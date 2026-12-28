"""The local web app: a JSON API over the store, and the built frontend (FRONTEND.md).

One process, one store, one writer. SQLite connections are thread-bound, so every request
is handed to a single worker thread that owns the store; the HTTP threads only wait for
the answer. Loopback only, because this surface can write.

The frontend renders what the hooks return. Nothing here computes a figure: it shapes the
store's own functions as JSON.
"""

from __future__ import annotations

from decimal import ROUND_HALF_UP, Decimal
import argparse
import base64
import hashlib
import hmac
import logging
import math
import mimetypes
import os
import re
import secrets as _secrets
import subprocess
import sys
import threading
import time
import types
import typing
import json
import webbrowser
from concurrent.futures import ThreadPoolExecutor
from dataclasses import fields, is_dataclass, replace
from datetime import date, datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Callable
from urllib.parse import parse_qs, unquote, urlsplit

from finance_tool import __version__, paths
from finance_tool import layout_sync as laysync
from finance_tool import query as sqlquery
from finance_tool import update_check as updates
from finance_tool import tiles as customtiles
from finance_tool.assistant import chat
from finance_tool.assistant.context import overview as ai_overview
from finance_tool.assistant.describe import describe
from finance_tool.assistant.tools import TOOL_SPECS, WRITE_TOOLS, execute_tool
from finance_tool.engine import audit as auditlog
from finance_tool.engine import categories as cats
from finance_tool.engine import categorise as cat
from finance_tool.engine import (
    classify, exports, intake, search, shared, sheets, sync, transfers,
)
from finance_tool.engine import periods as per
from finance_tool.engine import review
from finance_tool.hooks import library as hooks
from finance_tool.hooks import views as hookviews
from finance_tool.hooks.cache import HookCache
from finance_tool.hooks.scope import ACCOUNT_SCOPED
from finance_tool.hooks.types import HookContext, WidgetData
from finance_tool.httpapi import hash_pin, verify_pin
from finance_tool.llm import factory
from finance_tool.llm.base import LLMError
from finance_tool.store import codec
from finance_tool.store import db as dbm
from finance_tool.store import documents
from finance_tool.engine import recurrence as recur
from finance_tool.engine.recurrence import OVERRIDABLE
from finance_tool.engine.rrule import parse_rrule
from finance_tool.store.entities import (
    EXPENSE, INCOME, Canvas, CustomTile, Item, PlacedWidget,
)
from finance_tool.store.secrets import SECRET_KEYS, load_secrets, save_secrets
from finance_tool.store.store import Store, StoreChangedError, StoreError, new_id
from finance_tool.words import plural

ID_PATTERN = re.compile(r"[A-Za-z0-9_-]{1,64}")

STATIC_DIR = Path(__file__).resolve().parent / "static"
DEFAULT_PORT = 8000
MAX_BODY = 32 * 1024 * 1024          # statements arrive base64-encoded
# Each in-flight upload buffers up to MAX_BODY. Eight concurrent requests keeps the worst
# case near 256 MB instead of the ~2 GB that 64 MB × 32 allowed.
MAX_CONNECTIONS = 8

log = logging.getLogger("gridfinance.webapp")

# The ledger holds account names, every transaction and the assistant profile, so the
# shell gets a strict policy: assets from this origin only, no framing, no remote content.
API_CSP = "default-src 'none'; frame-ancestors 'none'; base-uri 'none'"
APP_CSP = (
    "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
    "img-src 'self' data:; font-src 'self' data:; connect-src 'self'; "
    "frame-ancestors 'none'; base-uri 'none'; form-action 'none'; object-src 'none'"
)

_RESERVED_NAMES = {"CON", "PRN", "AUX", "NUL",
                   *(f"COM{i}" for i in range(1, 10)),
                   *(f"LPT{i}" for i in range(1, 10))}


def _open_with_os(path: Path) -> None:
    """Hand a file to the user's own program for it. Callers pass allow-listed types only."""
    if sys.platform == "win32":
        os.startfile(path)                       # noqa: S606 - no shell, a vetted path
    else:
        subprocess.Popen(["open" if sys.platform == "darwin" else "xdg-open", str(path)])


def _file_date(value: object) -> date | None:
    if value in (None, ""):
        return None
    try:
        return date.fromisoformat(str(value))
    except ValueError:
        raise ApiError(400, f"{value!r} is not a date") from None


def _decode_uploads(value: object) -> list[tuple[str, bytes]]:
    """``[{name, data: base64}]`` as (safe name, bytes), refused as a whole if any is bad."""
    if not isinstance(value, list) or not all(isinstance(entry, dict) for entry in value):
        raise ApiError(400, "files must be a list")
    out = []
    for entry in value:
        name = _safe_upload_name(entry.get("name"))
        try:
            data = base64.b64decode(entry.get("data") or "", validate=True)
            documents.check(name, data)
        except documents.DocumentError as exc:
            raise ApiError(400, str(exc)) from None
        except (ValueError, TypeError):
            raise ApiError(400, f"{name} did not arrive intact") from None
        out.append((name, data))
    return out


def _safe_upload_name(value: object) -> str:
    """Take only the basename, strip Windows-hostile characters and device names."""
    name = str(value or "statement").replace("\\", "/").rsplit("/", 1)[-1]
    name = "".join(ch for ch in name if ch.isprintable() and ch not in '<>:"|?*')
    name = name.strip().rstrip(". ")
    if not name or name in {".", ".."}:
        return "statement"
    if name.split(".", 1)[0].rstrip().upper() in _RESERVED_NAMES:
        name = f"upload-{name}"
    if len(name) > 180:
        stem, dot, suffix = name.rpartition(".")
        name = (stem[:160] if stem else name[:160]) + (dot + suffix[:20] if dot else "")
    return name or "statement"

# Tables the UI may write through the generic entity routes. Reviews, imports, messages
# and the audit log are written only by the engine, never edited by hand.
WRITABLE = ("items", "accounts", "transactions", "rules", "goals", "tracker", "people",
            "notes", "custom_tiles")
READABLE = tuple(dbm.TABLES)

SETTING_FIELDS: dict[str, type] = {
    "lens": str, "canvas_active": str, "animate": bool, "currency": str,
    "ai_provider": str, "ai_model": str, "ai_effort": str, "ai_base_url": str,
    "ai_writes": bool, "ai_confirm": bool, "ai_tools_off": list, "review_threshold": float, "enable_bank_sync": bool,
    "feed_provider": str, "feed_include_pending": bool, "inbox_poll_minutes": int,
    "feed_poll_minutes": int, "sheets_enabled": bool, "sheets_url": str,
    "feed_last_sync": str, "update_checks": bool, "update_dismissed": str,
    "inbox_auto_import": bool, "ai_sql": bool,
    "onboarded": bool,
}

DEFAULT_DASHBOARD = (
    ("hero_pl", 0, 0, 10, 4), ("due_soon", 10, 0, 6, 4), ("spent", 16, 0, 8, 4),
    ("outgoing_ledger", 0, 4, 12, 7), ("incoming_ledger", 12, 4, 12, 7),
    ("savings_goals", 0, 11, 8, 4), ("bills_calendar", 8, 11, 16, 6),
)


def _is_network_path(value: str) -> bool:
    """UNC, device or otherwise network-addressed paths never reach the migration.

    Mapped network drives (``Z:\\``) do not start with ``\\\\``, so on Windows the drive
    type is asked directly. A mapped share is still a network source even though its
    text looks local.
    """
    text = value.strip()
    if text.startswith("\\\\") or text.startswith("//") or text.startswith("\\?\\"):
        return True
    if sys.platform == "win32":
        drive, _rest = os.path.splitdrive(text)
        if drive.startswith("\\\\"):
            return True
        if drive:
            try:
                import ctypes

                # DRIVE_REMOTE (4): a mapped network drive.
                if ctypes.windll.kernel32.GetDriveTypeW(f"{drive}\\") == 4:
                    return True
            except (AttributeError, OSError, ValueError):
                pass
    return False


def _same_or_within(child: Path, root: Path) -> bool:
    child, root = Path(child), Path(root)
    try:
        child_s, root_s = os.path.normcase(str(child)), os.path.normcase(str(root))
    except (TypeError, ValueError):
        return False
    return child_s == root_s or child_s.startswith(root_s.rstrip("\\/") + os.sep)


def _is_reparse_point(path: Path) -> bool:
    try:
        info = os.lstat(path)
    except OSError:
        return False
    if os.path.islink(path):
        return True
    # FILE_ATTRIBUTE_REPARSE_POINT. A junction or symlink is not a database we trust.
    return bool(getattr(info, "st_file_attributes", 0) & 0x400)


def _has_reparse_between(path: Path, root: Path) -> bool:
    """Whether the source or any directory between it and the allow-list root is a link."""
    current = Path(path)
    root = Path(root)
    while True:
        if _is_reparse_point(current):
            return True
        if os.path.normcase(str(current)) == os.path.normcase(str(root)):
            return False
        if not _same_or_within(current, root) or current.parent == current:
            return False
        current = current.parent


def _check_types(entity: Any) -> None:
    """Refuse a field of the wrong primitive type before it reaches the store.

    The codec is lenient on purpose (it reads old files); this is the trust boundary for
    anything the UI sends, so a string in an amount is a 400 here and not a crash in a hook.
    """
    hints = typing.get_type_hints(type(entity))
    for f in fields(entity):
        value = getattr(entity, f.name)
        hint = hints.get(f.name)
        optional = False
        if typing.get_origin(hint) in (typing.Union, types.UnionType):
            options = [a for a in typing.get_args(hint) if a is not type(None)]
            optional = len(options) < len(typing.get_args(hint))
            hint = options[0] if len(options) == 1 else None
        if value is None:
            if hint in (float, int) and not optional:
                raise ValueError(f"{f.name} must be a number")
            continue
        if hint is float:
            if isinstance(value, bool) or not isinstance(value, (int, float)):
                raise ValueError(f"{f.name} must be a number")
            if not math.isfinite(value):
                raise ValueError(f"{f.name} must be a finite number")
            setattr(entity, f.name, float(value))
        elif hint is int:
            if isinstance(value, bool) or not isinstance(value, int):
                raise ValueError(f"{f.name} must be a whole number")
        elif hint is bool and not isinstance(value, bool):
            raise ValueError(f"{f.name} must be true or false")
        elif hint is str and not isinstance(value, str):
            raise ValueError(f"{f.name} must be text")
        elif hint in (date, datetime) and not isinstance(value, hint):
            # The codec leaves an unparseable date as the raw value; it must not persist.
            raise ValueError(f"{f.name} must be a valid date")
        elif typing.get_origin(hint) is list and not isinstance(value, list):
            raise ValueError(f"{f.name} must be a list")
        elif typing.get_origin(hint) is dict and not isinstance(value, dict):
            raise ValueError(f"{f.name} must be an object")


def _int(value: Any, name: str, default: int = 0, low: int | None = None,
         high: int | None = None) -> int:
    """A whole number from a query string or body, clamped; anything else is a 400."""
    if value is None or value == "":
        return default
    if isinstance(value, bool):
        raise ApiError(400, f"{name} must be a whole number")
    try:
        number = int(value)
    except (TypeError, ValueError, OverflowError):
        raise ApiError(400, f"{name} must be a whole number") from None
    if low is not None:
        number = max(low, number)
    if high is not None:
        number = min(high, number)
    return number


def _list(value: Any, name: str, kind: type | None = None) -> list:
    """A list (or nothing) from a body; a wrong shape is a 400, not a crash."""
    if value is None:
        return []
    if not isinstance(value, list) or (kind and not all(isinstance(v, kind) for v in value)):
        raise ApiError(400, f"{name} must be a list" + (f" of {kind.__name__}s" if kind else ""))
    return value


def _flag(value: Any, name: str, default: bool = False) -> bool:
    """Strict booleans: the string "false" is not a yes."""
    if value is None:
        return default
    if not isinstance(value, bool):
        raise ApiError(400, f"{name} must be true or false")
    return value


def _has_surrogate(value: Any) -> bool:
    """Whether any string in a decoded JSON payload cannot be encoded as UTF-8."""
    if isinstance(value, str):
        try:
            value.encode("utf-8")
        except UnicodeEncodeError:
            return True
        return False
    if isinstance(value, dict):
        return any(_has_surrogate(k) or _has_surrogate(v) for k, v in value.items())
    if isinstance(value, list):
        return any(_has_surrogate(v) for v in value)
    return False


def _override_value(name: str, value: Any) -> Any:
    """A per-occurrence override is amount, note or due, each of its own type."""
    if name not in OVERRIDABLE:
        raise ValueError(f"{name} cannot be overridden; use one of {', '.join(OVERRIDABLE)}")
    if name == "amount":
        if isinstance(value, bool) or not isinstance(value, (int, float)) \
                or not math.isfinite(value) or value < 0:
            raise ValueError("an amount override must be a number of zero or more")
    elif not isinstance(value, str):
        raise ValueError(f"a {name} override must be text")
    return value


MAX_GOAL_TARGET = 1e12
UNDO_SECONDS = 86400     # how long an approved AI change can still be undone
UNDO_KEEP = 200          # how many undo records are kept
UNDO_META = "ai_undo"    # the meta-table key the undo records are saved under
_UNDO_COLLECTIONS = ("items", "accounts", "transactions", "rules", "goals", "tracker",
                     "people", "reviews", "notes", "custom_tiles", "files")


def _undo_rows(store) -> dict:
    """Every row an assistant tool can touch, as JSON-safe dicts keyed by (collection, id)."""
    return {(c, str(row[dbm.TABLES[c][1]])): row for c in _UNDO_COLLECTIONS
            for row in codec.encode(getattr(store.doc, c))}


