"""The trust boundary: what the API and the assistant tools refuse before it is stored."""

import json
from datetime import date

import pytest

from finance_tool import webapp
from finance_tool.assistant.tools import execute_tool
from finance_tool.demo import TODAY, demo_store

ITEM = {"name": "S", "type": "expense", "amount": 5, "start": "2026-10-02",
        "recurrence": {"rrule": "FREQ=DAILY"}}


@pytest.fixture
def server(tmp_path):
    def factory():
        store = demo_store(TODAY, data_dir=tmp_path)
        store.save()
        return store

    srv = webapp.Server(tmp_path, port=0, today=TODAY, store_factory=factory)
    yield srv
    srv.close()


def call(srv, method, path, body=None):
    return srv.dispatch(method, path, body or {})


@pytest.mark.parametrize("patch", [
    {"start": "garbage"}, {"start": "2026-02-30"}, {"start": 20261005}, {"type": "banana"},
    {"amount": -100}, {"amount": float("inf")}, {"amount": None}, {"id": "../../x"},
    {"id": "sp", "parent_id": "sp"}, {"recurrence": "FREQ=DAILY"},
    {"recurrence": {"rrule": "FREQ=SOMETIMES"}},
])
def test_a_bad_item_is_a_400_and_never_stored(server, patch):
    before = len(server.app.store.doc.items)
    status, payload = call(server, "POST", "/api/e/items", ITEM | patch)
    assert status == 400 and "could not be read" in payload["error"] or status == 400
    assert len(server.app.store.doc.items) == before


def test_a_bad_transaction_or_account_is_a_400(server):
    for body in ({"date": "2026-13-01", "amount": -5}, {"amount": None},
                 {"date": "2026-10-01", "amount": 1, "account": "nope"}):
        assert call(server, "POST", "/api/e/transactions", body)[0] == 400
    assert call(server, "PUT", "/api/e/accounts/a_everyday", {"balance": float("inf")})[0] == 400
    assert call(server, "PUT", "/api/e/accounts/a_everyday", {"balance": None})[0] == 400
    assert call(server, "POST", "/api/e/goals", {"name": "g", "target": -1})[0] == 400


def test_a_duplicate_id_is_a_409_and_the_original_survives(server):
    status, _ = call(server, "POST", "/api/e/items", ITEM | {"id": "d_rent"})
    assert status == 409
    assert sum(i.id == "d_rent" for i in server.app.store.doc.items) == 1
    assert call(server, "POST", "/api/e/transactions", {"id": "t_1", "amount": 1})[0] == 409


def test_item_amounts_are_rounded_to_cents(server):
    status, payload = call(server, "POST", "/api/e/items", ITEM | {"amount": 50.556})
    assert status == 200 and payload["amount"] == 50.56
    status, payload = call(server, "POST", "/api/e/items", ITEM | {"id": "d_half", "amount": 50.555})
    assert status == 200 and payload["amount"] == 50.56  # half a cent rounds up, not to the float below


def test_non_finite_numbers_never_reach_the_json(server):
    from finance_tool.webapp import _jsonable
    assert _jsonable({"a": float("nan"), "b": float("inf")}) == {"a": None, "b": None}


def test_an_occurrence_override_is_whitelisted_and_typed(server):
    path = "/api/items/d_rent/occurrence"
    base = {"action": "override", "date": "2026-10-01", "field": "amount"}
    for value in ("abc", None, -5, float("inf"), {"x": 1}, True):
        assert call(server, "POST", path, base | {"value": value})[0] == 400
    assert call(server, "POST", path, base | {"field": "name", "value": 5})[0] == 400
    assert call(server, "POST", path, base | {"value": 12.5})[0] == 200
    assert call(server, "POST", path, base | {"date": "2026-10-15", "value": 1})[0] == 400
    assert not call(server, "POST", "/api/tiles", {"tiles": [{"hook": "hero_pl"}]})[1] \
        ["tiles"]["hero_pl"].get("error")


def test_occurrence_flags_are_strict_and_people_must_be_members(server):
    path = "/api/items/d_rent/occurrence"
    paid = {"action": "paid", "date": "2026-10-01"}
    assert call(server, "POST", path, paid | {"paid": "false"})[0] == 400
    assert call(server, "POST", path, paid | {"date": "2026-10-15"})[0] == 400
    share = {"action": "share_paid", "date": "2026-10-12", "person": "ghost"}
    assert call(server, "POST", "/api/items/d_spotify/occurrence", share)[0] == 400
    assert call(server, "POST", "/api/import/scan", {"approve": "no"})[0] == 400


