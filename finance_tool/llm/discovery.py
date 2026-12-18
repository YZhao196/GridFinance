"""Model discovery for external providers (§10.6).

Ollama has its own native endpoint; everything else here speaks either the OpenAI
``/models`` shape or Anthropic's version of it. The opener is injectable so tests never
touch the network.
"""

from __future__ import annotations

import json
from typing import Any, Callable
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from finance_tool.llm.base import LLMError, redact

Opener = Callable[[str, dict[str, str]], bytes]


def _get(url: str, headers: dict[str, str], opener: Opener | None,
         timeout: float) -> Any:
    try:
        if opener is not None:
            raw = opener(url, headers)
        else:
            with urlopen(Request(url, headers=headers), timeout=timeout) as response:
                # urllib follows redirects. Refuse a final URL that is not the secure
                # endpoint we validated, so a redirect cannot leak the key in clear.
                from finance_tool.llm.factory import redirect_problem

                problem = redirect_problem(response.geturl(), url)
                if problem:
                    raise LLMError(problem)
                raw = response.read()
    except HTTPError as exc:
        detail = ""
        try:
            detail = redact(exc.read().decode("utf-8", "replace"),
                            headers.get("Authorization", "").removeprefix("Bearer "),
                            headers.get("x-api-key"))[:200]
        except OSError:
            pass
        raise LLMError(f"{url} returned HTTP {exc.code}"
                       + (f": {detail}" if detail else "")) from exc
    except (URLError, OSError) as exc:
        raise LLMError(f"Could not reach {url}: {exc}") from exc
    try:
        return json.loads(raw.decode("utf-8") if isinstance(raw, bytes) else raw)
    except (ValueError, UnicodeDecodeError) as exc:
        raise LLMError(f"{url} returned something that is not JSON") from exc


def _names(payload: Any, url: str, *, keys: tuple[str, ...]) -> list[str]:
    rows = payload.get("data") if isinstance(payload, dict) else None
    if rows is None and isinstance(payload, dict):
        rows = payload.get("models")
    if not isinstance(rows, list):
        raise LLMError(f"{url} returned no model list")
    names: list[str] = []
    for row in rows:
        if isinstance(row, dict):
            name = next((row.get(k) for k in keys if row.get(k)), None)
            if name:
                names.append(str(name))
        elif isinstance(row, str):
            names.append(row)
    return sorted(set(names))


def openai_models(base_url: str | None, api_key: str | None = None, *,
                  opener: Opener | None = None, timeout: float = 8.0,
                  label: str = "provider") -> list[str]:
    """``GET {base}/models`` — OpenAI, DeepSeek, OpenRouter, LM Studio and friends."""
    base = (base_url or "").strip().rstrip("/")
    if not base:
        raise LLMError(f"Enter the {label} base URL first.")
    url = f"{base}/models"
    headers = {"Accept": "application/json"}
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"
    payload = _get(url, headers, opener, timeout)
    return _names(payload, url, keys=("id", "name", "model"))


def anthropic_models(api_key: str | None, base_url: str | None = None, *,
                     opener: Opener | None = None, timeout: float = 8.0) -> list[str]:
    base = (base_url or "https://api.anthropic.com").strip().rstrip("/")
    url = f"{base}/models?limit=100" if base.endswith("/v1") else f"{base}/v1/models?limit=100"
    headers = {"Accept": "application/json", "anthropic-version": "2023-06-01"}
    if api_key:
        headers["x-api-key"] = api_key
    payload = _get(url, headers, opener, timeout)
    return _names(payload, url, keys=("id", "name"))
