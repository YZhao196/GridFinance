"""The local web app: a JSON API over the store, and the built frontend.

Routes are exercised through ``Server.dispatch`` (the same path a socket request takes,
including the single worker thread that owns the store), with one real HTTP round trip
for the static files and the cross-origin refusal.
"""

import base64
import json
import threading
import urllib.error
import urllib.request
from datetime import date
from pathlib import Path

import pytest

from finance_tool import webapp
from finance_tool.demo import TODAY, demo_store
from finance_tool.engine import review
from finance_tool.store.entities import Transaction

STATEMENTS = Path(__file__).parent / "statements"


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


def ok(srv, method, path, body=None):
    status, payload = call(srv, method, path, body)
    assert status == 200, payload
    return payload


# ---------------------------------------------------------------------------- first run


def test_an_empty_store_gets_a_dashboard_never_a_blank_canvas(tmp_path):
    srv = webapp.Server(tmp_path, port=0, today=date(2026, 10, 7))
    try:
        boot = ok(srv, "GET", "/api/bootstrap")
        assert [c["name"] for c in boot["canvases"]] == ["Dashboard"]
        assert boot["canvases"][0]["widgets"], "the default Glance tiles are seeded"
        assert boot["has_data"] is False
    finally:
        srv.close()


def test_every_hook_answers_on_demo_data_without_an_error(server):
    boot = ok(server, "GET", "/api/bootstrap")
    tiles = [{"key": h, "hook": h, "config": {}} for h in boot["hooks"]]
    out = ok(server, "POST", "/api/tiles", {"lens": "month", "tiles": tiles})
    errors = {k: v["error"] for k, v in out["tiles"].items() if "error" in v}
    assert errors == {}
    assert out["period"]["label"] == "October 2026"


def test_an_unknown_tile_is_one_tiles_error_not_a_failed_canvas(server):
    out = ok(server, "POST", "/api/tiles", {"tiles": [
        {"key": "a", "hook": "nope", "config": {}}, {"key": "b", "hook": "hero_pl", "config": {}}]})
    assert "error" in out["tiles"]["a"]
    assert out["tiles"]["b"]["data"]["value"] is not None


def test_none_is_absence_and_travels_as_null(server):
    out = ok(server, "POST", "/api/tiles", {"tiles": [{"key": "x", "hook": "spend_by_tag", "config": {}}]})
    assert out["tiles"]["x"] == {"data": None}


def test_a_month_picked_on_the_trend_narrows_the_donut_alone(server):
    base = ok(server, "POST", "/api/tiles", {"tiles": [{"key": "d", "hook": "category_donut", "config": {}}]})
    picked = ok(server, "POST", "/api/tiles", {"tiles": [
        {"key": "d", "hook": "category_donut", "config": {"anchor": "2025-11-10"}}]})
    assert base["tiles"]["d"]["data"]["note"] == "October 2026"
    assert picked["tiles"]["d"]["data"] is None or picked["tiles"]["d"]["data"]["note"] != "October 2026"


# ---------------------------------------------------------------------------- canvases


def test_layout_survives_a_restart(tmp_path):
    def factory():
        s = demo_store(TODAY, data_dir=tmp_path)
        s.save()
        return s

    srv = webapp.Server(tmp_path, port=0, today=TODAY, store_factory=factory)
    boot = ok(srv, "GET", "/api/bootstrap")
    canvas = boot["canvases"][0]
    moved = [dict(w, x=3, y=9) for w in canvas["widgets"][:1]] + canvas["widgets"][1:]
    ok(srv, "PUT", f"/api/canvases/{canvas['id']}", {"widgets": moved})
    srv.close()

    again = webapp.Server(tmp_path, port=0, today=TODAY)
    try:
        first = ok(again, "GET", "/api/bootstrap")["canvases"][0]["widgets"][0]
        assert (first["x"], first["y"]) == (3, 9)
    finally:
        again.close()


def test_the_last_canvas_cannot_be_deleted_and_others_can(server):
    boot = ok(server, "GET", "/api/bootstrap")
    only = boot["canvases"][0]["id"]
    status, payload = call(server, "DELETE", f"/api/canvases/{only}")
    assert status == 409 and "last canvas" in payload["error"]

    extra = ok(server, "POST", "/api/canvases", {"name": "Bills"})
    ok(server, "DELETE", f"/api/canvases/{extra['id']}")
    assert len(ok(server, "GET", "/api/bootstrap")["canvases"]) == 1


def test_a_blank_canvas_name_is_refused(server):
    cid = ok(server, "GET", "/api/bootstrap")["canvases"][0]["id"]
    status, _ = call(server, "PUT", f"/api/canvases/{cid}", {"name": "   "})
    assert status == 400


# ---------------------------------------------------------------------------- entities


def test_items_can_be_created_edited_and_deleted_and_every_write_is_audited(server):
    made = ok(server, "POST", "/api/e/items", {"name": "Gym", "type": "expense", "amount": 30.0,
                                               "start": "2026-10-01", "recurrence": {"rrule": "FREQ=MONTHLY"}})
    ok(server, "PUT", f"/api/e/items/{made['id']}", {"amount": 35.5})
    assert ok(server, "GET", f"/api/e/items/{made['id']}")["amount"] == 35.5
    ok(server, "DELETE", f"/api/e/items/{made['id']}")
    assert call(server, "GET", f"/api/e/items/{made['id']}")[0] == 404
    actions = [e["action"] for e in ok(server, "GET", "/api/audit")["rows"]]
    assert actions[:3] == ["delete", "edit", "create"]


