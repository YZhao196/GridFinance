"""Ollama discovery (§10.6).

Ollama speaks an OpenAI-compatible API under ``/v1`` and a native API elsewhere; model
listing lives on the native side at ``/api/tags``. Keeping that here means the factory and
the Settings screen do not have to know which URL shape the user pasted.
"""

from __future__ import annotations

import json
from typing import Any, Callable
from urllib.error import URLError
from urllib.request import urlopen

from finance_tool.llm.base import LLMError

DEFAULT_HOST = "http://localhost:11434"


def host(base_url: str | None = None) -> str:
    """The server root, accepting a host with or without the OpenAI ``/v1`` suffix."""
    value = (base_url or DEFAULT_HOST).strip().rstrip("/")
    if value.endswith("/v1"):
        value = value[:-3].rstrip("/")
    return value or DEFAULT_HOST


def list_models(base_url: str | None = None, *,
                opener: Callable[[str], bytes] | None = None,
                timeout: float = 3.0) -> list[str]:
    """The model names Ollama reports, sorted; raises ``LLMError`` when it is unreachable."""
    root = host(base_url)
    url = f"{root}/api/tags"
    try:
        if opener is not None:
            raw = opener(url)
        else:
            with urlopen(url, timeout=timeout) as response:
                raw = response.read()
    except (URLError, OSError) as exc:
        raise LLMError(f"Could not reach Ollama at {root}: {exc}") from exc
    try:
        payload: Any = json.loads(raw.decode("utf-8") if isinstance(raw, bytes) else raw)
    except (ValueError, UnicodeDecodeError) as exc:
        raise LLMError("Ollama returned something that is not JSON") from exc
    rows = payload.get("models") if isinstance(payload, dict) else None
    if not isinstance(rows, list):
        raise LLMError("Ollama returned no model list")
    names = []
    for row in rows:
        if isinstance(row, dict):
            name = row.get("name") or row.get("model")
            if name:
                names.append(str(name))
    return sorted(set(names))
