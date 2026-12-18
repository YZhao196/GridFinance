"""Which provider is configured, and building it from settings and secrets (§24).

No module-level cache holds a provider: a cached client keeps the plaintext key in memory
for the life of the process. Building one per call is cheap next to the API call it makes.
"""

from __future__ import annotations

import importlib
from typing import Any
from urllib.parse import urlsplit

from finance_tool.llm.base import LLMError, Provider, redact
from finance_tool.store.secrets import Secrets
from finance_tool.store.store import Store

PROVIDERS = ("anthropic", "openai", "deepseek", "openrouter", "custom", "ollama")
KEY_FIELDS = {
    "anthropic": "llm_anthropic",
    "openai": "llm_openai",
    "deepseek": "llm_deepseek",
    "openrouter": "llm_openrouter",
    "custom": "llm_custom",
}
DEFAULT_MODELS = {
    "anthropic": "claude-sonnet-5-5",
    "openai": "gpt-4o-mini",
    "deepseek": "deepseek-chat",
    "openrouter": "",
    "custom": "",
    "ollama": "llama3.1",
}
BASE_URLS = {
    "anthropic": "https://api.anthropic.com",
    "openai": "https://api.openai.com/v1",
    "openrouter": "https://openrouter.ai/api/v1",
    "deepseek": "https://api.deepseek.com/v1",
    "ollama": "http://localhost:11434/v1",
}
LOCAL_PROVIDERS = {"ollama"}
# Everything but Anthropic and Ollama speaks the OpenAI chat-completions shape.
OPENAI_COMPATIBLE = {"openai", "deepseek", "openrouter", "custom"}


LOOPBACK_HOSTS = {"127.0.0.1", "localhost", "::1"}


def base_url_problem(url: str | None) -> str:
    """Why an endpoint URL is unsafe to send a key to, or ``""`` when it is fine.

    The key and the whole finance snapshot go to this host, so cleartext is only accepted
    on this machine. Anything else must be HTTPS.
    """
    value = (url or "").strip()
    if not value:
        return ""
    try:
        parts = urlsplit(value)
    except ValueError:
        return "The endpoint URL is not valid."
    scheme = (parts.scheme or "").lower()
    if scheme not in {"http", "https"}:
        return "The endpoint URL must start with https://"
    host = (parts.hostname or "").lower()
    if scheme == "http" and host not in LOOPBACK_HOSTS:
        return ("Use https:// for any endpoint that is not on this computer; "
                "http:// is only allowed for 127.0.0.1 or localhost.")
    return ""


def redirect_problem(final_url: str, original_url: str | None = None) -> str:
    """Why a redirect's final URL is unsafe to use, or ``""`` when it is fine.

    An endpoint validated as HTTPS must not be allowed to redirect to plaintext: that
    would send the key and the finance snapshot in clear. The final URL is re-checked
    against the same rule as the configured base URL, and an https→http hop is refused
    even if the destination would otherwise be loopback-allowed.
    """
    problem = base_url_problem(final_url)
    if problem:
        return problem
    if original_url:
        try:
            original_scheme = (urlsplit(original_url).scheme or "").lower()
            final_scheme = (urlsplit(final_url).scheme or "").lower()
        except ValueError:
            return "The endpoint URL is not valid."
        if original_scheme == "https" and final_scheme != "https":
            return "The endpoint redirected to a non-HTTPS URL, which is not allowed."
    return ""


def _httpx():
    """The HTTP library the installed SDKs use: ``httpx``, or ``httpx2`` in their newest majors."""
    for name in ("httpx", "httpx2"):
        try:
            return importlib.import_module(name)
        except ImportError:
            continue
    return None


def safe_http_client():
    """An httpx client that refuses to follow redirects, for the AI SDKs.

    Returns ``None`` when httpx is unavailable (the SDKs cannot be built then either).
    Passing this to the SDKs makes a 3xx an error instead of a silent hop that could
    downgrade an HTTPS endpoint to HTTP.
    """
    httpx = _httpx()
    if httpx is None:
        return None
    try:
        return httpx.Client(follow_redirects=False)
    except Exception:
        return None


def sdk_limits() -> dict[str, Any]:
    """Client limits for the AI SDKs: a stalled provider must not hold the app for the
    SDK default of ten minutes and two retries. No retry: a stalled call is bounded by the
    60 s read timeout, not doubled to two minutes."""
    httpx = _httpx()
    return {"timeout": httpx.Timeout(60, connect=5), "max_retries": 0} if httpx else {}


def _normalise_base_url(provider: str, url: str | None) -> str:
    """Ollama's OpenAI-compatible endpoint lives under ``/v1``; accept the host too."""
    value = (url or "").strip().rstrip("/")
    if provider == "ollama" and value and not value.endswith("/v1"):
        value += "/v1"
    return value


def _infer(secrets: Secrets) -> str:
    for provider in ("anthropic", "openai", "deepseek", "openrouter"):
        if secrets.has(KEY_FIELDS[provider]):
            return provider
    return ""


