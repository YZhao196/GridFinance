"""The shared half of live bank sync (§22).

A feed (today, Redbark) fetches accounts and rows into a :class:`FetchResult`; this module
owns the part every feed shares: currency policy, account adoption, the per-account
high-water mark, the overlap window and the import pipeline.

**Failure must never look like success.** A revoked connection, a lapsed subscription and
an expired consent all surface as an explicit error, because a silent "no new
transactions" is the failure mode that makes a user stop trusting the app.
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
from typing import Any, Protocol
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

from finance_tool.engine import importers as imp
from finance_tool.store.entities import Account, Rule
from finance_tool.store.secrets import Secrets
from finance_tool.store.store import StoreView, new_id
from finance_tool.words import plural

DEFAULT_TIMEOUT = 25.0
DEFAULT_LOOKBACK_DAYS = 90
# Banks post a transaction days after it happens, so a strictly incremental fetch misses
# anything that lands late. The window is pulled back by a few days and dedupe absorbs
# the overlap, which costs nothing and is the difference between a complete ledger and a
# quietly incomplete one.
OVERLAP_DAYS = 5


# ------------------------------------------------------------------------ failures


class SyncError(Exception):
    """Anything that stopped a sync from happening. Always shown, never swallowed."""

    def __init__(self, message: str, *, status: int | None = None, kind: str = "error"):
        super().__init__(message)
        self.message = message
        self.status = status
        self.kind = kind

    @property
    def needs_reconnect(self) -> bool:
        """A consent that has to be redone: revoked, lapsed, or rejected (§22)."""
        return self.kind in {"revoked", "lapsed", "unauthorised"} or self.status in {401, 402, 403}

    @property
    def is_transient(self) -> bool:
        return self.status is not None and self.status >= 500

    def __str__(self) -> str:
        return self.message


# ----------------------------------------------------------------------- transport

@dataclass(frozen=True)
class Response:
    status: int
    body: bytes = b""
    headers: dict[str, str] = field(default_factory=dict)

    @property
    def text(self) -> str:
        return self.body.decode("utf-8", errors="replace")

    def json(self) -> Any:
        try:
            return json.loads(self.text)
        except ValueError as exc:
            raise SyncError("the bridge returned something that is not JSON") from exc


class Transport(Protocol):
    """The seam tests stub. Everything above it is protocol logic; nothing below is."""

    def request(self, method: str, url: str, *, data: bytes | None = None,
                headers: dict[str, str] | None = None) -> Response: ...


class _SameHostRedirect(HTTPRedirectHandler):
    """Never carry a bearer key to a different host after a redirect."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if urlsplit(req.full_url).hostname != urlsplit(newurl).hostname:
            return None
        return super().redirect_request(req, fp, code, msg, headers, newurl)


_OPENER = build_opener(_SameHostRedirect)


class UrllibTransport:
    """The real one: stdlib only, no new dependency (§22)."""

    def __init__(self, timeout: float = DEFAULT_TIMEOUT):
        self.timeout = timeout

    def request(self, method: str, url: str, *, data: bytes | None = None,
                headers: dict[str, str] | None = None) -> Response:
        request = Request(url, data=data, headers=headers or {}, method=method)
        try:
            with _OPENER.open(request, timeout=self.timeout) as handle:
                return Response(status=handle.status, body=handle.read(),
                                headers=dict(handle.headers))
        except HTTPError as exc:
            # An HTTP error is a response with a status, and the status is the message.
            return Response(status=exc.code, body=exc.read() or b"", headers=dict(exc.headers or {}))
        except URLError as exc:
            raise SyncError(f"could not reach the bridge: {exc.reason}") from exc
        except OSError as exc:
            raise SyncError(f"could not reach the bridge: {exc}") from exc


# ------------------------------------------------------------------------ payloads


@dataclass(frozen=True)
class RemoteTransaction:
    id: str
    amount: float
    description: str
    posted: date | None = None
    posted_epoch: int = 0
    pending: bool = False
    transacted_at: int = 0
    merchant: str | None = None
    category: str | None = None


