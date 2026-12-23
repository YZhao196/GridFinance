"""A link-shared Google Sheet as a read-only feed (§22).

Redbark's Saver plan writes transactions to a Google Sheet but does not include the API,
so the sheet is the way in for those users. It is also a plain spreadsheet feed: any
sheet with the same columns works.

The sheet must be shared as "anyone with the link (Viewer)". That link *is* the
credential, so it is a deliberate trade-off — no Google Cloud project, no OAuth client,
no service-account key, and anyone who obtains the link can read the sheet. The UI and
the docs say so.

Rows are mapped into the same :class:`~finance_tool.engine.sync.FetchResult` the API
produces. Google's export endpoint sends no ETag and forbids caching, so each refresh
fetches the CSV and hashes it; identical content is a no-op, and changed content imports
only the rows the store does not already have.
"""

from __future__ import annotations

import csv
import hashlib
import io
import re
from collections.abc import Callable
from dataclasses import dataclass, replace
from datetime import date, datetime, timezone
from typing import Any, Protocol
from urllib.error import HTTPError, URLError
from urllib.parse import parse_qs, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

from finance_tool.engine import importers as imp
from finance_tool.engine import sync
from finance_tool.engine.sync import FetchResult, RemoteAccount, RemoteTransaction
from finance_tool.words import plural

MAX_SHEET_BYTES = 8 * 1024 * 1024
DEFAULT_TIMEOUT = 25.0
PENDING_STATUSES = {"pending", "authorised", "authorized"}

_SHEET_PATH = re.compile(r"^/spreadsheets/d/([A-Za-z0-9_-]+)(?:/|$)")
_GID = re.compile(r"^\d{1,12}$")
_SPACE = re.compile(r"[^a-z0-9]+")

# The canonical names a column may use. Redbark's "Transactions only" layout uses the
# first spelling; the rest are what a hand-made sheet tends to call the same thing.
_COLUMNS = {
    "id": ("transaction id", "transactionid", "id"),
    "date": ("date", "local date", "transaction date"),
    "post_date": ("post date", "posted date", "posted"),
    "amount": ("amount", "value"),
    "currency": ("currency", "ccy"),
    "direction": ("direction", "debit credit", "dr cr"),
    "description": ("description", "narrative", "details", "memo"),
    "merchant": ("merchant", "merchant name", "payee"),
    "category": ("category", "custom category", "category name"),
    "account": ("account", "account name"),
    "status": ("status",),
}


class SheetError(ValueError):
    """A sheet that cannot be read, with a reason a person can act on."""


@dataclass(frozen=True)
class SheetResponse:
    status: int
    body: bytes = b""


@dataclass(frozen=True)
class SheetOutcome:
    result: sync.SyncResult
    digest: str
    changed: bool


@dataclass(frozen=True)
class SheetRow:
    account: str
    transaction_id: str
    posted: date | None
    amount: float | None
    description: str
    merchant: str | None
    category: str | None
    currency: str
    pending: bool


class Transport(Protocol):
    def fetch(self, url: str) -> SheetResponse: ...


