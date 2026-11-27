"""Tool registry: the single catalogue of contracts. Implementations register at import time (builtin, connectors)."""

from __future__ import annotations

from .contracts import ToolContract

_REGISTRY: dict[str, ToolContract] = {}


def register(contract: ToolContract) -> ToolContract:
    if contract.name in _REGISTRY and _REGISTRY[contract.name].version != contract.version:
        raise RuntimeError(f"conflicting versions for tool {contract.name}")
    _REGISTRY[contract.name] = contract
    return contract


def get(name: str) -> ToolContract | None:
    _ensure_loaded()
    return _REGISTRY.get(name)


def all_tools(include_test: bool = False) -> list[ToolContract]:
    _ensure_loaded()
    return sorted((t for t in _REGISTRY.values() if include_test or not t.test_only), key=lambda t: (t.action_class, t.name))


_loaded = False


def _ensure_loaded() -> None:
    global _loaded
    if not _loaded:
        _loaded = True
        from . import builtin  # noqa: F401  (registers builtin tools)
        from .connectors import catalog  # noqa: F401  (registers connector tools)