def test_an_item_with_end_before_start_or_a_bad_due_day_is_a_400(server):
    base = {"name": "Gym", "type": "expense", "amount": 30.0, "start": "2026-10-07",
            "recurrence": {"rrule": "FREQ=MONTHLY"}}
    status, payload = call(server, "POST", "/api/e/items", base | {"end": "2026-09-01"})
    assert status == 400 and "End date" in payload["error"]
    for bad in ("45", "0", "abc"):
        assert call(server, "POST", "/api/e/items", base | {"due": bad})[0] == 400
    for good in ("31", "2026-10-20"):
        ok(server, "POST", "/api/e/items", base | {"due": good})


def test_an_account_that_still_has_transactions_cannot_be_deleted(server):
    status, payload = call(server, "DELETE", "/api/e/accounts/a_everyday")
    assert status == 409 and "transactions" in payload["error"]


def test_tables_the_engine_owns_are_not_editable_by_hand(server):
    assert call(server, "POST", "/api/e/audit", {"action": "forged"})[0] == 403
    assert call(server, "DELETE", "/api/e/messages/x")[0] == 403


def test_a_malformed_entity_is_a_readable_400(server):
    status, payload = call(server, "POST", "/api/e/items", {"amount": "not a number"})
    assert status == 400 and "could not be read" in payload["error"]


def test_a_paid_toggle_goes_through_the_occurrence_api(server):
    item = ok(server, "GET", "/api/e/items/d_rent")
    day = "2026-11-01"
    assert day not in item["paid"]
    ok(server, "POST", "/api/items/d_rent/occurrence", {"action": "paid", "date": day, "paid": True})
    assert day in ok(server, "GET", "/api/e/items/d_rent")["paid"]
    assert call(server, "POST", "/api/items/d_rent/occurrence", {"action": "bogus", "date": day})[0] == 400


# ---------------------------------------------------------------------------- custom tiles & sql


def test_a_custom_tile_is_validated_by_running_it_and_a_write_is_refused(server):
    status, payload = call(server, "POST", "/api/e/custom_tiles",
                           {"title": "Bad", "kind": "metric", "sql": "DELETE FROM items"})
    assert status == 400 and "refused" in payload["error"]

    tile = ok(server, "POST", "/api/e/custom_tiles",
              {"title": "Txns", "kind": "metric", "sql": "SELECT COUNT(*) AS n FROM transactions"})
    out = ok(server, "POST", "/api/tiles", {"tiles": [{"key": "c", "hook": f"custom:{tile['id']}", "config": {}}]})
    assert out["tiles"]["c"]["data"]["value"] == 12


def test_sql_is_read_only_and_says_why(server):
    got = ok(server, "POST", "/api/sql", {"sql": "SELECT COUNT(*) AS n FROM transactions"})
    assert got["rows"] == [{"n": 12}] and got["ms"] >= 0
    status, payload = call(server, "POST", "/api/sql", {"sql": "DELETE FROM transactions"})
    assert status == 400 and "SELECT" in payload["error"]
    assert ok(server, "GET", "/api/transactions")["total"] == 12


def test_schema_lists_every_table(server):
    names = [t["name"] for t in ok(server, "GET", "/api/schema")["tables"]]
    assert {"items", "transactions", "reviews"} <= set(names)


# ---------------------------------------------------------------------------- settings


def test_currency_is_fixed_once_data_exists(server):
    status, payload = call(server, "PATCH", "/api/settings", {"currency": "USD"})
    assert status == 409 and "fixed" in payload["error"]


def test_settings_apply_immediately_and_are_validated(server):
    ok(server, "PATCH", "/api/settings", {"ai_writes": False, "review_threshold": 0.8, "lens": "quarter"})
    s = ok(server, "GET", "/api/bootstrap")["settings"]
    assert (s["ai_writes"], s["review_threshold"], s["lens"]) == (False, 0.8, "quarter")
    assert call(server, "PATCH", "/api/settings", {"review_threshold": 7})[0] == 400


def test_secrets_are_write_only_and_never_echoed(server, tmp_path):
    ok(server, "PUT", "/api/secrets/llm_openai", {"value": "sk-secret-value"})
    boot = ok(server, "GET", "/api/bootstrap")
    assert boot["secrets"]["llm_openai"] is True
    assert "sk-secret-value" not in json.dumps(boot)
    assert "sk-secret-value" not in (tmp_path / "secrets.json").read_text()
    assert call(server, "PUT", "/api/secrets/app_pin_hash", {"value": "x"})[0] == 404
    ok(server, "DELETE", "/api/secrets/llm_openai")
    assert ok(server, "GET", "/api/bootstrap")["secrets"]["llm_openai"] is False