@dataclass(frozen=True)
class RemoteAccount:
    id: str
    name: str = ""
    currency: str = ""
    balance: float | None = None
    transactions: list[RemoteTransaction] = field(default_factory=list)
    account_type: str = ""
    masked: str = ""
    available: float | None = None
    connection_id: str | None = None

    @property
    def latest_epoch(self) -> int:
        return max((t.posted_epoch for t in self.transactions), default=0)


@dataclass(frozen=True)
class FetchResult:
    accounts: list[RemoteAccount] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    raw: dict[str, Any] = field(default_factory=dict)
    # Per-account failures from a feed that otherwise worked. A whole-feed failure is a
    # SyncError; these are the accounts inside it that could not be read.
    errors: list[str] = field(default_factory=list)
    failed_ids: list[str] = field(default_factory=list)
    skipped_pending: int = 0
    provider: str = ""

    @property
    def transactions(self) -> int:
        return sum(len(a.transactions) for a in self.accounts)


def _date_epoch(when: date) -> int:
    return int(datetime(when.year, when.month, when.day, tzinfo=timezone.utc).timestamp())


def epoch_to_date(epoch: Any) -> date | None:
    """Feed timestamps are unix seconds; a pending row has ``0`` and no date."""
    try:
        seconds = int(epoch)
    except (TypeError, ValueError):
        return None
    if seconds <= 0:
        return None
    try:
        return datetime.fromtimestamp(seconds, tz=timezone.utc).date()
    except (OverflowError, OSError, ValueError):
        return None


# --------------------------------------------------------------------------- gating


FEED_PROVIDERS = ("redbark",)


def provider_for(view: StoreView, secrets: Secrets | None = None,
                 wanted: str | None = None) -> str:
    """Which live feed to use: explicit, then stored, then whether its key exists."""
    if wanted:
        name = wanted.strip().lower()
        return name if name in FEED_PROVIDERS else ""
    stored = (view.settings.feed_provider or "").strip().lower()
    if stored in FEED_PROVIDERS:
        return stored
    if secrets is None:
        return ""
    return "redbark" if secrets.has("feed_redbark") else ""


def sync_enabled(view: StoreView, secrets: Secrets | None = None) -> bool:
    """Off by default, so file import remains the always-on path (§22)."""
    if not view.settings.enable_bank_sync:
        return False
    if secrets is None:
        return True
    return bool(provider_for(view, secrets))


# -------------------------------------------------------------------------- the sync


@dataclass(frozen=True)
class SyncResult:
    """A sync's outcome, in a shape that cannot be mistaken for "nothing new"."""

    ok: bool = False
    summary: imp.ImportSummary = field(default_factory=imp.ImportSummary)
    error: SyncError | None = None
    accounts: int = 0
    skipped_accounts: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    marks: dict[str, int] = field(default_factory=dict)
    settled: int = 0
    provider: str = ""
    failed_accounts: int = 0
    pending_settled: int = 0
    pending_dropped: int = 0

    @property
    def needs_reconnect(self) -> bool:
        return self.error is not None and self.error.needs_reconnect

    @property
    def imported(self) -> int:
        return self.summary.imported

    def describe(self) -> str:
        if not self.ok:
            return f"Sync failed: {self.error}" if self.error else "Sync failed"
        parts = [self.summary.describe()]
        if self.settled:
            parts.append(f"{self.settled} marked paid")
        if self.pending_settled or self.pending_dropped:
            parts.append(
                f"{plural(self.pending_settled, 'pending transaction')} settled, "
                f"{self.pending_dropped} dropped")
        if self.failed_accounts:
            parts.append(f"{plural(self.failed_accounts, 'account')} failed")
        if self.skipped_accounts:
            parts.append(f"{plural(len(self.skipped_accounts), 'account')} skipped")
        return "; ".join(parts)


