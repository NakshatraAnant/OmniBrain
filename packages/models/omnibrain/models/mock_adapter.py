"""Deterministic MOCK provider for development without API keys.

It does not pretend to reason. Callers attach `metadata["mock_output"]` produced by OMNIBRAIN's deterministic
components (heuristic planner, extractive synthesiser, rule-based critic/extractor). The adapter returns it with
mode="mock" so every downstream record (model_calls, eval_runs, UI badges) shows that no real model was used.
Task classes without a deterministic implementation (e.g. LLM-as-judge) raise ModelError → callers mark the work
BLOCKED rather than fabricating a result.
"""

from __future__ import annotations

import json
from collections.abc import AsyncIterator

from .base import ModelError, ModelRequest, ModelResponse, Usage


def _approx_tokens(s: str) -> int:
    return max(1, len(s) // 4)


class MockAdapter:
    provider = "mock"
    mode = "mock"

    async def complete(self, model: str, req: ModelRequest) -> ModelResponse:
        out = req.metadata.get("mock_output")
        if out is None:
            raise ModelError(f"no deterministic implementation for task class '{req.task_class}' in mock mode; "
                             "configure a live model provider", retryable=False)
        prompt = req.system + "".join(m.content for m in req.messages)
        if isinstance(out, (dict, list)):
            text = json.dumps(out)
            parsed = out if isinstance(out, dict) else {"items": out}
        else:
            text, parsed = str(out), None
        return ModelResponse(text=text, provider="mock", model=model, mode="mock",
                             usage=Usage(_approx_tokens(prompt), _approx_tokens(text)), parsed=parsed, stop_reason="end_turn")

    async def stream(self, model: str, req: ModelRequest) -> AsyncIterator[str]:
        resp = await self.complete(model, req)
        for i in range(0, len(resp.text), 64):
            yield resp.text[i:i + 64]
