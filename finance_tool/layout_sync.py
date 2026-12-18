"""Canvas layout sync over the private tailnet (§26).

The ledger stays on the computer that owns it. Only the *layout* moves between devices:
canvas names, tile ids, positions, sizes and per-tile configuration. Nothing here reads a
transaction, an account or an amount, and the listener refuses every request that does
not carry the shared sync key.

The transport is Tailscale: the listener binds the device's own ``100.x`` address, so a
peer reaches it through WireGuard rather than the local network or the internet. The
Tailscale CLI is found, never assumed; when it is missing the UI explains what to install
instead of failing at a socket.

Merge is per canvas, last writer wins on each canvas's own ``updated_at`` stamp. Deletion
leaves a tombstone, so a canvas deleted here is not resurrected by a peer that still has
it. Canvas *order* is deliberately local: it is the one part of a layout that has no
natural winner when two devices disagree.
"""

from __future__ import annotations

import copy
import hmac
import ipaddress
import json
import os
import platform
import re
import secrets as _secrets
import shutil
import socket
import subprocess
import threading
import time
import urllib.error
import urllib.request
from dataclasses import asdict, dataclass, field
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, Callable
from urllib.parse import urlsplit

from finance_tool.store import codec
from finance_tool.store.entities import Canvas, PlacedWidget
from finance_tool.store.store import Store, layout_stamp

FORMAT = "gridfinance.layout/1"
DEFAULT_PORT = 8767
MAX_BODY = 2_000_000
MAX_CANVASES = 200
MAX_WIDGETS = 500
TOMBSTONE_TTL_DAYS = 365
REQUEST_TIMEOUT = 6.0
HEALTH_TIMEOUT = 1.5
_max_widget = 400          # the dot grid is 48 wide; this only bounds hostile input
_HOST_PATTERN = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9.-]{0,251})$")
_TAILSCALE_V4 = ipaddress.ip_network("100.64.0.0/10")
_TAILSCALE_V6 = ipaddress.ip_network("fd7a:115c:a1e0::/48")


class LayoutSyncError(ValueError):
    """The bundle, the peer address or the sync key is unusable."""


# ------------------------------------------------------------------------- time


def now_stamp() -> str:
    return layout_stamp()


def _time_key(value: Any) -> datetime:
    text = str(value or "").strip()
    if not text:
        return datetime.min.replace(tzinfo=timezone.utc)
    try:
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return datetime.min.replace(tzinfo=timezone.utc)
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed


def _newer(candidate: Any, current: Any) -> bool:
    return _time_key(candidate) > _time_key(current)


def _stamp(value: Any) -> str:
    """Keep a valid stamp, or the empty epoch marker. Never trust a peer's text."""
    text = str(value or "").strip()
    if not text:
        return ""
    try:
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return ""
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc).isoformat(timespec="microseconds")


# -------------------------------------------------------------------- tailscale


@dataclass
class TailscaleStatus:
    installed: bool = False
    running: bool = False
    ip: str = ""
    name: str = ""
    version: str = ""
    peers: list[dict[str, Any]] = field(default_factory=list)
    error: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _tailscale_binary() -> str | None:
    """The CLI on PATH or in its usual install location. Never guessed via a shell."""
    found = shutil.which("tailscale")
    if found:
        return found
    candidates: list[str] = []
    if platform.system() == "Windows":
        for root in (os.environ.get("ProgramFiles"), os.environ.get("ProgramFiles(x86)"),
                     os.environ.get("LOCALAPPDATA")):
            if root:
                candidates.append(os.path.join(root, "Tailscale", "tailscale.exe"))
    elif platform.system() == "Darwin":
        candidates += ["/Applications/Tailscale.app/Contents/MacOS/Tailscale",
                       "/opt/homebrew/bin/tailscale", "/usr/local/bin/tailscale"]
    for path in candidates:
        if os.path.isfile(path):
            return path
    return None


_status_cache: tuple[float, TailscaleStatus] | None = None
_status_lock = threading.Lock()
_STATUS_TTL = 5.0