def test_pin_rules_and_it_is_only_ever_a_hash(server, tmp_path):
    assert call(server, "POST", "/api/pin", {"pin": "12"})[0] == 400
    ok(server, "POST", "/api/pin", {"pin": "12345678"})
    assert "12345678" not in (tmp_path / "secrets.json").read_text()
    assert call(server, "POST", "/api/pin", {"pin": "77777777", "current": "00000000"})[0] == 403
    ok(server, "POST", "/api/pin", {"pin": "", "current": "12345678"})
    assert ok(server, "GET", "/api/bootstrap")["secrets"]["app_pin_hash"] is False


# ---------------------------------------------------------------------------- review


def _queue_two(server):
    def run(store):
        for tid, kw in (("t_4", dict(reason="low_confidence", suggested_category="Cafes", suggested_confidence=0.7)),
                        ("t_5", dict(reason="no_ai"))):
            review.queue(store, store.get("transactions", tid), **kw)
        store.save()
    server.worker.submit(run, server.app.store).result()


def test_a_review_can_be_assigned_with_a_rule_and_is_audited(server):
    _queue_two(server)
    queue = ok(server, "GET", "/api/review")
    assert queue["open"] == 2
    first = next(r for r in queue["rows"] if r["suggested_category"] == "Cafes")
    out = ok(server, "POST", f"/api/review/{first['id']}/resolve", {"category": "Cafes", "make_rule": True})
    assert out["open"] == 0, "the rule also settles the sibling question"
    assert any("rule" in e["detail"] for e in ok(server, "GET", "/api/audit")["rows"])
    assert any(r["category"] == "Cafes" for r in ok(server, "GET", "/api/e/rules")["rows"])
    assert call(server, "POST", f"/api/review/{first['id']}/resolve", {"category": "Cafes"})[0] == 404


def test_skip_and_accept_all(server):
    _queue_two(server)
    queue = ok(server, "GET", "/api/review")["rows"]
    bare = next(r for r in queue if not r["suggested_category"])
    ok(server, "POST", f"/api/review/{bare['id']}/skip")
    assert ok(server, "POST", "/api/review/accept-all")["accepted"] == 1
    assert ok(server, "GET", "/api/review")["open"] == 0


def test_the_bell_counts_open_reviews_and_is_absent_at_zero(server):
    bell = lambda: ok(server, "POST", "/api/tiles", {"tiles": [{"key": "a", "hook": "alerts", "config": {}}]})["tiles"]["a"]["data"]
    assert bell() is None
    _queue_two(server)
    assert bell()["value"] == 2


# ---------------------------------------------------------------------------- import, transfers, plan actions


def test_import_reports_counts_and_a_second_run_is_a_duplicate(server):
    data = base64.b64encode((STATEMENTS / "statement_signed.csv").read_bytes()).decode()
    first = ok(server, "POST", "/api/import", {"files": [{"name": "s.csv", "data": data, "account": "a_everyday"}]})
    assert first["files"][0]["status"] == "ok"
    again = ok(server, "POST", "/api/import", {"files": [{"name": "s2.csv", "data": data, "account": "a_everyday"}]})
    assert again["files"][0]["status"] == "already_imported"


def test_a_failed_import_is_named_not_silent(server):
    junk = base64.b64encode(b"\x00\x01 not a statement").decode()
    out = ok(server, "POST", "/api/import", {"files": [{"name": "bad.pdf", "data": junk}]})
    assert out["files"][0]["status"] == "error" and out["files"][0]["error"]
    history = ok(server, "GET", "/api/e/imports")["rows"]
    assert any(r["status"] == "error" for r in history)


def test_a_path_in_an_uploaded_name_cannot_escape_the_inbox(server, tmp_path):
    data = base64.b64encode(b"Date,Description,Amount\n2026-10-01,X,-1.00\n").decode()
    ok(server, "POST", "/api/import", {"files": [{"name": "../../evil.csv", "data": data}]})
    assert not (tmp_path.parent / "evil.csv").exists()


def test_transfers_are_found_then_filed_only_on_request(server):
    def add(store):
        store.doc.transactions += [
            Transaction(id="x1", date=TODAY, amount=-250.0, description="TO SAVINGS", account="a_everyday", source="demo"),
            Transaction(id="x2", date=TODAY, amount=250.0, description="FROM EVERYDAY", account="a_savings", source="demo")]
        store.version += 1
    server.worker.submit(add, server.app.store).result()
    found = ok(server, "GET", "/api/transfers")["rows"]
    assert [(p["debit_id"], p["credit_id"]) for p in found] == [("x1", "x2")]
    assert ok(server, "GET", "/api/e/transactions/x1")["category"] in (None, "")
    assert ok(server, "POST", "/api/transfers", {"pairs": [{"debit_id": "x1", "credit_id": "x2"}]})["filed"] == 1
    assert ok(server, "GET", "/api/e/transactions/x1")["category"] == "Transfers"
    assert ok(server, "GET", "/api/transfers")["rows"] == []


def test_settle_up_marks_a_persons_shares_paid(server):
    roster = lambda: ok(server, "POST", "/api/tiles", {"tiles": [{"key": "p", "hook": "people_roster", "config": {}}]})["tiles"]["p"]["data"]
    assert roster()["value"] > 0
    ok(server, "POST", "/api/people/p_sam/settle")
    sam = next(r for r in roster()["rows"] if r["label"] == "Sam")
    assert sam["value"] == pytest.approx(0.0, abs=0.005)