def _undo_diff(before: dict, after: dict) -> list[dict]:
    """What one tool call did, as the inverse needs it: only the fields it touched."""
    out = []
    for (c, i), row in after.items():
        old = before.get((c, i))
        if old is None:
            out.append({"c": c, "id": i, "op": "created", "after": row})
        elif old != row:
            # A document is one thing: undo must not unfile it after you have worked on it.
            keys = list(row) if c == "files" else [k for k in row if row[k] != old.get(k)]
            out.append({"c": c, "id": i, "op": "changed",
                        "before": {k: old.get(k) for k in keys},
                        "after": {k: row[k] for k in keys}})
    out += [{"c": c, "id": i, "op": "deleted", "before": row}
            for (c, i), row in before.items() if (c, i) not in after]
    return out


class ApiError(Exception):
    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status
        self.message = message


def _jsonable(value: Any) -> Any:
    """Anything a hook or entity can hold, as JSON-safe values."""
    if isinstance(value, float) and not math.isfinite(value):
        return None                                  # NaN and Infinity are not JSON
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    if isinstance(value, (date, datetime)):
        return value.isoformat()
    if isinstance(value, dict):
        return {(_jsonable(k) if isinstance(k, (date, datetime)) else str(k)): _jsonable(v)
                for k, v in value.items()}
    if isinstance(value, (list, tuple, set, frozenset)):
        return [_jsonable(v) for v in value]
    if is_dataclass(value) and not isinstance(value, type):
        return {f.name: _jsonable(getattr(value, f.name)) for f in fields(value)}
    return str(value)


def _day(value: Any, default: date | None = None) -> date | None:
    try:
        return date.fromisoformat(str(value)[:10])
    except (TypeError, ValueError):
        return default


def _payload(data: WidgetData | None) -> dict | None:
    if data is None:
        return None
    return {
        "value": data.value, "delta": data.delta, "sign": data.effective_sign,
        "note": data.note, "is_empty": data.is_empty, "has_series": data.has_series,
        "series": None if data.series is None
        else [[d.isoformat(), v] for d, v in data.series],
        "rows": None if data.rows is None else [
            {"label": r.label, "value": r.value, "detail": r.detail,
             "sign": r.effective_sign, "tags": list(r.tags), "target": _jsonable(r.target),
             "reference": _jsonable(r.reference)} for r in data.rows],
        "extra": _jsonable(data.extra),
    }


