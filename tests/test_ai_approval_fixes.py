"""Undo of an approved AI change, queued MCP writes, and validation before queueing."""

import json

from tests.test_mcp import TODAY, _install_fake, _store
from tests.test_webapp import call, ok, server  # noqa: F401  (server is a fixture)

from finance_tool import webapp


def _srv_app(srv):
    return srv.app if hasattr(srv, "app") else srv


def test_undo_refuses_when_anything_else_changed_since_approval(server):
    ok(server, "PATCH", "/api/settings", {"ai_writes": True, "ai_confirm": True})
    store = _srv_app(server).store
    queued = json.loads(webapp.execute_tool(
        store, "set_category", {"transaction_id": "t_4", "category": "Cafes"},
        today=webapp.date.today()))
    approved = ok(server, "POST", f"/api/proposals/{queued['action_id']}/approve")
    ok(server, "POST", "/api/e/people", {"name": "Zed Person"})
    status, payload = call(server, "POST", "/api/proposals/undo", {"id": approved["undo_id"]})
    assert status == 409, payload
    assert ok(server, "GET", "/api/e/transactions/t_4")["category"] == "Cafes"
    assert any(p.name == "Zed Person" for p in store.doc.people)


def test_undo_expires(server, monkeypatch):
    ok(server, "PATCH", "/api/settings", {"ai_writes": True, "ai_confirm": True})
    store = _srv_app(server).store
    queued = json.loads(webapp.execute_tool(
        store, "set_category", {"transaction_id": "t_4", "category": "Cafes"},
        today=webapp.date.today()))
    approved = ok(server, "POST", f"/api/proposals/{queued['action_id']}/approve")
    real = webapp.time.monotonic
    monkeypatch.setattr(webapp.time, "monotonic", lambda: real() + webapp.UNDO_SECONDS + 5)
    assert call(server, "POST", "/api/proposals/undo", {"id": approved["undo_id"]})[0] == 404


def test_a_write_that_cannot_apply_is_rejected_not_queued(server):
    ok(server, "PATCH", "/api/settings", {"ai_writes": True, "ai_confirm": True})
    store = _srv_app(server).store
    today = webapp.date.today()
    bad = [("set_category", {"transaction_id": "nope", "category": "Cafes"}),
           ("set_category", {"transaction_id": "t_4", "category": "No Such Cat"}),
           ("add_note", {"transaction_id": "nope", "note": "x"}),
           ("add_expense", {"name": "", "amount": 5}),
           ("add_expense", {"name": "Rent", "amount": -1}),
           ("append_to_note", {"note_id": "nope", "text": "x"}),
           ("settle_bill", {"item_id": "nope", "date": "2026-01-01"})]
    for tool, args in bad:
        result = json.loads(webapp.execute_tool(store, tool, args, today=today))
        assert "error" in result and "pending_approval" not in result, (tool, result)
    assert store.doc.proposals == []


def test_a_queued_mcp_write_takes_no_backup(tmp_path, monkeypatch):
    _install_fake(monkeypatch)
    from finance_tool.mcp_server import create_server
    store = _store(tmp_path, ai_confirm=True)
    srv = create_server(store, today=TODAY)
    for _ in range(3):
        assert "pending_approval" in srv.tools["set_category"](
            transaction_id="t1", category="Housing")
    backups = tmp_path / "backups"
    assert not backups.exists() or not any(backups.iterdir())
    store.close()
