"""Provider-neutral LLM plumbing, with fake SDKs and no network."""

import json
import sys
import types

import pytest

from finance_tool.llm import base
from finance_tool.llm import factory
from finance_tool.store.entities import Settings, StoreDocument
from finance_tool.store.secrets import Secrets
from finance_tool.store.store import Store


def _store(**settings):
    return Store(doc=StoreDocument(), settings=Settings(**settings), data_dir=None)


def test_the_provider_is_inferred_from_the_key_that_exists():
    store = _store()

    config = factory.resolve(store, Secrets(llm_anthropic="k"))

    assert config["provider"] == "anthropic"
    assert config["model"] == factory.DEFAULT_MODELS["anthropic"]
    assert config["configured"] is True


def test_a_stored_provider_wins_and_ollama_needs_no_key():
    store = _store(ai_provider="ollama", ai_model="llama3.1")

    config = factory.resolve(store, Secrets())

    assert config["provider"] == "ollama"
    assert config["configured"] is True


def test_no_provider_configured_has_a_reason():
    store = _store()

    status = factory.provider_status(store, Secrets())

    assert status["configured"] is False
    assert "Settings" in status["reason"]


def test_a_cloud_provider_without_a_key_is_not_built():
    config = {"provider": "openai", "model": "gpt", "api_key": None, "base_url": ""}
    assert factory.build(config) is None


def test_test_key_refuses_an_unknown_provider():
    ok, detail = factory.test_key("mystery", "model", "key")
    assert ok is False
    assert "Unknown provider" in detail


def test_json_object_tolerates_fences_and_prose_but_rejects_nonsense():
    assert base.json_object('```json\n{"a": 1}\n```') == {"a": 1}
    assert base.json_object('```json {"a": 1}```') == {"a": 1}
    assert base.json_object('Here is the answer: {"a": 1}') == {"a": 1}
    with pytest.raises(base.LLMError):
        base.json_object("not json")


def test_openrouter_without_a_model_asks_for_one():
    store = _store(ai_provider="openrouter")

    status = factory.provider_status(store, Secrets(llm_openrouter="key"))

    assert status["configured"] is False
    assert "Choose a model" in status["reason"]


def test_ollama_test_key_does_not_claim_a_missing_key():
    ok, detail = factory.test_key("ollama", "", "")
    assert ok is False
    assert "Choose a model" in detail


def test_ollama_accepts_a_host_and_adds_the_v1_suffix():
    store = _store(ai_provider="ollama", ai_model="llama3.1",
                   ai_base_url="http://localhost:11434")

    assert factory.resolve(store, Secrets())["base_url"] == \
        "http://localhost:11434/v1"

    store.settings.ai_base_url = "http://localhost:11434/v1/"
    assert factory.resolve(store, Secrets())["base_url"] == \
        "http://localhost:11434/v1"


def test_ollama_models_are_discovered_from_tags():
    payload = json.dumps({"models": [
        {"name": "llama3.1:latest"}, {"name": "qwen2.5:7b"},
    ]}).encode()

    models = factory.list_models("ollama", "http://localhost:11434/v1",
                                 opener=lambda url, headers: payload)

    assert models == ["llama3.1:latest", "qwen2.5:7b"]
    assert factory.list_models("mystery") == []


def test_openai_compatible_models_use_the_key_and_base_url():
    payload = json.dumps({"data": [{"id": "model-b"}, {"id": "model-a"}]}).encode()
    seen = {}

    def opener(url, headers):
        seen.update(url=url, auth=headers.get("Authorization"))
        return payload

    models = factory.list_models("custom", "https://api.example.com/v1",
                                 api_key="k", opener=opener)

    assert models == ["model-a", "model-b"]
    assert seen == {"url": "https://api.example.com/v1/models", "auth": "Bearer k"}


def test_anthropic_models_use_its_own_endpoint_and_headers():
    payload = json.dumps({"data": [{"id": "claude-test"}]}).encode()
    seen = {}

    def opener(url, headers):
        seen.update(url=url, key=headers.get("x-api-key"),
                    version=headers.get("anthropic-version"))
        return payload

    models = factory.list_models("anthropic", api_key="k", opener=opener)

    assert models == ["claude-test"]
    assert seen["url"] == "https://api.anthropic.com/v1/models?limit=100"
    assert seen["key"] == "k"


def test_a_custom_endpoint_needs_a_base_url():
    store = _store(ai_provider="custom", ai_model="model")

    status = factory.provider_status(store, Secrets(llm_custom="k"))
    assert status["configured"] is False
    assert "base URL" in status["reason"]

    store.settings.ai_base_url = "https://api.example.com/v1"
    assert factory.resolve(store, Secrets(llm_custom="k"))["configured"] is True


