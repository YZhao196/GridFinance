"""The loopback JSON API for an external personal assistant (§24)."""

import json
from datetime import date

import pytest

from finance_tool import assistant_api as bridge
from finance_tool.httpapi import hash_pin
from finance_tool.llm.base import AssistantTurn
from finance_tool.store.entities import Account, Settings, StoreDocument, Transaction
from finance_tool.store.store import Store

TODAY = date(2026, 11, 1)
PIN = "12345678"


class FakeProvider:
    name = "fake"

    def __init__(self, reply="You spent $42.00."):
        self.reply = reply

    def complete(self, *, system, messages, tools=None, max_tokens=8192):
        return AssistantTurn(self.reply)

    def classify(self, transactions, categories):
        return []


def _store(tmp_path, **settings):
    store = Store(data_dir=tmp_path, doc=StoreDocument(
        accounts=[Account(id="a_1", name="Everyday", kind="transaction",
                          balance=100.0, currency="AUD")],
        transactions=[Transaction(id="t1", date=date(2026, 10, 1), amount=-42.0,
                                  description="COLES", account="a_1",
                                  category="Groceries")],
    ), settings=Settings(**settings))
    store.save()
    store.close()


def _api(tmp_path, *, provider=True, pin=PIN):
    resolver = (lambda store, secrets: FakeProvider()) if provider else None
    return bridge.Api(data_dir=tmp_path, pin_hash=hash_pin(PIN) if pin else None,
                      provider_resolver=resolver, today=TODAY)


def test_health_is_open_and_the_rest_needs_the_pin(tmp_path):
    _store(tmp_path)
    api = _api(tmp_path)

    assert api.get("/health", {}) == (200, {"status": "ok"})
    with pytest.raises(bridge.ApiError) as caught:
        api.get("/context", {})
    assert caught.value.status == 401
    with pytest.raises(bridge.ApiError) as caught:
        api.get("/context", {"X-PIN": "99999999"})
    assert caught.value.status == 401


def test_without_a_configured_pin_protected_routes_refuse(tmp_path):
    _store(tmp_path)
    api = _api(tmp_path, pin=None)

    with pytest.raises(bridge.ApiError) as caught:
        api.get("/context", {})

    assert caught.value.status == 503
    assert "PIN" in caught.value.message


def test_context_hooks_and_tiles_are_readable(tmp_path):
    _store(tmp_path)
    api = _api(tmp_path)
    headers = {"Authorization": f"Bearer {PIN}"}

    status, context = api.get("/context", headers)
    status_hooks, hooks = api.get("/hooks", headers)
    status_tile, tile = api.get("/tiles/notepad?lens=month&anchor=2026-10-15",
                                headers)

    assert status == 200 and "Accounts:" in context["context"]
    assert status_hooks == 200 and "notepad" in hooks["hooks"]
    assert status_tile == 200 and tile["hook"] == "notepad"
    with pytest.raises(bridge.ApiError) as caught:
        api.get("/tiles/not_a_hook", headers)
    assert caught.value.status == 404


def test_models_endpoint_reports_ollama_models(tmp_path, monkeypatch):
    _store(tmp_path, ai_provider="ollama", ai_model="llama3.1")
    monkeypatch.setattr(bridge.factory, "list_models",
                        lambda provider, base_url, **_: ["llama3.1:latest"])
    api = _api(tmp_path)

    status, payload = api.get("/models", {"X-PIN": PIN})

    assert status == 200
    assert payload["provider"] == "ollama"
    assert payload["models"] == ["llama3.1:latest"]


def test_query_is_read_only(tmp_path):
    _store(tmp_path)
    api = _api(tmp_path)
    headers = {"X-PIN": PIN}

    status, result = api.post("/query", headers,
                              {"sql": "SELECT COUNT(*) AS n FROM transactions"})
    assert status == 200 and result["rows"][0]["n"] == 1

    with pytest.raises(bridge.ApiError) as caught:
        api.post("/query", headers, {"sql": "DELETE FROM transactions"})
    assert caught.value.status == 400


def test_ask_delegates_to_the_finance_assistant_and_persists(tmp_path):
    _store(tmp_path)
    api = _api(tmp_path)

    status, result = api.post("/ask", {"X-PIN": PIN},
                              {"message": "what did I spend?",
                               "context": "Canvas: Dashboard"})

    assert status == 200 and result["ok"] is True
    assert result["reply"] == "You spent $42.00."

    store = Store.load(tmp_path, create=False)
    try:
        assert [message.role for message in store.doc.messages] == \
            ["user", "assistant"]
    finally:
        store.close()


def test_ask_without_a_provider_says_why(tmp_path):
    _store(tmp_path)
    api = _api(tmp_path, provider=False)

    with pytest.raises(bridge.ApiError) as caught:
        api.post("/ask", {"X-PIN": PIN}, {"message": "hello"})

    assert caught.value.status == 503
    assert "no AI provider" in caught.value.message


def test_ask_requires_a_message(tmp_path):
    _store(tmp_path)
    api = _api(tmp_path)

    with pytest.raises(bridge.ApiError) as caught:
        api.post("/ask", {"X-PIN": PIN}, {"message": "  "})

    assert caught.value.status == 400
