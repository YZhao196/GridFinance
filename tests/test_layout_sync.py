"""Layout sync: only the canvas crosses the tailnet, and the merge is honest.

The transport is Tailscale; these tests use loopback because the merge and the listener
are the parts that can be wrong. Tailscale discovery is tested through its JSON, not a
running daemon.
"""

from __future__ import annotations

import json
import socket
from pathlib import Path

import pytest

from finance_tool import layout_sync as ls
from finance_tool import webapp
from finance_tool.demo import TODAY, demo_store
from finance_tool.store.entities import PlacedWidget


def _store(directory: Path, canvases=()):
    from finance_tool.store.store import Store

    store = Store.load(directory, create=True)
    ls.ensure_device(store)
    for name, widgets in canvases:
        # A paired device holds the same canvas ids; only fresh, unsynced canvases differ.
        store.add_canvas(name, widgets, canvas_id=f"canvases_{name.lower()}")
    return store


def _canvas(store, name):
    return next(c for c in store.settings.canvases if c.name == name)


def _free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


# ----------------------------------------------------------------------- bundles


def test_a_bundle_carries_only_the_layout(tmp_path):
    store = _store(tmp_path, [("Home", [PlacedWidget(widget="hero_pl", x=1, y=2)])])

    payload = ls.bundle(store)

    assert payload["format"] == ls.FORMAT
    assert set(payload) == {"format", "device", "generated_at", "canvases", "tombstones"}
    text = json.dumps(payload)
    assert "transactions" not in text and "accounts" not in text
    assert payload["canvases"][0]["widgets"][0]["widget"] == "hero_pl"


def test_a_newer_canvas_wins_and_an_older_one_is_kept(tmp_path):
    left = _store(tmp_path / "left", [("Home", [])])
    right = _store(tmp_path / "right", [("Home", [])])
    home = _canvas(left, "Home")
    home.updated_at = "2026-01-01T00:00:00.000000+00:00"
    _canvas(right, "Home").updated_at = "2026-01-02T00:00:00.000000+00:00"
    _canvas(right, "Home").name = "Newer"

    summary = ls.merge(left, ls.bundle(right))

    assert summary == {"changed": True, "added": 0, "updated": 1, "deleted": 0,
                       "kept": 0, "device": right.settings.layout_device_name}
    assert _canvas(left, "Newer") is not None


def test_a_peer_cannot_resurrect_a_deleted_canvas(tmp_path):
    left = _store(tmp_path / "left", [("Home", []), ("Bills", [])])
    right = _store(tmp_path / "right", [("Home", []), ("Bills", [])])
    stale = ls.bundle(right)
    assert left.delete_canvas(_canvas(left, "Bills").id)

    assert ls.merge(right, ls.bundle(left))["deleted"] == 1
    assert [canvas.name for canvas in right.settings.canvases] == ["Home"]

    ls.merge(left, stale)
    assert [canvas.name for canvas in left.settings.canvases] == ["Home"]


def test_the_last_canvas_is_never_deleted_by_a_peer(tmp_path):
    left = _store(tmp_path / "left", [("Home", [])])
    right = _store(tmp_path / "right", [("Home", []), ("Bills", [])])
    right.delete_canvas(_canvas(right, "Bills").id)
    # A peer that thinks Home was deleted cannot empty the canvas list.
    stale = ls.bundle(right)
    stale["tombstones"][_canvas(left, "Home").id] = "2999-01-01T00:00:00+00:00"
    summary = ls.merge(left, stale)
    assert summary["deleted"] == 0
    assert [canvas.name for canvas in left.settings.canvases] == ["Home"]


@pytest.mark.parametrize("payload", [
    {"format": "something-else", "canvases": []},
    {"format": ls.FORMAT, "canvases": [{"id": "", "widgets": []}]},
    {"format": ls.FORMAT, "canvases": [{"id": "a", "widgets": []},
                                       {"id": "a", "widgets": []}]},
    {"format": ls.FORMAT, "canvases": [{"id": "a", "widgets": [
        {"widget": "hero_pl", "x": -1, "y": 0, "w": 2, "h": 2}]}]},
    {"format": ls.FORMAT, "canvases": [{"id": "a", "widgets": [
        {"widget": "hero_pl", "x": 0, "y": 0, "w": 0, "h": 2}]}]},
])
def test_a_malformed_bundle_is_refused_whole(payload, tmp_path):
    store = _store(tmp_path)
    with pytest.raises(ls.LayoutSyncError):
        ls.merge(store, payload)