def tailscale_status(*, force: bool = False) -> TailscaleStatus:
    """What the Tailscale CLI says, cached briefly so a UI refresh is not a subprocess."""
    global _status_cache
    with _status_lock:
        if not force and _status_cache is not None:
            stamp, cached = _status_cache
            if time.monotonic() - stamp < _STATUS_TTL:
                return cached
        result = _read_tailscale()
        _status_cache = (time.monotonic(), result)
        return result


def _read_tailscale() -> TailscaleStatus:
    binary = _tailscale_binary()
    if binary is None:
        return TailscaleStatus(error="Tailscale is not installed on this computer.")
    try:
        completed = subprocess.run([binary, "status", "--json"], capture_output=True,
                                   text=True, timeout=5, check=False)
    except (OSError, subprocess.SubprocessError):
        return TailscaleStatus(installed=True,
                               error="Tailscale did not answer. Start it and try again.")
    if completed.returncode != 0:
        detail = (completed.stderr or "").strip().splitlines()
        return TailscaleStatus(
            installed=True,
            error=detail[-1][:200] if detail else
            "Tailscale is installed but not running. Sign in and connect it.")
    try:
        payload = json.loads(completed.stdout or "{}")
    except ValueError:
        return TailscaleStatus(installed=True, error="Tailscale returned unreadable status.")
    return parse_status(payload)


def parse_status(payload: dict[str, Any]) -> TailscaleStatus:
    """Turn ``tailscale status --json`` into the fields this app uses."""
    self_info = payload.get("Self") if isinstance(payload, dict) else None
    self_info = self_info if isinstance(self_info, dict) else {}
    ips = [str(value) for value in self_info.get("TailscaleIPs") or []]
    ip = next((value for value in ips if is_tailscale_ip(value)), "")
    name = str(self_info.get("HostName") or "")
    if not name:
        name = str(self_info.get("DNSName") or "").split(".", 1)[0]
    peers: list[dict[str, Any]] = []
    raw_peers = payload.get("Peer") if isinstance(payload, dict) else None
    if isinstance(raw_peers, dict):
        for key, raw in raw_peers.items():
            if not isinstance(raw, dict):
                continue
            peer_ips = [str(value) for value in raw.get("TailscaleIPs") or []]
            peer_ip = next((value for value in peer_ips if is_tailscale_ip(value)), "")
            if not peer_ip:
                continue
            peer_name = str(raw.get("HostName") or "")
            if not peer_name:
                peer_name = str(raw.get("DNSName") or "").split(".", 1)[0]
            peers.append({
                "id": str(raw.get("ID") or key),
                "name": peer_name or peer_ip,
                "dns_name": str(raw.get("DNSName") or "").rstrip("."),
                "os": str(raw.get("OS") or ""),
                "ip": peer_ip,
                "online": bool(raw.get("Online")),
            })
    peers.sort(key=lambda row: (not row["online"], row["name"].casefold(), row["ip"]))
    return TailscaleStatus(
        installed=True,
        running=str(payload.get("BackendState") or "") == "Running",
        ip=ip,
        name=name,
        version=str(payload.get("Version") or ""),
        peers=peers,
    )


def is_tailscale_ip(value: str) -> bool:
    try:
        address = ipaddress.ip_address(str(value).strip().strip("[]"))
    except ValueError:
        return False
    return address in _TAILSCALE_V4 if address.version == 4 else address in _TAILSCALE_V6


def is_bind_host(value: str) -> bool:
    """A listener may expose the private tailnet, or loopback for a single machine."""
    try:
        address = ipaddress.ip_address(str(value).strip().strip("[]"))
    except ValueError:
        return False
    if address.version == 4:
        return address.is_loopback or address in _TAILSCALE_V4
    return address.is_loopback or address in _TAILSCALE_V6