def test_an_unreachable_ollama_is_a_clear_error():
    def refuse(url, headers):
        raise OSError("connection refused")

    with pytest.raises(base.LLMError, match="Could not reach Ollama at http://localhost:11434"):
        factory.list_models("ollama", "http://localhost:11434", opener=refuse)


def test_a_missing_sdk_is_not_reported_as_configured(monkeypatch):
    monkeypatch.setitem(sys.modules, "anthropic", None)
    config = {"provider": "anthropic", "model": "m", "api_key": "k",
              "base_url": "", "effort": "high"}
    assert factory.build(config) is None


def test_classifications_are_parsed_tolerantly():
    parsed = base.parse_classifications({"classifications": [
        {"index": 0, "category": "Groceries", "confidence": 1.7, "reason": "ok"},
        {"index": "bad", "category": "X", "confidence": 1},
        {"index": 2, "category": "Housing", "confidence": "0.4"},
    ]})

    assert [(item.index, item.category, item.confidence) for item in parsed] == [
        (0, "Groceries", 1.0), (2, "Housing", 0.4)]


# ----------------------------------------------------------- fake Anthropic SDK


def _install_anthropic(monkeypatch, response):
    class Messages:
        def __init__(self):
            self.kwargs = None

        def create(self, **kwargs):
            self.kwargs = kwargs
            return response

    class Client:
        def __init__(self, api_key, **kwargs):
            self.init = dict(kwargs, api_key=api_key)
            self.messages = Messages()

    module = types.ModuleType("anthropic")
    module.Anthropic = Client
    module.APIStatusError = RuntimeError
    module.APIConnectionError = RuntimeError
    monkeypatch.setitem(sys.modules, "anthropic", module)
    return module


class _Block:
    def __init__(self, kind, **kwargs):
        self.type = kind
        for key, value in kwargs.items():
            setattr(self, key, value)


class _Response:
    def __init__(self, content, stop_reason="end_turn"):
        self.content = content
        self.stop_reason = stop_reason


def test_anthropic_complete_captures_text_tools_and_thinking(monkeypatch):
    response = _Response([
        _Block("thinking", thinking="reasoning here"),
        _Block("text", text="Hello"),
        _Block("tool_use", id="call_1", name="search_transactions",
               input={"query": "coles"}),
    ], stop_reason="tool_use")
    _install_anthropic(monkeypatch, response)
    from finance_tool.llm.anthropic_provider import AnthropicProvider

    provider = AnthropicProvider("key", "model")
    turn = provider.complete(system="sys", messages=[base.neutral_user("hi")],
                             tools=[base.ToolSpec("search_transactions", "find", {})])

    assert turn.text == "Hello"
    assert turn.thinking == "reasoning here"
    assert turn.tool_calls[0].name == "search_transactions"
    assert turn.tool_calls[0].arguments == {"query": "coles"}
    kwargs = provider._client.messages.kwargs
    assert kwargs["tools"][0]["name"] == "search_transactions"
    assert kwargs["thinking"]["type"] == "enabled"


def test_an_anthropic_thinking_rejection_falls_back_and_a_retry_failure_is_an_llm_error(
        monkeypatch):
    class StatusError(Exception):
        status_code = 400
        message = "thinking not supported"

    class ConnectionError_(Exception):
        pass

    class Messages:
        def __init__(self):
            self.calls = 0

        def create(self, **kwargs):
            self.calls += 1
            if self.calls == 1:
                raise StatusError()
            raise ConnectionError_("offline")

    class Client:
        def __init__(self, api_key, **kwargs):
            self.init = dict(kwargs, api_key=api_key)
            self.messages = Messages()

    module = types.ModuleType("anthropic")
    module.Anthropic = Client
    module.APIStatusError = StatusError
    module.APIConnectionError = ConnectionError_
    monkeypatch.setitem(sys.modules, "anthropic", module)
    from finance_tool.llm.anthropic_provider import AnthropicProvider

    provider = AnthropicProvider("key", "model", effort="high")
    with pytest.raises(base.LLMError, match="Could not reach"):
        provider.complete(system="sys", messages=[base.neutral_user("hi")])
    assert provider._client.messages.calls == 2