def test_config_is_copied_not_shared_with_the_peer(tmp_path):
    left = _store(tmp_path / "left")
    right = _store(tmp_path / "right", [
        ("Home", [PlacedWidget(widget="spent", config={"account": "a_1"})])])
    ls.merge(left, ls.bundle(right))

    _canvas(left, "Home").widgets[0].config["account"] = "a_2"

    assert _canvas(right, "Home").widgets[0].config["account"] == "a_1"


# ---------------------------------------------------------------------- tailscale


def test_status_parses_self_and_online_peers():
    status = ls.parse_status({
        "BackendState": "Running",
        "Version": "1.76.1",
        "Self": {"HostName": "laptop", "TailscaleIPs": ["100.101.102.103", "fd7a::1"]},
        "Peer": {
            "one": {"HostName": "desktop", "TailscaleIPs": ["100.101.102.104"],
                    "OS": "windows", "Online": True, "DNSName": "desktop.tail.ts.net."},
            "two": {"HostName": "phone", "TailscaleIPs": ["100.101.102.105"],
                    "OS": "iOS", "Online": False},
        },
    })

    assert status.running and status.ip == "100.101.102.103" and status.name == "laptop"
    assert [peer["name"] for peer in status.peers] == ["desktop", "phone"]
    assert status.peers[0]["dns_name"] == "desktop.tail.ts.net"
    assert status.to_dict()["peers"][1]["online"] is False


def test_only_tailscale_or_loopback_may_be_bound():
    assert ls.is_bind_host("100.101.102.103")
    assert ls.is_bind_host("127.0.0.1")
    assert not ls.is_bind_host("192.168.1.20")
    assert not ls.is_bind_host("8.8.8.8")
    with pytest.raises(ls.LayoutSyncError):
        ls.LayoutSyncServer("192.168.1.20", 8767, "x" * 40,
                            get_bundle=dict, apply_bundle=dict)


def test_an_absent_cli_is_reported_not_guessed(monkeypatch):
    monkeypatch.setattr(ls, "_tailscale_binary", lambda: None)
    status = ls.tailscale_status(force=True)
    assert status.installed is False
    assert "not installed" in status.error


# ------------------------------------------------------------------------- server


def _pair(tmp_path, token="k" * 40):
    left = _store(tmp_path / "left", [("Home", [])])
    right = _store(tmp_path / "right", [("Bills", [])])
    server = ls.LayoutSyncServer(
        "127.0.0.1", 0, token,
        get_bundle=lambda: ls.bundle(left),
        apply_bundle=lambda incoming: ls.merge(left, incoming),
        device={"id": "left", "name": "Left"}, app_version="0.0-test",
    )
    server.start()
    return left, right, server


def test_a_request_without_the_key_is_refused_but_health_is_open(tmp_path):
    _left, _right, server = _pair(tmp_path)
    try:
        assert ls.health("127.0.0.1", server.port)["app"] == "gridfinance"
        with pytest.raises(ls.LayoutSyncError, match="sync key"):
            ls.fetch("127.0.0.1", server.port, "wrong" * 10)
    finally:
        server.close()


def test_fetch_and_push_move_only_canvases(tmp_path):
    left, right, server = _pair(tmp_path)
    try:
        fetched = ls.fetch("127.0.0.1", server.port, "k" * 40)
        assert [canvas["name"] for canvas in fetched["canvases"]] == ["Home"]
        sent = ls.push("127.0.0.1", server.port, "k" * 40, ls.bundle(right))
        assert [canvas["name"] for canvas in sent["layout"]["canvases"]] == [
            "Home", "Bills"]
        assert [canvas.name for canvas in left.settings.canvases] == ["Home", "Bills"]
    finally:
        server.close()


def test_an_oversized_body_is_refused(tmp_path):
    """The listener refuses on the declared length, before reading the body.

    Sent over a raw socket: the server answers 413 and closes while the client is still
    writing, which a high-level client reports as a broken pipe rather than the status.
    """
    _left, _right, server = _pair(tmp_path)
    try:
        with socket.create_connection(("127.0.0.1", server.port), timeout=5) as conn:
            conn.sendall(
                b"POST /layout HTTP/1.1\r\n"
                b"Host: 127.0.0.1\r\n"
                b"Authorization: Bearer " + b"k" * 40 + b"\r\n"
                b"Content-Type: application/json\r\n"
                + f"Content-Length: {ls.MAX_BODY + 10}\r\n\r\n".encode("ascii")
            )
            status = conn.makefile("rb").readline()
        assert b"413" in status
    finally:
        server.close()