def clean_host(value: Any) -> str:
    """A peer address without a port, a scheme or a path, and nothing that can escape."""
    text = str(value or "").strip().strip("[]")
    try:
        address = ipaddress.ip_address(text)
    except ValueError:
        address = None
    if address is not None:
        # The layout key travels in cleartext HTTP, so only a tailnet or this machine may
        # receive it.
        if not is_bind_host(text):
            raise LayoutSyncError("that is not a Tailscale address")
        return str(address)
    if not text or len(text) > 253 or not _HOST_PATTERN.match(text) or ".." in text:
        raise LayoutSyncError("that is not a Tailscale address")
    if text.lower() != "localhost" and not text.lower().endswith(".ts.net"):
        raise LayoutSyncError("that is not a Tailscale address")
    return text


def clean_port(value: Any) -> int:
    try:
        port = int(value)
    except (TypeError, ValueError):
        raise LayoutSyncError("the sync port must be a number") from None
    if not 1024 <= port <= 65535:
        raise LayoutSyncError("the sync port must be between 1024 and 65535")
    return port


# --------------------------------------------------------------------- identity


def default_device_name() -> str:
    name = platform.node() or socket.gethostname() or "This device"
    return name.split(".", 1)[0].strip()[:60] or "This device"


def ensure_device(store: Store) -> bool:
    """Give the store a stable device id and a friendly name; return whether it changed."""
    settings = store.settings
    changed = False
    if not settings.layout_device_id:
        settings.layout_device_id = "device_" + _secrets.token_hex(8)
        changed = True
    if not settings.layout_device_name:
        settings.layout_device_name = default_device_name()
        changed = True
    return changed


# ----------------------------------------------------------------------- bundle


def bundle(store: Store) -> dict[str, Any]:
    """This device's layout, in the only shape that crosses the tailnet."""
    settings = store.settings
    return {
        "format": FORMAT,
        "device": {"id": settings.layout_device_id,
                   "name": settings.layout_device_name or default_device_name()},
        "generated_at": now_stamp(),
        "canvases": [codec.encode(canvas) for canvas in settings.canvases],
        "tombstones": dict(settings.layout_tombstones or {}),
    }


def _validate_widget(raw: Any) -> PlacedWidget:
    if not isinstance(raw, dict):
        raise LayoutSyncError("a tile is not an object")
    try:
        widget = codec.decode_dataclass(PlacedWidget, raw)
    except (TypeError, ValueError, KeyError) as exc:
        raise LayoutSyncError(f"a tile could not be read: {exc}") from exc
    if not isinstance(widget.widget, str) or not widget.widget.strip():
        raise LayoutSyncError("a tile has no id")
    if not isinstance(widget.config, dict):
        raise LayoutSyncError("a tile's config is not an object")
    for name in ("x", "y", "w", "h"):
        value = getattr(widget, name)
        if isinstance(value, bool) or not isinstance(value, int):
            raise LayoutSyncError(f"a tile's {name} is not a whole number")
    if not 1 <= widget.w <= _max_widget or not 1 <= widget.h <= _max_widget:
        raise LayoutSyncError("a tile has an impossible size")
    if not 0 <= widget.x <= 10000 or not 0 <= widget.y <= 10000:
        raise LayoutSyncError("a tile has an impossible position")
    widget.widget = widget.widget.strip()[:120]
    widget.config = copy.deepcopy(widget.config)
    return widget