def test_anthropic_classify_reads_json(monkeypatch):
    response = _Response([_Block("text", text=(
        '{"classifications":[{"index":0,"category":"Groceries",'
        '"confidence":0.9,"reason":"coles"}]}'))])
    _install_anthropic(monkeypatch, response)
    from finance_tool.llm.anthropic_provider import AnthropicProvider

    provider = AnthropicProvider("key", "model")
    found = provider.classify([{"description": "COLES", "amount": -10}],
                              ["Groceries"])

    assert found == [base.Classification(0, "Groceries", 0.9, "coles")]


# -------------------------------------------------------------- fake OpenAI SDK


def _install_openai(monkeypatch, message, finish_reason="stop"):
    class Completions:
        def create(self, **kwargs):
            choice = types.SimpleNamespace(message=message, finish_reason=finish_reason)
            return types.SimpleNamespace(choices=[choice])

    class Chat:
        def __init__(self):
            self.completions = Completions()

    class Client:
        def __init__(self, api_key, base_url=None, **kwargs):
            self.chat = Chat()

    module = types.ModuleType("openai")
    module.OpenAI = Client
    module.APIStatusError = RuntimeError
    module.APIConnectionError = RuntimeError
    monkeypatch.setitem(sys.modules, "openai", module)


def test_openai_complete_reads_tool_calls_and_reasoning(monkeypatch):
    call = types.SimpleNamespace(
        id="call_1", function=types.SimpleNamespace(
            name="get_finance_context", arguments="{}"))
    message = types.SimpleNamespace(content="", tool_calls=[call],
                                    reasoning_content="thought")
    _install_openai(monkeypatch, message, finish_reason="tool_calls")
    from finance_tool.llm.openai_provider import OpenAIProvider

    provider = OpenAIProvider("key", "gpt", label="openai")
    turn = provider.complete(system="sys", messages=[base.neutral_user("hi")])

    assert turn.tool_calls[0].name == "get_finance_context"
    assert turn.thinking == "thought"
    assert turn.stop_reason == "tool_calls"

    replayed = provider._messages("sys", [base.neutral_assistant(
        base.AssistantTurn("", tool_calls=[]))])
    assert replayed[1]["content"] == ""      # OpenAI rejects a null content here


def _install_openai_capture(monkeypatch, captured: dict, *, status_error=None):
    class Completions:
        def create(self, **kwargs):
            if status_error is not None:
                raise status_error
            captured.update(kwargs)
            message = types.SimpleNamespace(
                content='{"classifications":[]}', tool_calls=[])
            choice = types.SimpleNamespace(message=message, finish_reason="stop")
            return types.SimpleNamespace(choices=[choice])

    class Chat:
        def __init__(self):
            self.completions = Completions()

    class Client:
        def __init__(self, api_key, base_url=None, **kwargs):
            self.chat = Chat()

    module = types.ModuleType("openai")
    module.OpenAI = Client
    module.APIStatusError = (type(status_error) if status_error is not None
                             else RuntimeError)
    module.APIConnectionError = RuntimeError
    monkeypatch.setitem(sys.modules, "openai", module)


def test_ollama_classification_omits_response_format(monkeypatch):
    captured: dict = {}
    _install_openai_capture(monkeypatch, captured)
    from finance_tool.llm.openai_provider import OpenAIProvider

    provider = OpenAIProvider("ollama", "llama3.1", base_url="http://x/v1",
                              label="ollama")
    provider.classify([{"description": "COLES", "amount": -10}], ["Groceries"])

    assert "response_format" not in captured


def test_ollama_tool_rejection_names_the_model(monkeypatch):
    class StatusError(Exception):
        status_code = 400
        message = "registry.ollama.ai/library/llama3.1 does not support tools"

    _install_openai_capture(monkeypatch, {}, status_error=StatusError())
    from finance_tool.llm.openai_provider import OpenAIProvider

    provider = OpenAIProvider("ollama", "llama3.1", base_url="http://x/v1",
                              label="ollama")
    with pytest.raises(base.LLMError, match="does not support tool calls in Ollama"):
        provider.complete(system="sys", messages=[base.neutral_user("hi")],
                          tools=[base.ToolSpec("x", "x", {})])


# --------------------------------------------- stalls, base_url, bad bodies, key echo


def test_the_sdk_clients_get_short_timeouts_one_retry_and_the_base_url(monkeypatch):
    httpx = types.ModuleType("httpx")
    httpx.Timeout = lambda read, connect=None: ("timeout", read, connect)
    httpx.Client = lambda **kwargs: object()
    monkeypatch.setitem(sys.modules, "httpx", httpx)
    module = _install_anthropic(monkeypatch, None)
    from finance_tool.llm.anthropic_provider import AnthropicProvider

    client = AnthropicProvider("k", "m", base_url="http://127.0.0.1:1")._client
    assert client.init["base_url"] == "http://127.0.0.1:1"
    assert client.init["max_retries"] == 0
    assert client.init["timeout"] == ("timeout", 60, 5)
    built = factory.build({"provider": "anthropic", "model": "m", "api_key": "k",
                           "base_url": "http://127.0.0.1:2"})
    assert built._client.init["base_url"] == "http://127.0.0.1:2"
    assert module  # the fake stayed installed


