"""A slow network call must not hold the store thread.

Every API request normally runs on one worker thread. The handlers that wait on an AI
provider or a feed run on the request thread instead and visit the store thread only for the
short steps that touch data. Each test stalls the network call, then proves the app still
answers and writes, and that the result is still committed once the call returns.
"""

import threading
import time

import pytest

from finance_tool import webapp
from finance_tool.demo import TODAY, demo_store
from finance_tool.engine import feeds, sync
from finance_tool.llm.base import AssistantTurn, Classification, ToolCall

FAST = 2.0   # seconds; the stall below is far longer than this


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


class Gate:
    """Blocks the network call until the test lets it go."""

    def __init__(self):
        self.entered = threading.Event()
        self.release = threading.Event()

    def wait(self):
        self.entered.set()
        assert self.release.wait(30), "the test never released the stalled call"


def open_gate():
    gate = Gate()
    gate.release.set()
    return gate


def in_thread(fn):
    out = {}
    thread = threading.Thread(target=lambda: out.update(result=fn()), daemon=True)
    thread.start()
    return thread, out


def assert_app_stays_responsive(srv, gate, name):
    assert gate.entered.wait(10), "the handler never reached the network call"
    started = time.monotonic()
    ok(srv, "GET", "/api/bootstrap")
    ok(srv, "POST", "/api/e/people", {"name": name})
    assert time.monotonic() - started < FAST


class StallingProvider:
    name = "fake"

    def __init__(self, gate, turns=(), classifications=()):
        self.gate, self.turns = gate, list(turns)
        self.classifications = list(classifications)

    def complete(self, *, system, messages, tools=None, max_tokens=8192):
        self.gate.wait()
        return self.turns.pop(0)

    def classify(self, transactions, categories):
        self.gate.wait()
        return list(self.classifications)


def use(monkeypatch, provider):
    monkeypatch.setattr(webapp.factory, "get_provider", lambda store, secrets: provider)


def test_a_stalled_chat_does_not_block_reads_or_writes_and_still_persists(server, monkeypatch):
    gate = Gate()
    use(monkeypatch, StallingProvider(gate, [AssistantTurn("Hello there.")]))
    thread, out = in_thread(lambda: call(server, "POST", "/api/chat", {"message": "hi"}))
    assert_app_stays_responsive(server, gate, "During Chat")
    gate.release.set()
    thread.join(10)
    status, payload = out["result"]
    assert status == 200 and payload["messages"][-1]["content"] == "Hello there."
    assert [m["role"] for m in ok(server, "GET", "/api/chat")["messages"]] == ["user", "assistant"]
    names = [p["name"] for p in ok(server, "GET", "/api/e/people")["rows"]]
    assert "During Chat" in names, "the concurrent edit survived the chat's save"


def test_a_proposal_made_by_a_split_chat_can_still_be_approved(server, monkeypatch):
    ok(server, "PATCH", "/api/settings", {"ai_writes": True, "ai_confirm": True})
    gate = Gate()
    use(monkeypatch, StallingProvider(gate, [
        AssistantTurn("", tool_calls=[ToolCall("w1", "set_category",
                                               {"transaction_id": "t_4", "category": "Cafes"})]),
        AssistantTurn("Proposed Cafes."),
    ]))
    thread, out = in_thread(lambda: call(server, "POST", "/api/chat", {"message": "do t_4"}))
    assert_app_stays_responsive(server, gate, "During Proposal")
    gate.release.set()
    thread.join(10)
    assert out["result"][0] == 200
    assert not ok(server, "GET", "/api/e/transactions/t_4")["category"]
    proposal = ok(server, "GET", "/api/bootstrap")["ai"]["proposals"][0]
    ok(server, "POST", f"/api/proposals/{proposal['id']}/approve")
    assert ok(server, "GET", "/api/e/transactions/t_4")["category"] == "Cafes"


def test_a_stalled_classify_run_does_not_block_and_skips_rows_answered_meanwhile(
        server, monkeypatch):
    uncategorised = ok(server, "GET", "/api/transactions?uncategorised=true")["rows"]
    mine, other = uncategorised[0]["id"], uncategorised[1]["id"]
    gate = Gate()
    use(monkeypatch, StallingProvider(gate, classifications=[
        Classification(0, "Cafes", 0.99), Classification(1, "Cafes", 0.99)]))
    thread, out = in_thread(lambda: call(server, "POST", "/api/classify"))
    assert_app_stays_responsive(server, gate, "During Classify")
    ok(server, "PUT", f"/api/e/transactions/{mine}", {"category": "Groceries"})
    gate.release.set()
    thread.join(10)
    assert out["result"][0] == 200
    assert ok(server, "GET", f"/api/e/transactions/{mine}")["category"] == "Groceries", \
        "an answer the user gave while the model was thinking is not overwritten"
    assert ok(server, "GET", f"/api/e/transactions/{other}")["category"] == "Cafes"