def validate_bundle(payload: Any) -> dict[str, Any]:
    """Accept a peer's bundle only if every field is in the shape this app writes."""
    if not isinstance(payload, dict):
        raise LayoutSyncError("the layout is not an object")
    if payload.get("format") != FORMAT:
        raise LayoutSyncError("that device speaks a different layout format")
    raw_canvases = payload.get("canvases")
    if not isinstance(raw_canvases, list):
        raise LayoutSyncError("the layout has no canvases list")
    if len(raw_canvases) > MAX_CANVASES:
        raise LayoutSyncError("the layout has too many canvases")
    device = payload.get("device") if isinstance(payload.get("device"), dict) else {}
    seen: set[str] = set()
    canvases: list[dict[str, Any]] = []
    for raw in raw_canvases:
        if not isinstance(raw, dict):
            raise LayoutSyncError("a canvas is not an object")
        canvas_id = str(raw.get("id") or "").strip()
        if not canvas_id or len(canvas_id) > 120 or canvas_id in seen:
            raise LayoutSyncError("a canvas has a missing or repeated id")
        seen.add(canvas_id)
        raw_widgets = raw.get("widgets")
        if not isinstance(raw_widgets, list) or len(raw_widgets) > MAX_WIDGETS:
            raise LayoutSyncError("a canvas has an unusable tile list")
        canvases.append({
            "id": canvas_id,
            "name": str(raw.get("name") or "")[:120],
            "widgets": [codec.encode(_validate_widget(item)) for item in raw_widgets],
            "updated_at": _stamp(raw.get("updated_at")),
        })
    raw_tombstones = payload.get("tombstones")
    tombstones: dict[str, str] = {}
    if isinstance(raw_tombstones, dict):
        for canvas_id, stamp in list(raw_tombstones.items())[:MAX_CANVASES]:
            key, value = str(canvas_id).strip(), _stamp(stamp)
            if key and value:
                tombstones[key[:120]] = value
    return {
        "format": FORMAT,
        "device": {"id": str(device.get("id") or "")[:120],
                   "name": str(device.get("name") or "")[:120]},
        "generated_at": _stamp(payload.get("generated_at")),
        "canvases": canvases,
        "tombstones": tombstones,
    }


def _to_canvas(raw: dict[str, Any]) -> Canvas:
    return codec.decode_dataclass(Canvas, raw)


def _prune(tombstones: dict[str, str]) -> dict[str, str]:
    cutoff = datetime.now(timezone.utc) - timedelta(days=TOMBSTONE_TTL_DAYS)
    return {key: value for key, value in tombstones.items() if _time_key(value) >= cutoff}


def merge(store: Store, incoming: dict[str, Any]) -> dict[str, Any]:
    """Apply a validated peer bundle to the store. Mutates; the caller saves.

    Returns a summary with counts and whether anything changed, so the web layer can
    decide whether to save, clear the hook cache and write an audit entry.
    """
    data = validate_bundle(incoming)
    settings = store.settings
    tombstones = {str(key): _stamp(value)
                  for key, value in (settings.layout_tombstones or {}).items() if _stamp(value)}
    local = {canvas.id: canvas for canvas in settings.canvases}
    added = updated = deleted = kept = 0

    for raw in data["canvases"]:
        canvas = _to_canvas(raw)
        # An unstamped (pre-sync) canvas is treated as the oldest possible edit, so a
        # local deletion or edit is never undone by a peer that never stamped it.
        local_tombstone = tombstones.get(canvas.id, "")
        if local_tombstone and not _newer(canvas.updated_at, local_tombstone):
            kept += 1
            continue
        current = local.get(canvas.id)
        if current is None:
            settings.canvases.append(canvas)
            local[canvas.id] = canvas
            tombstones.pop(canvas.id, None)
            added += 1
        elif _newer(canvas.updated_at, current.updated_at):
            current.name = canvas.name
            current.widgets = canvas.widgets
            current.updated_at = canvas.updated_at
            tombstones.pop(canvas.id, None)
            updated += 1
        else:
            kept += 1

    for canvas_id, stamp in data["tombstones"].items():
        current = local.get(canvas_id)
        local_tombstone = tombstones.get(canvas_id, "")
        if current is None:
            if _newer(stamp, local_tombstone):
                tombstones[canvas_id] = stamp
            continue
        # A deletion wins a tie. Canvas timestamps have microsecond resolution, but a
        # platform clock can repeat one within a tick; an edit and its deletion must not
        # then leave the canvas alive on one device and gone on another.
        if _time_key(stamp) < _time_key(current.updated_at):
            continue
        if len(settings.canvases) <= 1:
            # The app always keeps one canvas. Refuse the deletion, and say so by keeping
            # the canvas; the peer will still hold its tombstone.
            kept += 1
            continue
        settings.canvases[:] = [item for item in settings.canvases
                                if item.id != canvas_id]
        local.pop(canvas_id, None)
        tombstones[canvas_id] = stamp
        deleted += 1

    if settings.canvases and store.canvas(settings.canvas_active) is None:
        settings.canvas_active = settings.canvases[0].id
    settings.layout_tombstones = _prune(tombstones)
    changed = bool(added or updated or deleted)
    if changed:
        store.version += 1
    return {"changed": changed, "added": added, "updated": updated,
            "deleted": deleted, "kept": kept,
            "device": data["device"].get("name") or data["device"].get("id") or "a peer"}


