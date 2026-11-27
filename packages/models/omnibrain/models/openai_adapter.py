"""OpenAI adapter (Chat Completions over HTTPS). Second vendor for fallback and independent critic routing."""

from __future__ import annotations

import json
import time
from collections.abc import AsyncIterator
from typing import Any

import httpx

from .base import ModelError, ModelRequest, ModelResponse, ToolCall, Usage

API = "https://api.openai.com/v1/chat/completions"


class OpenAIAdapter:
    provider = "openai"
    mode = "live"

    def __init__(self, api_key: str, timeout_s: float = 120.0) -> None:
        self._headers = {"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"}
        self._timeout = timeout_s

    def _body(self, model: str, req: ModelRequest, stream: bool = False) -> dict[str, Any]:
        msgs: list[dict[str, Any]] = []
        if req.system:
            msgs.append({"role": "system", "content": req.system})
        msgs += [{"role": m.role, "content": m.content} for m in req.messages]
        body: dict[str, Any] = {"model": model, "messages": msgs, "max_completion_tokens": req.max_tokens, "stream": stream}
        if req.tools:
            body["tools"] = [{"type": "function", "function": {"name": t.name, "description": t.description,
                                                               "parameters": t.input_schema}} for t in req.tools]
        if req.response_schema is not None:
            body["response_format"] = {"type": "json_schema",
                                       "json_schema": {"name": "output", "schema": req.response_schema, "strict": False}}
        return body

    async def complete(self, model: str, req: ModelRequest) -> ModelResponse:
        t0 = time.monotonic()
        async with httpx.AsyncClient(timeout=self._timeout) as c:
            try:
                r = await c.post(API, headers=self._headers, json=self._body(model, req))
            except httpx.TransportError as e:
                raise ModelError("openai connection error", retryable=True) from e
        if r.status_code >= 400:
            raise ModelError(f"openai error {r.status_code}", retryable=r.status_code in (408, 409, 429) or r.status_code >= 500)
        data = r.json()
        choice = data["choices"][0]
        msg = choice["message"]
        calls = [ToolCall(id=tc["id"], name=tc["function"]["name"], arguments=json.loads(tc["function"]["arguments"] or "{}"))
                 for tc in msg.get("tool_calls") or []]
        text = msg.get("content") or ""
        parsed = None
        if req.response_schema is not None:
            try:
                parsed = json.loads(text)
            except json.JSONDecodeError as e:
                raise ModelError("structured output was not valid JSON", retryable=True) from e
        u = data.get("usage", {})
        return ModelResponse(text=text, provider=self.provider, model=model, mode="live",
                             usage=Usage(u.get("prompt_tokens", 0), u.get("completion_tokens", 0)), tool_calls=calls,
                             parsed=parsed, stop_reason=choice.get("finish_reason"), latency_ms=int((time.monotonic() - t0) * 1000))

    async def stream(self, model: str, req: ModelRequest) -> AsyncIterator[str]:
        async with httpx.AsyncClient(timeout=self._timeout) as c, c.stream(
                "POST", API, headers=self._headers, json=self._body(model, req, stream=True)) as r:
            async for line in r.aiter_lines():
                if not line.startswith("data: ") or line.endswith("[DONE]"):
                    continue
                delta = json.loads(line[6:])["choices"][0].get("delta", {})
                if delta.get("content"):
                    yield delta["content"]