def test_tracking_an_untracked_charge_adds_a_plan_item(server):
    made = ok(server, "POST", "/api/charges/track", {"name": "Netflix", "average": 22.99, "interval_days": 30, "ids": []})
    assert made["recurrence"] == {"rrule": "FREQ=MONTHLY"} and made["subscription"] is True
    assert any(i["name"] == "Netflix" for i in ok(server, "GET", "/api/e/items")["rows"])


# ---------------------------------------------------------------------------- transactions, search, chat


def test_transactions_sort_filter_and_page(server):
    page = ok(server, "GET", "/api/transactions?limit=5&sort=amount&dir=asc")
    assert page["total"] == 12 and len(page["rows"]) == 5
    assert page["rows"][0]["amount"] == min(r["amount"] for r in page["rows"])
    assert ok(server, "GET", "/api/transactions?uncategorised=true")["total"] == 2
    assert ok(server, "GET", "/api/transactions?q=woolworths")["total"] == 1
    money_in = ok(server, "GET", "/api/transactions?type=in&limit=50")
    assert money_in["total"] and all(r["amount"] > 0 for r in money_in["rows"])
    money_out = ok(server, "GET", "/api/transactions?type=out&limit=50")
    assert money_out["total"] and all(r["amount"] < 0 for r in money_out["rows"])


def test_a_category_change_goes_through_review_and_search_finds_it(server):
    ok(server, "PUT", "/api/e/transactions/t_4", {"category": "Cafes"})
    assert ok(server, "GET", "/api/e/transactions/t_4")["category"] == "Cafes"
    hits = ok(server, "GET", "/api/search?q=rent")["rows"]
    assert any(h["kind"] == "item" for h in hits)


def test_chat_without_a_provider_says_what_settings_needs(server):
    status, payload = call(server, "POST", "/api/chat", {"message": "hello"})
    assert status == 503 and "provider" in payload["error"].lower()
    assert call(server, "POST", "/api/chat", {"message": " "})[0] == 400
    assert ok(server, "GET", "/api/chat")["messages"] == []


def test_period_stepping_uses_the_engines_own_labels(server):
    prev = ok(server, "GET", "/api/period?lens=month&anchor=2026-10-07&step=-1")
    assert prev["label"] == "September 2026" and prev["anchor"] == "2026-09-01"


def test_revisions_can_be_taken_and_the_export_is_idempotent(server):
    ok(server, "POST", "/api/revisions", {"reason": "manual"})
    assert ok(server, "GET", "/api/revisions")["rows"]
    first = ok(server, "POST", "/api/export")["files"]
    assert first == ok(server, "POST", "/api/export")["files"]


# ---------------------------------------------------------------------------- the socket


def _serve(server):
    t = threading.Thread(target=server.httpd.serve_forever, daemon=True)
    t.start()
    return f"http://127.0.0.1:{server.port}", t


def test_static_files_are_served_with_an_spa_fallback_and_no_traversal(server, tmp_path):
    static = tmp_path / "static"
    (static / "assets").mkdir(parents=True)
    (static / "index.html").write_text("<!doctype html><title>shell</title>")
    (static / "assets" / "app.js").write_text("console.log(1)")
    (tmp_path / "secret.txt").write_text("nope")
    server.static_dir = static
    base, thread = _serve(server)
    try:
        assert b"shell" in urllib.request.urlopen(base + "/").read()
        assert b"shell" in urllib.request.urlopen(base + "/some/route").read()
        resp = urllib.request.urlopen(base + "/assets/app.js")
        assert "immutable" in resp.headers["Cache-Control"]
        assert b"nope" not in urllib.request.urlopen(base + "/..%2fsecret.txt").read()
    finally:
        server.httpd.shutdown()
        thread.join(timeout=3)


def test_a_cross_origin_page_cannot_write_to_the_loopback_server(server):
    base, thread = _serve(server)
    try:
        req = urllib.request.Request(base + "/api/revisions", data=b"{}", method="POST",
                                     headers={"Origin": "https://evil.example", "Content-Type": "application/json",
                                              "X-GridFinance-Token": server.token})
        with pytest.raises(urllib.error.HTTPError) as caught:
            urllib.request.urlopen(req)
        assert caught.value.code == 403
        same = urllib.request.Request(base + "/api/bootstrap", headers={"Origin": "http://localhost:5173",
                                                                        "X-GridFinance-Token": server.token})
        assert urllib.request.urlopen(same).status == 200
    finally:
        server.httpd.shutdown()
        thread.join(timeout=3)


def test_the_api_needs_the_launch_token(server):
    base, thread = _serve(server)
    try:
        with pytest.raises(urllib.error.HTTPError) as caught:
            urllib.request.urlopen(base + "/api/bootstrap")
        assert caught.value.code == 401
        wrong = urllib.request.Request(base + "/api/bootstrap", headers={"X-GridFinance-Token": "wrong"})
        with pytest.raises(urllib.error.HTTPError) as caught:
            urllib.request.urlopen(wrong)
        assert caught.value.code == 401
        right = urllib.request.Request(base + "/api/bootstrap", headers={"X-GridFinance-Token": server.token})
        assert urllib.request.urlopen(right).status == 200
    finally:
        server.httpd.shutdown()
        thread.join(timeout=3)


