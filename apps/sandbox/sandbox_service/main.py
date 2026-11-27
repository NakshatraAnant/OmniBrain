"""Sandbox service: separately deployed computation service (ADR-009). Only the API/worker can reach it (internal
network + bearer token). It never receives secrets and has no default network egress."""

from __future__ import annotations

import asyncio
import hmac
import os
from typing import Any

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel, Field

from .executor import ExecRequest, execute

app = FastAPI(title="OMNIBRAIN Sandbox", version="2.0.0", docs_url=None, redoc_url=None)
_DEV_TOKEN = "dev-sandbox-token"  # noqa: S105  # nosec B105 - local-only default, refused outside development/test below
_TOKEN = os.environ.get("OMNIBRAIN_SANDBOX_TOKEN") or _DEV_TOKEN
if _TOKEN == _DEV_TOKEN and os.environ.get("OMNIBRAIN_ENV", "development") not in ("development", "test"):
    raise RuntimeError("OMNIBRAIN_SANDBOX_TOKEN must be set outside development/test (run scripts/gen_secrets.py)")
_SEM = asyncio.Semaphore(int(os.environ.get("OMNIBRAIN_SANDBOX_CONCURRENCY", "4")))


class ExecBody(BaseModel):
    code: str = Field(max_length=200_000)
    inputs: dict[str, Any] = Field(default_factory=dict)
    files: dict[str, str] = Field(default_factory=dict)
    timeout_s: float = Field(default=20.0, gt=0, le=120)
    memory_mb: int = Field(default=512, ge=64, le=4096)
    cpu_s: int = Field(default=15, ge=1, le=120)


@app.get("/health")
async def health() -> dict[str, Any]:
    return {"status": "ok", "service": "sandbox", "network_egress": "blocked-by-guard", "os": os.name}


@app.post("/execute")
async def run(body: ExecBody, authorization: str = Header(default="")) -> dict[str, Any]:
    if not hmac.compare_digest(authorization, f"Bearer {_TOKEN}"):
        raise HTTPException(401, "invalid sandbox token")
    async with _SEM:
        res = await asyncio.to_thread(execute, ExecRequest(**body.model_dump()))
    return res.to_dict()
