"""Any OpenAI-compatible endpoint: OpenAI, DeepSeek, OpenRouter, Ollama, LM Studio."""

from __future__ import annotations

import base64
import json

from finance_tool.llm.anthropic_provider import CLASSIFY_SYSTEM
from finance_tool.llm.base import (
    AssistantTurn,
    Classification,
    LLMError,
    ToolCall,
    ToolSpec,
    json_object,
    parse_classifications,
    redact,
)


class OpenAIProvider:
    def __init__(self, api_key: str, model: str, base_url: str | None = None,
                 label: str = "openai"):
        import openai

        self._openai = openai
        from finance_tool.llm.factory import safe_http_client, sdk_limits

        client_kwargs: dict = {}
        http_client = safe_http_client()
        if http_client is not None:
            # Never follow a redirect: a validated HTTPS endpoint must not be able to
            # 307/308 the API key and snapshot to a plaintext URL.
            client_kwargs["http_client"] = http_client
        self._client = openai.OpenAI(api_key=api_key or "not-needed",
                                     base_url=base_url or None,
                                     **sdk_limits(), **client_kwargs)
        # The placeholders stand in for "no key"; redacting them would mangle messages.
        self._secret = "" if api_key in ("ollama", "not-needed") else api_key
        self._model = model
        self._base_url = base_url or ""
        self.name = label

    def _reach_error(self, exc: Exception) -> LLMError:
        exc = redact(exc, self._secret)
        where = f" at {self._base_url}" if self._base_url else ""
        if self.name == "ollama":
            return LLMError(
                f"Could not reach Ollama{where}: {exc}. Is Ollama running?")
        return LLMError(f"Could not reach {self.name}{where}: {exc}")

    def _unreadable(self) -> LLMError:
        return LLMError(f"{self.name} returned a response the app could not read; "
                        "check the endpoint URL and model.")

    def _messages(self, system: str, messages: list[dict]) -> list[dict]:
        out: list[dict] = [{"role": "system", "content": system}]
        for message in messages:
            role = message.get("role")
            if role == "user":
                text = message.get("content") or ""
                parts = [self._part(a) for a in message.get("attachments") or []]
                out.append({"role": "user", "content":
                            [{"type": "text", "text": text}, *parts] if parts else text})
            elif role == "assistant":
                entry: dict = {"role": "assistant",
                               "content": message.get("content") or ""}
                calls = message.get("tool_calls") or []
                if calls:
                    entry["tool_calls"] = [
                        {"id": call["id"], "type": "function",
                         "function": {"name": call["name"],
                                      "arguments": json.dumps(call["arguments"],
                                                              ensure_ascii=False)}}
                        for call in calls
                    ]
                out.append(entry)
            elif role == "tool":
                out.append({"role": "tool",
                            "tool_call_id": message.get("tool_call_id", ""),
                            "content": message.get("content") or "(no output)"})
        return out

    def _part(self, attachment: dict) -> dict:
        """An image or PDF in the chat-completions shape, or a line saying it cannot be read."""
        mime, name = attachment["mime"], attachment["name"]
        url = f"data:{mime};base64,{base64.b64encode(attachment['data']).decode('ascii')}"
        pdf = mime == "application/pdf"
        # DeepSeek takes neither; only OpenAI and OpenRouter document PDF file parts.
        if self.name == "deepseek" or (pdf and self.name not in ("openai", "openrouter")):
            return {"type": "text", "text":
                    f"[{name} cannot be read by this model. Tell the user: switch to "
                    "Anthropic or OpenAI in Settings, or paste the text.]"}
        if pdf:
            return {"type": "file", "file": {"filename": name, "file_data": url}}
        return {"type": "image_url", "image_url": {"url": url}}

    def complete(self, *, system: str, messages: list[dict],
                 tools: list[ToolSpec] | None = None,
                 max_tokens: int = 8192) -> AssistantTurn:
        kwargs: dict = {"model": self._model, "max_tokens": max_tokens,
                        "messages": self._messages(system, messages)}
        if tools:
            kwargs["tools"] = [
                {"type": "function", "function": {
                    "name": spec.name, "description": spec.description,
                    "parameters": spec.input_schema}}
                for spec in tools
            ]
        try:
            response = self._client.chat.completions.create(**kwargs)
        except self._openai.APIStatusError as exc:
            detail = redact(getattr(exc, "message", "") or exc, self._secret)
            if (self.name == "ollama" and exc.status_code == 400
                    and "tool" in detail.lower()):
                raise LLMError(
                    f"{self._model} does not support tool calls in Ollama; choose a "
                    "model that supports tools") from exc
            raise LLMError(f"{self.name} API error ({exc.status_code}): {detail}") from exc
        except self._openai.APIConnectionError as exc:
            raise self._reach_error(exc) from exc

        try:
            choice = response.choices[0]
            message = choice.message
            calls: list[ToolCall] = []
            for index, call in enumerate(getattr(message, "tool_calls", None) or []):
                try:
                    arguments = json.loads(call.function.arguments or "{}")
                except json.JSONDecodeError:
                    arguments = {}
                calls.append(ToolCall(id=call.id or f"call_{index}",
                                      name=call.function.name, arguments=arguments))
            thinking = (getattr(message, "reasoning_content", None)
                        or getattr(message, "reasoning", "") or "")
            return AssistantTurn(text=message.content or "", tool_calls=calls,
                                 stop_reason=choice.finish_reason or "end_turn",
                                 thinking=str(thinking))
        except (ValueError, AttributeError, IndexError, TypeError) as exc:
            raise self._unreadable() from exc

    def classify(self, transactions: list[dict], categories: list[str]) -> list[Classification]:
        if not transactions:
            return []
        lines = [json.dumps({
            "index": index,
            "date": txn.get("date"),
            "description": txn.get("description"),
            "merchant": txn.get("merchant"),
            "amount": txn.get("amount"),
            **({"note": txn["note"]} if txn.get("note") else {}),
        }, ensure_ascii=False) for index, txn in enumerate(transactions)]
        prompt = (
            "Allowed categories: " + ", ".join(categories) + "\n\n"
            "Return JSON shaped exactly like "
            '{"classifications":[{"index":0,"category":"...","confidence":0.9,"reason":"..."}]}'
            "\n\nTransactions:\n" + "\n".join(lines)
        )
        kwargs: dict = {
            "model": self._model,
            "max_tokens": 4096,
            "messages": [{"role": "system", "content": CLASSIFY_SYSTEM},
                         {"role": "user", "content": prompt}],
        }
        # Ollama's OpenAI compatibility does not accept `response_format` on every model,
        # and the tolerant JSON parser already handles fenced or prose-wrapped output.
        if self.name != "ollama":
            kwargs["response_format"] = {"type": "json_object"}
        try:
            response = self._client.chat.completions.create(**kwargs)
        except self._openai.APIStatusError as exc:
            detail = redact(getattr(exc, "message", "") or exc, self._secret)
            raise LLMError(
                f"{self.name} API error ({exc.status_code}): {detail}") from exc
        except self._openai.APIConnectionError as exc:
            raise self._reach_error(exc) from exc

        try:
            text = response.choices[0].message.content or "{}"
        except (ValueError, AttributeError, IndexError, TypeError) as exc:
            raise self._unreadable() from exc
        return parse_classifications(json_object(text))
