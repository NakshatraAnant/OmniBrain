"""Model routing by task class with primary/fallback, retries, cost computation and mode transparency."""

from __future__ import annotations

import asyncio
import random
from dataclasses import dataclass
from functools import lru_cache
from typing import Any

import yaml
from omnibrain.core.config import get_settings

from .base import ModelAdapter, ModelError, ModelRequest, ModelResponse
from .mock_adapter import MockAdapter


@dataclass(frozen=True)
class Route:
    task_class: str
    primary: str
    fallback: str | None


@lru_cache
def routing_table() -> dict[str, Any]:
    return yaml.safe_load(get_settings().model_routes_file.read_text(encoding="utf-8"))


def price(route: str, input_tokens: int, output_tokens: int) -> float:
    p = routing_table().get("pricing", {}).get(route)
    if not p:
        return 0.0
    return round(input_tokens / 1e6 * p["input"] + output_tokens / 1e6 * p["output"], 6)


class ModelRouter:
    def __init__(self, adapters: dict[str, ModelAdapter] | None = None, mode: str | None = None) -> None:
        s = get_settings()
        self.adapters: dict[str, ModelAdapter] = adapters if adapters is not None else {}
        if adapters is None:
            if s.anthropic_api_key:
                from .anthropic_adapter import AnthropicAdapter

                self.adapters["anthropic"] = AnthropicAdapter(s.anthropic_api_key, s.model_timeout_s)
            if s.openai_api_key:
                from .openai_adapter import OpenAIAdapter

                self.adapters["openai"] = OpenAIAdapter(s.openai_api_key, s.model_timeout_s)
        self.adapters.setdefault("mock", MockAdapter())
        requested = mode or s.model_mode
        live_available = any(a.mode == "live" for a in self.adapters.values())
        self.mode = "live" if (requested == "live" or (requested == "auto" and live_available)) else "mock"
        if requested == "live" and not live_available:
            self.mode = "unavailable"

    def describe(self) -> dict[str, Any]:
        tbl = routing_table()
        return {
            "mode": self.mode,
            "routes_version": tbl.get("version"),
            "providers_configured": sorted(k for k, a in self.adapters.items() if a.mode == "live"),
            "routes": {k: self.resolve(k).__dict__ for k in tbl["routes"]},
        }

    def resolve(self, task_class: str) -> Route:
        tbl = routing_table()
        if self.mode != "live":
            return Route(task_class, tbl["mock_route"], None)
        r = tbl["routes"].get(task_class) or tbl["routes"]["draft"]
        return Route(task_class, r["primary"], r.get("fallback"))

    def route_label(self, task_class: str) -> str:
        r = self.resolve(task_class)
        return r.primary + (f"|{r.fallback}" if r.fallback else "")

    async def complete(self, req: ModelRequest, max_attempts: int = 3) -> ModelResponse:
        if self.mode == "unavailable":
            raise ModelError("OMNIBRAIN_MODEL_MODE=live but no provider API key is configured", retryable=False)
        route = self.resolve(req.task_class)
        candidates = [route.primary] + ([route.fallback] if route.fallback else [])
        last: Exception | None = None
        for idx, target in enumerate(candidates):
            provider, model = target.split(":", 1)
            adapter = self.adapters.get(provider)
            if adapter is None:
                last = ModelError(f"provider {provider} not configured")
                continue
            for attempt in range(max_attempts):
                try:
                    resp = await adapter.complete(model, req)
                    resp.cost_usd = price(target, resp.usage.input_tokens, resp.usage.output_tokens)
                    resp.fallback_used = idx > 0
                    return resp
                except ModelError as e:
                    last = e
                    if not e.retryable:
                        break
                    await asyncio.sleep(min(8.0, (2 ** attempt) * 0.5) + random.random() * 0.25)
        raise ModelError(f"all routes failed for {req.task_class}: {last}", retryable=False)


_router: ModelRouter | None = None


def get_router() -> ModelRouter:
    global _router
    if _router is None:
        _router = ModelRouter()
    return _router


def set_router(r: ModelRouter | None) -> None:
    global _router
    _router = r
