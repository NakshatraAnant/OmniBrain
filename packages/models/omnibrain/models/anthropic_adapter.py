"""Anthropic adapter using the official `anthropic` SDK (Messages API)."""

from __future__ import annotations

import time
from collections.abc import AsyncIterator
from typing import Any

from .base import ModelError, ModelRequest, ModelResponse, ToolCall, Usage


class AnthropicAdapter:
    provider = "anthropic"
    mode = "live"

    def __init__(self, api_key: str, timeout_s: float = 120.0) -> None:
        import anthropic

        self._anthropic = anthropic
        self.client = anthropic.AsyncAnthropic(api_key=api_key, timeout=timeout_s, max_retries=2)

    def _params(self, model: str, req: ModelRequest) -> dict[str, Any]:
        params: dict[str, Any] = {
            "model": model,
            "max_tokens": req.max_tokens,
            "messages": [{"role": m.role, "content": m.content} for m in req.messages if m.role != "system"],
        }
        if req.system:
            params["system"] = req.system
        if req.tools:
            params["tools"] = [{"name": t.name, "description": t.description, "input_schema": t.input_schema} for t in req.tools]
        if req.response_schema is not None:
            params["output_config"] = {"format": {"type": "json_schema", "schema": req.response_schema}}
        return params

    async def complete(self, model: str, req: ModelRequest) -> ModelResponse:
        t0 = time.monotonic()
        try:
            resp = await self.client.messages.create(**self._params(model, req))
        except (self._anthropic.RateLimitError, self._anthropic.APIConnectionError, self._anthropic.InternalServerError) as e:
            raise ModelError(f"anthropic transient error: {type(e).__name__}", retryable=True) from e
        except self._anthropic.APIStatusError as e:
            raise ModelError(f"anthropic error {e.status_code}", retryable=e.status_code >= 500) from e
        if resp.stop_reason == "refusal":
            raise ModelError("model declined the request (refusal)", retryable=False)
        text_parts: list[str] = []
        calls: list[ToolCall] = []
        for block in resp.content:
            if block.type == "text":
                text_parts.append(block.text)
            elif block.type == "tool_use":
                calls.append(ToolCall(id=block.id, name=block.name, arguments=dict(block.input)))
        text = "".join(text_parts)
        parsed = None
        if req.response_schema is not None:
            import json

            try:
                parsed = json.loads(text)
            except json.JSONDecodeError as e:
                raise ModelError("structured output was not valid JSON", retryable=True) from e
        return ModelResponse(text=text, provider=self.provider, model=model, mode="live",
                             usage=Usage(resp.usage.input_tokens, resp.usage.output_tokens), tool_calls=calls, parsed=parsed,
                             stop_reason=resp.stop_reason, latency_ms=int((time.monotonic() - t0) * 1000))

    async def stream(self, model: str, req: ModelRequest) -> AsyncIterator[str]:
        async with self.client.messages.stream(**self._params(model, req)) as s:
            async for chunk in s.text_stream:
                yield chunk
