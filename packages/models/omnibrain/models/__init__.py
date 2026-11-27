"""omnibrain.models — ModelClient interface, vendor adapters (Anthropic, OpenAI), deterministic mock, router."""

from .base import Message, ModelError, ModelRequest, ModelResponse, ToolSpec
from .router import ModelRouter, get_router, set_router

__all__ = ["Message", "ModelError", "ModelRequest", "ModelResponse", "ModelRouter", "ToolSpec", "get_router", "set_router"]