class WebApp:
    """Route logic, separate from the socket so it can be tested directly."""

    def __init__(self, data_dir: Path, *, today: date | None = None,
                 store: Store | None = None):
        self.data_dir = Path(data_dir)
        self.fixed_today = today
        self.cache = HookCache()
        self.store = store if store is not None else Store.load(self.data_dir)
        # Layout sync is created by the server (it owns the store thread); these keep the
        # listener's callbacks on that thread and serialise layout reads with merges.
        self.store_call: Callable[[Callable[..., Any], tuple], Any] | None = None
        self.sync_server: laysync.LayoutSyncServer | None = None
        self.layout_error = ""
        self._layout_lock = threading.RLock()
        # One slow network job of each kind at a time; they run off the store thread.
        self._chat_lock = threading.Lock()
        self._chat_stops: set[threading.Event] = set()   # one per chat request in flight
        self._classify_lock = threading.Lock()
        self._sync_lock = threading.Lock()
        self._seed()
        if not self.store.read_only and self.store.data_dir is not None:
            documents.purge(self.store, datetime.now())

    # ------------------------------------------------------------------ plumbing

    def today(self) -> date:
        return self.fixed_today or date.today()

    @property
    def secrets_file(self) -> Path:
        return self.data_dir / "secrets.json"

    def secrets(self):
        return load_secrets(self.secrets_file)

    def _on_store(self, fn: Callable[[], Any], store: Store | None = None) -> Any:
        """Run ``fn`` on the store thread. Network handlers use this around their calls.

        ``store`` is the store the handler began with: if it was reloaded meanwhile the step
        is refused, so a result is never written over data the user did not see.
        """
        def step() -> Any:
            if store is not None and self.store is not store:
                raise ApiError(409, "Your data was reloaded while this was running, so it "
                                    "was not saved. Please repeat it.")
            return fn()
        return step() if self.store_call is None else self.store_call(step, ())

    def _provider(self):
        provider = factory.get_provider(self.store, self.secrets())
        if provider is None:
            status = factory.provider_status(self.store, self.secrets())
            raise ApiError(503, status["reason"] or "No AI provider is configured.")
        return provider

    def reload_store(self) -> None:
        """Pick up what another window or program saved; run on the store thread."""
        self.store.close()
        self.store = Store.load(self.data_dir)
        self.cache.clear()
        self._seed()

    def _seed(self) -> None:
        """First run, or a corrupt layout: a Dashboard, never a blank canvas (§8)."""
        store = self.store
        changed = False
        if not store.settings.grid_dots:
            # Layouts used the twelve-column grid. The canvas is now a square dot grid at
            # twice the column resolution, so horizontal coordinates double; rows keep
            # their 40px pitch.
            for canvas in store.settings.canvases:
                for widget in canvas.widgets:
                    widget.x *= 2
                    widget.w *= 2
            store.settings.grid_dots = True
            changed = True
        # Layout sync needs the device to be identifiable and every canvas dated before a
        # peer can tell which copy is newer. An old layout has no stamp, so today's is
        # used once and saved.
        changed = laysync.ensure_device(store) or changed
        stamp = laysync.now_stamp()
        for canvas in store.settings.canvases:
            if not getattr(canvas, "updated_at", ""):
                canvas.updated_at = stamp
                changed = True
        if store.read_only:
            return
        if not store.settings.canvases:
            widgets = [PlacedWidget(widget=w, x=x, y=y, w=w_, h=h)
                       for w, x, y, w_, h in DEFAULT_DASHBOARD]
            store.add_canvas("Dashboard", widgets, canvas_id="canvases_dashboard")
            changed = True
        elif store.canvas(store.settings.canvas_active) is None:
            store.settings.canvas_active = store.settings.canvases[0].id
            changed = True
        if changed:
            store.save_settings()

    def _commit(self, action: str = "", target: str = "", detail: str = "") -> None:
        if action:
            auditlog.record(self.store, "user", action, target=target, detail=detail)
        self.store.save()

    # ------------------------------------------------------------------ bootstrap

    def bootstrap(self) -> dict:
        store, view = self.store, self.store.view()
        secrets = self.secrets()
        status = factory.provider_status(store, secrets)
        sources = {name: bool(secrets.has(name)) for name in SECRET_KEYS}
        return {
            "app_version": __version__,
            "today": self.today().isoformat(),
            "settings": _jsonable({k: getattr(store.settings, k) for k in SETTING_FIELDS}
                                  | {"anchor": store.settings.anchor}),
            "canvases": [_jsonable(c) for c in store.settings.canvases],
            "accounts": [_jsonable(a) for a in view.accounts],
            "has_data": bool(view.accounts or view.transactions or view.items),
            "categories": {"names": list(cats.names()),
                           "options": classify.category_options(view),
                           "parents": cats.parent_map(),
                           "top": list(cats.top_level())},
            "hooks": hooks.hook_ids(),
            "account_scoped": sorted(ACCOUNT_SCOPED),
            "views": {k: [{"id": a, "label": b} for a, b in v]
                      for k, v in hookviews.MERGED_VIEWS.items()},
            "custom_tiles": [_jsonable(t) for t in store.doc.custom_tiles],
            "ai": {**status, "writes": store.settings.ai_writes,
                   "confirm": store.settings.ai_confirm,
                   "proposals": [_jsonable(p) | {"summary": describe(view, p.tool, p.args,
                                                                     old_word="now")}
                                 for p in store.doc.proposals]},
            "secrets": sources,
            "secrets_broken": sorted(secrets.broken),
            "secrets_plain": sorted(secrets.plaintext),
            "notes": list(store.notes),
            "read_only": store.read_only,
            "data_dir": str(self.data_dir),
            "data_warning": paths.data_warning(self.data_dir),
            "profile_external_change": self._profile_external_change(),
            "afm_found": self._afm_path() is not None,
            "layout": self.layout_status(secrets),
            "version": store.version,
        }

    def _afm_path(self) -> Path | None:
        candidate = paths.APP_ROOT.parent / "AI Finance Manager" / "data" / "finance.db"
        return candidate if candidate.exists() else None

    def _profile_external_change(self) -> bool:
        """Whether profile.md was edited outside the app and needs approval."""
        if self.store.data_dir is None:
            return False
        path = exports.ensure_profile(self.store.data_dir / "profile.md")
        try:
            text = path.read_text(encoding="utf-8")
        except OSError:
            return False
        return chat.profile_is_external(self.store, text)

    # ------------------------------------------------------------------ tiles

    def _context(self, lens: str, anchor: date) -> HookContext:
        lens = per.normalise_lens(lens)
        start, end = per.range_for_lens(lens, anchor)
        return HookContext(store=self.store.view(), lens=lens, start=start, end=end,
                           label=per.label_for(lens, (start, end)), today=self.today())

    def _run_one(self, ctx: HookContext, hook_id: str, config: dict) -> WidgetData | None:
        if hook_id.startswith("custom:"):
            tile = self.store.get("custom_tiles", hook_id.split(":", 1)[1])
            if tile is None:
                raise ApiError(404, "that custom tile no longer exists")
            return customtiles.run_tile(self.store, tile)
        hook = hooks.get_hook(hook_id)
        if hook is None:
            raise ApiError(404, f"unknown tile {hook_id!r}")
        return self.cache.call(hook_id, hook, ctx, config)

    def tiles(self, body: dict) -> dict:
        lens = per.normalise_lens(str(body.get("lens") or self.store.settings.lens))
        anchor = _day(body.get("anchor"), self.today())
        ctx = self._context(lens, anchor)
        requests = [t for t in (body.get("tiles") or []) if isinstance(t, dict)]
        # pl_trend reads the donut beside it, so the donut runs first (§28 peers).
        requests.sort(key=lambda t: t.get("hook") == "pl_trend")
        peers: dict[str, WidgetData] = {}
        out: dict[str, Any] = {}
        for request in requests:
            key = str(request.get("key") or request.get("hook"))
            hook_id = str(request.get("hook") or "")
            config = request.get("config") if isinstance(request.get("config"), dict) else {}
            try:
                data = self._run_one(replace(ctx, peers=dict(peers)) if peers else ctx,
                                     hook_id, config)
                if data is not None:
                    peers[hook_id] = data
                out[key] = {"data": _payload(data)}
            except ApiError as exc:
                out[key] = {"error": exc.message}
            except ValueError as exc:                       # a custom tile's own query
                out[key] = {"error": str(exc)}
            except Exception as exc:                        # a tile may never take the canvas
                out[key] = {"error": f"{type(exc).__name__}: {exc}"}
        return {"period": {"lens": ctx.lens, "start": ctx.start.isoformat(),
                           "end": ctx.end.isoformat(), "label": ctx.label},
                "version": self.store.version, "tiles": out}

    def period(self, query: dict) -> dict:
        lens = per.normalise_lens(query.get("lens", "month"))
        anchor = _day(query.get("anchor"), self.today())
        steps = _int(query.get("step"), "step", 0, -1000, 1000)
        try:
            start, end = per.step_lens(lens, anchor, steps) if steps else \
                per.range_for_lens(lens, anchor)
        except (ValueError, OverflowError):
            raise ApiError(400, "That period is out of range.") from None
        return {"lens": lens, "anchor": start.isoformat(), "start": start.isoformat(),
                "end": end.isoformat(), "label": per.label_for(lens, (start, end))}

    # ------------------------------------------------------------------ settings

    def patch_settings(self, body: dict) -> dict:
        store = self.store
        for name, kind in SETTING_FIELDS.items():
            if name not in body:
                continue
            value = body[name]
            if name == "currency" and value != store.settings.currency and (
                    store.doc.accounts or store.doc.transactions):
                raise ApiError(409, "The currency is fixed once an account or "
                                    "transaction exists.")
            if name == "ai_tools_off":
                if not isinstance(value, list):
                    raise ApiError(400, "ai_tools_off must be a list of tool names")
                value = [str(part) for part in value]
            elif kind is bool:
                value = _flag(value, name)
            else:
                if isinstance(value, bool) or (kind is not str and not isinstance(
                        value, (int, float) if kind is float else int)):
                    raise ApiError(400, f"{name} is not a valid {kind.__name__}")
                try:
                    value = kind(value)
                except (TypeError, ValueError):
                    raise ApiError(400, f"{name} is not a valid {kind.__name__}") from None
            if name == "review_threshold" and not 0 <= value <= 1:
                raise ApiError(400, "The review threshold is between 0 and 100%.")
            if name in {"inbox_poll_minutes", "feed_poll_minutes"} and value < 1:
                raise ApiError(400, f"{name} must be at least 1.")
            if name == "lens" and value not in per.LENSES:
                raise ApiError(400, f"lens must be one of {', '.join(per.LENSES)}.")
            if name == "canvas_active" and store.canvas(value) is None:
                raise ApiError(400, "That canvas does not exist.")
            if name == "ai_base_url":
                problem = factory.base_url_problem(str(value or ""))
                if problem:
                    raise ApiError(400, problem)
            if name == "sheets_url":
                value = str(value or "").strip()
                if value:
                    try:
                        sheets.export_url(value)
                    except sheets.SheetError as exc:
                        raise ApiError(400, str(exc)) from None
                if value != store.settings.sheets_url:
                    store.settings.sheets_hash = ""
            setattr(store.settings, name, value)
        if "anchor" in body:
            if body["anchor"] is not None and _day(body["anchor"]) is None:
                raise ApiError(400, "anchor must be an ISO date (YYYY-MM-DD) or null.")
            store.settings.anchor = _day(body["anchor"])
        store.version += 1
        store.save_settings()
        return self.bootstrap()["settings"] | {}

    # ------------------------------------------------------------------ canvases

    def canvas_create(self, body: dict) -> dict:
        name = str(body.get("name") or "").strip() or "Untitled"
        canvas = self.store.add_canvas(name, [])
        self.store.save_settings()
        return _jsonable(canvas)

    def canvas_update(self, canvas_id: str, body: dict) -> dict:
        canvas = self.store.canvas(canvas_id)
        if canvas is None:
            raise ApiError(404, "no such canvas")
        if "name" in body:
            name = str(body["name"]).strip()
            if not name:
                raise ApiError(400, "A canvas needs a name.")
            canvas.name = name
        if "widgets" in body:
            try:
                canvas.widgets = [codec.decode_dataclass(PlacedWidget, w)
                                  for w in body["widgets"]]
            except (TypeError, ValueError, KeyError) as exc:
                raise ApiError(400, f"bad layout: {exc}") from exc
        if "name" in body or "widgets" in body:
            canvas.updated_at = laysync.now_stamp()
        self.store.version += 1
        self.store.save_settings()
        return _jsonable(canvas)

    def canvas_delete(self, canvas_id: str) -> dict:
        if self.store.canvas(canvas_id) is None:
            raise ApiError(404, "no such canvas")
        if not self.store.delete_canvas(canvas_id):
            raise ApiError(409, "The last canvas cannot be deleted.")
        self.store.save_settings()
        return {"ok": True, "active": self.store.settings.canvas_active}

    def canvas_move(self, canvas_id: str, body: dict) -> dict:
        if self.store.canvas(canvas_id) is None:
            raise ApiError(404, "no such canvas")
        self.store.reorder_canvas(canvas_id, _int(body.get("index"), "index"))
        self.store.save_settings()
        return {"ok": True}

    def canvas_duplicate(self, canvas_id: str) -> dict:
        source = self.store.canvas(canvas_id)
        if source is None:
            raise ApiError(404, "no such canvas")
        copy = self.store.add_canvas(f"{source.name} copy",
                                     [replace(w, config=dict(w.config))
                                      for w in source.widgets])
        self.store.save_settings()
        return _jsonable(copy)

    # ------------------------------------------------------------------ layout sync

    def layout_status(self, secrets=None) -> dict:
        """The Devices panel's whole state: Tailscale, the listener, the key, the last sync."""
        settings = self.store.settings
        status = laysync.tailscale_status()
        if secrets is None:
            secrets = self.secrets()
        server = self.sync_server
        running = bool(server is not None and server.running)
        host = settings.layout_sync_host or status.ip
        address = server.address if running and server is not None else (
            f"{host}:{settings.layout_sync_port}" if host else "")
        return {
            "device": {"id": settings.layout_device_id,
                       "name": settings.layout_device_name},
            "tailscale": status.to_dict(),
            "enabled": settings.layout_sync_enabled,
            "running": running,
            "host": server.host if running and server is not None
            else settings.layout_sync_host,
            "address": address,
            "port": settings.layout_sync_port,
            "key_present": bool(secrets.layout_sync),
            "last": settings.layout_sync_last,
            "error": self.layout_error,
        }

    def export_layout(self) -> dict:
        with self._layout_lock:
            return laysync.bundle(self.store)

    def layout_apply(self, incoming: dict) -> dict:
        """Merge a peer's bundle and keep the store, cache and audit in step."""
        with self._layout_lock:
            summary = laysync.merge(self.store, incoming)
            if summary["changed"]:
                self.cache.clear()
                self._commit("layout_sync", summary["device"],
                             laysync.describe(summary))
            return summary

    def _layout_token(self) -> str:
        token = self.secrets().layout_sync
        if not token:
            raise ApiError(400, "Generate a layout sync key first.")
        return token

    def _note_layout(self, text: str) -> None:
        self.store.settings.layout_sync_last = (
            f"{datetime.now().isoformat(timespec='seconds')} {text}")
        self.store.save_settings()

    def layout_key(self, *, rotate: bool = False) -> dict:
        secrets = self.secrets()
        if rotate or not secrets.layout_sync:
            if self.sync_server is not None:
                self.stop_layout_sync()
            secrets.layout_sync = _secrets.token_urlsafe(32)
            save_secrets(secrets, self.secrets_file)
            if self.store.settings.layout_sync_enabled:
                # The listener holds the old key; start it again with the new one.
                try:
                    self.start_layout_sync()
                except ApiError:
                    self.store.settings.layout_sync_enabled = False
                    self.store.save_settings()
                    raise
        return {"key": secrets.layout_sync, "address": self.layout_status()["address"]}

    def layout_configure(self, body: dict) -> dict:
        """Enable, disable or re-point the listener. It is only saved once it binds."""
        settings = self.store.settings
        old = (settings.layout_sync_enabled, settings.layout_sync_port,
               settings.layout_sync_host, settings.layout_device_name)
        if "port" in body:
            try:
                settings.layout_sync_port = laysync.clean_port(body["port"])
            except laysync.LayoutSyncError as exc:
                raise ApiError(400, str(exc)) from None
        if "host" in body:
            text = str(body.get("host") or "").strip()
            if text and not laysync.is_bind_host(text):
                raise ApiError(400, "Layout sync listens on this device's Tailscale "
                                    "address, or loopback for one machine.")
            settings.layout_sync_host = text
        if "device_name" in body:
            settings.layout_device_name = str(body.get("device_name") or "").strip()[:60] \
                or laysync.default_device_name()
        if "key" in body:
            # Pairing: the second device pastes the first device's key so both sides
            # accept each other. The value is stored encrypted like every credential.
            pasted = str(body.get("key") or "").strip()
            if pasted and not 16 <= len(pasted) <= 128:
                raise ApiError(400, "That does not look like a layout sync key.")
            if pasted:
                secrets = self.secrets()
                secrets.layout_sync = pasted
                save_secrets(secrets, self.secrets_file)
        wanted = bool(body.get("enabled", settings.layout_sync_enabled))
        try:
            if wanted:
                if not self.secrets().layout_sync:
                    # Turning it on is the moment to mint the shared key; the panel
                    # shows it so the other device can be paired.
                    self.layout_key()
                self.start_layout_sync()
                settings.layout_sync_enabled = True
            else:
                self.stop_layout_sync()
                settings.layout_sync_enabled = False
        except Exception:
            (settings.layout_sync_enabled, settings.layout_sync_port,
             settings.layout_sync_host, settings.layout_device_name) = old
            raise
        self.layout_error = ""
        self.store.save_settings()
        return self.layout_status()

    def start_layout_sync(self) -> None:
        """Bind the layout listener on this device's private Tailscale address."""
        self.stop_layout_sync()
        settings = self.store.settings
        token = self._layout_token()
        host = settings.layout_sync_host.strip()
        if not host:
            status = laysync.tailscale_status(force=True)
            if not status.ip:
                raise ApiError(400, status.error or
                               "Tailscale is not connected. Connect it, then try again.")
            host = status.ip
        if not laysync.is_bind_host(host):
            raise ApiError(400, "Layout sync listens on this device's Tailscale address.")
        server = laysync.LayoutSyncServer(
            host, settings.layout_sync_port, token,
            get_bundle=self.export_layout,
            apply_bundle=lambda incoming: self._on_store_thread(self.layout_apply,
                                                                incoming),
            device={"id": settings.layout_device_id, "name": settings.layout_device_name},
            app_version=__version__,
        )
        try:
            server.start()
        except OSError as exc:
            message = (f"Layout sync could not listen on {host}:"
                       f"{settings.layout_sync_port}. {exc.strerror or exc}")
            self.layout_error = message
            raise ApiError(400, message) from None
        self.sync_server = server
        self.layout_error = ""

    def _on_store_thread(self, fn: Callable[..., Any], *args: Any) -> Any:
        if self.store_call is None:
            return fn(*args)
        return self.store_call(fn, args)

    def stop_layout_sync(self) -> None:
        server, self.sync_server = self.sync_server, None
        if server is not None:
            server.close()

    def _layout_peer(self, fn: Callable[[], Any]) -> Any:
        """Peer input is untrusted: every failure is a 400, never a traceback."""
        try:
            return fn()
        except laysync.LayoutSyncError as exc:
            raise ApiError(400, str(exc)) from None

    def _is_self(self, host: str, port: int) -> bool:
        server = self.sync_server
        if server is None or port != server.port:
            return False
        if host == server.host or host in {"127.0.0.1", "::1", "localhost"}:
            return True
        return host == laysync.tailscale_status().ip

    def layout_pull(self, body: dict) -> dict:
        def run() -> tuple[str, int, dict]:
            host = laysync.clean_host(body.get("host"))
            port = laysync.clean_port(body.get("port") or
                                      self.store.settings.layout_sync_port)
            if self._is_self(host, port):
                raise ApiError(400, "That is this device. Choose another one.")
            return host, port, laysync.fetch(host, port, self._layout_token())

        host, _port, incoming = self._layout_peer(run)
        summary = self.layout_apply(incoming)
        text = f"Pulled from {host}: {laysync.describe(summary)}"
        self._note_layout(text)
        return {"ok": True, "text": text, "summary": summary,
                "layout": self.layout_status()}

    def layout_push(self, body: dict) -> dict:
        def run() -> tuple[str, dict]:
            host = laysync.clean_host(body.get("host"))
            port = laysync.clean_port(body.get("port") or
                                      self.store.settings.layout_sync_port)
            if self._is_self(host, port):
                raise ApiError(400, "That is this device. Choose another one.")
            token = self._layout_token()
            # Merge the peer's copy first, then send the union back, then take whatever
            # the peer merged concurrently. Both ends end with the same canvases.
            pulled = self.layout_apply(laysync.fetch(host, port, token))
            remote = laysync.push(host, port, token, self.export_layout())
            pushed = self.layout_apply(remote["layout"])
            theirs = remote.get("summary") if isinstance(remote.get("summary"), dict) else {}
            summary = {name: pulled.get(name, 0) + pushed.get(name, 0) + theirs.get(name, 0)
                       for name in ("added", "updated", "deleted", "kept")}
            summary["changed"] = bool(pulled.get("changed") or pushed.get("changed")
                                      or theirs.get("changed"))
            summary["device"] = pulled.get("device") or pushed.get("device") or host
            return host, summary

        host, summary = self._layout_peer(run)
        text = f"Synced with {host}: {laysync.describe(summary)}"
        self._note_layout(text)
        return {"ok": True, "text": text, "summary": summary,
                "layout": self.layout_status()}

    def layout_sync_now(self, body: dict) -> dict:
        """Sync with one named peer, or with every reachable GridFinance on the tailnet."""
        settings = self.store.settings
        port = self._layout_peer(lambda: laysync.clean_port(
            body.get("port") or settings.layout_sync_port))
        explicit = str(body.get("host") or "").strip()
        if explicit:
            result = self.layout_push({"host": explicit, "port": port})
            return {**result, "peers": [{"name": explicit, "ok": True,
                                         "text": result["text"]}]}
        if not settings.layout_sync_enabled:
            raise ApiError(400, "Turn on layout sync first.")
        status = laysync.tailscale_status(force=True)
        peers = [peer for peer in status.peers if peer["online"]][:12]
        if not peers:
            raise ApiError(400, "No other online Tailscale device is available. "
                                "Start Tailscale on the other device and try again.")
        with ThreadPoolExecutor(max_workers=min(8, len(peers))) as pool:
            found = list(pool.map(lambda peer: laysync.health(peer["ip"], port), peers))
        reachable = [(peer, info) for peer, info in zip(peers, found) if info]
        if not reachable:
            raise ApiError(400, "No other GridFinance device answered on the tailnet. "
                                "Turn on layout sync on the other device.")
        results = []
        for peer, _info in reachable[:8]:
            try:
                outcome = self.layout_push({"host": peer["ip"], "port": port})
            except ApiError as exc:
                results.append({"name": peer["name"], "ok": False, "text": exc.message})
            else:
                results.append({"name": peer["name"], "ok": True, "text": outcome["text"]})
        text = "; ".join(f"{row['name']}: {row['text']}" for row in results)
        self._note_layout(text)
        return {"ok": all(row["ok"] for row in results), "text": text,
                "peers": results, "layout": self.layout_status()}

    # ------------------------------------------------------------------ entities

    def entity_list(self, table: str, query: dict) -> dict:
        if table not in READABLE:
            raise ApiError(404, "unknown table")
        rows = [_jsonable(e) for e in getattr(self.store.doc, table)]
        return {"rows": rows, "total": len(rows)}

    def entity_get(self, table: str, entity_id: str) -> dict:
        if table not in READABLE:
            raise ApiError(404, "unknown table")
        entity = self.store.get(table, entity_id)
        if entity is None:
            raise ApiError(404, "not found")
        return _jsonable(entity)

    def entity_save(self, table: str, entity_id: str | None, body: dict) -> dict:
        if table not in WRITABLE:
            raise ApiError(403, f"{table} cannot be edited here")
        cls = dbm.TABLES[table][0]
        if entity_id is None:
            merged = dict(body)
            merged.setdefault("id", new_id(table))
            if not isinstance(merged["id"], str) or not ID_PATTERN.fullmatch(merged["id"]):
                raise ApiError(400, "An id is letters, digits, dashes and underscores only.")
            if self.store.get(table, merged["id"]) is not None:
                raise ApiError(409, f"{merged['id']} already exists.")
        else:
            current = self.store.get(table, entity_id)
            if current is None:
                raise ApiError(404, "not found")
            merged = codec.encode(current) | {k: v for k, v in body.items() if k != "id"}
        try:
            entity = codec.decode_dataclass(cls, merged)
            _check_types(entity)
            self._validate(table, entity)
        except (TypeError, ValueError, KeyError, AttributeError, OverflowError) as exc:
            raise ApiError(400, f"That {table[:-1] if table.endswith('s') else table} "
                                f"could not be read: {exc}") from exc
        if table == "items":
            if entity.start and entity.end and entity.end < entity.start:
                raise ApiError(400, "End date must be on or after the start date.")
            due = str(entity.due).strip() if entity.due not in (None, "") else ""
            if due and not (due.isdigit() and 1 <= int(due) <= 31):
                try:
                    date.fromisoformat(due)
                except ValueError:
                    raise ApiError(400, "Due day must be a day of the month from 1 to 31, or a date.") from None
        if table == "transactions" and (entity.category or "").strip().casefold() \
                == cats.UNCATEGORISED.casefold():
            entity.category = None
        if table == "transactions" and entity_id is None and not getattr(entity, "provenance", ""):
            # A row typed into the app is trusted; an imported row keeps its provenance.
            entity.provenance = "user"
        if table == "rules" and (getattr(entity, "match_type", "") or "").lower() == "regex" \
                and not cat.is_safe_regex(getattr(entity, "match", "")):
            raise ApiError(400, "That regex is too complex or unsafe to run.")
        if table == "custom_tiles":
            try:
                customtiles.run_tile(self.store, entity)
            except ValueError as exc:
                raise ApiError(400, f"The query was refused: {exc}") from exc
            entity.updated_at = datetime.now()
            entity.created_at = entity.created_at or entity.updated_at
        if table == "transactions" and entity_id is not None:
            # The category goes through review so an open question is closed with it.
            before = self.store.get(table, entity_id)
            if (entity.category or "") != (before.category or ""):
                if entity.category:
                    review.resolve_transaction(self.store, entity_id, entity.category)
                    entity.category = self.store.get(table, entity_id).category
                else:
                    # Clearing a category is a real edit (it is what undo does).
                    entity.category = None
                    entity.category_source = ""
                    entity.category_confidence = None
        if entity_id is None:
            self.store.add(table, entity)
        else:
            self.store.update(table, entity)
        label = getattr(entity, "name", "") or getattr(entity, "title", "") \
            or getattr(entity, "description", "") or entity.id
        self._commit("create" if entity_id is None else "edit", f"{table}/{entity.id}",
                     str(label)[:80])
        return _jsonable(entity)

    def _validate(self, table: str, entity: Any) -> None:
        """Meaning, after _check_types has settled the shapes: a ValueError is a 400."""
        if table == "items":
            if entity.type not in (INCOME, EXPENSE):
                raise ValueError("type must be income or expense")
            if entity.amount < 0:
                raise ValueError("amount cannot be negative")
            # Half-cents round up like the display does; round() on the float would go down.
            entity.amount = float(Decimal(repr(entity.amount)).quantize(Decimal('0.01'), ROUND_HALF_UP))
            parent, seen = entity.parent_id, {entity.id}
            while parent:
                if parent in seen:
                    raise ValueError("parent_id would make the item its own ancestor")
                seen.add(parent)
                found = self.store.get("items", parent)
                parent = found.parent_id if found else None
            rule = (entity.recurrence or {}).get(recur.RRULE_KEY)
            if rule and parse_rrule(rule) is None:
                raise ValueError("the repeat rule could not be understood")
            for day, bucket in entity.overrides.items():
                if not isinstance(bucket, dict):
                    raise ValueError("overrides must be objects")
                for name, value in bucket.items():
                    if name in OVERRIDABLE:
                        _override_value(name, value)
        elif table == "transactions":
            if entity.account and self.store.get("accounts", entity.account) is None:
                raise ValueError(f"account {entity.account} does not exist")
        elif table == "goals" and entity.target < 0:
            raise ValueError("target cannot be negative")
        elif table == "goals" and entity.target > MAX_GOAL_TARGET:
            raise ValueError(f"target cannot be more than {MAX_GOAL_TARGET:,.0f}")
        elif table == "people" and not (entity.name or "").strip():
            raise ValueError("a person needs a name")

    def entity_delete(self, table: str, entity_id: str) -> dict:
        if table not in WRITABLE:
            raise ApiError(403, f"{table} cannot be deleted here")
        entity = self.store.get(table, entity_id)
        if entity is None:
            raise ApiError(404, "not found")
        if table == "accounts" and any(t.account == entity_id
                                       for t in self.store.doc.transactions):
            raise ApiError(409, "This account still has transactions, so it cannot be "
                                "deleted.")
        self.store.revision("before-delete")
        if table == "items":
            self.store.delete_item(entity_id)
        else:
            self.store.remove(table, entity_id)
        self._commit("delete", f"{table}/{entity_id}",
                     str(getattr(entity, "name", "") or getattr(entity, "title", ""))[:80])
        return {"ok": True}

    def occurrence(self, item_id: str, body: dict) -> dict:
        action = str(body.get("action") or "")
        occ = _day(body.get("date"))
        if occ is None:
            raise ApiError(400, "a date is required")
        store = self.store
        paid = _flag(body.get("paid"), "paid", True)
        item = store.get("items", item_id)
        if item is None:
            raise ApiError(404, "no such item")
        # Setting state needs a real occurrence; undoing it (paid false, uncancel, clear) never does.
        if action in {"cancel", "override"} or (action in {"paid", "share_paid"} and paid):
            if not recur.occurrence_dates(item, occ, occ, include_cancelled=True):
                raise ApiError(400, f"{occ.isoformat()} is not an occurrence of this item.")
        try:
            if action == "paid":
                store.mark_paid(item_id, occ, paid)
            elif action == "share_paid":
                person = body.get("person")
                if paid and person not in shared.split_members(item):
                    raise ApiError(400, "That person does not share this item.")
                store.mark_share_paid(item_id, occ, str(person), paid)
            elif action == "cancel":
                store.cancel_occurrence(item_id, occ)
            elif action == "uncancel":
                store.uncancel_occurrence(item_id, occ)
            elif action == "override":
                try:
                    value = _override_value(str(body.get("field")), body.get("value"))
                except ValueError as exc:
                    raise ApiError(400, str(exc)) from None
                store.set_override(item_id, occ, str(body["field"]), value)
            elif action == "clear_override":
                store.clear_override(item_id, occ, body.get("field"))
            else:
                raise ApiError(400, f"unknown action {action!r}")
        except (StoreError, KeyError) as exc:
            raise ApiError(400, str(exc)) from exc
        self._commit()
        return _jsonable(store.get("items", item_id))


    # ------------------------------------------------------------------ plan actions

    def settle_person(self, person_id: str) -> dict:
        """Mark every unpaid share this person owes as paid (the roster's Settle up)."""
        view = self.store.view()
        if view.person(person_id) is None:
            raise ApiError(404, "no such person")
        span = shared.default_span(view, self.today())
        count = 0
        for row in shared.share_rows(view, *span, include_paid=False):
            if person_id in row.unpaid:
                self.store.mark_share_paid(row.occurrence.item_id, row.occurrence.date,
                                           person_id, True)
                count += 1
        self._commit("settle_up", person_id, f"{plural(count, 'share')} marked paid")
        return {"settled": count}

    def track_charge(self, body: dict) -> dict:
        """Turn an untracked recurring charge into a plan item (nothing is written before)."""
        days = _int(body.get("interval_days"), "interval_days", 30)
        if days <= 8:
            rule = "FREQ=WEEKLY"
        elif days <= 16:
            rule = "FREQ=WEEKLY;INTERVAL=2"
        elif days <= 45:
            rule = "FREQ=MONTHLY"
        elif days <= 100:
            rule = "FREQ=MONTHLY;INTERVAL=3"
        else:
            rule = "FREQ=YEARLY"
        txns = [self.store.get("transactions", str(i)) for i in _list(body.get("ids"), "ids")]
        txns = [t for t in txns if t is not None]
        category = next((t.category for t in txns if t.category), "") or "Subscriptions"
        start = max((t.date for t in txns if t.date), default=self.today())
        average = body.get("average") or 0
        if isinstance(average, bool) or not isinstance(average, (int, float)) \
                or not math.isfinite(average):
            raise ApiError(400, "average must be a number")
        item = Item(id=new_id("items"), name=str(body.get("name") or body.get("merchant")
                                                  or "Charge"),
                    type=EXPENSE, amount=round(abs(float(average)), 2),
                    start=start, recurrence={"rrule": rule}, category=category,
                    subscription=True)
        self.store.add_item(item)
        self._commit("track_charge", item.id, item.name)
        return _jsonable(item)

    # ------------------------------------------------------------------ transactions

    def transactions(self, query: dict) -> dict:
        view = self.store.view()
        txns = list(view.transactions)
        if query.get("include_transfers") != "true":
            txns = [t for t in txns if not cats.is_transfer(t.category)]
        accounts = {a.id: a for a in view.accounts}
        q = (query.get("q") or "").strip().casefold()
        if q:
            txns = [t for t in txns if q in (t.description or "").casefold()
                    or q in (t.merchant or "").casefold()
                    or q in (t.category or "").casefold()
                    or any(q in tag.casefold() for tag in t.tags)]
        # "Uncategorised" is the name of having no category, however a row came to hold it.
        uncategorised = query.get("uncategorised") == "true" \
            or (query.get("category") or "").casefold() == cats.UNCATEGORISED.casefold()
        for key in ("account", "category", "merchant"):
            wanted = query.get(key)
            if wanted and not (key == "category" and uncategorised):
                txns = [t for t in txns if (getattr(t, key) or "") == wanted]
        if query.get("tag"):
            txns = [t for t in txns if query["tag"] in t.tags]
        if query.get("review") == "true":
            txns = [t for t in txns if t.needs_review]
        if uncategorised:
            txns = [t for t in txns if not t.category or t.category == cats.UNCATEGORISED]
        if query.get("type") in {"in", "out"}:
            want_in = query["type"] == "in"
            txns = [t for t in txns if (t.amount > 0) == want_in]
        start, end = _day(query.get("start")), _day(query.get("end"))
        if start:
            txns = [t for t in txns if t.date and t.date >= start]
        if end:
            txns = [t for t in txns if t.date and t.date <= end]
        sort = query.get("sort") or "date"
        reverse = (query.get("dir") or "desc") == "desc"
        keys: dict[str, Callable] = {
            "date": lambda t: (t.date or date.min, t.id),
            "amount": lambda t: t.amount,
            "description": lambda t: (t.description or "").casefold(),
            "merchant": lambda t: (t.merchant or "").casefold(),
            "category": lambda t: (t.category or "").casefold(),
            "account": lambda t: (accounts[t.account].name if t.account in accounts
                                  else "").casefold(),
        }
        txns.sort(key=keys.get(sort, keys["date"]), reverse=reverse)
        total = len(txns)
        offset = _int(query.get("offset"), "offset", 0, 0)
        limit = _int(query.get("limit"), "limit", 100, 1, 1000)
        return {"total": total, "offset": offset,
                "sum": round(sum(t.amount for t in txns), 2),
                "rows": [_jsonable(t) for t in txns[offset:offset + limit]]}

    def _batch_ids(self, ids: list) -> list[str]:
        """Every id must name a transaction: one bad id refuses the whole batch."""
        if not ids or not all(isinstance(i, str) for i in ids):
            raise ApiError(400, "choose at least one transaction")
        ids = list(dict.fromkeys(ids))
        known = {t.id for t in self.store.doc.transactions}
        missing = [i for i in ids if i not in known]
        if missing:
            raise ApiError(400, f"no transaction {missing[0]!r}"
                                + (f" (and {len(missing) - 1} more)" if len(missing) > 1 else ""))
        return ids

    def bulk_category(self, body: dict) -> dict:
        """Set (or, with an empty category, clear) categories in one snapshot, all or nothing.

        Either `{"changes": [{"id", "category"}]}` (an undo restores a different category per
        row) or `{"ids": [...], "category": "x"}`. Same meaning as PUT /api/e/transactions.
        """
        if "changes" in body:
            changes = _list(body["changes"], "changes", dict)
            wanted = {}
            for c in changes:
                if not isinstance(c.get("id"), str):
                    raise ApiError(400, "choose at least one transaction")
                if not isinstance(c.get("category") or "", str):
                    raise ApiError(400, "a category must be text")
                wanted[c["id"]] = (c.get("category") or "").strip()
        else:
            raw = body.get("category") or ""
            if not isinstance(raw, str):
                raise ApiError(400, "a category must be text")
            category = raw.strip()
            if not category:
                raise ApiError(400, "choose a category")
            ids_in = _list(body.get("ids"), "ids")
            if not all(isinstance(i, str) for i in ids_in):
                raise ApiError(400, "choose at least one transaction")
            wanted = {i: category for i in ids_in}
        ids = self._batch_ids(list(wanted))
        snapshot = self.store.revision("before-bulk-category")
        by_id = {t.id: t for t in self.store.doc.transactions}
        done = 0
        try:
            for txn_id in ids:
                txn, category = by_id[txn_id], wanted[txn_id]
                if category.casefold() == cats.UNCATEGORISED.casefold():
                    category = ""
                if (txn.category or "") == category:
                    continue
                if category:
                    review.resolve_transaction(self.store, txn_id, category)
                else:
                    txn.category, txn.category_source, txn.category_confidence = None, "", None
                done += 1
        except Exception:
            if snapshot is not None:
                self.store.restore(snapshot)  # never leave half a batch behind
            raise
        self._commit("set_category", plural(done, "transaction"),
                     next(iter(wanted.values())) if len(set(wanted.values())) == 1 else "")
        return {"updated": done}

    def bulk_delete(self, body: dict) -> dict:
        ids = self._batch_ids(_list(body.get("ids"), "ids"))
        self.store.revision("before-delete")
        doomed = set(ids)
        self.store.doc.transactions[:] = [t for t in self.store.doc.transactions
                                          if t.id not in doomed]
        self.store.version += 1
        self._commit("delete", plural(len(ids), "transaction"))
        return {"deleted": len(ids)}

    # ------------------------------------------------------------------ review

    def _review_row(self, item) -> dict:
        txn = self.store.get("transactions", item.transaction_id)
        account = self.store.get("accounts", txn.account) if txn else None
        return {**_jsonable(item),
                "transaction": _jsonable(txn),
                "account_name": account.name if account else ""}

    def review_list(self, query: dict) -> dict:
        items = review.open_items(self.store.view())
        rows = [self._review_row(i) for i in items]
        wanted = query.get("filter") or "all"
        q = (query.get("q") or "").strip().casefold()
        if wanted != "all":
            rows = [r for r in rows if r["reason"] == wanted
                    or (wanted == "no_suggestion" and not r["suggested_category"])]
        if q:
            rows = [r for r in rows if r["transaction"] and (
                q in (r["transaction"].get("description") or "").casefold()
                or q in (r["transaction"].get("merchant") or "").casefold())]
        return {"rows": rows, "open": len(items),
                "reasons": sorted({i.reason for i in items})}

    def review_resolve(self, review_id: str, body: dict) -> dict:
        category = str(body.get("category") or "").strip() or None
        item = review.resolve(self.store, review_id, category,
                              answer=str(body.get("answer") or ""),
                              make_rule=bool(body.get("make_rule")),
                              rule_pattern=body.get("pattern") or None)
        if item is None:
            raise ApiError(404, "that question was already answered")
        self._commit("review_resolve", review_id,
                     f"{category or 'left uncategorised'}"
                     f"{' + rule' if body.get('make_rule') else ''}")
        return {"ok": True, "open": review.open_count(self.store.view())}

    def review_skip(self, review_id: str) -> dict:
        if not review.skip(self.store, review_id):
            raise ApiError(404, "that question was already answered")
        self._commit("review_skip", review_id)
        return {"ok": True, "open": review.open_count(self.store.view())}

    def review_suggest(self, review_id: str, body: dict) -> dict:
        """A category from the user's own description of a transaction (the mockup's AI field).

        Runs on the request thread: only the lookup holds the store, not the provider call.
        """
        def prepare():
            item = next((i for i in review.open_items(self.store.view())
                         if i.id == review_id), None)
            if item is None:
                raise ApiError(404, "that question was already answered")
            note = str(body.get("note") or "").strip()
            if not note:
                raise ApiError(400, "Describe the transaction first.")
            provider = self._provider()
            txn = next((t for t in self.store.doc.transactions
                        if t.id == item.transaction_id), None)
            if txn is None:
                raise ApiError(404, "that transaction is no longer in the store")
            row = {"date": txn.date.isoformat() if txn.date else None,
                   "description": txn.description, "merchant": txn.merchant,
                   "amount": txn.amount, "note": note}
            return provider, row, classify.category_options(self.store.view())

        provider, row, options = self._on_store(prepare)
        try:
            answers = provider.classify([row], options)
        except LLMError as exc:
            raise ApiError(502, str(exc)) from exc
        if not answers:
            raise ApiError(502, "The provider returned no classification.")
        answer = answers[0]
        return {"category": answer.category, "confidence": answer.confidence,
                "reason": answer.reason}

    def review_accept_all(self) -> dict:
        done = 0
        for item in review.open_items(self.store.view()):
            if item.suggested_category:
                if review.resolve(self.store, item.id, item.suggested_category):
                    done += 1
        self._commit("review_accept_all", "", f"{plural(done, 'suggestion')} accepted")
        return {"accepted": done, "open": review.open_count(self.store.view())}

    def suggestions(self) -> dict:
        found = cat.suggest_rules(self.store.view())
        return {"rows": [{"index": i, "merchant": s.merchant, "occurrences": s.occurrences,
                          "total": s.total, "category": s.category, "sample": s.sample,
                          "tags": list(s.tags)} for i, s in enumerate(found)]}

    def suggestion_accept(self, body: dict) -> dict:
        found = cat.suggest_rules(self.store.view())
        index = _int(body.get("index"), "index", -1)
        if not 0 <= index < len(found):
            raise ApiError(404, "that suggestion has changed; reopen the list")
        try:
            rule = cat.accept_suggestion(self.store, found[index],
                                         category=body.get("category") or None)
        except ValueError as exc:
            raise ApiError(400, str(exc)) from exc
        self._commit("accept_suggestion", rule.id, f"{rule.match} -> {rule.category}")
        return _jsonable(rule)

    def classify_now(self) -> dict:
        """Request thread: the provider calls run off the store thread (see ``_on_store``)."""
        with self._classify_lock:
            store = self.store
            run = lambda fn: self._on_store(fn, store)  # noqa: E731
            provider = run(self._provider)
            try:
                stats = classify.classify_pending(store, classifier=provider, on_store=run)
            except (LLMError, classify.ClassifyError) as exc:
                raise ApiError(502, str(exc)) from exc
            run(lambda: self._commit("classify_pending", "", ""))
            return _jsonable(stats)

    # ------------------------------------------------------------------ import

    def import_files(self, body: dict) -> dict:
        inbox = self.data_dir / "statements" / "inbox"
        inbox.mkdir(parents=True, exist_ok=True)
        processed = self.data_dir / "statements" / "processed"
        # Validate and decode everything before writing, so a bad file strands nothing.
        decoded: list[tuple[str, bytes, str | None]] = []
        for entry in _list(body.get("files"), "files", dict):
            name = _safe_upload_name(entry.get("name"))
            if Path(name).suffix.casefold() not in intake.INBOX_SUFFIXES:
                raise ApiError(400, f"{name} is not a supported statement type "
                                    f"({', '.join(sorted(intake.INBOX_SUFFIXES))})")
            try:
                data = base64.b64decode(entry.get("data") or "", validate=True)
            except ValueError:
                raise ApiError(400, f"{name} could not be read") from None
            decoded.append((name, data, entry.get("account") or None))
        written: list[tuple[Path, str | None]] = []
        for name, data, account in decoded:
            target = inbox / name
            counter = 1
            while target.exists():
                target = inbox / f"{Path(name).stem}-{counter}{Path(name).suffix}"
                counter += 1
            target.write_bytes(data)
            written.append((target, account))
        outcomes = []
        before = self.store.version
        for path, account in written:
            try:
                outcome = intake.import_path(self.store, path, account=account)
            except Exception as exc:
                outcome = intake.ImportOutcome(filename=path.name, status="error",
                                               error=str(exc))
            outcomes.append((path, outcome))
        if self.store.version != before:
            self.store.save()
        result = []
        for path, outcome in outcomes:
            warnings = list(outcome.warnings)
            if outcome.status in {"ok", "already_imported"} and path.exists():
                _ok, warning = intake._move(path, processed, outcome.record_id or "imported")
                if warning:
                    warnings.append(warning)
            summary = outcome.summary
            result.append({
                "filename": outcome.filename, "status": outcome.status,
                "error": outcome.error, "warnings": warnings,
                "record_id": outcome.record_id,
                "text": outcome.describe(),
                "summary": _jsonable(summary) if summary is not None else None,
            })
        return {"files": result}

    def scan_inbox(self, body: dict | None = None) -> dict:
        """Report the inbox, and import it only with explicit approval.

        The folder may live in a cloud-synced tree, so a file appearing there is not the
        same as the user asking for it. The background poll therefore lists files; a
        person clicking Scan (or the auto-import setting) is the approval.
        """
        inbox = self.data_dir / "statements" / "inbox"
        approved = _flag((body or {}).get("approve"), "approve") or self.store.settings.inbox_auto_import
        if not approved:
            inbox.mkdir(parents=True, exist_ok=True)
            waiting = sorted(p for p in inbox.iterdir()
                             if p.is_file() and p.suffix.casefold() in intake.INBOX_SUFFIXES)
            return {"files": [{"filename": p.name, "status": "awaiting_approval",
                               "error": "", "warnings": [],
                               "text": f"{p.name}: waiting for your approval"}
                              for p in waiting],
                    "pending": len(waiting), "approved": False,
                    "at": datetime.now().isoformat(timespec="seconds"),
                    "inbox": str(inbox)}
        outcomes = intake.scan_inbox(self.store, folder=inbox,
                                     processed_dir=self.data_dir / "statements" / "processed")
        return {"files": [{"filename": o.filename, "status": o.status, "error": o.error,
                           "text": o.describe(), "warnings": o.warnings} for o in outcomes],
                "pending": 0, "approved": True,
                "at": datetime.now().isoformat(timespec="seconds"),
                "inbox": str(inbox)}

    def check_update(self) -> dict:
        """The running version against the latest published GitHub release."""
        return updates.check(__version__).to_dict()

    def sync_now(self) -> dict:
        """Refresh every enabled feed; the sheet uses its ETag to skip unchanged pulls.

        Request thread: the store thread only prepares and commits, never waits on a feed.
        """
        with self._sync_lock:
            store = self.store
            run = lambda fn: self._on_store(fn, store)  # noqa: E731

            def plan():
                s_ = store.settings
                return (store.read_only, s_.enable_bank_sync, s_.sheets_enabled,
                        s_.sheets_url, s_.feed_include_pending, s_.sheets_hash,
                        self.secrets())

            (read_only, bank, sheet, url, include_pending, digest,
             secrets) = run(plan)
            if read_only:
                return {"ok": False, "text": "Another window holds the store open.",
                        "reconnect": False, "warnings": [], "imported": 0, "at": ""}
            results: list[sync.SyncResult] = []
            parts: list[str] = []
            if bank:
                pulled = sync.run_sync(store, secrets, today=self.today(), on_store=run)
                results.append(pulled)
                parts.append(pulled.describe())
            if sheet:
                if not url:
                    failed = sync.SyncResult(ok=False, error=sync.SyncError(
                        "Google Sheets: paste the sheet link first", kind="disabled"))
                    results.append(failed)
                    parts.append(failed.describe())
                else:
                    try:
                        outcome = sheets.run_sheet_sync(
                            store, url=url, today=self.today(),
                            include_pending=include_pending, digest=digest,
                            imported_at=datetime.now(), on_store=run)
                    except sheets.SheetError as exc:
                        failed = sync.SyncResult(ok=False, error=sync.SyncError(str(exc)))
                        results.append(failed)
                        parts.append(failed.describe())
                    else:
                        if store.settings.sheets_url == url:  # not if the link changed meanwhile
                            run(lambda: setattr(store.settings, "sheets_hash",
                                                outcome.digest))
                        results.append(outcome.result)
                        parts.append(outcome.result.describe() if outcome.changed
                                     else "Google Sheets: no changes")
            if not results:
                return {"ok": False, "text": "No feed is enabled — add a Redbark key or a "
                                            "sheet link", "reconnect": False,
                        "warnings": [], "imported": 0, "at": ""}
            everything_ok = all(result.ok and not result.failed_accounts
                                for result in results)

            def commit():
                if everything_ok:  # a failed sync must not be stamped as "Last refreshed"
                    store.settings.feed_last_sync = datetime.now().isoformat(
                        timespec="seconds")
                store.save()
                return store.settings.feed_last_sync

            at = run(commit)
            return {"ok": all(result.ok for result in results), "text": "; ".join(parts),
                    "reconnect": any(result.needs_reconnect for result in results),
                    "warnings": [warning for result in results
                                 for warning in result.warnings],
                    "imported": sum(result.imported for result in results),
                    "at": at}

    # ------------------------------------------------------------------ transfers

    def transfers_detect(self) -> dict:
        pairs = transfers.detect_transfers(self.store.view())
        by_id = {t.id: t for t in self.store.doc.transactions}
        accounts = {a.id: a.name for a in self.store.doc.accounts}
        rows = []
        for pair in pairs:
            debit, credit = by_id.get(pair.debit_id), by_id.get(pair.credit_id)
            protected = any(t is not None and t.category_source in transfers.PROTECTED_SOURCES
                            and not cats.is_transfer(t.category) for t in (debit, credit))
            rows.append({"debit_id": pair.debit_id, "credit_id": pair.credit_id,
                         "amount": pair.amount, "day_gap": pair.day_gap,
                         "date": debit.date.isoformat() if debit and debit.date else None,
                         "from": accounts.get(pair.from_account, pair.from_account),
                         "to": accounts.get(pair.to_account, pair.to_account),
                         "protected": protected})
        return {"rows": rows}

    def transfers_apply(self, body: dict) -> dict:
        pairs = _list(body.get("pairs"), "pairs")
        if not all(isinstance(p, dict) and "debit_id" in p and "credit_id" in p for p in pairs):
            raise ApiError(400, "each pair needs a debit_id and a credit_id")
        wanted = {(p["debit_id"], p["credit_id"]) for p in pairs}
        chosen = [p for p in transfers.detect_transfers(self.store.view())
                  if (p.debit_id, p.credit_id) in wanted]
        self.store.revision("before-transfers")
        count = transfers.apply_transfers(self.store, chosen)
        self._commit("file_transfers", "", f"{count} filed")
        return {"filed": count}

    # ------------------------------------------------------------------ sql, search

    def sql(self, body: dict) -> dict:
        if self.store.db_path is None:
            raise ApiError(503, "this store has no database file")
        started = time.perf_counter()
        try:
            result = sqlquery.run_query(str(body.get("sql") or ""),
                                        path=self.store.db_path,
                                        limit=_int(body.get("limit"), "limit", 200))
        except ValueError as exc:
            raise ApiError(400, str(exc)) from exc
        result["ms"] = round((time.perf_counter() - started) * 1000, 1)
        return _jsonable(result)

    def schema(self) -> dict:
        tables = []
        for line in sqlquery.SCHEMA_DOC.splitlines():
            m = re.match(r"^(\w+)\((.*)\)$", line.strip())
            if m:
                tables.append({"name": m.group(1),
                               "columns": [c.strip() for c in m.group(2).split(",")]})
        return {"tables": tables, "doc": sqlquery.SCHEMA_DOC}

    def search(self, query: dict) -> dict:
        results = search.search(self.store.view(), query.get("q") or "", limit=30)
        return {"rows": [{"kind": r.kind, "id": r.id, "title": r.title,
                          "subtitle": r.subtitle, "target": _jsonable(r.navigation)}
                         for r in results]}

    # ------------------------------------------------------------------ chat

    def chat_history(self, query: dict) -> dict:
        limit = _int(query.get("limit"), "limit", 60, 1, 500)
        messages = self.store.doc.messages
        visible = [m for m in messages if m.role in {"user", "assistant", "tool"}]
        tail = visible[-limit:]
        view = self.store.view()

        def attached(ids):
            out = []
            for file_id in ids or []:
                record = view.file(file_id)
                out.append({"id": file_id,
                            "name": record.name if record else "removed file",
                            "size": record.size if record else 0,
                            "kept": bool(record and record.kept and record.deleted_at is None),
                            "available": bool(record and record.deleted_at is None
                                              and documents.path_of(self.store, record))})
            return out

        def calls(m):
            if m.role != "assistant":
                return _jsonable(m.tool_calls)
            return [_jsonable(c) | {"label": describe(view, c.get("name", ""), c.get("arguments"))}
                    for c in m.tool_calls]

        return {"total": len(visible), "messages": [
            {"id": m.id, "role": m.role, "content": m.content, "thinking": m.thinking,
             "tool_calls": calls(m), "files": attached(m.files),
             "at": m.created_at.isoformat() if m.created_at else None} for m in tail]}

    def chat_send(self, body: dict) -> dict:
        message = str(body.get("message") or "").strip()
        uploads = _decode_uploads(body.get("files") or [])
        known = body.get("file_ids") or []
        if not isinstance(known, list):
            raise ApiError(400, "file_ids must be a list")
        known = list(dict.fromkeys(str(i) for i in known))
        if not message and not uploads and not known:
            raise ApiError(400, "A message is required.")
        if len(uploads) + len(known) > chat.MAX_FILES:
            raise ApiError(400, f"Attach at most {chat.MAX_FILES} files to a message.")
        if sum(len(data) for _, data in uploads) > chat.MAX_ATTACHED:
            raise ApiError(400, "Those files are too large to send together (20 MB at most).")
        # Request thread: the model's reply is awaited here, and only each step that touches
        # the ledger (reading it, running a tool, saving) goes to the store thread.
        stop = threading.Event()
        self._chat_stops.add(stop)
        try:
            with self._chat_lock:
                store = self.store
                run = lambda fn: self._on_store(fn, store)  # noqa: E731
                provider = run(self._provider)

                def around_write(tool, call_id, args, act):
                    before, profile = _undo_rows(store), self._profile_state()
                    label = describe(store.view(), tool, args, old_word="was")
                    result = act()
                    self._record_undo(tool, label, before, profile, call_id)
                    return result

                def attach():
                    for file_id in known:
                        record = store.view().file(file_id)
                        if record is None or record.deleted_at is not None:
                            raise ApiError(404, "an attached file is no longer available")
                    if not uploads:
                        return known
                    if store.read_only:
                        raise ApiError(409, "Another window has the store open, so files "
                                            "cannot be saved from this one.")
                    with documents.adding(store):
                        added = [documents.add(store, name, data, kept=False,
                                               now=datetime.now()).id for name, data in uploads]
                        store.save()
                    return list(dict.fromkeys(known + added))

                ids = run(attach)
                try:
                    chat.send(store, message or "Please look at the attached file.",
                              files=ids, provider=provider, today=self.today(),
                              save=True, context=str(body.get("context") or ""),
                              on_store=run, should_stop=stop.is_set,
                              around_write=around_write)
                except LLMError as exc:
                    raise ApiError(502, str(exc)) from exc
                return run(lambda: self.chat_history({"limit": "60"}))
        finally:
            self._chat_stops.discard(stop)

    def chat_stop(self) -> dict:
        for event in list(self._chat_stops):
            event.set()
        return {"ok": True}

    def ai_overview(self) -> dict:
        store = self.store
        status = factory.provider_status(store, self.secrets())
        profile = (self.data_dir / "profile.md")
        text = profile.read_text(encoding="utf-8", errors="replace") if profile.exists() else ""
        return ai_overview(store.view(), today=self.today()) | {
            "local": chat.is_local(status.get("provider", ""), store.settings.ai_base_url or ""),
            "profile": bool(text.strip()) and text.strip() != exports.PROFILE_TEMPLATE.strip()
            and not chat.profile_is_external(store, text),
        }

    def ai_changes(self) -> dict:
        now = time.time()
        return {"changes": [
            {"id": r["id"], "tool": r["tool"], "label": r.get("label") or r["tool"].replace("_", " "),
             "at": r.get("at"), "call_id": r.get("call_id", "")}
            for r in reversed(self._undo_records()) if r["expires"] > now]}

    def chat_clear(self) -> dict:
        count = chat.clear(self.store)

        def commit():
            self._commit("clear_chat", "", plural(count, "message"))

        if not self.store.read_only and self.store.data_dir is not None:
            documents.purge(self.store, datetime.now(), save=commit)
        else:
            commit()
        return {"cleared": count}

    def chat_delete(self, message_id: str) -> dict:
        messages = self.store.doc.messages
        index = next((i for i, m in enumerate(messages) if m.id == message_id), None)
        if index is None:
            raise ApiError(404, "that message is no longer in the transcript")
        del messages[index]
        self.store.save()
        return self.chat_history({"limit": "60"})

    def chat_truncate(self, body: dict) -> dict:
        message_id = str(body.get("from") or "")
        messages = self.store.doc.messages
        index = next((i for i, m in enumerate(messages) if m.id == message_id), None)
        if index is None:
            raise ApiError(404, "that message is no longer in the transcript")
        self.store.doc.messages = messages[:index]
        self.store.save()
        return self.chat_history({"limit": "60"})

    # ------------------------------------------------------------------ documents

    def _file_row(self, record) -> dict:
        row = _jsonable(record)
        row.pop("path", None)
        row.pop("sha256", None)
        row["available"] = documents.path_of(self.store, record) is not None
        row["days_left"] = (record.expires - self.today()).days if record.expires else None
        return row

    def _file(self, file_id: str):
        record = self.store.view().file(file_id)
        if record is None:
            raise ApiError(404, "that file is no longer here")
        return record

    def files_list(self) -> dict:
        kept = sorted((r for r in self.store.doc.files if r.kept),
                      key=lambda r: (r.added_at or datetime.min, r.id), reverse=True)
        return {"files": [self._file_row(r) for r in kept],
                "categories": list(documents.CATEGORIES),
                "max_bytes": documents.MAX_BYTES}

    def files_add(self, body: dict) -> dict:
        [(name, data)] = _decode_uploads([body])
        if self.store.read_only:
            raise ApiError(409, "Another window has the store open, so files cannot be saved "
                                "from this one.")
        before = {r.id for r in self.store.doc.files if r.kept}
        with documents.adding(self.store):
            record = documents.add(self.store, name, data, kept=True, now=datetime.now())
            self._commit("add_document", record.id, record.name)
        return self._file_row(record) | {"duplicate": record.id in before}

    def files_patch(self, file_id: str, body: dict) -> dict:
        record = self._file(file_id)
        new: dict = {}                      # checked in full before anything is changed
        if "name" in body:
            new["name"] = " ".join(str(body["name"] or "").split())[:120]
            if not new["name"]:
                raise ApiError(400, "a name is required")
        if "category" in body:
            new["category"] = str(body["category"] or "")
            if new["category"] and new["category"] not in documents.CATEGORIES:
                raise ApiError(400, "unknown category")
        if "date" in body:
            new["doc_date"] = _file_date(body["date"])
        if "expires" in body:
            new["expires"] = _file_date(body["expires"])
        if "note" in body:
            new["note"] = str(body["note"] or "")[:2000]
        if "kept" in body:
            new["kept"] = bool(body["kept"])
        if "deleted" in body:
            new["deleted_at"] = datetime.now() if body["deleted"] else None
        for key, value in new.items():
            setattr(record, key, value)
        self.store.update("files", record)
        self._commit("edit_document", record.id, record.name)
        return self._file_row(record)

    def files_open(self, file_id: str) -> dict:
        path = documents.path_of(self.store, self._file(file_id))
        if path is None:
            raise ApiError(404, "that file is missing from the data folder")
        try:
            _open_with_os(path)
        except OSError:
            raise ApiError(500, "Nothing on this computer opened that file.") from None
        return {"ok": True}

    def files_delete(self, file_id: str) -> dict:
        record = self._file(file_id)
        if record.deleted_at is None:
            raise ApiError(409, "Move it to the bin first.")
        name = record.name
        if documents.remove(self.store, [record],
                            lambda: self._commit("delete_document", file_id, name)):
            raise ApiError(409, "That file is open in another program. Close it, then try again.")
        return {"ok": True}

    # ------------------------------------------------------------------ approvals (Ask first)

    def _proposal(self, proposal_id: str):
        found = next((p for p in self.store.doc.proposals if p.id == proposal_id), None)
        if found is None:
            raise ApiError(404, "that change was already decided, or the app restarted")
        return found

    def proposal_approve(self, proposal_id: str) -> dict:
        entry = self._proposal(proposal_id)
        snapshot = self.store.revision("before-approve")
        rows, profile = _undo_rows(self.store), self._profile_state()
        label = describe(self.store.view(), entry.tool, entry.args, old_word="was")
        result = json.loads(execute_tool(self.store, entry.tool, dict(entry.args or {}),
                                         today=self.today(), approved=True))
        if "error" in result:
            raise ApiError(400, str(result["error"]))
        self.store.doc.proposals.remove(entry)
        self.store.save()
        undo_id = self._record_undo(entry.tool, label, rows, profile)
        if undo_id is None and snapshot is not None:
            # No store rows changed (a profile or file write): only the whole-store
            # snapshot can undo it, and only while nothing else has changed.
            undo_id = new_id("undo")
            queue = self.store.__dict__.setdefault("undo", {})
            now = time.monotonic()
            for stale in [k for k, v in queue.items() if v[2] < now]:
                del queue[stale]
            # The snapshot is the whole store, so it is only safe to restore while nothing
            # else has changed since this approval.
            queue[undo_id] = (snapshot, self.store.version, now + UNDO_SECONDS)
        return {"ok": True, "result": result, "undo_id": undo_id}

    def _profile_state(self) -> dict:
        """profile.md and its approval hash: the one thing a tool writes outside the store."""
        path = self.data_dir / "profile.md"
        # latin-1 round-trips any bytes, so an odd encoding cannot break an approval.
        return {"text": path.read_bytes().decode("latin-1") if path.exists() else None,
                "hash": self.store.settings.profile_hash}

    def _record_undo(self, tool: str, label: str, before: dict, profile: dict,
                     call_id: str = "") -> str | None:
        """Keep what one assistant write changed, so it can be put back. None: no change."""
        changes = _undo_diff(before, _undo_rows(self.store))
        now_profile = self._profile_state()
        if now_profile["text"] != profile["text"]:
            changes.append({"c": "profile", "id": "profile.md", "op": "changed",
                            "before": profile, "after": now_profile})
        if not changes:
            return None
        undo_id = new_id("undo")
        now = time.time()
        records = [r for r in self._undo_records() if r["expires"] > now]
        records.append({"id": undo_id, "expires": now + UNDO_SECONDS, "tool": tool,
                        "label": label, "call_id": call_id, "changes": changes,
                        "at": datetime.now().isoformat(timespec="seconds")})
        self._save_undo(records[-UNDO_KEEP:])
        return undo_id

    def _undo_records(self) -> list[dict]:
        row = self.store._conn.execute(
            f'SELECT value FROM "{dbm.META_TABLE}" WHERE key = ?', (UNDO_META,)).fetchone()
        return json.loads(row["value"]) if row else []

    def _save_undo(self, records: list[dict]) -> None:
        conn = self.store._conn
        conn.execute(f'INSERT OR REPLACE INTO "{dbm.META_TABLE}" (key, value) VALUES (?, ?)',
                     (UNDO_META, json.dumps(records)))
        conn.commit()

    def _undo_precise(self, records: list[dict], record: dict) -> dict:
        rows = _undo_rows(self.store)
        for ch in record["changes"]:
            now = rows.get((ch["c"], ch["id"]))
            if ch["c"] == "profile":
                bad = self._profile_state()["text"] != ch["after"]["text"]
                what = "was edited"
            elif ch["op"] == "created":
                bad = now != ch["after"]
                what = "was edited"
            elif ch["op"] == "changed":
                bad = now is None or any(now.get(k) != v for k, v in ch["after"].items())
                what = "changed " + ", ".join(ch["after"])
            else:
                bad = now is not None
                what = "was re-created"
            if bad and ch["c"] == "files":
                raise ApiError(409, "That document has been changed or removed since, so it "
                                    "was left as it is.")
            if bad:
                raise ApiError(409, f"{ch['c']} {ch['id']} {what} since the approval, so "
                                    "undoing would overwrite that; undo it by hand instead")
        for ch in record["changes"]:
            if ch["c"] == "profile":
                path = self.data_dir / "profile.md"
                if ch["before"]["text"] is None:
                    path.unlink(missing_ok=True)
                else:
                    path.write_bytes(ch["before"]["text"].encode("latin-1"))
                self.store.settings.profile_hash = ch["before"]["hash"]
                continue
            cls = dbm.TABLES[ch["c"]][0]
            now = rows.get((ch["c"], ch["id"]))
            if ch["op"] == "created":
                self.store.remove(ch["c"], ch["id"])
            elif ch["op"] == "changed":
                restored = codec.decode_dataclass(cls, now | ch["before"])
                if (ch["c"] == "files" and not restored.kept
                        and restored.id not in documents.referred(self.store)):
                    # A chat file whose chat is gone: bin it, or the next start deletes it.
                    restored.kept, restored.deleted_at = True, datetime.now()
                self.store.update(ch["c"], restored)
            else:
                self.store.add(ch["c"], codec.decode_dataclass(cls, ch["before"]))
        self.store.save()
        self._save_undo([r for r in records if r is not record])
        self.cache.clear()
        return {"ok": True}

    def proposal_undo(self, body: dict) -> dict:
        undo_id = str(body.get("id") or "")
        records = [r for r in self._undo_records() if r["expires"] > time.time()]
        record = next((r for r in records if r["id"] == undo_id), None)
        if record is not None:
            return self._undo_precise(records, record)
        queue = self.store.__dict__.get("undo") or {}
        entry = queue.pop(undo_id, None)
        if entry is None or entry[2] < time.monotonic():
            raise ApiError(404, "there is nothing to undo")
        snapshot, version, _ = entry
        if self.store.version != version:
            raise ApiError(409, "other changes were made since, so undoing this would "
                                "lose them; undo it by hand instead")
        self.store.restore(snapshot)
        self.cache.clear()
        self._seed()
        return {"ok": True}

    def proposal_reject(self, proposal_id: str) -> dict:
        entry = self._proposal(proposal_id)
        self.store.doc.proposals.remove(entry)
        auditlog.record(self.store, "user", "reject_ai_change", target=entry.tool,
                        detail=json.dumps(entry.args)[:200])
        self.store.save()
        return {"ok": True}

    # ------------------------------------------------------------------ ai, secrets

    def ai_tools(self) -> dict:
        off = set(self.store.settings.ai_tools_off or [])
        return {"tools": [{"name": spec.name, "description": spec.description,
                           "write": spec.name in WRITE_TOOLS, "on": spec.name not in off}
                          for spec in TOOL_SPECS],
                "off": sorted(off)}

    def ai_models(self) -> dict:
        config = self._on_store(lambda: factory.resolve(self.store, self.secrets()))
        models: list[str] = []
        if config["provider"]:
            try:
                models = factory.list_models(config["provider"], config["base_url"],
                                             api_key=config["api_key"])
            except LLMError as exc:
                raise ApiError(503, str(exc)) from exc
        return {"provider": config["provider"], "model": config["model"], "models": models}

    def ai_test(self, body: dict) -> dict:
        def prepare():
            provider = str(body.get("provider") or self.store.settings.ai_provider)
            secrets = self.secrets()
            key = str(body.get("api_key") or getattr(secrets, f"llm_{provider}", "") or "")
            return (provider, str(body.get("model") or self.store.settings.ai_model), key,
                    body.get("base_url") or self.store.settings.ai_base_url or None)

        ok, text = factory.test_key(*self._on_store(prepare))  # the network call, off-thread
        return {"ok": ok, "text": text}

    def secret_set(self, name: str, body: dict) -> dict:
        if name not in SECRET_KEYS or name == "app_pin_hash":
            raise ApiError(404, "unknown credential")
        secrets = self.secrets()
        secrets.set(name, str(body.get("value") or "") or None)
        save_secrets(secrets, self.secrets_file)
        return {"ok": True, "secrets": {n: secrets.has(n) for n in SECRET_KEYS}}

    def secret_clear(self, name: str | None) -> dict:
        secrets = self.secrets()
        for key in SECRET_KEYS if name is None else (name,):
            if key not in SECRET_KEYS:
                raise ApiError(404, "unknown credential")
            if key == "app_pin_hash":
                # The PIN is only changed through pin_set, which proves the current one.
                # Clear-all skips it too; a named delete is refused rather than ignored.
                if name is None:
                    continue
                raise ApiError(403, "The PIN can only be changed with the current PIN.")
            secrets.revoke(key)
        save_secrets(secrets, self.secrets_file)
        return {"ok": True, "secrets": {n: secrets.has(n) for n in SECRET_KEYS}}

    def pin_set(self, body: dict) -> dict:
        secrets = self.secrets()
        pin, current = str(body.get("pin") or ""), str(body.get("current") or "")
        if secrets.app_pin_hash and not verify_pin(current, secrets.app_pin_hash):
            raise ApiError(403, "The current PIN is not right.")
        if not pin:                                          # removing it
            secrets.app_pin_hash = None
        elif not re.fullmatch(r"\d{8,32}", pin):
            raise ApiError(400, "A PIN is 8 to 32 digits.")
        else:
            secrets.app_pin_hash = hash_pin(pin)
        save_secrets(secrets, self.secrets_file)
        return {"ok": True, "set": bool(secrets.app_pin_hash)}

    # ------------------------------------------------------------------ data

    def profile_get(self) -> dict:
        path = exports.ensure_profile(self.data_dir / "profile.md")
        text = path.read_text(encoding="utf-8")
        return {"text": text, "path": str(path),
                "external_change": chat.profile_is_external(self.store, text)}

    def profile_put(self, body: dict) -> dict:
        path = exports.ensure_profile(self.data_dir / "profile.md")
        text = str(body.get("text") or "")
        try:
            data = text.encode("utf-8")
        except UnicodeEncodeError:
            raise ApiError(400, "The profile contains text that cannot be saved.") from None
        tmp = path.with_name(path.name + ".tmp")
        tmp.write_bytes(data)                       # a failed write must not truncate it
        os.replace(tmp, path)
        # Saving in the app is the approval: record the hash the assistant will trust.
        self.store.settings.profile_hash = chat.profile_digest(text)
        self.store.version += 1
        self.store.save()
        return {"ok": True}

    def export_all(self) -> dict:
        files = exports.export_all(self.store, today=self.today(),
                                   out_dir=self.data_dir / "exports")
        return {"files": [str(f) for f in files], "folder": str(self.data_dir / "exports")}

    def export_json(self) -> dict:
        target = self.data_dir / "exports" / f"store-{datetime.now():%Y%m%d-%H%M%S}.json"
        self.store.export_json(target)
        return {"file": str(target)}

    def revisions(self) -> dict:
        return {"rows": [{"name": r.path.name, "when": r.when.isoformat(),
                          "reason": r.reason, "size": r.size}
                         for r in reversed(self.store.revisions())]}

    def revision_make(self, body: dict) -> dict:
        self.store.revision(str(body.get("reason") or "manual").strip() or "manual")
        return self.revisions()

    def revision_restore(self, body: dict) -> dict:
        name = Path(str(body.get("name") or "")).name
        target = next((r.path for r in self.store.revisions() if r.path.name == name), None)
        if target is None:
            raise ApiError(404, "that revision no longer exists")
        self.store.restore(target)
        self.cache.clear()
        self._seed()
        return {"ok": True}

    def audit(self, query: dict) -> dict:
        limit = _int(query.get("limit"), "limit", 100, 1, 500)
        entries = auditlog.recent(self.store.view(), limit=limit)
        return {"rows": [_jsonable(e) for e in entries]}

    # ------------------------------------------------------------------ migration

    def _migrate_roots(self) -> list[Path]:
        """Directories a migration source may come from: AFM's own tree, by default."""
        roots = [paths.APP_ROOT.parent / "AI Finance Manager"]
        extra = os.environ.get("GRIDFINANCE_MIGRATE_DIR", "")
        for part in extra.split(os.pathsep):
            if part.strip():
                try:
                    roots.append(Path(part).expanduser().resolve())
                except (OSError, ValueError):
                    continue
        return roots

    def _migrate_source(self, raw: object) -> Path:
        if raw in (None, ""):
            found = self._afm_path()
            if found is None:
                raise ApiError(400, "there is no AI Finance Manager database to migrate")
            # The auto-discovered path gets the same network/reparse checks as a supplied
            # one; the environment could point the AFM tree at a synced or mapped share.
            if _is_network_path(str(found)):
                raise ApiError(400, "a network or UNC path is not allowed as a migration "
                                    "source")
            if _is_reparse_point(found):
                raise ApiError(400, "the migration source is a link or reparse point, "
                                    "which is not allowed")
            return found
        text = str(raw)
        if _is_network_path(text):
            raise ApiError(400, "a network or UNC path is not allowed as a migration source")
        try:
            source = Path(text).expanduser().resolve()
        except (OSError, ValueError):
            raise ApiError(400, "that path could not be read") from None
        # Classify the resolved path too: a relative path or a link can land on a mapped
        # drive that the raw string did not reveal.
        if _is_network_path(str(source)):
            raise ApiError(400, "a network or UNC path is not allowed as a migration source")
        roots = self._migrate_roots()
        root = next((r for r in roots if _same_or_within(source, r)), None)
        if root is None:
            raise ApiError(403, "the migration source must be the AI Finance Manager "
                                "database or inside an approved folder")
        if _has_reparse_between(source, root):
            raise ApiError(400, "the migration source is a link or reparse point, which "
                                "is not allowed")
        return source

    def migrate(self, body: dict) -> dict:
        from finance_tool import migrate_afm
        source = self._migrate_source(body.get("path"))
        dry = bool(body.get("dry_run", True))
        if not dry:
            # A non-dry migration replaces the live ledger, so it needs the same proof as
            # changing the PIN. A dry run reads nothing but the source.
            secrets = self.secrets()
            if not secrets.app_pin_hash:
                raise ApiError(403, "Set a PIN in Settings first; a real migration needs it.")
            if not verify_pin(str(body.get("pin") or ""), secrets.app_pin_hash):
                raise ApiError(403, "The PIN is not right.")
        # A store holding only the seeded Dashboard has nothing to protect, so it needs no force.
        view = self.store.view()
        empty = not (view.accounts or view.transactions or view.items or view.doc.messages
                     or view.doc.files)
        force = bool(body.get("force")) or empty
        try:
            if dry:
                report = migrate_afm.migrate(source, self.data_dir, dry_run=True,
                                             force=force)
            else:
                self.store.close()
                try:
                    report = migrate_afm.migrate(source, self.data_dir,
                                                 force=force)
                finally:
                    self.store = Store.load(self.data_dir)
                    self.cache.clear()
                    self._seed()
        except (migrate_afm.MigrationError, StoreError) as exc:
            # The migration error can contain paths and SQLite wording; log it and give
            # the UI a stable message instead.
            log.exception("migration from %s failed", source)
            raise ApiError(400, "The migration could not be completed. The details were "
                                "written to the app log.") from exc
        return {"report": _jsonable(report), "text": report.describe(),
                "balanced": report.balanced}


