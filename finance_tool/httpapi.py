"""A read-only, CDR-shaped local API (§24).

This is not a Consumer Data Right implementation: there is no OAuth, no mTLS and no
accreditation. It exposes the same *data shapes* over ``127.0.0.1`` so a local tool can
read the ledger. The database is opened read-only for every request, and an optional PIN
hash gates the whole surface.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import logging
import re
import secrets
import sqlite3
import time
from dataclasses import dataclass, field
from datetime import date
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Callable
from urllib.parse import parse_qs, urlencode, urlsplit

from finance_tool import paths
from finance_tool.store import db as dbm
from finance_tool.store.secrets import load_secrets
from finance_tool.store.store import Store, StoreError

ACCOUNT_TYPES = {
    "transaction": "TRANS_AND_SAVINGS_ACCOUNTS",
    "savings": "SAVINGS",
    "credit_card": "CRED_AND_CHRG_CARDS",
    "loan": "RESIDENTIAL_MORTGAGES",
}
NOT_FOUND = "urn:au-cds:error:cds-all:Resource/NotFound"


PIN_ITERATIONS = 240_000
log = logging.getLogger("gridfinance.httpapi")


def hash_pin(pin: str) -> str:
    """Hash a PIN with a random salt and PBKDF2; never store a raw digest."""
    if not re.fullmatch(r"\d{8,32}", str(pin)):
        raise ValueError("A PIN is 8 to 32 digits.")
    salt = secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac("sha256", str(pin).encode("utf-8"), salt, PIN_ITERATIONS)
    return "pbkdf2-sha256${}${}${}".format(
        PIN_ITERATIONS,
        base64.b64encode(salt).decode("ascii"),
        base64.b64encode(digest).decode("ascii"),
    )


def verify_pin(pin: str, stored: str | None) -> bool:
    """Check a PIN against a current PBKDF2 hash or a legacy unsalted SHA-256 hash."""
    if not stored:
        return False
    if stored.startswith("pbkdf2-sha256$"):
        try:
            _, iterations, salt_b64, digest_b64 = stored.split("$", 3)
            salt = base64.b64decode(salt_b64)
            expected = base64.b64decode(digest_b64)
            actual = hashlib.pbkdf2_hmac("sha256", str(pin).encode("utf-8"),
                                         salt, int(iterations))
        except (ValueError, TypeError):
            return False
        return hmac.compare_digest(actual, expected)
    # Files written before the salted format keep working until the PIN is changed.
    legacy = hashlib.sha256(str(pin).encode("utf-8")).hexdigest()
    return hmac.compare_digest(legacy, stored)


@dataclass
class PinLimiter:
    """A small in-memory lockout so a short PIN cannot be guessed over loopback."""

    max_failures: int = 5
    window: float = 300.0
    lock_for: float = 300.0
    now: Callable[[], float] = time.monotonic
    failures: list[float] = field(default_factory=list)
    locked_until: float = 0.0

    def locked(self) -> bool:
        return self.now() < self.locked_until

    def record(self, ok: bool) -> None:
        if ok:
            self.failures.clear()
            self.locked_until = 0.0
            return
        moment = self.now()
        self.failures = [at for at in self.failures if moment - at < self.window]
        self.failures.append(moment)
        if len(self.failures) >= self.max_failures:
            self.locked_until = moment + self.lock_for


def _account_id(account) -> str:
    return account.external_id or f"acc_{account.id}"


def _account_payload(account) -> dict:
    payload = {
        "accountId": _account_id(account),
        "displayName": account.name,
        "accountType": ACCOUNT_TYPES.get(account.kind, "TRANS_AND_SAVINGS_ACCOUNTS"),
        "maskedNumber": account.masked or "",
        "currency": account.currency or "",
    "balance": {"currentBalance": account.balance},
    }
    return payload


def _transaction_payload(txn, account) -> dict:
    when = txn.date.isoformat() if txn.date else None
    payload = {
        "transactionId": txn.external_id or f"txn_{txn.id}",
        "accountId": _account_id(account),
        "isDetailAvailable": False,
        "type": "CREDIT" if txn.amount > 0 else "DEBIT",
        "status": (txn.status or "posted").upper(),
        "description": txn.description,
        "postingDateTime": f"{when}T00:00:00Z" if when else None,
        "valueDateTime": f"{(txn.value_date or txn.date).isoformat()}T00:00:00Z"
                         if (txn.value_date or txn.date) else None,
        "amount": txn.amount,
    }
    if txn.merchant:
        payload["reference"] = txn.merchant
    return payload


@dataclass
class Api:
    """The route logic, separated from the socket so it can be tested directly."""

    store_loader: Callable[[], Store] = field(
        default_factory=lambda: (lambda: Store.load(paths.DATA_DIR, create=False)))
    pin_hash: str | None = None
    limiter: PinLimiter = field(default_factory=PinLimiter)

    def get(self, path: str, headers: dict[str, str]) -> tuple[int, dict]:
        parts = urlsplit(path)
        route = parts.path.rstrip("/") or "/"
        if route == "/health":
            return 200, {"status": "ok"}

        if self.pin_hash and self.limiter.locked():
            return 429, {"errors": [{"code": "too-many-attempts",
                                     "title": "Too many PIN attempts; try again later."}]}
        if not self._authorised(headers):
            return 401, {"errors": [{"code": "unauthorised", "title": "Unauthorised"}]}

        try:
            store = self.store_loader()
        except (StoreError, dbm.StoreDatabaseError, sqlite3.DatabaseError, OSError) as exc:
            return 503, {"errors": [{"code": "store-unavailable", "title": str(exc)}]}

        if store.db_path is None or not store.db_path.exists():
            store.close()
            return 503, {"errors": [{"code": "store-unavailable",
                                     "title": "there is no store to read"}]}
        if any("could not be read" in note for note in store.notes):
            store.close()
            return 503, {"errors": [{"code": "store-unavailable",
                                     "title": "the store could not be read"}]}
        try:
            return self._route(store, route, parse_qs(parts.query))
        except ValueError as exc:
            return 400, {"errors": [{"code": "bad-request", "title": str(exc)}]}
        except Exception:  # a broken read must be a response, not a dropped socket
            log.exception("unhandled CDR API read error")
            return 500, {"errors": [{"code": "server-error",
                                     "title": "An unexpected error occurred."}]}
        finally:
            store.close()

    def _authorised(self, headers: dict[str, str]) -> bool:
        if not self.pin_hash:
            return True
        lower = {key.lower(): value for key, value in headers.items()}
        token = ""
        authorization = lower.get("authorization", "")
        if authorization.lower().startswith("bearer "):
            token = authorization[7:].strip()
        token = token or lower.get("x-pin", "")
        ok = verify_pin(token, self.pin_hash)
        self.limiter.record(ok)
        return ok

    def _route(self, store: Store, route: str, query: dict[str, list[str]]):
        if route == "/cds-au/v1/discovery/status":
            return 200, _envelope({"status": "OK",
                                   "updateTime": f"{date.today().isoformat()}T00:00:00Z",
                                   "explanation": "Local GridFinance compatibility layer"},
                                  route)
        if route == "/cds-au/v1/banking/accounts":
            accounts = [_account_payload(account) for account in store.view().accounts]
            return 200, _envelope({"accounts": accounts}, route,
                                  {"totalRecords": len(accounts)})
        if route.startswith("/cds-au/v1/banking/accounts/"):
            return self._account_route(store, route, query)
        return 404, _error(NOT_FOUND, "Resource not found")

    def _account_route(self, store: Store, route: str, query: dict[str, list[str]]):
        rest = route[len("/cds-au/v1/banking/accounts/"):]
        pieces = rest.split("/")
        account_id = pieces[0]
        view = store.view()
        account = view.account_by_external(account_id) or next(
            (item for item in view.accounts
             if item.id == account_id or f"acc_{item.id}" == account_id), None)
        if account is None:
            return 404, _error(NOT_FOUND, "Account not found")

        if len(pieces) == 1:
            return 200, _envelope(_account_payload(account), route)
        if pieces[1] == "balance":
            return 200, _envelope({
                "accountId": _account_id(account),
                "currentBalance": account.balance,
                "availableBalance": account.balance,
                "currency": account.currency or "",
                "balanceAsOf": account.balance_as_of.isoformat()
                               if account.balance_as_of else None,
            }, route)
        if pieces[1] == "transactions":
            return self._transactions(store, account, route, query)
        return 404, _error(NOT_FOUND, "Resource not found")

    def _transactions(self, store: Store, account, route: str,
                      query: dict[str, list[str]]):
        start = _iso(query.get("from", [""])[0])
        end = _iso(query.get("to", [""])[0])
        try:
            page_size = max(1, min(int(query.get("page-size", ["100"])[0]), 1000))
            page = max(1, int(query.get("page", ["1"])[0]))
        except ValueError as exc:
            raise ValueError("page-size and page must be integers") from exc

        rows = [txn for txn in store.view().transactions if txn.account == account.id]
        if start:
            rows = [txn for txn in rows if txn.date and txn.date >= start]
        if end:
            rows = [txn for txn in rows if txn.date and txn.date <= end]
        rows.sort(key=lambda txn: (txn.date or date.min, txn.id), reverse=True)
        total = len(rows)
        window = rows[(page - 1) * page_size: page * page_size]
        meta = {"totalRecords": total,
                "totalPages": max(1, (total + page_size - 1) // page_size)}
        if page * page_size < total:
            params = {key: values[-1] for key, values in query.items()}
            params["page"] = str(page + 1)
            params["page-size"] = str(page_size)
            meta["next"] = f"{route}?{urlencode(params)}"
        return 200, _envelope({"transactions": [
            _transaction_payload(txn, account) for txn in window]}, route, meta)


def _envelope(data: Any, route: str, meta: dict | None = None) -> dict:
    return {"data": data, "links": {"self": route}, "meta": meta or {}}


def _error(code: str, title: str) -> dict:
    return {"errors": [{"code": code, "title": title}]}


def _iso(value: str | None) -> date | None:
    if not value:
        return None
    try:
        return date.fromisoformat(value)
    except ValueError as exc:
        raise ValueError(f"{value!r} is not an ISO date") from exc


class _Handler(BaseHTTPRequestHandler):
    api: Api
    timeout = 15

    def do_GET(self) -> None:  # noqa: N802 — BaseHTTPRequestHandler's name
        status, payload = self.api.get(self.path, dict(self.headers))
        body = json.dumps(payload, ensure_ascii=False, default=str).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args) -> None:
        pass


def make_server(api: Api, *, host: str = "127.0.0.1", port: int = 0):
    handler = type("BoundHandler", (_Handler,), {"api": api})
    return ThreadingHTTPServer((host, port), handler)


def serve(*, data_dir: Path | None = None, pin_hash: str | None = None,
          host: str = "127.0.0.1", port: int = 8000) -> None:
    if not pin_hash:
        raise ValueError("the read API needs a PIN; set one in GridFinance first")
    directory = Path(data_dir) if data_dir is not None else paths.DATA_DIR
    api = Api(store_loader=lambda: Store.load(directory, create=False), pin_hash=pin_hash)
    server = make_server(api, host=host, port=port)
    try:
        server.serve_forever()
    finally:
        server.server_close()


def main() -> None:
    secrets = load_secrets()
    if "app_pin_hash" in secrets.broken:
        raise SystemExit("the stored PIN could not be decrypted on this account; "
                         "reset it in GridFinance before starting the read API")
    if not secrets.app_pin_hash:
        raise SystemExit("set a PIN in GridFinance before starting the read API")
    serve(pin_hash=secrets.app_pin_hash)


if __name__ == "__main__":
    main()