def _unlinked_match(store, remote: RemoteAccount) -> Account | None:
    """A manually created account this remote account probably is.

    A statement-first user has an account with no external id; matching it by masked
    number, then by name, avoids a second copy of the same money. An account with a stale
    external id but no provider is still unowned by any feed, so it is adoptable too. Only
    an unambiguous match is adopted — two candidate accounts is a question, not a guess.
    """
    candidates = [
        account for account in store.view().accounts
        if (not account.external_id or not account.provider)
        and (not account.currency or not remote.currency
             or account.currency.strip().upper() == remote.currency.strip().upper())
        # Two different masked numbers are two different accounts, whatever the names.
        and not (account.masked and remote.masked and account.masked != remote.masked)
    ]
    if remote.masked:
        matches = [account for account in candidates
                   if account.masked and account.masked == remote.masked]
        if len(matches) == 1:
            return matches[0]
    if remote.name:
        matches = [account for account in candidates
                   if account.name.casefold() == remote.name.casefold()]
        if len(matches) == 1:
            return matches[0]
    return None


def _local_account(store, remote: RemoteAccount, provider: str, today: date,
                   *, update_balance: bool = True) -> Account:
    existing = store.view().account_by_external(remote.id, provider=provider)
    changed = False
    if existing is None:
        existing = _unlinked_match(store, remote)
        if existing is None:
            balance = (remote.balance if update_balance and remote.balance is not None
                       else None)
            return store.add("accounts", Account(
                id=new_id("accounts"), name=remote.name,
                kind=remote.account_type or "transaction",
                balance=balance if balance is not None else 0.0,
                balance_as_of=today if balance is not None else None,
                currency=remote.currency, external_id=remote.id, provider=provider,
                masked=remote.masked,
            ))
        existing.external_id = remote.id
        existing.provider = provider
        changed = True

    # Names, kinds and masked numbers are the user's to rename; the feed fills them
    # only when they are empty. The balance is the feed's to state, but never over a
    # figure dated later than the feed's reading, and never into another currency.
    if remote.name and not existing.name:
        existing.name = remote.name
        changed = True
    newer = existing.balance_as_of is None or today >= existing.balance_as_of
    if (update_balance and remote.balance is not None
            and existing.balance != remote.balance and newer):
        existing.balance = remote.balance
        existing.balance_as_of = today
        changed = True
    if remote.currency and not existing.currency:
        existing.currency = remote.currency
        changed = True
    if remote.account_type and not existing.kind:
        existing.kind = remote.account_type
        changed = True
    if remote.masked and not existing.masked:
        existing.masked = remote.masked
        changed = True
    if not existing.provider:
        existing.provider = provider
        changed = True
    if changed:
        # Account figures feed net worth, so a hook cache keyed on store.version must
        # notice a balance that moved.
        store.version += 1
    return existing


def _since_for(store, remote_id: str, *, provider: str | None = None,
               today: date, lookback_days: int) -> date:
    account = store.view().account_by_external(remote_id, provider=provider)
    if account is None or not account.high_water:
        return today - timedelta(days=lookback_days)
    marked = epoch_to_date(account.high_water) or today
    return marked - timedelta(days=OVERLAP_DAYS)


def _start_for(store, provider: str, *, today: date, lookback_days: int) -> date:
    """The earliest window any account of this provider needs.

    Scoped to the provider: an account from a different feed must not drag this feed's
    start date backwards.
    """
    marks = [
        _since_for(store, account.external_id, provider=provider, today=today,
                   lookback_days=lookback_days)
        for account in store.view().accounts
        if account.external_id and account.provider == provider
        # A skipped foreign-currency account never advances, so it must not pin the window.
        and (not account.currency or not store.settings.currency
             or account.currency.strip().upper() == store.settings.currency.strip().upper())
    ]
    return min(marks) if marks else today - timedelta(days=lookback_days)