# --------------------------------------------------------------------------- routing

Route = tuple[str, "re.Pattern[str]", Callable[..., Any]]


def _routes(app: WebApp) -> list[Route]:
    def r(method: str, pattern: str, fn: Callable[..., Any], *, offstore: bool = False) -> Route:
        # An off-store handler runs on the request thread and hands the store thread only
        # the steps that touch data; it is for routes that wait on the network.
        fn.offstore = offstore  # type: ignore[attr-defined]
        return method, re.compile(f"^{pattern}$"), fn

    return [
        r("GET", "/api/bootstrap", lambda m, q, b: app.bootstrap()),
        r("POST", "/api/tiles", lambda m, q, b: app.tiles(b)),
        r("GET", "/api/period", lambda m, q, b: app.period(q)),
        r("PATCH", "/api/settings", lambda m, q, b: app.patch_settings(b)),
        r("POST", "/api/canvases", lambda m, q, b: app.canvas_create(b)),
        r("PUT", "/api/canvases/([^/]+)", lambda m, q, b: app.canvas_update(m[1], b)),
        r("DELETE", "/api/canvases/([^/]+)", lambda m, q, b: app.canvas_delete(m[1])),
        r("POST", "/api/canvases/([^/]+)/move", lambda m, q, b: app.canvas_move(m[1], b)),
        r("POST", "/api/canvases/([^/]+)/duplicate",
          lambda m, q, b: app.canvas_duplicate(m[1])),
        r("GET", "/api/layout", lambda m, q, b: app.layout_status()),
        r("POST", "/api/layout", lambda m, q, b: app.layout_configure(b)),
        r("GET", "/api/layout/key", lambda m, q, b: app.layout_key()),
        r("POST", "/api/layout/key/rotate", lambda m, q, b: app.layout_key(rotate=True)),
        r("POST", "/api/layout/pull", lambda m, q, b: app.layout_pull(b)),
        r("POST", "/api/layout/push", lambda m, q, b: app.layout_push(b)),
        r("POST", "/api/layout/sync", lambda m, q, b: app.layout_sync_now(b)),
        r("POST", "/api/people/([^/]+)/settle", lambda m, q, b: app.settle_person(m[1])),
        r("POST", "/api/charges/track", lambda m, q, b: app.track_charge(b)),
        r("GET", "/api/transactions", lambda m, q, b: app.transactions(q)),
        r("POST", "/api/transactions/category", lambda m, q, b: app.bulk_category(b)),
        r("POST", "/api/transactions/delete", lambda m, q, b: app.bulk_delete(b)),
        r("POST", "/api/items/([^/]+)/occurrence", lambda m, q, b: app.occurrence(m[1], b)),
        r("GET", "/api/e/(\\w+)", lambda m, q, b: app.entity_list(m[1], q)),
        r("POST", "/api/e/(\\w+)", lambda m, q, b: app.entity_save(m[1], None, b)),
        r("GET", "/api/e/(\\w+)/([^/]+)", lambda m, q, b: app.entity_get(m[1], m[2])),
        r("PUT", "/api/e/(\\w+)/([^/]+)", lambda m, q, b: app.entity_save(m[1], m[2], b)),
        r("DELETE", "/api/e/(\\w+)/([^/]+)", lambda m, q, b: app.entity_delete(m[1], m[2])),
        r("GET", "/api/review", lambda m, q, b: app.review_list(q)),
        r("POST", "/api/review/accept-all", lambda m, q, b: app.review_accept_all()),
        r("POST", "/api/review/([^/]+)/resolve", lambda m, q, b: app.review_resolve(m[1], b)),
        r("POST", "/api/review/([^/]+)/skip", lambda m, q, b: app.review_skip(m[1])),
        r("POST", "/api/review/([^/]+)/suggest", lambda m, q, b: app.review_suggest(m[1], b), offstore=True),
        r("GET", "/api/suggestions", lambda m, q, b: app.suggestions()),
        r("POST", "/api/suggestions/accept", lambda m, q, b: app.suggestion_accept(b)),
        r("POST", "/api/classify", lambda m, q, b: app.classify_now(), offstore=True),
        r("POST", "/api/import", lambda m, q, b: app.import_files(b)),
        r("POST", "/api/import/scan", lambda m, q, b: app.scan_inbox(b)),
        r("POST", "/api/sync", lambda m, q, b: app.sync_now(), offstore=True),
        r("GET", "/api/update", lambda m, q, b: app.check_update()),
        r("GET", "/api/transfers", lambda m, q, b: app.transfers_detect()),
        r("POST", "/api/transfers", lambda m, q, b: app.transfers_apply(b)),
        r("POST", "/api/sql", lambda m, q, b: app.sql(b)),
        r("GET", "/api/schema", lambda m, q, b: app.schema()),
        r("GET", "/api/search", lambda m, q, b: app.search(q)),
        r("GET", "/api/chat", lambda m, q, b: app.chat_history(q)),
        r("POST", "/api/chat", lambda m, q, b: app.chat_send(b), offstore=True),
        r("DELETE", "/api/chat", lambda m, q, b: app.chat_clear()),
        r("DELETE", "/api/chat/([^/]+)", lambda m, q, b: app.chat_delete(m[1])),
        r("POST", "/api/chat/truncate", lambda m, q, b: app.chat_truncate(b)),
        r("POST", "/api/chat/stop", lambda m, q, b: app.chat_stop(), offstore=True),
        r("GET", "/api/ai/overview", lambda m, q, b: app.ai_overview()),
        r("GET", "/api/files", lambda m, q, b: app.files_list()),
        r("POST", "/api/files", lambda m, q, b: app.files_add(b)),
        r("PATCH", "/api/files/([^/]+)", lambda m, q, b: app.files_patch(m[1], b)),
        r("DELETE", "/api/files/([^/]+)", lambda m, q, b: app.files_delete(m[1])),
        r("POST", "/api/files/([^/]+)/open", lambda m, q, b: app.files_open(m[1])),
        r("GET", "/api/ai/changes", lambda m, q, b: app.ai_changes()),
        r("GET", "/api/ai/tools", lambda m, q, b: app.ai_tools()),
        r("POST", "/api/proposals/([^/]+)/approve", lambda m, q, b: app.proposal_approve(m[1])),
        r("POST", "/api/proposals/([^/]+)/reject", lambda m, q, b: app.proposal_reject(m[1])),
        r("POST", "/api/proposals/undo", lambda m, q, b: app.proposal_undo(b)),
        r("GET", "/api/ai/models", lambda m, q, b: app.ai_models(), offstore=True),
        r("POST", "/api/ai/test", lambda m, q, b: app.ai_test(b), offstore=True),
        r("PUT", "/api/secrets/(\\w+)", lambda m, q, b: app.secret_set(m[1], b)),
        r("DELETE", "/api/secrets/(\\w+)", lambda m, q, b: app.secret_clear(m[1])),
        r("DELETE", "/api/secrets", lambda m, q, b: app.secret_clear(None)),
        r("POST", "/api/pin", lambda m, q, b: app.pin_set(b)),
        r("GET", "/api/profile", lambda m, q, b: app.profile_get()),
        r("PUT", "/api/profile", lambda m, q, b: app.profile_put(b)),
        r("POST", "/api/export", lambda m, q, b: app.export_all()),
        r("POST", "/api/export-json", lambda m, q, b: app.export_json()),
        r("GET", "/api/revisions", lambda m, q, b: app.revisions()),
        r("POST", "/api/revisions", lambda m, q, b: app.revision_make(b)),
        r("POST", "/api/revisions/restore", lambda m, q, b: app.revision_restore(b)),
        r("GET", "/api/audit", lambda m, q, b: app.audit(q)),
        r("POST", "/api/migrate", lambda m, q, b: app.migrate(b)),
    ]


