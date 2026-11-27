"""Thin, vendor-neutral ModelClient interface (ADR-003 / 17.2.5): messages, tools, structured output, streaming, usage."""

from __future__ import annotations

from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from typing import Any, Literal, Protocol

Role = Literal["user", "assistant", "system"]


@dataclass
class Message:
    role: Role
    content: str


@dataclass
class ToolSpec:
    name: str
    description: str
    input_schema: dict[str, Any]


@dataclass
class ModelRequest:
    task_class: str  # plan | route | draft | critic | extract | judge | summarize | code
    messages: list[Message]
    system: str = ""
    tools: list[ToolSpec] = field(default_factory=list)
    response_schema: dict[str, Any] | None = None  # JSON schema for structured output
    max_tokens: int = 4096
    metadata: dict[str, Any] = field(default_factory=dict)  # mock-provider hints, prompt_version, task context


@dataclass
class ToolCall:
    id: str
    name: str
    arguments: dict[str, Any]


@dataclass
class Usage:
    input_tokens: int = 0
    output_tokens: int = 0


@dataclass
class ModelResponse:
    text: str
    provider: str
    model: str
    mode: Literal["live", "mock"]
    usage: Usage = field(default_factory=Usage)
    tool_calls: list[ToolCall] = field(default_factory=list)
    parsed: dict[str, Any] | None = None
    stop_reason: str | None = None
    latency_ms: int = 0
    cost_usd: float = 0.0
    fallback_used: bool = False


class ModelAdapter(Protocol):
    provider: str
    mode: Literal["live", "mock"]

    async def complete(self, model: str, req: ModelRequest) -> ModelResponse: ...

    def stream(self, model: str, req: ModelRequest) -> AsyncIterator[str]: ...


class ModelError(Exception):
    def __init__(self, message: str, retryable: bool = False) -> None:
        super().__init__(message)
        self.retryable = retryable