def _protected_ids(store) -> set[str]:
    """Ids of transactions something the user or the app acted on points at.

    Reconciliation stores no link from a bank row to a plan occurrence (``Item.paid`` is
    just a list of dates), so the only recorded link is an assistant ``settle_bill`` audit
    entry naming the transaction. Hand-marked payments are guessed by ``_looks_hand_paid``.
    """
    from finance_tool.engine import transfers
    from finance_tool.engine.categorise import SEED_PREFIX

    doc = store.doc
    ids = {item.transaction_id for item in doc.reviews}
    for entry in doc.audit:
        ids.add(entry.target)
        ids.update(re.findall(r"transaction (\S+)", entry.detail or ""))
    for pair in transfers.detect_transfers(store.view()):
        ids.update((pair.debit_id, pair.credit_id))
    ids.update(t.id for t in doc.transactions
               if t.rule_id and not t.rule_id.startswith(SEED_PREFIX))
    return ids


def _looks_hand_paid(store, txn) -> bool:
    """A guess, since no link is stored: the amount of a bill marked paid within five days."""
    return any(abs(abs(txn.amount) - abs(item.amount)) < 0.005
               and any(abs((txn.date - paid).days) <= 5 for paid in item.paid)
               for item in store.doc.items)


def _hand_touched(txn, protected: set[str]) -> bool:
    """A row someone shaped or something refers to (category chosen, note, tag, transfer,
    user rule, review item, audit link) is never dropped."""
    return bool(txn.note or txn.tags or imp.cats.is_transfer(txn.category)
                or txn.category_source not in ("", "rule", "bank")
                or txn.id in protected)


def _settle_pending(store, account: str, usable: list[imp.RawTxn], *, source: str,
                    since: date | None, prune: bool) -> tuple[int, int]:
    """Make stored pending rows follow the feed; returns (settled, dropped).

    A pending row whose id comes back posted (or with a new amount) is updated in place;
    one whose id no longer appears inside the fetched window was replaced under a new id,
    so it is dropped rather than counted beside its posted twin, unless something refers
    to it.
    """
    held = {t.external_id: t for t in store.doc.transactions
            if t.account == account and t.external_id and t.status == "pending"}
    if not held:
        return 0, 0
    prints = {p.external_id: p.fingerprint for p in imp.plan_import(
        [], usable, source=source, account=account, identity_source="import").rows
        if p.external_id}
    returned = {raw.external_id for raw in usable if raw.external_id}
    settled = dropped = 0
    for raw in usable:
        txn = held.get(raw.external_id)
        if txn is None or (raw.status == "pending" and raw.amount == txn.amount
                           and raw.date == txn.date):
            continue
        txn.status, txn.amount, txn.date = raw.status, raw.amount, raw.date
        txn.fingerprint = prints.get(raw.external_id) or txn.fingerprint
        settled += 1
    if prune and since is not None:
        candidates = {ext: t for ext, t in held.items()
                      if ext not in returned and t.date and t.date >= since}
        protected = _protected_ids(store) if candidates else set()
        # A hand-paid bill's flag lives on the bill, so its look-alike pending row is only
        # worth keeping while nothing posted stands in for it: beside a twin it counts twice.
        posted = [*(r for r in usable if r.status != "pending"),
                  *(r for r in store.doc.transactions
                    if r.account == account and r.status != "pending")]
        stale = {id(t) for t in candidates.values() if not _hand_touched(t, protected) and not (
            _looks_hand_paid(store, t)
            and not any(r.amount == t.amount and r.date and abs((r.date - t.date).days) <= 5
                        for r in posted))}
        # A protected row (tagged, noted, ruled...) whose bank re-issued it posted under a new
        # id IS that transaction: adopt the posted identity so the import sees it as already
        # held, and the user's tag stays on one row instead of beside a double.
        known = {t.external_id for t in store.doc.transactions
                 if t.account == account and t.external_id}
        twins = [raw for raw in usable if raw.status != "pending" and raw.external_id
                 and raw.external_id not in known]
        for t in candidates.values():
            if id(t) in stale:
                continue
            near = [raw for raw in twins if raw.amount == t.amount and raw.date
                    and abs((raw.date - t.date).days) <= 3]
            if len(near) != 1:
                continue  # none, or ambiguous: leave both and let the user decide
            raw = near[0]
            twins.remove(raw)
            t.external_id, t.status, t.date = raw.external_id, raw.status, raw.date
            t.fingerprint = prints.get(raw.external_id) or t.fingerprint
            settled += 1
        if stale:
            store.doc.transactions[:] = [t for t in store.doc.transactions
                                         if id(t) not in stale]
            dropped = len(stale)
    if settled or dropped:
        store.version += 1
    return settled, dropped


