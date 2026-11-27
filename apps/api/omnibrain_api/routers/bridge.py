"""Bridge device management API (enrolment tokens, CSR enrolment, owner approval, capabilities, revocation)."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends
from omnibrain.core import audit
from omnibrain.core.db import jdump
from pydantic import BaseModel, Field
from sqlalchemy import text

from .. import bridge_service as svc
from ..common import ptx, rows
from ..security import Principal, current, require_roles

router = APIRouter(prefix="/v1/bridge", tags=["bridge"])


@router.post("/enroll-token", status_code=201)
async def enroll_token(p: Principal = Depends(require_roles("owner"))) -> dict[str, Any]:
    tok = await svc.create_enrollment_token(p.tenant_id, p.user_id)
    return {"token": tok, "expires_in_minutes": 30, "command": f"python -m omnibrain_bridge.daemon enroll --token {tok} --name my-laptop "
                                                              "--folder <path> --command git --command pytest"}


class EnrollIn(BaseModel):
    token: str
    name: str = Field(min_length=1, max_length=80)
    csr_pem: str
    capabilities: dict[str, Any] = Field(default_factory=dict)


@router.post("/enroll", status_code=202)
async def enroll(body: EnrollIn) -> dict[str, Any]:
    return await svc.enroll(body.token, body.name, body.csr_pem, body.capabilities)


@router.get("/enroll/{device_id}/status")
async def status(device_id: str, tenant: str) -> dict[str, Any]:
    return await svc.enrollment_status(device_id, tenant)


@router.get("/devices")
async def devices(p: Principal = Depends(current)) -> list[dict[str, Any]]:
    async with ptx(p) as conn:
        return await rows(conn, "SELECT id, name, status, cert_fingerprint, capabilities, enrolled_at, last_seen_at, revoked_at, created_at, "
                                "(SELECT count(*) FROM bridge_tasks b WHERE b.device_id = d.id) AS tasks FROM devices d ORDER BY created_at DESC")


@router.post("/devices/{did}/approve")
async def approve(did: str, p: Principal = Depends(require_roles("owner"))) -> dict[str, Any]:
    return await svc.approve(p.tenant_id, p.user_id, did)


@router.post("/devices/{did}/revoke")
async def revoke(did: str, p: Principal = Depends(require_roles("owner"))) -> dict[str, Any]:
    await svc.revoke(p.tenant_id, p.user_id, did)
    return {"device_id": did, "status": "revoked"}


@router.patch("/devices/{did}/capabilities")
async def capabilities(did: str, body: dict[str, Any], p: Principal = Depends(require_roles("owner"))) -> dict[str, Any]:
    caps = svc._clean_caps(body)
    async with ptx(p) as conn:
        await conn.execute(text("UPDATE devices SET capabilities = CAST(:c AS jsonb) WHERE id = :d"), {"c": jdump(caps), "d": did})
        await audit.append(conn, p.tenant_id, f"user:{p.user_id}", "bridge.capabilities_changed", f"device:{did}", caps)
    return {"device_id": did, "capabilities": caps}


@router.get("/tasks")
async def tasks(p: Principal = Depends(current)) -> list[dict[str, Any]]:
    async with ptx(p) as conn:
        return await rows(conn, "SELECT id, device_id, task_id, kind, args, status, result, created_at, completed_at FROM bridge_tasks ORDER BY created_at DESC LIMIT 100")