class _GoogleRedirect(HTTPRedirectHandler):
    """Only Google's own export hosts; a sheet link is not a general URL fetcher."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        host = urlsplit(newurl).hostname or ""
        if host != "docs.google.com" and not host.endswith(".googleusercontent.com"):
            return None
        return super().redirect_request(req, fp, code, msg, headers, newurl)


_OPENER = build_opener(_GoogleRedirect)


class UrllibSheetTransport:
    def __init__(self, timeout: float = DEFAULT_TIMEOUT):
        self.timeout = timeout

    def fetch(self, url: str) -> SheetResponse:
        request = Request(url, headers={"User-Agent": "gridfinance", "Accept": "text/csv"})
        try:
            with _OPENER.open(request, timeout=self.timeout) as handle:
                length = int(handle.headers.get("Content-Length") or 0)
                if length > MAX_SHEET_BYTES:
                    raise SheetError("the sheet is larger than 8 MB")
                body = handle.read(MAX_SHEET_BYTES + 1)
                if len(body) > MAX_SHEET_BYTES:
                    raise SheetError("the sheet is larger than 8 MB")
                return SheetResponse(200, body)
        except HTTPError as exc:
            if exc.code == 404:
                raise SheetError("Google could not find that sheet — check the link") from exc
            if exc.code in (401, 403):
                raise SheetError(
                    "Google refused the sheet — share it as 'Anyone with the link "
                    "(Viewer)' and try again") from exc
            if exc.code == 429:
                raise SheetError("Google rate-limited the sheet; try again shortly") from exc
            if exc.code >= 500:
                raise SheetError(f"Google is unwell (HTTP {exc.code})") from exc
            raise SheetError(f"Google returned HTTP {exc.code}") from exc
        except URLError as exc:
            raise SheetError(f"could not reach Google: {exc.reason}") from exc
        except OSError as exc:
            raise SheetError(f"could not reach Google: {exc}") from exc


def export_url(raw: str) -> str:
    """The CSV export URL behind a Sheets link, with its tab's gid kept."""
    text = str(raw or "").strip()
    if not text:
        raise SheetError("paste the Google Sheet link")
    parts = urlsplit(text)
    if parts.scheme != "https" or parts.hostname != "docs.google.com":
        raise SheetError("the sheet link must be an https://docs.google.com/spreadsheets link")
    match = _SHEET_PATH.match(parts.path)
    if not match:
        raise SheetError("that is not a Google Sheets link")
    gid = "0"
    for query in (parts.query, parts.fragment):
        if not query:
            continue
        values = parse_qs(query)
        if values.get("gid"):
            gid = str(values["gid"][0])
            break
    if not _GID.fullmatch(gid):
        gid = "0"
    return (f"https://docs.google.com/spreadsheets/d/{match.group(1)}"
            f"/export?format=csv&gid={gid}")


def _column_map(fieldnames: list[str] | None) -> dict[str, str]:
    headers = [str(name or "").lstrip("﻿") for name in (fieldnames or [])]
    by_norm = {_SPACE.sub(" ", header.strip().lower()).strip(): header for header in headers}
    found: dict[str, str] = {}
    for key, names in _COLUMNS.items():
        for name in names:
            if name in by_norm:
                found[key] = by_norm[name]
                break
    return found


def _text(row: dict, column: str | None) -> str:
    if not column:
        return ""
    return str(row.get(column) or "").strip()


def _date(value: str) -> date | None:
    text = str(value or "").strip()
    return imp.parse_date(text) if text else None


def _pending(status: str) -> bool:
    return status.strip().lower() in PENDING_STATUSES


def parse_csv(text: str) -> tuple[list[SheetRow], int]:
    """Rows and the count that could not be read. Raises when the columns are missing."""
    if not str(text or "").strip():
        raise SheetError("the sheet is empty")
    reader = csv.DictReader(io.StringIO(text.lstrip("﻿")))
    columns = _column_map(reader.fieldnames)
    missing = [name for name in ("date", "amount", "account") if name not in columns]
    if missing:
        found = ", ".join(str(name) for name in (reader.fieldnames or []) if name) or "none"
        raise SheetError(
            "the sheet needs Date, Amount and Account columns; it has: " + found)

    rows: list[SheetRow] = []
    unreadable = 0
    for raw in reader:
        if not any(str(value or "").strip() for value in raw.values()):
            continue
        account = _text(raw, columns["account"])
        posted = _date(_text(raw, columns["date"])) or _date(_text(raw, columns.get("post_date")))
        amount = imp.parse_amount(_text(raw, columns["amount"]))
        if not account or posted is None or amount is None:
            unreadable += 1
            continue
        direction = _text(raw, columns.get("direction")).lower()
        if direction.startswith(("debit", "dr", "withdraw")) and amount > 0:
            amount = -amount
        elif direction.startswith(("credit", "cr", "deposit")) and amount < 0:
            amount = -amount
        currency = _text(raw, columns.get("currency")).upper()
        merchant = _text(raw, columns.get("merchant"))
        category = _text(raw, columns.get("category"))
        rows.append(SheetRow(
            account=account,
            transaction_id=_text(raw, columns.get("id")),
            posted=posted,
            amount=amount,
            description=_text(raw, columns.get("description")),
            merchant=merchant or None,
            category=category or None,
            currency=currency,
            pending=_pending(_text(raw, columns.get("status"))),
        ))
    return rows, unreadable