class _BoundedHTTPServer(ThreadingHTTPServer):
    """Bound the number of concurrent request threads a local client can create."""

    daemon_threads = True
    # On Windows SO_REUSEADDR lets a second server bind over a live listener, so requests
    # would reach the wrong process. Windows already allows rebinding past TIME_WAIT.
    allow_reuse_address = sys.platform != "win32"

    def __init__(self, *args, **kwargs):
        self._slots = threading.BoundedSemaphore(MAX_CONNECTIONS)
        super().__init__(*args, **kwargs)

    def process_request(self, request, client_address):
        if not self._slots.acquire(blocking=False):
            self.shutdown_request(request)
            return
        try:
            super().process_request(request, client_address)
        except BaseException:
            self._slots.release()
            raise

    def process_request_thread(self, request, client_address):
        try:
            super().process_request_thread(request, client_address)
        finally:
            self._slots.release()


class Server:
    """Owns the worker thread and the socket."""

    def __init__(self, data_dir: Path, *, host: str = "127.0.0.1", port: int = DEFAULT_PORT,
                 today: date | None = None, static_dir: Path | None = None,
                 store_factory: Callable[[], Store] | None = None, token: str | None = None):
        if host not in {"127.0.0.1", "localhost", "::1"}:
            raise ValueError("the web app binds to loopback only")
        # Every launch gets a fresh secret. The launcher opens the browser with it in the
        # fragment, so a local process cannot call the write-capable API just by finding
        # the port; it would have to read the token out of the browser.
        self.token = token or _secrets.token_urlsafe(32)
        self.static_dir = Path(static_dir) if static_dir else STATIC_DIR
        self.worker = ThreadPoolExecutor(max_workers=1, thread_name_prefix="store")
        # The store must be opened on the thread that will use it.
        self.app: WebApp = self.worker.submit(
            lambda: WebApp(data_dir, today=today,
                           store=store_factory() if store_factory else None)).result()
        # The layout listener runs on its own threads but its writes belong to the store
        # thread, like every API request.
        self.app.store_call = lambda fn, args: self.worker.submit(fn, *args).result()
        if self.app.store.settings.layout_sync_enabled:
            try:
                self.worker.submit(self.app.start_layout_sync).result()
            except ApiError as exc:
                # A device that booted before Tailscale did keeps the setting but reports
                # why the listener is down; the Devices panel can retry.
                self.app.layout_error = exc.message
            except Exception:
                log.exception("could not start layout sync")
                self.app.layout_error = "Layout sync could not start."
        self.routes = _routes(self.app)
        handler = type("Handler", (_Handler,), {"server_ref": self})
        self.httpd = _BoundedHTTPServer((host, port), handler)

    @property
    def port(self) -> int:
        return self.httpd.server_address[1]

    @property
    def url(self) -> str:
        """The launch URL, with the per-launch token in the fragment."""
        return f"http://127.0.0.1:{self.port}/#token={self.token}"

    def dispatch(self, method: str, path: str, body: dict) -> tuple[int, Any]:
        parts = urlsplit(path)
        route = unquote(parts.path).rstrip("/") or "/"
        query = {k: v[0] for k, v in parse_qs(parts.query).items()}
        for verb, pattern, fn in self.routes:
            match = pattern.match(route)
            if match and verb == method:
                try:
                    result = (fn(match, query, body) if getattr(fn, "offstore", False)
                              else self.worker.submit(fn, match, query, body).result())
                    return 200, result
                except ApiError as exc:
                    return exc.status, {"error": exc.message}
                except StoreChangedError:
                    # Without a reload every later save would be refused the same way.
                    log.exception("store changed under %s %s; reloading", method, route)
                    try:
                        self.worker.submit(self.app.reload_store).result()
                    except Exception:
                        log.exception("could not reload the store")
                    return 409, {"error": "Another window or program (such as the assistant "
                                          "or MCP server) changed your data, so it has been "
                                          "reloaded and this change was not saved. Please "
                                          "repeat it."}
                except StoreError:
                    # Details can name paths or SQLite internals. Keep them in the log.
                    log.exception("store error on %s %s", method, route)
                    return 409, {"error": "The change could not be saved because the "
                                          "store changed or is unavailable. The details "
                                          "were written to the app log."}
                except Exception:
                    # Details (paths, SQLite and provider text) go to the server log, not
                    # to the client. The token holder still gets a stable message.
                    log.exception("unhandled error on %s %s", method, route)
                    return 500, {"error": "An unexpected error occurred. The details were "
                                          "written to the app log."}
        if any(pattern.match(route) for _, pattern, _ in self.routes):
            return 405, {"error": "method not allowed"}
        return 404, {"error": "not found"}

    def serve_forever(self) -> None:
        try:
            self.httpd.serve_forever()
        finally:
            self.close()

    def close(self) -> None:
        self.httpd.server_close()
        try:
            self.worker.submit(self.app.stop_layout_sync).result(timeout=5)
        except Exception:
            pass
        try:
            self.worker.submit(self.app.store.close).result(timeout=5)
        except Exception:
            pass
        self.worker.shutdown(wait=False)