def test_canvas_routes_404_for_a_missing_canvas(server):
    call(server, "POST", "/api/canvases", {"name": "two"})
    assert call(server, "DELETE", "/api/canvases/nope")[0] == 404
    assert call(server, "POST", "/api/canvases/nope/move", {"index": 1})[0] == 404
    active = server.app.store.settings.canvas_active
    assert call(server, "POST", f"/api/canvases/{active}/move", {"index": "x"})[0] == 400


def test_settings_are_validated(server):
    for body in ({"lens": "zzz"}, {"canvas_active": "nope"}, {"inbox_poll_minutes": 0},
                 {"inbox_poll_minutes": -5}, {"feed_poll_minutes": 2.7},
                 {"review_threshold": True}, {"anchor": "garbage"},
                 {"ai_writes": "false"}, {"ai_sql": "no"}):
        assert call(server, "PATCH", "/api/settings", body)[0] == 400, body
    assert call(server, "PATCH", "/api/settings", {"ai_writes": False, "lens": "year"})[0] == 200


@pytest.mark.parametrize("path", [
    "/api/period?lens=month&step=abc", "/api/transactions?limit=x", "/api/transactions?offset=x",
    "/api/chat?limit=x", "/api/audit?limit=x",
])
def test_bad_query_numbers_are_a_400(server, path):
    assert call(server, "GET", path)[0] == 400


@pytest.mark.parametrize("path", ["/api/period?step=99999999", "/api/period?step=-99999",
                                  "/api/period?lens=year&step=9000"])
def test_a_huge_period_step_is_clamped_not_a_500(server, path):
    assert call(server, "GET", path)[0] in (200, 400)


@pytest.mark.parametrize("path,body", [
    ("/api/charges/track", {"interval_days": "x"}), ("/api/charges/track", {"average": "abc"}),
    ("/api/charges/track", {"ids": 5}), ("/api/suggestions/accept", {"index": "x"}),
    ("/api/transactions/category", {"ids": 5, "category": "Cafes"}),
    ("/api/import", {"files": "x"}), ("/api/import", {"files": [1]}),
    ("/api/transfers", {"pairs": "x"}), ("/api/transfers", {"pairs": [1]}),
    ("/api/transfers", {"pairs": [["t_1"]]}),
])
def test_bad_body_shapes_are_a_400(server, path, body):
    assert call(server, "POST", path, body)[0] == 400


def test_a_lone_surrogate_and_deep_nesting_are_refused(server):
    class Fake:
        headers = {"Content-Length": "0"}

    import io
    def body(raw):
        h = webapp._Handler.__new__(webapp._Handler)
        h.headers = {"Content-Length": str(len(raw))}
        h.rfile = io.BytesIO(raw)
        return h._body()

    for raw in (b'{"name": "bad\\ud800"}', b"[" * 100000):
        with pytest.raises(webapp.ApiError) as caught:
            body(raw)
        assert caught.value.status == 400


def test_the_profile_is_not_truncated_by_unwritable_text(server):
    ok = call(server, "PUT", "/api/profile", {"text": "MY PROFILE"})
    assert ok[0] == 200
    assert call(server, "PUT", "/api/profile", {"text": "\ud800"})[0] == 400
    assert call(server, "GET", "/api/profile")[1]["text"] == "MY PROFILE"


def test_a_nul_path_is_not_a_dropped_connection(server, tmp_path):
    import urllib.request
    # Never write into the real finance_tool/static: it is the committed frontend build.
    server.static_dir = tmp_path / "static"
    server.static_dir.mkdir()
    (server.static_dir / "index.html").write_text("<html></html>")
    import threading
    t = threading.Thread(target=server.httpd.serve_forever, daemon=True)
    t.start()
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{server.port}/index.html%00.png") as r:
            assert r.status == 200
    finally:
        server.httpd.shutdown()


@pytest.fixture
def store(tmp_path):
    s = demo_store(TODAY, data_dir=tmp_path)
    s.settings.ai_writes, s.settings.ai_confirm = True, False
    return s


def run(store, name, args):
    return json.loads(execute_tool(store, name, args, today=TODAY))