def apply_fetch(
    store,
    fetched: FetchResult,
    *,
    provider: str,
    today: date,
    imported_at: datetime | None = None,
    rules: list[Rule] | None = None,
    warn_missing_balance: bool = True,
    since: date | None = None,
) -> SyncResult:
    """Put a feed's accounts and rows through the import pipeline.

    This is the half every provider shares: currency policy, account upsert, the
    high-water mark, and the promise that an undated row is counted rather than dropped.
    A transaction-only feed (a Google Sheet) has no balances, so it turns that warning
    off rather than repeating it on every refresh.
    """
    currency = (store.settings.currency or "").strip().upper()
    summaries: list[imp.ImportSummary] = []
    skipped: list[str] = []
    warnings = list(fetched.warnings)
    warnings.extend(fetched.errors)
    if fetched.skipped_pending:
        warnings.append(f"{plural(fetched.skipped_pending, 'pending transaction was', 'pending transactions were')} skipped")
    marks_out: dict[str, int] = {}
    settled_rows = dropped_rows = 0

    for remote in fetched.accounts:
        foreign = bool(remote.currency and remote.currency.upper() != currency)
        local = _local_account(store, remote, provider, today,
                               update_balance=not foreign)
        if (warn_missing_balance and remote.balance is None
                and local.balance_as_of is None and not local.balance):
            warnings.append(
                f"{remote.name}: the feed did not report a balance; it was recorded as "
                "unknown")

        if foreign:
            # §22: flagged, never summed. The account and its balance are recorded so it
            # is visible, and not one transaction from it is imported. Its balance is not
            # written into the local currency either.
            skipped.append(f"{remote.name} ({remote.currency})")
            warnings.append(
                f"{remote.name} is in {remote.currency} and the app works in {currency}; "
                "its transactions were not imported")
            continue

        if not local.currency:
            local.currency = currency
            store.version += 1

        usable: list[imp.RawTxn] = []
        undated = 0
        for txn in remote.transactions:
            if txn.posted is None:
                undated += 1
                continue
            description = (imp.clean_description(txn.description)
                           or txn.merchant or "Unknown transaction")
            usable.append(imp.RawTxn(
                date=txn.posted, amount=txn.amount, description=description,
                external_id=txn.id or None,
                merchant=txn.merchant or imp.guess_merchant(description),
                raw={"provider_category": txn.category},
                status="pending" if txn.pending else "posted",
                identity_description=txn.description,
            ))
        if undated:
            # Counted and said out loud. A transaction the feed sent with a date this
            # app cannot read must not disappear into "no new transactions".
            warnings.append(
                f"{plural(undated, 'transaction')} from {remote.name} had no readable date and "
                "were not imported")

        done, gone = _settle_pending(
            store, local.id, usable, source=f"{provider}:{remote.id}", since=since,
            prune=remote.id not in fetched.failed_ids
            and store.settings.feed_include_pending)
        settled_rows += done
        dropped_rows += gone
        summary = imp.import_rows(
            store, usable, source=f"{provider}:{remote.id}", account=local.id,
            rules=rules, now=imported_at,
            # Same identity as a statement import, so the same transaction arriving from
            # both a feed and a file is recognised as one row.
            identity_source="import",
        )
        summaries.append(summary)

        if remote.id in fetched.failed_ids:
            high_water = local.high_water or 0
        elif remote.latest_epoch:
            high_water = max(remote.latest_epoch, local.high_water or 0)
        else:
            # The feed was read through today and had nothing to import. Record that, so
            # an empty account does not re-request the whole lookback window forever.
            high_water = max(_date_epoch(today), local.high_water or 0)
        if high_water != (local.high_water or 0):
            local.high_water = high_water
            # The watermark is part of what a caller persists; a run that imported no
            # rows but moved it must still look like a change.
            store.version += 1
        marks_out[remote.id] = high_water

    if not fetched.accounts:
        warnings.append("the feed returned no accounts")

    summary = imp.rolled_up_import_summaries(summaries)
    if fetched.errors and len(fetched.errors) >= max(1, len(fetched.accounts)):
        # Every account failed. That is a failed sync, not an empty one. A single failed
        # account beside healthy ones is a partial success: ok stays true, and
        # ``describe`` names the failure.
        return SyncResult(
            ok=False,
            summary=summary,
            error=SyncError("; ".join(fetched.errors), kind="error"),
            accounts=len(fetched.accounts),
            skipped_accounts=skipped,
            warnings=warnings,
            marks=marks_out,
            provider=provider,
            failed_accounts=len(fetched.errors),
            pending_settled=settled_rows,
            pending_dropped=dropped_rows,
        )

    return SyncResult(
        ok=True,
        summary=summary,
        accounts=len(fetched.accounts),
        skipped_accounts=skipped,
        warnings=warnings,
        marks=marks_out,
        provider=provider,
        failed_accounts=len(fetched.errors),
        pending_settled=settled_rows,
        pending_dropped=dropped_rows,
    )


