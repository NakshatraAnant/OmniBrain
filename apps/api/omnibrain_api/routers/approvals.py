"""Approvals (17.15.4/5): list with what/why/impact/reversibility/provenance/expiry; decide once; step-up for C5–C8."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends
from omnibrain.core.errors import NotFound
from omnibrain.policy import approvals as svc
from pydantic import BaseModel

from ..common import one, ptx, rows
from ..security import Principal, check_company, current, rate_limit

router = APIRouter(prefix="/v1/approvals", tags=["approvals"])


@router.get("")
async def list_approvals(status: str | None = "pending", company_id: str | None = None, p: Principal = Depends(current)) -> list[dict[str, Any]]:
    async with ptx(p) as conn:
        await svc.expire_due(conn, p.tenant_id)
        items = await rows(conn, "SELECT a.id AS approval_id, a.*, c.name AS company_name, t.goal AS task_goal, "
                                 "(SELECT json_build_object('decision', d.decision, 'user_id', d.user_id, 'note', d.note, 'at', d.created_at) "
                                 " FROM approval_decisions d WHERE d.approval_id = a.id) AS decision_record "
                                 "FROM approvals a LEFT JOIN companies c ON c.id = a.company_id JOIN tasks t ON t.id = a.task_id "
                                 "WHERE (CAST(:s AS text) IS NULL OR :s = 'all' OR a.status = :s) AND (CAST(:c AS uuid) IS NULL OR a.company_id = CAST(:c AS uuid)) "
                                 "ORDER BY (a.status = 'pending') DESC, a.expires_at ASC LIMIT 200", {"s": status, "c": company_id})
    for i in items:
        i["action"] = i["requested_action"]
    return items


@router.get("/{aid}")
async def get_approval(aid: str, p: Principal = Depends(current)) -> dict[str, Any]:
    async with ptx(p) as conn:
        a = await one(conn, "SELECT a.*, t.goal AS task_goal FROM approvals a JOIN tasks t ON t.id = a.task_id WHERE a.id = :a", {"a": aid})
    if not a:
        raise NotFound("approval not found")
    return a


class DecideIn(BaseModel):
    decision: str
    note: str | None = None
    modification: dict[str, Any] | None = None


@router.post("/{aid}/decide", dependencies=[Depends(rate_limit("approvals.decide", 10, 60))])
async def decide(aid: str, body: DecideIn, p: Principal = Depends(current)) -> dict[str, Any]:
    async with ptx(p) as conn:
        a = await one(conn, "SELECT company_id FROM approvals WHERE id = :a", {"a": aid})
        if not a:
            raise NotFound("approval not found")
        check_company(p, a["company_id"])
        return await svc.decide(conn, tenant_id=p.tenant_id, approval_id=aid, user=p.as_user(), decision=body.decision,
                                note=body.note, modification=body.modification, step_up_ok=p.step_up_ok())