def test_it_refuses_to_bind_beyond_loopback(tmp_path):
    with pytest.raises(ValueError):
        webapp.Server(tmp_path, host="0.0.0.0", port=0)


# ---------------------------------------------------------------------------- chat, classify, migration


class FakeProvider:
    name = "fake"

    def __init__(self, turns, classifications=None):
        self.turns = list(turns)
        self.classifications = classifications or []

    def complete(self, *, system, messages, tools=None, max_tokens=8192):
        self.last_tools = tools
        return self.turns.pop(0)

    def classify(self, transactions, categories):
        return list(self.classifications)


@pytest.fixture
def with_provider(monkeypatch):
    def install(provider):
        monkeypatch.setattr(webapp.factory, "get_provider", lambda store, secrets: provider)
    return install


def test_chat_round_trip_stores_tool_rounds_and_thinking(server, with_provider):
    from finance_tool.llm.base import AssistantTurn, ToolCall
    with_provider(FakeProvider([
        AssistantTurn("", tool_calls=[ToolCall("c1", "get_finance_context", {})], thinking="look first"),
        AssistantTurn("You have **two** accounts.", thinking="done"),
    ]))
    hist = ok(server, "POST", "/api/chat", {"message": "how many accounts?", "context": "Tiles in view: hero_pl"})
    roles = [m["role"] for m in hist["messages"]]
    assert roles == ["user", "assistant", "tool", "assistant"]
    first, tool, last = hist["messages"][1], hist["messages"][2], hist["messages"][3]
    assert first["tool_calls"][0]["name"] == "get_finance_context"
    assert tool["tool_calls"][0]["tool_call_id"] == "c1", "the UI pairs a result to its call by this id"
    assert last["content"] == "You have **two** accounts." and last["thinking"] == "done"
    assert ok(server, "GET", "/api/chat?limit=2")["total"] == 4
    ok(server, "DELETE", "/api/chat")
    assert ok(server, "GET", "/api/chat")["messages"] == []


def test_tools_can_be_switched_off_and_are_not_offered_to_the_model(server, with_provider):
    from finance_tool.llm.base import AssistantTurn
    provider = FakeProvider([AssistantTurn("hi")])
    with_provider(provider)
    tools = ok(server, "GET", "/api/ai/tools")["tools"]
    assert any(t["name"] == "query_sql" and t["on"] for t in tools)
    ok(server, "PATCH", "/api/settings", {"ai_tools_off": ["query_sql"]})
    ok(server, "POST", "/api/chat", {"message": "hi"})
    assert "query_sql" not in [t.name for t in provider.last_tools]
    assert "query_sql" in [t["name"] for t in ok(server, "GET", "/api/ai/tools")["tools"] if not t["on"]]


def test_chat_messages_can_be_deleted_and_truncated(server, with_provider):
    from finance_tool.llm.base import AssistantTurn
    with_provider(FakeProvider([AssistantTurn("Hello.")]))
    history = ok(server, "POST", "/api/chat", {"message": "hi"})
    ids = [m["id"] for m in history["messages"]]
    assert len(ids) >= 2
    after = ok(server, "DELETE", f"/api/chat/{ids[-1]}")
    assert len(after["messages"]) == len(ids) - 1
    assert ok(server, "POST", "/api/chat/truncate", {"from": ids[0]})["messages"] == []


def test_a_description_can_ask_the_assistant_for_a_category(server, with_provider):
    from finance_tool.llm.base import Classification
    with_provider(FakeProvider([], classifications=[Classification(0, "Cafes", 0.2)]))
    ok(server, "POST", "/api/classify")
    rows = ok(server, "GET", "/api/review")["rows"]
    assert rows
    with_provider(FakeProvider([], classifications=[Classification(0, "Groceries", 0.9, "from the note")]))
    result = ok(server, "POST", f"/api/review/{rows[0]['id']}/suggest", {"note": "weekly shop"})
    assert result["category"] == "Groceries" and result["confidence"] == 0.9


def test_a_write_tool_is_refused_with_the_switch_off_and_audited_when_on(server, with_provider):
    from finance_tool.llm.base import AssistantTurn, ToolCall
    call_set = lambda: AssistantTurn("", tool_calls=[ToolCall("w1", "set_category", {"transaction_id": "t_4", "category": "Cafes"})])
    ok(server, "PATCH", "/api/settings", {"ai_writes": False})
    with_provider(FakeProvider([call_set(), AssistantTurn("Refused.")]))
    ok(server, "POST", "/api/chat", {"message": "categorise t_4"})
    assert not ok(server, "GET", "/api/e/transactions/t_4")["category"]

    ok(server, "PATCH", "/api/settings", {"ai_writes": True, "ai_confirm": False})
    with_provider(FakeProvider([call_set(), AssistantTurn("Done.")]))
    ok(server, "POST", "/api/chat", {"message": "categorise t_4"})
    assert ok(server, "GET", "/api/e/transactions/t_4")["category"] == "Cafes"
    assert any(e["actor"] == "ai" for e in ok(server, "GET", "/api/audit")["rows"])