def resolve(store: Store, secrets: Secrets) -> dict[str, Any]:
    settings = store.settings
    provider = (settings.ai_provider or "").strip().lower()
    if provider not in PROVIDERS:
        provider = _infer(secrets)
    model = settings.ai_model or DEFAULT_MODELS.get(provider, "")
    api_key = getattr(secrets, KEY_FIELDS[provider], None) if provider in KEY_FIELDS else None
    base_url = _normalise_base_url(
        provider, settings.ai_base_url or BASE_URLS.get(provider, ""))
    problem = base_url_problem(base_url)
    configured = bool(provider) and (provider in LOCAL_PROVIDERS or bool(api_key))
    # A custom endpoint is only a provider once you point it somewhere.
    if provider == "custom":
        configured = bool(api_key) and bool(base_url)
    if problem:
        configured = False
    return {
        "provider": provider,
        "model": model,
        "effort": settings.ai_effort or "high",
        "api_key": api_key,
        "base_url": base_url,
        "base_url_error": problem,
        "configured": configured,
    }


def build(config: dict[str, Any]) -> Provider | None:
    provider = (config.get("provider") or "").lower()
    if provider not in PROVIDERS:
        return None
    if config.get("base_url_error") or base_url_problem(config.get("base_url")):
        return None
    if provider not in LOCAL_PROVIDERS and not config.get("api_key"):
        return None
    if provider == "custom" and not config.get("base_url"):
        return None
    if not config.get("model"):
        return None
    try:
        if provider == "anthropic":
            from finance_tool.llm.anthropic_provider import AnthropicProvider
            return AnthropicProvider(api_key=config["api_key"], model=config["model"],
                                     effort=config.get("effort") or "high",
                                     base_url=config.get("base_url") or None)
        from finance_tool.llm.openai_provider import OpenAIProvider
        return OpenAIProvider(api_key=config.get("api_key") or "ollama",
                              model=config["model"],
                              base_url=(_normalise_base_url(
                                  provider, config.get("base_url")) or None),
                              label=provider)
    except ImportError:
        return None


def _sdk_ready(config: dict[str, Any]) -> bool:
    try:
        return build(config) is not None
    except Exception:
        return False


def get_provider(store: Store, secrets: Secrets) -> Provider | None:
    return build(resolve(store, secrets))


def list_models(provider: str, base_url: str | None = None, *,
                api_key: str | None = None, opener=None) -> list[str]:
    """The model names a provider reports: discovered from its own catalogue, with the
    user's key where the endpoint needs one."""
    name = (provider or "").strip().lower()
    if name in PROVIDERS:
        problem = base_url_problem(_normalise_base_url(
            name, base_url or BASE_URLS.get(name, "")))
        if problem:
            raise LLMError(problem)
    if name == "ollama":
        from finance_tool.llm.ollama import list_models as discover
        legacy = (lambda url: opener(url, {})) if opener else None
        return discover(base_url or BASE_URLS["ollama"], opener=legacy)
    if name == "anthropic":
        from finance_tool.llm.discovery import anthropic_models
        return anthropic_models(api_key, base_url or BASE_URLS["anthropic"], opener=opener)
    if name in OPENAI_COMPATIBLE:
        from finance_tool.llm.discovery import openai_models
        return openai_models(base_url or BASE_URLS.get(name, ""), api_key,
                             opener=opener, label=name)
    return []


def provider_status(store: Store, secrets: Secrets) -> dict[str, Any]:
    config = resolve(store, secrets)
    ready = config["configured"] and _sdk_ready(config)
    return {
        "provider": config["provider"],
        "model": config["model"],
        "configured": ready,
        "reason": None if ready else _missing_reason(config),
    }


def _missing_reason(config: dict[str, Any]) -> str:
    provider = config["provider"]
    if config.get("base_url_error"):
        return config["base_url_error"]
    if not provider:
        return "Choose a provider and paste an API key in Settings."
    if provider == "custom" and not config.get("base_url"):
        return "Enter the OpenAI-compatible endpoint's base URL."
    if not config["model"]:
        return f"Choose a model for {provider}."
    if not config["configured"]:
        if provider in LOCAL_PROVIDERS:
            return "Ollama needs no key — check that it is running."
        return f"Paste a {provider} API key in Settings."
    return f"Install the 'ai' extra to use {provider}: pip install gridfinance[ai]."


def test_key(provider: str, model: str, api_key: str,
             base_url: str | None = None) -> tuple[bool, str]:
    provider = (provider or "").strip().lower()
    if provider not in PROVIDERS:
        return False, f"Unknown provider {provider!r}."
    config = {"provider": provider, "model": model, "api_key": api_key,
              "base_url": _normalise_base_url(
                  provider, base_url or BASE_URLS.get(provider, "")),
              "effort": "low"}
    if not model:
        return False, f"Choose a model for {provider}."
    if provider == "custom" and not config["base_url"]:
        return False, "Enter the OpenAI-compatible endpoint's base URL."
    problem = base_url_problem(config["base_url"])
    if problem:
        return False, problem
    client = build(config)
    if client is None:
        if provider in LOCAL_PROVIDERS and not api_key:
            return False, f"Install the 'ai' extra to use {provider}."
        if not api_key:
            return False, "No API key provided."
        return False, f"Install the 'ai' extra to use {provider}."
    try:
        turn = client.complete(system="You are a connection test. Reply with OK.",
                               messages=[{"role": "user", "content": "ping"}],
                               max_tokens=256)
    except Exception as exc:  # the caller shows the reason
        return False, redact(exc, api_key)[:300]
    return True, (turn.text or "OK").strip()[:80]