def _no_credential(name: str) -> SyncResult:
    return SyncResult(ok=False, error=SyncError(
        f"no {name} credential is configured — reconnect required",
        status=401, kind="unauthorised"))


def run_sync(
    store,
    secrets: Secrets,
    *,
    today: date,
    imported_at: datetime | None = None,
    transport: Transport | None = None,
    rules: list[Rule] | None = None,
    provider: str | None = None,
    on_store: Callable[[Callable[[], Any]], Any] | None = None,
) -> SyncResult:
    """What the UI calls: pick a provider, read its credential, sync.

    ``on_store`` runs a step on the thread that owns the store, so the network call can
    happen elsewhere without holding it; without one, every step runs inline.
    """
    run = on_store or (lambda fn: fn())

    def prepare():
        if not store.settings.enable_bank_sync:
            return SyncResult(ok=False, error=SyncError(
                "bank sync is turned off in Settings", kind="disabled"))
        if provider is not None and provider.strip().lower() not in FEED_PROVIDERS:
            return SyncResult(ok=False, error=SyncError(
                f"unknown feed provider {provider!r}", kind="disabled"))
        selected = provider_for(store.view(), secrets, provider)
        if not selected:
            return SyncResult(ok=False, error=SyncError(
                "no bank connection is configured — reconnect required",
                status=401, kind="unauthorised"))
        start = _start_for(store, selected, today=today, lookback_days=DEFAULT_LOOKBACK_DAYS)
        return selected, start, store.settings.feed_include_pending

    planned = run(prepare)
    if isinstance(planned, SyncResult):
        return planned
    selected, start, include_pending = planned
    from finance_tool.engine import feeds

    try:
        key = secrets.feed_redbark
        if not key:
            return _no_credential("Redbark")
        fetched = feeds.fetch_redbark(
            key, since=start, today=today, include_pending=include_pending,
            transport=transport)
    except SyncError as exc:
        return SyncResult(ok=False, error=exc, provider=selected)
    return run(lambda: apply_fetch(store, fetched, provider=selected, today=today,
                                   imported_at=imported_at, rules=rules, since=start))


def high_water_date(store, remote_id: str, provider: str | None = None) -> date | None:
    account = store.view().account_by_external(remote_id, provider=provider)
    return epoch_to_date(account.high_water) if account and account.high_water else None