def test_a_provider_failure_is_a_502_and_keeps_the_conversation_usable(server, with_provider):
    from finance_tool.llm.base import LLMError

    class Broken(FakeProvider):
        def complete(self, **kw):
            raise LLMError("rate limited")

    with_provider(Broken([]))
    status, payload = call(server, "POST", "/api/chat", {"message": "hi"})
    assert status == 502 and "rate limited" in payload["error"]


def test_classify_pending_queues_low_confidence_rows_for_pending(server, with_provider):
    from finance_tool.llm.base import Classification
    with_provider(FakeProvider([], classifications=[Classification(0, "Cafes", 0.2), Classification(1, "Cafes", 0.99)]))
    out = ok(server, "POST", "/api/classify")
    assert out["ai"] + out["queued"] >= 1
    assert ok(server, "GET", "/api/review")["open"] >= 1 or out["ai"] >= 1


def test_classify_without_a_provider_says_what_settings_needs(server):
    status, payload = call(server, "POST", "/api/classify")
    assert status == 503 and payload["error"]


def test_migration_dry_run_then_real_run_from_an_afm_database(tmp_path, monkeypatch):
    from test_migrate_afm import _afm_db
    monkeypatch.setenv("GRIDFINANCE_MIGRATE_DIR", str(tmp_path))
    source = _afm_db(tmp_path / "afm")
    dest = tmp_path / "gf"
    srv = webapp.Server(dest, port=0, today=TODAY)
    try:
        ok(srv, "POST", "/api/pin", {"pin": "12345678"})
        dry = ok(srv, "POST", "/api/migrate", {"path": str(source), "dry_run": True})
        assert dry["balanced"] and "dry run" in dry["text"]
        assert ok(srv, "GET", "/api/bootstrap")["has_data"] is False, "a dry run writes nothing"
        # A real migration replaces the store, so it needs the PIN again.
        assert call(srv, "POST", "/api/migrate",
                    {"path": str(source), "dry_run": False})[0] == 403
        real = ok(srv, "POST", "/api/migrate",
                  {"path": str(source), "dry_run": False, "pin": "12345678"})
        assert real["balanced"]
        after = ok(srv, "GET", "/api/bootstrap")
        assert after["has_data"] is True and after["canvases"], "the store reopens and keeps a Dashboard"
        status, payload = call(srv, "POST", "/api/migrate", {"path": str(tmp_path / "missing.db"), "dry_run": True})
        # A migration error no longer echoes internals; the UI gets a stable message and
        # the path/SQLite detail goes to the log (R-09).
        assert status == 400 and "migration could not be completed" in payload["error"].lower()
        assert str(tmp_path) not in payload["error"]
    finally:
        srv.close()


def test_clearing_a_category_is_a_real_edit_so_undo_can_restore_uncategorised(server):
    ok(server, "PUT", "/api/e/transactions/t_4", {"category": "Cafes"})
    assert ok(server, "GET", "/api/e/transactions/t_4")["category"] == "Cafes"
    ok(server, "PUT", "/api/e/transactions/t_4", {"category": ""})
    cleared = ok(server, "GET", "/api/e/transactions/t_4")
    assert not cleared["category"] and cleared["category_source"] == ""


def test_a_deleted_entity_can_be_restored_with_its_id_and_an_edit_can_be_put_back(server):
    before = ok(server, "GET", "/api/e/people/p_sam")
    ok(server, "PUT", "/api/e/people/p_sam", {"name": "Samantha"})
    ok(server, "PUT", "/api/e/people/p_sam", before)                      # Undo of an edit
    assert ok(server, "GET", "/api/e/people/p_sam")["name"] == "Sam"
    ok(server, "DELETE", "/api/e/people/p_sam")
    assert call(server, "GET", "/api/e/people/p_sam")[0] == 404
    ok(server, "POST", "/api/e/people", before)                           # Undo of a delete
    assert ok(server, "GET", "/api/e/people/p_sam")["name"] == "Sam"


def test_hero_reports_each_accounts_net_for_the_period(server):
    data = ok(server, "POST", "/api/tiles", {"tiles": [{"key": "h", "hook": "hero_pl", "config": {}}]})["tiles"]["h"]["data"]
    accounts = data["extra"]["accounts"]
    assert {a["id"] for a in accounts} == {"a_everyday"}
    assert accounts[0]["name"] == "Everyday" and accounts[0]["net"] < 0


def test_a_bill_can_be_created_through_the_items_route(server):
    created = ok(server, "POST", "/api/e/items", {
        "name": "Internet", "type": "expense", "amount": 79,
        "start": "2026-10-05", "recurrence": {"rrule": "FREQ=MONTHLY;BYMONTHDAY=5"},
        "category": "Utilities", "subscription": True,
    })
    assert created["id"]
    stored = ok(server, "GET", f"/api/e/items/{created['id']}")
    assert stored["name"] == "Internet"
    assert stored["recurrence"] == {"rrule": "FREQ=MONTHLY;BYMONTHDAY=5"}