def describe(summary: dict[str, Any]) -> str:
    parts = []
    for name, label in (("added", "added"), ("updated", "updated"),
                        ("deleted", "deleted")):
        if summary.get(name):
            parts.append(f"{summary[name]} {label}")
    return ", ".join(parts) if parts else "already up to date"


# ----------------------------------------------------------------- peer client


def _clean_token(token: Any) -> str:
    text = str(token or "")
    if len(text) < 16:
        raise LayoutSyncError("no layout sync key is set; generate one first")
    return text


def _http_json(url: str, *, token: str = "", body: dict[str, Any] | None = None,
               timeout: float = REQUEST_TIMEOUT) -> dict[str, Any]:
    headers = {"Accept": "application/json"}
    data = None
    if token:
        headers["Authorization"] = f"Bearer {token}"
    if body is not None:
        data = json.dumps(body).encode("utf-8")
        headers["Content-Type"] = "application/json"
    request = urllib.request.Request(url, data=data, headers=headers,
                                     method="POST" if body is not None else "GET")
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            raw = response.read(MAX_BODY + 1)
    except urllib.error.HTTPError as exc:
        if exc.code == 401:
            raise LayoutSyncError("that device refused the sync key") from None
        raise LayoutSyncError(f"that device answered {exc.code}") from None
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        reason = getattr(exc, "reason", None) or exc
        raise LayoutSyncError(f"could not reach that device: {reason}") from None
    if len(raw) > MAX_BODY:
        raise LayoutSyncError("that device sent an oversized layout")
    try:
        payload = json.loads(raw.decode("utf-8"))
    except (ValueError, UnicodeDecodeError):
        raise LayoutSyncError("that device sent an unreadable layout") from None
    if not isinstance(payload, dict):
        raise LayoutSyncError("that device sent an unreadable layout")
    return payload


def _base(host: str, port: int) -> str:
    return f"http://{clean_host(host)}:{clean_port(port)}"


def fetch(host: str, port: int, token: str) -> dict[str, Any]:
    payload = _http_json(_base(host, port) + "/layout", token=_clean_token(token))
    return validate_bundle(payload.get("layout"))


def push(host: str, port: int, token: str, layout: dict[str, Any]) -> dict[str, Any]:
    payload = _http_json(_base(host, port) + "/layout", token=_clean_token(token),
                         body={"layout": validate_bundle(layout)})
    summary = payload.get("summary") if isinstance(payload.get("summary"), dict) else {}
    return {"layout": validate_bundle(payload.get("layout")), "summary": summary}


def health(host: str, port: int) -> dict[str, Any] | None:
    """Whether a peer runs GridFinance's layout listener, without revealing a key."""
    try:
        payload = _http_json(_base(host, port) + "/health", timeout=HEALTH_TIMEOUT)
    except LayoutSyncError:
        return None
    return payload if payload.get("app") == "gridfinance" else None


# ----------------------------------------------------------------- sync server


