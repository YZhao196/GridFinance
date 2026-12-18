"""A loopback JSON API for an external personal assistant (§24).

Two jobs:

* **Read the ledger** — the finance context, any tile's computed data, and one read-only
  SQL statement.
* **Talk to the finance AI** — POST a message and get the in-app assistant's reply, with
  its tools and Thinking already applied.

The MCP server exposes the same capabilities to an MCP client; this exists for assistants
that speak HTTP instead. The surface is loopback-only, PIN-gated, and the PIN is mandatory
because ``/ask`` can reach tools that write (still under ``Settings.ai_writes`` and the
audit log, never elevated by this API).
"""

from __future__ import annotations

import argparse
import json
import logging
import sys
from dataclasses import dataclass, field
from datetime import date
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Callable
from urllib.parse import parse_qs, unquote, urlsplit

from finance_tool import paths
from finance_tool.assistant import chat
from finance_tool.assistant.context import finance_context
from finance_tool.assistant.tools import execute_tool
from finance_tool.engine import periods as per
from finance_tool.hooks import library as hooks
from finance_tool.hooks.scope import ACCOUNT_SCOPED
from finance_tool.httpapi import PinLimiter, verify_pin
from finance_tool.llm import factory
from finance_tool.llm.base import LLMError, Provider
from finance_tool.store import db as dbm
from finance_tool.store.secrets import Secrets, load_secrets
from finance_tool.store.store import Store, StoreError

MAX_BODY = 1_000_000
MAX_MESSAGE = 8_000
DEFAULT_PORT = 8765
log = logging.getLogger("gridfinance.assistant_api")
GENERIC_ERROR = "An unexpected error occurred. The details were written to the app log."


class ApiError(Exception):
    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status
        self.message = message


@dataclass
class Api:
    """Route logic separated from the socket so it can be tested directly."""

    data_dir: Path = paths.DATA_DIR
    pin_hash: str | None = None
    limiter: PinLimiter = field(default_factory=PinLimiter)
    provider_resolver: Callable[[Store, Secrets], Provider | None] | None = None
    today: date | None = None

    def _day(self) -> date:
        return self.today or date.today()

    def _load(self, *, write: bool = False) -> Store:
        directory = Path(self.data_dir)
        if not (directory / dbm.DB_NAME).exists():
            raise ApiError(503, f"there is no GridFinance store at {directory}")
        try:
            return Store.load(directory, create=write)
        except StoreError as exc:
            raise ApiError(503, str(exc)) from exc

    def _secret_file(self) -> Path:
        return Path(self.data_dir) / "secrets.json"

    def _authorised(self, headers: dict[str, str]) -> bool:
        if not self.pin_hash:
            raise ApiError(503, "no PIN is configured; set one in Settings → Security")
        if self.limiter.locked():
            raise ApiError(429, "too many PIN attempts; try again later")
        lower = {key.lower(): value for key, value in headers.items()}
        token = ""
        authorization = lower.get("authorization", "")
        if authorization.lower().startswith("bearer "):
            token = authorization[7:].strip()
        token = token or lower.get("x-pin", "")
        ok = verify_pin(token, self.pin_hash)
        self.limiter.record(ok)
        return ok

    def _provider(self, store: Store) -> Provider | None:
        loaded = load_secrets(self._secret_file())
        if self.provider_resolver is not None:
            return self.provider_resolver(store, loaded)
        return factory.get_provider(store, loaded)

    # ------------------------------------------------------------------ GET

    def get(self, path: str, headers: dict[str, str]) -> tuple[int, dict]:
        parts = urlsplit(path)
        route = parts.path.rstrip("/") or "/"
        if route == "/health":
            return 200, {"status": "ok"}
        if not self._authorised(headers):
            raise ApiError(401, "PIN required")

        if route == "/context":
            store = self._load()
            try:
                return 200, {"context": finance_context(store.view(), today=self._day())}
            finally:
                store.close()

        if route == "/hooks":
            return 200, {"hooks": hooks.hook_ids(),
                         "account_scoped": sorted(ACCOUNT_SCOPED)}

        if route == "/models":
            store = self._load()
            try:
                loaded = load_secrets(self._secret_file())
                config = factory.resolve(store, loaded)
                models: list[str] = []
                if config["provider"]:
                    try:
                        models = factory.list_models(config["provider"],
                                                     config["base_url"],
                                                     api_key=config["api_key"])
                    except LLMError as exc:
                        raise ApiError(503, str(exc)) from exc
                return 200, {
                    "provider": config["provider"],
                    "model": config["model"],
                    "configured": config["configured"],
                    "models": models,
                }
            finally:
                store.close()

        if route.startswith("/tiles/"):
            hook_id = unquote(route[len("/tiles/"):])
            query = parse_qs(parts.query)
            config: dict[str, Any] = {}
            for key in ("account", "include_transfers"):
                if key in query and query[key][0]:
                    config[key] = (query[key][0].lower() == "true"
                                   if key == "include_transfers" else query[key][0])
            arguments = {
                "hook_id": hook_id,
                "lens": (query.get("lens") or ["month"])[0],
                "anchor": (query.get("anchor") or [""])[0],
                "config": config,
            }
            if arguments["lens"] not in per.LENSES:
                raise ApiError(400, f"lens must be one of {', '.join(per.LENSES)}")
            if arguments["anchor"]:
                try:
                    date.fromisoformat(arguments["anchor"])
                except ValueError:
                    raise ApiError(400, f"{arguments['anchor']!r} is not an ISO date") from None
            store = self._load()
            try:
                wanted = config.get("account")
                if wanted and wanted != "total" and store.get("accounts", wanted) is None:
                    raise ApiError(400, f"unknown account {wanted!r}")
                payload = json.loads(execute_tool(store, "read_tile", arguments,
                                                  today=self._day()))
            finally:
                store.close()
            if "error" in payload:
                raise ApiError(404, payload["error"])
            return 200, payload

        raise ApiError(404, "not found")

    # ----------------------------------------------------------------- POST

    def post(self, path: str, headers: dict[str, str], payload: dict) -> tuple[int, dict]:
        parts = urlsplit(path)
        route = parts.path.rstrip("/") or "/"
        if not self._authorised(headers):
            raise ApiError(401, "PIN required")

        if route == "/query":
            sql = str(payload.get("sql") or "")
            try:
                limit = int(payload.get("limit") or 200)
            except (TypeError, ValueError, OverflowError):
                raise ApiError(400, "limit must be a whole number") from None
            store = self._load()
            try:
                result = json.loads(execute_tool(
                    store, "query_sql", {"sql": sql, "limit": limit},
                    today=self._day()))
            finally:
                store.close()
            if "error" in result:
                raise ApiError(400, result["error"])
            return 200, result

        if route == "/ask":
            message = str(payload.get("message") or "").strip()
            if not message:
                raise ApiError(400, "a message is required")
            if len(message) > MAX_MESSAGE:
                raise ApiError(413, "the message is too long")
            store = self._load(write=True)
            try:
                provider = self._provider(store)
                if provider is None:
                    loaded = load_secrets(self._secret_file())
                    status = factory.provider_status(store, loaded)
                    raise ApiError(
                        503,
                        f"no AI provider is configured: {status['reason']}")
                try:
                    result = chat.send(
                        store, message, provider=provider, today=self._day(),
                        save=True, context=str(payload.get("context") or ""))
                except LLMError as exc:
                    raise ApiError(502, str(exc)) from exc
            finally:
                store.close()
            return 200, {"ok": True, **result}

        raise ApiError(404, "not found")