def test_an_empty_final_answer_is_stored_as_a_visible_fallback(server, with_provider):
    from finance_tool.llm.base import AssistantTurn, ToolCall
    with_provider(FakeProvider([
        AssistantTurn("", tool_calls=[ToolCall("c1", "get_finance_context", {})]),
        AssistantTurn(""),
    ]))
    history = ok(server, "POST", "/api/chat", {"message": "anything"})
    last = history["messages"][-1]
    assert last["role"] == "assistant"
    assert last["content"].strip(), "the tile never ends on an empty assistant row"


def test_ask_first_queues_a_write_until_the_user_approves_it(server, with_provider):
    from finance_tool.llm.base import AssistantTurn, ToolCall
    ok(server, "PATCH", "/api/settings", {"ai_writes": True, "ai_confirm": True})
    with_provider(FakeProvider([
        AssistantTurn("", tool_calls=[ToolCall("w1", "set_category", {"transaction_id": "t_4", "category": "Cafes"})]),
        AssistantTurn("I have proposed Cafes; please approve."),
    ]))
    ok(server, "POST", "/api/chat", {"message": "categorise t_4"})
    assert not ok(server, "GET", "/api/e/transactions/t_4")["category"], "nothing is written before approval"
    proposals = ok(server, "GET", "/api/bootstrap")["ai"]["proposals"]
    assert [p["tool"] for p in proposals] == ["set_category"]

    approved = ok(server, "POST", f"/api/proposals/{proposals[0]['id']}/approve")
    assert ok(server, "GET", "/api/e/transactions/t_4")["category"] == "Cafes"
    assert ok(server, "GET", "/api/bootstrap")["ai"]["proposals"] == []
    assert call(server, "POST", f"/api/proposals/{proposals[0]['id']}/approve")[0] == 404

    ok(server, "POST", "/api/proposals/undo", {"id": approved["undo_id"]})
    assert not ok(server, "GET", "/api/e/transactions/t_4")["category"], "Undo puts the row back"


def test_a_rejected_proposal_writes_nothing_and_is_audited(server, with_provider):
    from finance_tool.llm.base import AssistantTurn, ToolCall
    ok(server, "PATCH", "/api/settings", {"ai_writes": True, "ai_confirm": True})
    with_provider(FakeProvider([
        AssistantTurn("", tool_calls=[ToolCall("w1", "set_category", {"transaction_id": "t_5", "category": "Cafes"})]),
        AssistantTurn("Proposed."),
    ]))
    ok(server, "POST", "/api/chat", {"message": "categorise t_5"})
    pid = ok(server, "GET", "/api/bootstrap")["ai"]["proposals"][0]["id"]
    ok(server, "POST", f"/api/proposals/{pid}/reject")
    assert not ok(server, "GET", "/api/e/transactions/t_5")["category"]
    assert any(e["action"] == "reject_ai_change" for e in ok(server, "GET", "/api/audit")["rows"])


def test_upload_names_are_safe_on_windows(tmp_path):
    assert webapp._safe_upload_name(r"..\..\evil.csv") == "evil.csv"
    assert webapp._safe_upload_name("CON") == "upload-CON"
    assert webapp._safe_upload_name('bad<>:"|?*.csv') == "bad.csv"
    assert webapp._safe_upload_name("   ") == "statement"


def test_a_revision_reason_cannot_escape_backups(server, tmp_path):
    ok(server, "POST", "/api/revisions", {"reason": r"..\..\evil"})
    files = list((tmp_path / "backups").glob("*.db"))
    assert files
    assert all(".." not in f.name for f in files)


def test_a_second_server_cannot_bind_over_a_live_listener_and_a_restart_can(tmp_path):
    import socket
    with socket.socket() as listener:
        # Like http.server, which is what a stale instance of this app would be.
        listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        listener.bind(("127.0.0.1", 0))
        listener.listen()
        with pytest.raises(OSError):
            webapp.Server(tmp_path, port=listener.getsockname()[1])
    first = webapp.Server(tmp_path, port=0)
    port = first.port
    threading.Thread(target=first.httpd.serve_forever, daemon=True).start()
    urllib.request.urlopen(f"http://127.0.0.1:{port}/", timeout=5).read()
    first.httpd.shutdown()
    first.close()
    webapp.Server(tmp_path, port=port).close()


def test_viewing_a_fresh_store_writes_no_notes_and_no_audit_entries(tmp_path):
    """Opening the dashboard (bootstrap, every tile, the notepad's list) must not write user data."""
    srv = webapp.Server(tmp_path, port=0, today=date(2026, 10, 7))
    try:
        boot = ok(srv, "GET", "/api/bootstrap")
        tiles = [{"key": h, "hook": h, "config": {}} for h in boot["hooks"]]
        ok(srv, "POST", "/api/tiles", {"tiles": tiles})
        assert ok(srv, "GET", "/api/e/notes")["rows"] == []
        assert ok(srv, "GET", "/api/audit")["rows"] == []
    finally:
        srv.close()