class LayoutSyncServer:
    """A layout-only listener on one private address. It has no ledger route."""

    def __init__(self, host: str, port: int, token: str,
                 get_bundle: Callable[[], dict[str, Any]],
                 apply_bundle: Callable[[dict[str, Any]], dict[str, Any]],
                 device: dict[str, Any] | None = None, app_version: str = ""):
        self.host = str(ipaddress.ip_address(str(host).strip().strip("[]")))
        if not is_bind_host(self.host):
            raise LayoutSyncError("layout sync binds the Tailscale address or loopback only")
        # Zero asks the OS for a free port; every other value is a real listener port.
        try:
            numeric_port = int(port)
        except (TypeError, ValueError):
            raise LayoutSyncError("the sync port must be a number") from None
        self.port = 0 if numeric_port == 0 else clean_port(numeric_port)
        self.token = _clean_token(token)
        self.get_bundle = get_bundle
        self.apply_bundle = apply_bundle
        self.device = dict(device or {})
        self.app_version = app_version
        self._httpd: ThreadingHTTPServer | None = None
        self._thread: threading.Thread | None = None

    @property
    def running(self) -> bool:
        return self._httpd is not None

    @property
    def address(self) -> str:
        host = f"[{self.host}]" if ":" in self.host else self.host
        return f"{host}:{self.port}"

    def authorised(self, header: str) -> bool:
        value = str(header or "")
        if value.lower().startswith("bearer "):
            value = value[7:].strip()
        try:
            return hmac.compare_digest(value.encode("utf-8"),
                                       self.token.encode("utf-8"))
        except (TypeError, UnicodeError):
            return False

    def start(self) -> None:
        if self._httpd is not None:
            return
        handler = type("Handler", (_LayoutHandler,), {"server_ref": self})
        self._httpd = ThreadingHTTPServer((self.host, self.port), handler)
        self._httpd.daemon_threads = True
        # Port 0 is only used by tests; the OS-chosen port becomes the real one.
        self.port = self._httpd.server_address[1]
        self._thread = threading.Thread(target=self._httpd.serve_forever,
                                        name="gridfinance-layout-sync", daemon=True)
        self._thread.start()

    def close(self) -> None:
        httpd, self._httpd = self._httpd, None
        if httpd is not None:
            try:
                httpd.shutdown()
            finally:
                httpd.server_close()
        thread, self._thread = self._thread, None
        if thread is not None and thread.is_alive():
            thread.join(timeout=2)

    def handle_get(self, path: str, headers: dict[str, str]) -> tuple[int, dict[str, Any]]:
        route = urlsplit(path).path.rstrip("/") or "/"
        if route == "/health":
            return 200, {"app": "gridfinance", "version": self.app_version,
                         "device": self.device, "format": FORMAT}
        if not self.authorised(headers.get("authorization", "")):
            return 401, {"error": "sync key required"}
        if route == "/layout":
            return 200, {"layout": self.get_bundle(), "device": self.device}
        return 404, {"error": "not found"}

    def handle_post(self, path: str, headers: dict[str, str],
                    body: Any) -> tuple[int, dict[str, Any]]:
        route = urlsplit(path).path.rstrip("/") or "/"
        if not self.authorised(headers.get("authorization", "")):
            return 401, {"error": "sync key required"}
        if route != "/layout":
            return 404, {"error": "not found"}
        if not isinstance(body, dict) or "layout" not in body:
            return 400, {"error": "the body must hold a layout"}
        try:
            summary = self.apply_bundle(body["layout"])
        except LayoutSyncError as exc:
            return 400, {"error": str(exc)}
        return 200, {"ok": True, "summary": summary, "layout": self.get_bundle(),
                     "device": self.device}


class _LayoutHandler(BaseHTTPRequestHandler):
    server_ref: LayoutSyncServer
    timeout = 15

    def _send(self, status: int, payload: dict[str, Any]) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        self.wfile.write(body)

    def _headers(self) -> dict[str, str]:
        return {key.lower(): value for key, value in self.headers.items()}

    def do_GET(self) -> None:  # noqa: N802
        try:
            status, payload = self.server_ref.handle_get(self.path, self._headers())
        except Exception:
            status, payload = 500, {"error": "layout sync failed"}
        self._send(status, payload)

    def do_POST(self) -> None:  # noqa: N802
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except (TypeError, ValueError):
            return self._send(400, {"error": "the request length is not a number"})
        if length < 0 or length > MAX_BODY:
            return self._send(413, {"error": "request too large"})
        raw = self.rfile.read(length) if length else b""
        try:
            body = json.loads(raw.decode("utf-8")) if raw else {}
        except (ValueError, UnicodeDecodeError):
            return self._send(400, {"error": "the body is not JSON"})
        try:
            status, payload = self.server_ref.handle_post(self.path, self._headers(), body)
        except Exception:
            status, payload = 500, {"error": "layout sync failed"}
        self._send(status, payload)

    def log_message(self, *_args) -> None:
        """A sync request carries no query and its address is not worth a log."""