def test_a_stalled_review_suggestion_does_not_block(server, monkeypatch):
    use(monkeypatch, StallingProvider(open_gate(), classifications=[Classification(0, "Cafes", 0.2)]))
    ok(server, "POST", "/api/classify")
    item = ok(server, "GET", "/api/review")["rows"][0]
    gate = Gate()
    use(monkeypatch, StallingProvider(gate, classifications=[Classification(0, "Cafes", 0.9, "r")]))
    thread, out = in_thread(lambda: call(
        server, "POST", f"/api/review/{item['id']}/suggest", {"note": "coffee"}))
    assert_app_stays_responsive(server, gate, "During Suggest")
    gate.release.set()
    thread.join(10)
    assert out["result"][0] == 200 and out["result"][1]["category"] == "Cafes"


def test_stalled_model_list_and_key_test_do_not_block(server, monkeypatch):
    gate = Gate()
    ok(server, "PATCH", "/api/settings", {"ai_provider": "ollama"})
    monkeypatch.setattr(webapp.factory, "list_models",
                        lambda *a, **k: (gate.wait(), ["m1"])[1])
    thread, out = in_thread(lambda: call(server, "GET", "/api/ai/models"))
    assert_app_stays_responsive(server, gate, "During Models")
    gate.release.set()
    thread.join(10)
    assert out["result"] == (200, {"provider": "ollama", "model": "llama3.1",
                                   "models": ["m1"]}) or out["result"][1]["models"] == ["m1"]

    gate2 = Gate()
    monkeypatch.setattr(webapp.factory, "test_key", lambda *a, **k: (gate2.wait(), (True, "fine"))[1])
    thread, out = in_thread(lambda: call(server, "POST", "/api/ai/test", {"provider": "ollama"}))
    assert_app_stays_responsive(server, gate2, "During Test")
    gate2.release.set()
    thread.join(10)
    assert out["result"] == (200, {"ok": True, "text": "fine"})


def test_a_stalled_feed_does_not_block_and_the_sync_still_commits(server, monkeypatch):
    ok(server, "PUT", "/api/secrets/feed_redbark", {"value": "test-key"})
    ok(server, "PATCH", "/api/settings", {"enable_bank_sync": True})
    gate = Gate()

    def stalled(key, **kwargs):
        gate.wait()
        return feeds.FetchResult(provider="redbark")

    monkeypatch.setattr(feeds, "fetch_redbark", stalled)
    thread, out = in_thread(lambda: call(server, "POST", "/api/sync"))
    assert_app_stays_responsive(server, gate, "During Sync")
    gate.release.set()
    thread.join(10)
    status, payload = out["result"]
    assert status == 200 and payload["ok"] is True and payload["at"], payload
    assert ok(server, "GET", "/api/bootstrap")["settings"]["feed_last_sync"] == payload["at"]


def test_a_failing_feed_reports_the_same_error_as_before(server, monkeypatch):
    ok(server, "PUT", "/api/secrets/feed_redbark", {"value": "test-key"})
    ok(server, "PATCH", "/api/settings", {"enable_bank_sync": True})

    def down(key, **kwargs):
        raise sync.SyncError("Redbark is down", status=503)

    monkeypatch.setattr(feeds, "fetch_redbark", down)
    status, payload = call(server, "POST", "/api/sync")
    assert status == 200 and payload["ok"] is False and "Redbark is down" in payload["text"]


def test_a_store_reloaded_during_a_slow_call_refuses_the_commit(server, monkeypatch):
    gate = Gate()
    use(monkeypatch, StallingProvider(gate, [AssistantTurn("late")]))
    thread, out = in_thread(lambda: call(server, "POST", "/api/chat", {"message": "hi"}))
    assert gate.entered.wait(10)
    server.worker.submit(server.app.reload_store).result()
    gate.release.set()
    thread.join(10)
    status, payload = out["result"]
    assert status == 409 and "reloaded" in payload["error"]
    assert ok(server, "GET", "/api/chat")["messages"] == []