def test_redact_hides_every_non_empty_secret():
    assert base.redact("a KEY1 b KEY2", "KEY1", "", None, "KEY2") == "a *** b ***"


def test_malformed_provider_answers_are_llm_errors(monkeypatch):
    from finance_tool.llm.anthropic_provider import AnthropicProvider
    from finance_tool.llm.openai_provider import OpenAIProvider

    for bad in ("<html>no</html>", types.SimpleNamespace(choices=[])):
        _install_openai(monkeypatch, None)
        provider = OpenAIProvider("k", "m")
        provider._client.chat.completions.create = lambda **kw: bad
        with pytest.raises(base.LLMError, match="could not read"):
            provider.complete(system="s", messages=[{"role": "user", "content": "x"}])
        with pytest.raises(base.LLMError, match="could not read"):
            provider.classify([{"description": "x"}], ["A"])
    _install_anthropic(monkeypatch, "<html>no</html>")
    provider = AnthropicProvider("k", "m")
    with pytest.raises(base.LLMError, match="could not read"):
        provider.complete(system="s", messages=[{"role": "user", "content": "x"}])
    with pytest.raises(base.LLMError, match="could not read"):
        provider.classify([{"description": "x"}], ["A"])


def test_an_upstream_that_echoes_the_key_never_reaches_the_error_text(monkeypatch):
    from finance_tool.llm.openai_provider import OpenAIProvider

    class Boom(Exception):
        status_code = 401

        def __init__(self):
            super().__init__("bad auth Bearer sk-SECRET123")
            self.message = "bad auth Bearer sk-SECRET123"

    _install_openai(monkeypatch, None)
    sys.modules["openai"].APIStatusError = Boom

    def fail(**kw):
        raise Boom()

    provider = OpenAIProvider("sk-SECRET123", "m")
    provider._client.chat.completions.create = fail
    with pytest.raises(base.LLMError) as caught:
        provider.complete(system="s", messages=[{"role": "user", "content": "x"}])
    assert "sk-SECRET123" not in str(caught.value) and "***" in str(caught.value)
    monkeypatch.setattr(factory, "build", lambda config: types.SimpleNamespace(
        complete=lambda **kw: (_ for _ in ()).throw(RuntimeError("echo sk-SECRET123"))))
    ok, text = factory.test_key("openai", "m", "sk-SECRET123")
    assert not ok and "sk-SECRET123" not in text


def test_the_real_sdk_clients_carry_the_timeout_retry_and_base_url():
    """Fake SDKs prove our call; this proves the real objects accept and keep it."""
    pytest.importorskip("openai")
    pytest.importorskip("anthropic")
    httpx = factory._httpx()  # httpx, or httpx2 under the newest SDK majors
    assert httpx is not None, "the SDKs are installed, so their HTTP library must be found"
    from finance_tool.llm.anthropic_provider import AnthropicProvider
    from finance_tool.llm.openai_provider import OpenAIProvider

    for client, url in ((AnthropicProvider("k", "m", base_url="http://127.0.0.1:1")._client,
                         "http://127.0.0.1:1"),
                        (OpenAIProvider("k", "m", base_url="http://127.0.0.1:2/v1")._client,
                         "http://127.0.0.1:2/v1")):
        assert client.timeout == httpx.Timeout(60, connect=5)
        assert client.max_retries == 0
        assert client._client.follow_redirects is False
        assert str(client.base_url).rstrip("/") == url


def test_an_sdk_without_the_thinking_keyword_still_answers(monkeypatch):
    seen = {}

    class Messages:
        def create(self, *, model, max_tokens, messages, system=None, tools=None):  # no thinking
            seen.update(model=model, max_tokens=max_tokens)
            return _Response([_Block("text", text="ok")])

    module = _install_anthropic(monkeypatch, None)

    class Client:
        def __init__(self, api_key, **kwargs):
            self.messages = Messages()

    module.Anthropic = Client
    provider = factory.build({"provider": "anthropic", "model": "m", "api_key": "k",
                              "effort": "high"})
    turn = provider.complete(system="s", messages=[base.neutral_user("hi")])
    assert turn.text == "ok" and "model" in seen