def _account_key(store, name: str) -> str:
    """A stable id for the row's account, reusing an existing account when there is one.

    A Redbark API account keeps its ``acct_…`` id, so switching between the API and the
    sheet does not make a second copy of the same money. A manual account is adopted by
    name inside the import pipeline; a new one gets a sheet-scoped id.
    """
    matches = [account for account in store.view().accounts
               if account.name.casefold() == name.casefold()]
    if len(matches) == 1:
        return matches[0].external_id or f"sheet:{name.casefold()}"
    return f"sheet:{name.casefold()}"


def build_fetch(store, rows: list[SheetRow], *, include_pending: bool) -> FetchResult:
    groups: dict[str, dict] = {}
    skipped = 0
    for row in rows:
        if row.pending and not include_pending:
            skipped += 1
            continue
        key = _account_key(store, row.account)
        group = groups.setdefault(key, {"name": row.account, "currency": "",
                                        "transactions": []})
        if not group["currency"] and row.currency:
            group["currency"] = row.currency
        group["transactions"].append(RemoteTransaction(
            id=row.transaction_id,
            amount=row.amount,
            description=row.description,
            posted=row.posted,
            posted_epoch=int(datetime(row.posted.year, row.posted.month, row.posted.day,
                                      tzinfo=timezone.utc).timestamp()),
            pending=row.pending,
            merchant=row.merchant,
            category=row.category,
        ))
    accounts = [
        RemoteAccount(id=key, name=str(group["name"]), currency=group["currency"],
                      transactions=group["transactions"])
        for key, group in groups.items()
    ]
    return FetchResult(accounts=accounts, skipped_pending=skipped, provider="sheets")


def run_sheet_sync(
    store,
    *,
    url: str,
    today: date,
    include_pending: bool,
    digest: str = "",
    transport: Transport | None = None,
    imported_at: datetime | None = None,
    on_store: Callable[[Callable[[], Any]], Any] | None = None,
) -> SheetOutcome:
    """One refresh: fetch the CSV, hash it, and import only when its bytes changed.

    ``on_store`` runs the store-touching part on the store's thread so the fetch does not
    hold it; without one it runs inline.
    """
    response = (transport or UrllibSheetTransport()).fetch(export_url(url))
    current = hashlib.sha256(response.body).hexdigest()
    if digest and current == digest:
        return SheetOutcome(sync.SyncResult(ok=True, provider="sheets"),
                            current, changed=False)
    return (on_store or (lambda fn: fn()))(lambda: _import_sheet(
        store, response, current, today=today, include_pending=include_pending,
        imported_at=imported_at))


def _import_sheet(store, response, current, *, today, include_pending, imported_at):
    text = response.body.decode("utf-8-sig", errors="replace")
    rows, unreadable = parse_csv(text)
    fetched = build_fetch(store, rows, include_pending=include_pending)
    warnings = list(fetched.warnings)
    if unreadable:
        warnings.append(f"{plural(unreadable, 'sheet row')} could not be read")
    if not rows:
        warnings.append("the sheet has no transaction rows")
    fetched = replace(fetched, warnings=warnings)

    result = sync.apply_fetch(store, fetched, provider="redbark", today=today,
                              imported_at=imported_at, warn_missing_balance=False)
    return SheetOutcome(result, current, changed=True)
