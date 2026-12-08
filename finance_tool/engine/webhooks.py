"""Redbark's signed webhook (§22).

Redbark POSTs ``transactions.synced`` events, not API responses: snake_case fields,
amounts as integers in the currency's smallest unit, dates in ``local_date``, and a
HMAC-SHA256 signature over ``<timestamp>.<raw body>``. Large syncs arrive as several
chunks, and redelivery is normal, so every event is applied as an upsert.

The payload is mapped into the same :class:`~finance_tool.engine.sync.FetchResult` the
pull API produces, which means currency policy, account adoption, dedupe and the
import pipeline are shared rather than reimplemented here.
"""

from __future__ import annotations

import hashlib
import hmac
import re
import time
from datetime import date, datetime, timezone
from typing import Any

from finance_tool.engine import importers as imp
from finance_tool.engine import sync
from finance_tool.engine.sync import FetchResult, RemoteAccount, RemoteTransaction

EVENT = "transactions.synced"
MAX_CLOCK_SKEW = 300              # Redbark's replay window, in seconds
PENDING_STATUSES = {"pending", "authorised", "authorized"}

# Minor units. Redbark sends integers, and most currencies have two decimals, but a
# handful do not; treating 1000 JPY as 10.00 would be silently wrong by a factor of 100.
_ZERO_DECIMAL = {"BIF", "CLP", "DJF", "GNF", "ISK", "JPY", "KMF", "KRW", "PYG",
                 "RWF", "UGX", "UYI", "VND", "VUV", "XAF", "XOF", "XPF"}
_THREE_DECIMAL = {"BHD", "IQD", "JOD", "KWD", "LYD", "OMR", "TND"}

_INTEGER = re.compile(r"^[+-]?\d+$")


class WebhookError(ValueError):
    """A payload that cannot be applied, as opposed to one that is merely unknown."""


def minor_units(currency: str | None) -> int:
    code = str(currency or "AUD").upper()
    if code in _ZERO_DECIMAL:
        return 0
    if code in _THREE_DECIMAL:
        return 3
    return 2


def verify_signature(secret: str, timestamp: str, signature: str, body: bytes,
                     *, now: float | None = None) -> bool:
    """Whether a delivery is authentic and fresh, per Redbark's documented scheme."""
    if not secret or not timestamp or not signature:
        return False
    try:
        sent = int(str(timestamp).strip())
    except (TypeError, ValueError):
        return False
    if abs((time.time() if now is None else now) - sent) > MAX_CLOCK_SKEW:
        return False
    expected = hmac.new(secret.encode("utf-8"),
                        str(timestamp).encode("utf-8") + b"." + body,
                        hashlib.sha256).hexdigest()
    provided = str(signature).strip()
    if provided.startswith("sha256="):
        provided = provided[7:]
    return hmac.compare_digest(expected, provided)


def _first(row: dict, *names: str, default: Any = None) -> Any:
    for name in names:
        value = row.get(name)
        if value not in (None, ""):
            return value
    return default


def _date(value: Any) -> date | None:
    text = str(value or "").strip()
    if not text:
        return None
    return imp.parse_date(text[:10])


def _epoch(when: date | None) -> int:
    if when is None:
        return 0
    return int(datetime(when.year, when.month, when.day, tzinfo=timezone.utc).timestamp())


def _amount(raw: Any, currency: str) -> float | None:
    """Smallest-unit integers become major units; anything else is read as major units."""
    if raw is None or isinstance(raw, bool):
        return None
    if isinstance(raw, int):
        units = minor_units(currency)
        return round(raw / 10 ** units, units)
    text = str(raw).strip()
    if not text:
        return None
    if _INTEGER.match(text):
        units = minor_units(currency)
        return round(int(text) / 10 ** units, units)
    return imp.parse_amount(text)


def _masked(label: Any) -> str:
    digits = "".join(ch for ch in str(label or "") if ch.isdigit())
    return f"****{digits[-4:]}" if len(digits) >= 4 else ""


