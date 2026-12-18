"""Undo of an approved AI change, queued MCP writes, and validation before queueing."""

import json

from tests.test_mcp import TODAY, _install_fake, _store
from tests.test_webapp import call, ok, server  # noqa: F401  (server is a fixture)

from finance_tool import webapp


def _srv_app(srv):
    return srv.app if hasattr(srv, "app") else srv


def _approve_set_category(server, txn="t_4", category="Cafes"):
    ok(server, "PATCH", "/api/settings", {"ai_writes": True, "ai_confirm": True})
    store = _srv_app(server).store
    queued = json.loads(webapp.execute_tool(
        store, "set_category", {"transaction_id": txn, "category": category},
        today=webapp.date.today()))
    return ok(server, "POST", f"/api/proposals/{queued['action_id']}/approve")


def test_undo_keeps_unrelated_edits_and_refuses_when_the_same_row_changed(server):
    approved = _approve_set_category(server)
    ok(server, "POST", "/api/e/people", {"name": "Zed Person"})   # unrelated edit
    ok(server, "PUT", "/api/e/transactions/t_5", {"note": "later"})  # another row
    ok(server, "PUT", "/api/e/transactions/t_4", {"note": "mine"})  # same row, other field
    ok(server, "POST", "/api/proposals/undo", {"id": approved["undo_id"]})
    store = _srv_app(server).store
    assert not ok(server, "GET", "/api/e/transactions/t_4")["category"]
    assert ok(server, "GET", "/api/e/transactions/t_4")["note"] == "mine"
    assert ok(server, "GET", "/api/e/transactions/t_5")["note"] == "later"
    assert any(p.name == "Zed Person" for p in store.doc.people)

    approved = _approve_set_category(server, "t_6")
    ok(server, "PUT", "/api/e/transactions/t_6", {"category": "Groceries"})
    status, payload = call(server, "POST", "/api/proposals/undo", {"id": approved["undo_id"]})
    assert status == 409 and "t_6" in payload["error"] and "category" in payload["error"]
    assert ok(server, "GET", "/api/e/transactions/t_6")["category"] == "Groceries"


def test_undo_survives_a_restart_and_undoes_created_rows(server, tmp_path):
    ok(server, "PATCH", "/api/settings", {"ai_writes": True, "ai_confirm": True})
    store = _srv_app(server).store
    queued = json.loads(webapp.execute_tool(
        store, "add_expense", {"name": "Gym", "amount": 12},
        today=webapp.date.today()))
    approved = ok(server, "POST", f"/api/proposals/{queued['action_id']}/approve")
    gym = approved["result"]["item_id"]
    server.close()
    again = webapp.Server(tmp_path, port=0, today=webapp.date.today())
    try:
        assert ok(again, "GET", f"/api/e/items/{gym}")["name"] == "Gym"
        ok(again, "POST", "/api/proposals/undo", {"id": approved["undo_id"]})
        assert call(again, "GET", f"/api/e/items/{gym}")[0] == 404
        assert call(again, "POST", "/api/proposals/undo",
                    {"id": approved["undo_id"]})[0] == 404
    finally:
        again.close()


def test_undo_expires(server, monkeypatch):
    approved = _approve_set_category(server)
    real = webapp.time.time
    monkeypatch.setattr(webapp.time, "time", lambda: real() + webapp.UNDO_SECONDS + 5)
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


def _snapshots(srv):
    return len(ok(srv, "GET", "/api/revisions")["rows"])


def _more_transactions(srv, n=25):
    store = _srv_app(srv).store
    from finance_tool.store.entities import Transaction
    for k in range(n):
        store.doc.transactions.append(Transaction(id=f"bulk_{k}", description=f"B{k}"))
    return [t.id for t in store.doc.transactions[-n:]]


def test_bulk_category_is_one_snapshot_atomic_and_can_clear(server):
    ids = _more_transactions(server)
    before = _snapshots(server)
    ok(server, "POST", "/api/transactions/category", {"ids": ids, "category": "Cafes"})
    assert _snapshots(server) == before + 1
    assert {ok(server, "GET", f"/api/e/transactions/{i}")["category"] for i in ids} == {"Cafes"}
    # one bad id refuses the whole batch and changes nothing
    status, payload = call(server, "POST", "/api/transactions/category",
                           {"ids": ids[:3] + ["nope"], "category": "Groceries"})
    assert status == 400 and "nope" in payload["error"]
    assert ok(server, "GET", f"/api/e/transactions/{ids[0]}")["category"] == "Cafes"
    # per-row undo, back to uncategorised
    ok(server, "POST", "/api/transactions/category",
       {"changes": [{"id": i, "category": ""} for i in ids]})
    assert all(not ok(server, "GET", f"/api/e/transactions/{i}")["category"] for i in ids)


def test_bulk_delete_is_one_snapshot_and_atomic(server):
    store = _srv_app(server).store
    ids = _more_transactions(server, 22)
    total = len(store.doc.transactions)
    assert call(server, "POST", "/api/transactions/delete", {"ids": ids[:2] + ["nope"]})[0] == 400
    assert len(store.doc.transactions) == total
    before = _snapshots(server)
    assert ok(server, "POST", "/api/transactions/delete", {"ids": ids})["deleted"] == 22
    assert _snapshots(server) == before + 1
    assert len(store.doc.transactions) == total - 22
    assert call(server, "POST", "/api/transactions/delete", {"ids": []})[0] == 400


def test_bulk_category_refuses_non_text_ids_and_categories_with_a_400(server):
    for body in ({"ids": [{"a": 1}], "category": "x"},
                 {"changes": [{"id": ["x"], "category": "x"}]},
                 {"changes": [{"category": "x"}]},
                 {"ids": ["t_4"], "category": 5},
                 {"changes": [{"id": "t_4", "category": 5}]}):
        status, payload = call(server, "POST", "/api/transactions/category", body)
        assert status == 400 and "error" in payload, body