def test_an_auto_change_is_listed_and_can_be_undone(server, with_provider):
    from finance_tool.llm.base import AssistantTurn, ToolCall
    ok(server, "PATCH", "/api/settings", {"ai_writes": True, "ai_confirm": False})
    with_provider(FakeProvider([
        AssistantTurn("", tool_calls=[ToolCall("g1", "save_goal", {"name": "Japan", "target": 5000})]),
        AssistantTurn("Done."),
    ]))
    history = ok(server, "POST", "/api/chat", {"message": "goal please"})
    assert history["messages"][1]["tool_calls"][0]["label"].startswith("Goal “Japan”")
    change = ok(server, "GET", "/api/ai/changes")["changes"][0]
    assert change["call_id"] == "g1" and change["label"] == "New goal “Japan”: target $5,000.00"
    ok(server, "POST", "/api/proposals/undo", {"id": change["id"]})
    assert not [g for g in ok(server, "GET", "/api/e/goals")["rows"] if g["name"] == "Japan"]
    assert ok(server, "GET", "/api/ai/changes")["changes"] == []


def test_a_profile_addition_can_be_undone(server, with_provider):
    from finance_tool.llm.base import AssistantTurn, ToolCall
    ok(server, "PATCH", "/api/settings", {"ai_writes": True, "ai_confirm": False})
    profile = server.app.data_dir / "profile.md"
    before = profile.read_text(encoding="utf-8") if profile.exists() else None
    with_provider(FakeProvider([
        AssistantTurn("", tool_calls=[ToolCall("p1", "append_to_profile", {"text": "Saving for a house"})]),
        AssistantTurn("Noted."),
    ]))
    ok(server, "POST", "/api/chat", {"message": "remember this"})
    # Ledger-independent writes may still wait for approval; approve if so.
    for waiting in server.app.store.doc.proposals[:]:
        ok(server, "POST", f"/api/proposals/{waiting.id}/approve")
    assert "Saving for a house" in profile.read_text(encoding="utf-8")
    change = ok(server, "GET", "/api/ai/changes")["changes"][0]
    ok(server, "POST", "/api/proposals/undo", {"id": change["id"]})
    after = profile.read_text(encoding="utf-8") if profile.exists() else None
    assert after == before


def test_an_odd_profile_encoding_does_not_block_an_approval(server, with_provider):
    from finance_tool.llm.base import AssistantTurn, ToolCall
    ok(server, "PATCH", "/api/settings", {"ai_writes": True, "ai_confirm": True})
    with_provider(FakeProvider([
        AssistantTurn("", tool_calls=[ToolCall("g1", "save_goal", {"name": "Japan", "target": 5})]),
        AssistantTurn("Waiting."),
    ]))
    ok(server, "POST", "/api/chat", {"message": "goal"})
    (server.app.data_dir / "profile.md").write_bytes(b"caf\xe9 notes")
    waiting = server.app.store.doc.proposals[0]
    ok(server, "POST", f"/api/proposals/{waiting.id}/approve")
    assert ok(server, "GET", "/api/ai/overview")


def test_a_price_change_keeps_the_bill_linked_and_can_be_undone(server, with_provider):
    from finance_tool.llm.base import AssistantTurn, ToolCall
    ok(server, "PATCH", "/api/settings", {"ai_writes": True, "ai_confirm": False})

    def state():
        items = {i.id: (i.amount, i.start, i.end) for i in server.app.store.doc.items}
        return items, [list(g.linked_def_ids) for g in server.app.store.doc.goals]

    before = state()
    with_provider(FakeProvider([
        AssistantTurn("", tool_calls=[ToolCall("u1", "update_bill", {"item_id": "d_save", "amount": 500})]),
        AssistantTurn("Done."),
    ]))
    ok(server, "POST", "/api/chat", {"message": "I now save 500"})
    for waiting in server.app.store.doc.proposals[:]:
        ok(server, "POST", f"/api/proposals/{waiting.id}/approve")
    items, links = state()
    assert items["d_save"][0] == 500 and len(items) == len(before[0]) + 1
    assert any(len(linked) == 2 for linked in links)
    ok(server, "POST", "/api/proposals/undo", {"id": ok(server, "GET", "/api/ai/changes")["changes"][0]["id"]})
    assert state() == before


def test_a_waiting_change_says_what_it_will_do(server, with_provider):
    from finance_tool.llm.base import AssistantTurn, ToolCall
    ok(server, "PATCH", "/api/settings", {"ai_writes": True, "ai_confirm": True})
    with_provider(FakeProvider([
        AssistantTurn("", tool_calls=[ToolCall("g1", "save_goal", {"name": "Japan", "target": 5000})]),
        AssistantTurn("Waiting."),
    ]))
    ok(server, "POST", "/api/chat", {"message": "goal please"})
    proposal = ok(server, "GET", "/api/bootstrap")["ai"]["proposals"][0]
    assert proposal["summary"] == "New goal “Japan”: target $5,000.00"


def test_overview_counts_what_needs_attention_and_stop_is_harmless_when_idle(server):
    out = ok(server, "GET", "/api/ai/overview")
    assert out["transactions"] > 0 and out["accounts"] > 0 and out["due"]["count"] >= 0
    assert out["spent"] >= 0 and out["since"] and out["profile"] is False
    assert ok(server, "POST", "/api/chat/stop") == {"ok": True}