class _Handler(BaseHTTPRequestHandler):
    timeout = 15
    server_ref: Server

    def _security_headers(self, csp: str) -> None:
        self.send_header("Content-Security-Policy", csp)
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Referrer-Policy", "no-referrer")

    def _send(self, status: int, payload: Any) -> None:
        body = json.dumps(_jsonable(payload), ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self._security_headers(API_CSP)
        self.end_headers()
        self.wfile.write(body)

    def _origin_ok(self) -> bool:
        """A page on another site must not be able to write to a loopback server."""
        origin = self.headers.get("Origin")
        if not origin:
            return True
        host = urlsplit(origin).hostname
        return host in {"127.0.0.1", "localhost", "::1"}

    def _body(self) -> dict:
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
            surrogate = _has_surrogate(payload)
        except (ValueError, UnicodeDecodeError, RecursionError):
            raise ApiError(400, "the body is not JSON") from None
        if not isinstance(payload, dict):
            raise ApiError(400, "the body must be an object")
        if surrogate:
            raise ApiError(400, "the body contains text that cannot be saved")
        return payload

    def _api(self, method: str) -> None:
        token = self.headers.get("X-GridFinance-Token") or ""
        try:
            # Compare bytes, not str: compare_digest raises TypeError on a non-ASCII str,
            # and a hostile header must fail closed rather than drop the connection with a
            # traceback.
            provided = token.encode("utf-8", "surrogatepass")
            expected = self.server_ref.token.encode("utf-8")
            authorised = hmac.compare_digest(provided, expected)
        except (TypeError, UnicodeError):
            authorised = False
        if not authorised:
            return self._send(401, {"error": "This window is not authorised. "
                                             "Open GridFinance from its launcher."})
        if not self._origin_ok():
            return self._send(403, {"error": "cross-origin requests are refused"})
        try:
            body = self._body() if method in {"POST", "PUT", "PATCH", "DELETE"} else {}
        except ApiError as exc:
            return self._send(exc.status, {"error": exc.message})
        status, payload = self.server_ref.dispatch(method, self.path, body)
        self._send(status, payload)

    def _static(self) -> None:
        root = self.server_ref.static_dir.resolve()
        route = unquote(urlsplit(self.path).path)
        try:
            target = (root / route.lstrip("/")).resolve()
            servable = target.is_file() and (root in target.parents or target == root)
        except (ValueError, OSError):                # a NUL byte or a name the OS refuses
            servable = False
        if not servable:
            target = root / "index.html"             # the app routes itself
        if not target.is_file():
            body = (b"The frontend has not been built. Run `npm install && npm run build` "
                    b"in the frontend folder.")
            self.send_response(503)
            self.send_header("Content-Type", "text/plain; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self._security_headers(APP_CSP)
            self.end_headers()
            self.wfile.write(body)
            return
        data = target.read_bytes()
        kind = mimetypes.guess_type(target.name)[0] or "application/octet-stream"
        self.send_response(200)
        self.send_header("Content-Type", kind + ("; charset=utf-8" if kind.startswith("text")
                                                 or kind.endswith("javascript") else ""))
        self.send_header("Content-Length", str(len(data)))
        # Hashed assets never change; the shell must always be re-read.
        immutable = "/assets/" in route
        self.send_header("Cache-Control", "public, max-age=31536000, immutable"
                         if immutable else "no-cache")
        self._security_headers(APP_CSP)
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self) -> None:  # noqa: N802
        if self.path.startswith("/api/"):
            self._api("GET")
        else:
            self._static()

    def do_POST(self) -> None:  # noqa: N802
        self._api("POST")

    def do_PUT(self) -> None:  # noqa: N802
        self._api("PUT")

    def do_PATCH(self) -> None:  # noqa: N802
        self._api("PATCH")

    def do_DELETE(self) -> None:  # noqa: N802
        self._api("DELETE")

    def log_message(self, *_args) -> None:
        """Quiet: a URL can carry a search and nothing here belongs in a log."""


def launch_hint(port: int, data_dir: Path | str) -> str:
    """What a log or console may say about a launch: never the bearer token."""
    return f"GridFinance listening on http://127.0.0.1:{port}/  (data: {data_dir})"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="GridFinance, in your browser")
    parser.add_argument("--data-dir", type=Path, default=paths.DATA_DIR)
    parser.add_argument("--port", type=int, default=DEFAULT_PORT)
    parser.add_argument("--demo", action="store_true",
                        help="run on a throwaway copy of the demo data")
    parser.add_argument("--no-browser", action="store_true")
    args = parser.parse_args(argv)

    data_dir, today, factory_ = args.data_dir, None, None
    if args.demo:
        import tempfile
        from finance_tool.demo import TODAY, demo_store
        data_dir = Path(tempfile.mkdtemp(prefix="gridfinance-demo-"))
        today = TODAY

        def factory_() -> Store:
            store = demo_store(TODAY, data_dir=data_dir)
            store.save()
            return store

    try:
        server = Server(data_dir, port=args.port, today=today, store_factory=factory_)
    except OSError as exc:
        print(f"could not start on port {args.port}: {exc}", file=sys.stderr)
        return 1
    url = server.url
    # The URL carries the token in its fragment. It goes to the browser, never to a log:
    # a packaged build redirects stdout to data/gridfinance.log.
    print(launch_hint(server.port, data_dir))
    if not args.no_browser:
        threading.Timer(0.4, lambda: webbrowser.open(url)).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