def test_add_expense_refuses_non_finite_amounts(store):
    for amount in (float("nan"), float("inf"), "nan", "inf", 1e400):
        assert "error" in run(store, "add_expense", {"name": "X", "amount": amount})
    assert not any(i.name == "X" for i in store.doc.items)


def test_add_note_without_a_note_keeps_the_existing_one(store):
    txn = store.doc.transactions[0]
    txn.note = "keep me"
    assert "error" in run(store, "add_note", {"transaction_id": txn.id})
    assert txn.note == "keep me"


def test_a_custom_tile_must_name_real_columns(store):
    result = run(store, "create_custom_tile", {
        "title": "t", "sql": "select 'a' as l, 1 as v", "kind": "metric",
        "value_column": "nope"})
    assert "error" in result and "'v'" not in result["error"] and "l, v" in result["error"]


def test_malformed_tool_arguments_are_a_json_error(store):
    assert "error" in run(store, "upcoming_expenses", {"days": 10**9})
    assert "error" in run(store, "search_transactions", "str")


def test_the_bridge_answers_a_bad_request_with_400(tmp_path):
    from finance_tool import assistant_api as bridge
    from finance_tool.httpapi import hash_pin
    demo_store(TODAY, data_dir=tmp_path).save()
    api = bridge.Api(data_dir=tmp_path, pin_hash=hash_pin("12345678"), today=TODAY)
    auth = {"Authorization": "Bearer 12345678"}
    for query in ("anchor=garbage", "lens=bogus", "account=zzz"):
        with pytest.raises(bridge.ApiError) as caught:
            api.get(f"/tiles/period_summary?{query}", auth)
        assert caught.value.status == 400
    with pytest.raises(bridge.ApiError) as caught:
        api.post("/query", auth, {"sql": "select 1", "limit": "abc"})
    assert caught.value.status == 400


def test_a_runaway_query_is_stopped_with_a_400(server, monkeypatch):
    from finance_tool import query
    monkeypatch.setattr(query, "QUERY_SECONDS", 0.3)
    sql = "with recursive c(x) as (select 1 union all select x+1 from c) select count(*) from c"
    status, payload = call(server, "POST", "/api/sql", {"sql": sql})
    assert status == 400 and "stopped" in payload["error"]
    assert call(server, "GET", "/api/bootstrap")[0] == 200


def test_a_change_made_by_another_process_reloads_instead_of_failing_forever(server, tmp_path):
    from finance_tool.store.store import Store
    ext = Store.load(tmp_path)
    ext.settings.ai_writes, ext.settings.ai_confirm = True, False
    execute_tool(ext, "add_expense", {"name": "FromMCP", "amount": 7}, today=TODAY, actor="mcp")
    ext.save()
    ext.close()
    status, payload = call(server, "PATCH", "/api/settings", {"animate": False})
    assert status == 409 and "repeat" in payload["error"]
    assert any(i.name == "FromMCP" for i in server.app.store.doc.items)
    assert call(server, "PATCH", "/api/settings", {"animate": False})[0] == 200


def test_a_failed_approval_leaves_the_proposal_queued(server):
    store = server.app.store
    store.settings.ai_writes, store.settings.ai_confirm = True, True
    execute_tool(store, "add_expense", {"name": "P", "amount": 3}, today=TODAY)
    pid = store.doc.proposals[0].id
    store.settings.ai_writes = False
    assert call(server, "POST", f"/api/proposals/{pid}/approve")[0] == 400
    assert [p.id for p in store.doc.proposals] == [pid]


def test_import_validates_the_whole_batch_before_writing_any_file(server, tmp_path):
    import base64
    good = {"name": "gg.csv", "data": base64.b64encode(b"date,amount\\n").decode()}
    for files in ([good, {"name": "b.csv", "data": "!!"}],
                  [good, {"name": "x.exe", "data": ""}]):
        assert call(server, "POST", "/api/import", {"files": files})[0] == 400
    inbox = tmp_path / "statements" / "inbox"
    assert not inbox.exists() or not list(inbox.iterdir())
    for files in ([None], ["abc"], {"name": "x"}):
        assert call(server, "POST", "/api/import", {"files": files})[0] == 400


def test_a_failed_import_keeps_the_chosen_account(server):
    import base64
    data = base64.b64encode(b"not,a,statement\\n").decode()
    call(server, "POST", "/api/import",
         {"files": [{"name": "x.csv", "data": data, "account": "a_everyday"}]})
    assert server.app.store.doc.imports[-1].account == "a_everyday"