def _map_transaction(row: dict, currency: str) -> RemoteTransaction | None:
    txn_id = _first(row, "id", "transaction_id")
    posted = _date(_first(row, "local_date", "post_date", "transaction_date"))
    amount = _amount(_first(row, "amount"), currency)
    if not txn_id or posted is None or amount is None:
        return None

    direction = str(row.get("direction") or "").lower()
    if direction == "debit" and amount > 0:
        amount = -amount
    elif direction == "credit" and amount < 0:
        amount = -amount

    status = str(row.get("status") or "posted").lower()
    description = str(_first(row, "description", "extended_description", "reference",
                             default="") or "")
    merchant = _first(row, "merchant_name", "merchant")
    category = _first(row, "category", "custom_category")
    return RemoteTransaction(
        id=str(txn_id),
        amount=amount,
        description=description,
        posted=posted,
        posted_epoch=_epoch(posted),
        pending=status in PENDING_STATUSES,
        merchant=str(merchant) if merchant else None,
        category=str(category) if category else None,
    )


def _rows(payload: dict) -> list[dict]:
    data = payload.get("data")
    if not isinstance(data, dict):
        raise WebhookError("the payload has no data object")
    rows: list[dict] = []
    for key in ("new", "updated"):
        value = data.get(key)
        if value is None:
            continue
        if not isinstance(value, list):
            raise WebhookError(f"the payload's data.{key} is not a list")
        rows.extend(row for row in value if isinstance(row, dict))
    return rows


def fetch_from_payload(payload: Any, *, include_pending: bool) -> tuple[FetchResult, str]:
    """A Redbark event as a FetchResult, plus the event type it carried."""
    if not isinstance(payload, dict):
        raise WebhookError("the webhook body is not a JSON object")
    event = str(payload.get("type") or "")
    if not event:
        raise WebhookError("the payload does not name an event type")
    if event != EVENT:
        return FetchResult(provider="redbark"), event

    groups: dict[str, dict[str, Any]] = {}
    warnings: list[str] = []
    skipped_pending = unreadable = 0
    for row in _rows(payload):
        account_id = _first(row, "account_public_id", "account_id")
        if not account_id:
            unreadable += 1
            continue
        currency = str(row.get("currency") or "AUD").upper()
        txn = _map_transaction(row, currency)
        if txn is None:
            unreadable += 1
            continue
        if txn.pending and not include_pending:
            skipped_pending += 1
            continue
        group = groups.setdefault(str(account_id), {
            "name": _first(row, "account_name", "account", default="Redbark account"),
            "masked": _masked(_first(row, "account", "account_number")),
            "currency": currency,
            "transactions": [],
        })
        group["transactions"].append(txn)

    accounts = [
        RemoteAccount(id=account_id, name=str(group["name"]),
                      currency=group["currency"], masked=group["masked"],
                      transactions=group["transactions"])
        for account_id, group in groups.items()
    ]
    if unreadable:
        warnings.append(f"{unreadable} webhook transaction(s) could not be read")
    return FetchResult(accounts=accounts, warnings=warnings,
                       skipped_pending=skipped_pending, provider="redbark"), event


def apply_event(store, payload: Any, *, today: date, include_pending: bool,
                now: datetime | None = None) -> dict:
    """Apply one ``transactions.synced`` delivery; redelivery is idempotent."""
    fetched, event = fetch_from_payload(payload, include_pending=include_pending)
    if event != EVENT:
        return {"ok": True, "ignored": event, "imported": 0, "accounts": 0,
                "warnings": []}
    result = sync.apply_fetch(store, fetched, provider="redbark", today=today,
                              imported_at=now, warn_missing_balance=False)
    return {
        "ok": result.ok,
        "event": event,
        "accounts": len(fetched.accounts),
        "imported": result.imported,
        "duplicates": result.summary.duplicates,
        "warnings": result.warnings,
        "text": result.describe(),
    }