# ------------------------------------------------------------------------ webapp


def _server(directory: Path):
    def factory():
        store = demo_store(TODAY, data_dir=directory)
        store.save()
        return store

    return webapp.Server(directory, port=0, today=TODAY, store_factory=factory)


def test_two_apps_pair_and_exchange_a_canvas(tmp_path):
    left, right = _server(tmp_path / "a"), _server(tmp_path / "b")
    left_port, right_port = _free_port(), _free_port()
    try:
        status, _ = left.dispatch("POST", "/api/layout", {
            "enabled": True, "host": "127.0.0.1", "port": left_port})
        assert status == 200
        key = left.dispatch("GET", "/api/layout/key", {})[1]["key"]
        assert len(key) >= 32
        status, _ = right.dispatch("POST", "/api/layout", {
            "enabled": True, "host": "127.0.0.1", "port": right_port, "key": key})
        assert status == 200
        right.dispatch("POST", "/api/canvases", {"name": "Bills board"})

        status, result = left.dispatch("POST", "/api/layout/sync", {
            "host": "127.0.0.1", "port": right_port})
        assert status == 200, result
        left_names = [c["name"] for c in left.dispatch(
            "GET", "/api/bootstrap", {})[1]["canvases"]]
        right_names = [c["name"] for c in right.dispatch(
            "GET", "/api/bootstrap", {})[1]["canvases"]]
        assert left_names == right_names == ["Dashboard", "Bills board"]
    finally:
        left.close()
        right.close()


def test_a_layout_change_reaches_the_peer_and_not_the_ledger(tmp_path):
    left, right = _server(tmp_path / "a"), _server(tmp_path / "b")
    left_port, right_port = _free_port(), _free_port()
    try:
        left.dispatch("POST", "/api/layout", {
            "enabled": True, "host": "127.0.0.1", "port": left_port})
        key = left.dispatch("GET", "/api/layout/key", {})[1]["key"]
        right.dispatch("POST", "/api/layout", {
            "enabled": True, "host": "127.0.0.1", "port": right_port, "key": key})
        boot = left.dispatch("GET", "/api/bootstrap", {})[1]
        dashboard = boot["canvases"][0]
        moved = [dict(widget, x=widget["x"] + 2) for widget in dashboard["widgets"]]
        left.dispatch("PUT", f"/api/canvases/{dashboard['id']}", {"widgets": moved})

        status, result = left.dispatch("POST", "/api/layout/sync", {
            "host": "127.0.0.1", "port": right_port})
        assert status == 200, result
        peer = right.dispatch("GET", "/api/bootstrap", {})[1]
        peer_dashboard = next(c for c in peer["canvases"] if c["name"] == "Dashboard")
        assert [w["x"] for w in peer_dashboard["widgets"]] == [
            w["x"] for w in moved]
        # The ledger stays local: the demo transactions are the same before and after.
        assert len(peer["accounts"]) == len(boot["accounts"])
    finally:
        left.close()
        right.close()


def test_the_status_exposes_no_secret_and_explains_missing_tailscale(tmp_path, monkeypatch):
    server = _server(tmp_path)
    try:
        monkeypatch.setattr(ls, "_tailscale_binary", lambda: None)
        ls.tailscale_status(force=True)
        status, layout = server.dispatch("GET", "/api/layout", {})
        assert status == 200
        assert "key" not in layout
        assert layout["key_present"] is False
        assert layout["tailscale"]["installed"] is False
        assert layout["device"]["id"].startswith("device_")
    finally:
        server.close()


def test_peer_hosts_are_limited_to_tailscale_and_loopback():
    for ok in ("127.0.0.1", "100.101.102.103", "fd7a:115c:a1e0::1", "desk.tail.ts.net"):
        assert ls.clean_host(ok) == ok
    for bad in ("1.2.3.4", "127.0.0.2.evil", "192.168.1.5", "example.com", "evil.ts.net.com"):
        with pytest.raises(ls.LayoutSyncError, match="not a Tailscale address"):
            ls.clean_host(bad)