# --------------------------------------------------------------------- the socket


class _Handler(BaseHTTPRequestHandler):
    api: Api
    timeout = 15

    def _read_body(self) -> dict:
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except (TypeError, ValueError):
            raise ApiError(400, "the request length is not a number") from None
        if length < 0:
            raise ApiError(400, "the request length is not valid")
        if length > MAX_BODY:
            raise ApiError(413, "request too large")
        raw = self.rfile.read(length) if length else b""
        if not raw:
            return {}
        try:
            payload = json.loads(raw.decode("utf-8"))
        except (ValueError, UnicodeDecodeError, RecursionError) as exc:
            raise ApiError(400, "the body is not JSON") from exc
        if not isinstance(payload, dict):
            raise ApiError(400, "the body must be an object")
        return payload

    def _send(self, status: int, payload: dict) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self) -> None:  # noqa: N802 - http.server name
        try:
            status, payload = self.api.get(self.path, dict(self.headers))
        except ApiError as exc:
            status, payload = exc.status, {"error": exc.message}
        except Exception:  # a broken read is a response, not a dropped socket
            log.exception("unhandled assistant API read error")
            status, payload = 500, {"error": GENERIC_ERROR}
        self._send(status, payload)

    def do_POST(self) -> None:  # noqa: N802
        try:
            payload = self._read_body()
            status, body = self.api.post(self.path, dict(self.headers), payload)
        except ApiError as exc:
            status, body = exc.status, {"error": exc.message}
        except Exception:
            log.exception("unhandled assistant API write error")
            status, body = 500, {"error": GENERIC_ERROR}
        self._send(status, body)

    def log_message(self, *_args) -> None:
        """Quiet: URLs can name a tile or a query, and nothing here belongs in a log."""


def make_server(api: Api, *, host: str = "127.0.0.1",
                port: int = DEFAULT_PORT) -> ThreadingHTTPServer:
    handler = type("BoundHandler", (_Handler,), {"api": api})
    return ThreadingHTTPServer((host, port), handler)


def serve(*, data_dir: Path | None = None, pin_hash: str | None = None,
          host: str = "127.0.0.1", port: int = DEFAULT_PORT,
          provider_resolver: Callable[[Store, Secrets], Provider | None] | None = None,
          today: date | None = None) -> None:
    if not pin_hash:
        raise ValueError("the assistant API needs a PIN; set one in GridFinance first")
    directory = Path(data_dir) if data_dir is not None else paths.DATA_DIR
    api = Api(data_dir=directory, pin_hash=pin_hash,
              provider_resolver=provider_resolver, today=today)
    server = make_server(api, host=host, port=port)
    try:
        server.serve_forever()
    finally:
        server.server_close()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Loopback JSON API for an external personal assistant")
    parser.add_argument("--data-dir", type=Path, default=paths.DATA_DIR)
    parser.add_argument("--port", type=int, default=DEFAULT_PORT)
    parser.add_argument("--host", default="127.0.0.1")
    args = parser.parse_args(argv)

    if args.host not in {"127.0.0.1", "localhost"}:
        print("the assistant API binds to loopback only", file=sys.stderr)
        return 2
    directory = Path(args.data_dir)
    loaded = load_secrets(directory / "secrets.json")
    if "app_pin_hash" in loaded.broken:
        print("the stored PIN could not be decrypted on this account; reset it in "
              "GridFinance first", file=sys.stderr)
        return 1
    if not loaded.app_pin_hash:
        print("set a PIN in GridFinance before starting the assistant API",
              file=sys.stderr)
        return 1
    serve(data_dir=directory, pin_hash=loaded.app_pin_hash,
          host=args.host, port=args.port)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
