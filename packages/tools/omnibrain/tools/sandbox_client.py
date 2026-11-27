"""Client for the separately deployed sandbox service. Never sends secrets; receives only code + inputs."""

from __future__ import annotations

from typing import Any

import httpx
from omnibrain.core.config import get_settings
from omnibrain.core.errors import ExternalDependencyMissing, TransientError


async def run_code(code: str, inputs: dict[str, Any] | None = None, files: dict[str, str] | None = None,
                   timeout_s: float = 20.0, memory_mb: int = 512) -> dict[str, Any]:
    s = get_settings()
    try:
        async with httpx.AsyncClient(timeout=timeout_s + 15) as c:
            r = await c.post(f"{s.sandbox_url}/execute", headers={"Authorization": f"Bearer {s.sandbox_token}"},
                             json={"code": code, "inputs": inputs or {}, "files": files or {}, "timeout_s": timeout_s,
                                   "memory_mb": memory_mb})
    except httpx.ConnectError as e:
        raise ExternalDependencyMissing(f"sandbox service unreachable at {s.sandbox_url}") from e
    except httpx.TransportError as e:
        raise TransientError("sandbox transport error") from e
    if r.status_code != 200:
        raise TransientError(f"sandbox returned {r.status_code}")
    return r.json()


async def health() -> dict[str, Any]:
    s = get_settings()
    async with httpx.AsyncClient(timeout=5) as c:
        r = await c.get(f"{s.sandbox_url}/health")
    return r.json()
