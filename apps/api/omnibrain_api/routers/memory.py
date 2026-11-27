"""Memory Centre API (17.15.8): list/filter, create, correct (If-Match version), confirm/reject, delete (propagating),
export; decisions and prediction ledger with calibration."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Header
from omnibrain.core.errors import NotFound, ValidationFailed
from omnibrain.memory import decisions as dec
from omnibrain.memory import service as mem
from pydantic import BaseModel, Field

from ..common import one, ptx, rows
from ..security import Principal, check_company, current

router = APIRouter(prefix="/v1", tags=["memory"])


@router.get("/memory")
async def list_memory(scope: str | None = None, company_id: str | None = None, project_id: str | None = None, status: str | None = None,
                      q: str | None = None, p: Principal = Depends(current)) -> list[dict[str, Any]]:
    if company_id:
        check_company(p, company_id)
    async with ptx(p) as conn:
        return await rows(conn, "SELECT m.id, m.scope, m.company_id, c.name AS company_name, m.project_id, m.memory_type, m.kind, m.statement, m.value, "
                                "m.source_type, m.source_ref, m.confidence, m.status, m.version, m.lineage_id, m.valid_from, m.valid_to, m.review_at, "
                                "m.superseded_by, m.created_at, m.updated_at, (m.review_at < now()) AS review_due, "
                                "(m.valid_to IS NOT NULL AND m.valid_to < now()) AS expired FROM memory_items m LEFT JOIN companies c ON c.id = m.company_id "
                                "WHERE m.deleted_at IS NULL AND (CAST(:s AS text) IS NULL OR m.scope = :s) "
                                "AND (CAST(:c AS uuid) IS NULL OR m.company_id = CAST(:c AS uuid)) AND (CAST(:p AS uuid) IS NULL OR m.project_id = CAST(:p AS uuid)) "
                                "AND (CAST(:st AS text) IS NULL OR m.status = :st) AND (CAST(:q AS text) IS NULL OR m.statement ILIKE '%' || :q || '%') "
                                "ORDER BY m.updated_at DESC LIMIT 500", {"s": scope, "c": company_id, "p": project_id, "st": status, "q": q})


class MemoryIn(BaseModel):
    scope: str
    statement: str = Field(min_length=3, max_length=1000)
    kind: str = "fact"
    company_id: str | None = None
    project_id: str | None = None
    confidence: str = "confirmed"


@router.post("/memory", status_code=201)
async def create_memory(body: MemoryIn, p: Principal = Depends(current)) -> dict[str, Any]:
    if body.company_id:
        check_company(p, body.company_id, write=True)
    return await mem.capture(tenant_id=p.tenant_id, user_id=p.user_id, scope=body.scope, statement=body.statement, kind=body.kind,
                             company_id=body.company_id, project_id=body.project_id, source_type="user_stated", source_ref=f"user:{p.user_id}",
                             confidence=body.confidence, status="active" if body.confidence == "confirmed" else "candidate")


class MemoryPatch(BaseModel):
    statement: str | None = None
    value: Any = None
    confidence: str | None = None
    valid_to: str | None = None


@router.patch("/memory/{mid}")
async def patch_memory(mid: str, body: MemoryPatch, if_match: str | None = Header(default=None), p: Principal = Depends(current)) -> dict[str, Any]:
    from datetime import datetime

    v = int(if_match.strip('"')) if if_match and if_match.strip('"').isdigit() else None
    vt = datetime.fromisoformat(body.valid_to) if body.valid_to else None
    return await mem.update(tenant_id=p.tenant_id, user_id=p.user_id, memory_id=mid, if_match_version=v, statement=body.statement,
                            value=body.value, confidence=body.confidence, valid_to=vt)


@router.post("/memory/{mid}/review")
async def review(mid: str, body: dict[str, Any], p: Principal = Depends(current)) -> dict[str, Any]:
    return await mem.review(tenant_id=p.tenant_id, user_id=p.user_id, memory_id=mid, action=body.get("action", ""))


@router.delete("/memory/{mid}")
async def delete_memory(mid: str, p: Principal = Depends(current)) -> dict[str, Any]:
    if p.role not in ("owner", "admin"):
        raise ValidationFailed("only the owner can delete memory")
    return await mem.delete(tenant_id=p.tenant_id, user_id=p.user_id, memory_id=mid)


@router.get("/memory/export")
async def export_memory(company_id: str | None = None, p: Principal = Depends(current)) -> dict[str, Any]:
    items = await list_memory(None, company_id, None, None, None, p)
    return {"exported_at": __import__("datetime").datetime.now().isoformat(), "count": len(items), "items": items}


# ---- decisions & predictions ---------------------------------------------------------------------------------------
@router.get("/decisions")
async def list_decisions(company_id: str | None = None, project_id: str | None = None, p: Principal = Depends(current)) -> list[dict[str, Any]]:
    async with ptx(p) as conn:
        return await rows(conn, "SELECT d.*, c.name AS company_name, (SELECT count(*) FROM predictions pr WHERE pr.decision_id = d.id) AS predictions "
                                "FROM decisions d LEFT JOIN companies c ON c.id = d.company_id WHERE (CAST(:c AS uuid) IS NULL OR d.company_id = CAST(:c AS uuid)) "
                                "AND (CAST(:p AS uuid) IS NULL OR d.project_id = CAST(:p AS uuid)) ORDER BY d.created_at DESC LIMIT 300",
                          {"c": company_id, "p": project_id})


class DecisionIn(BaseModel):
    title: str
    company_id: str | None = None
    project_id: str | None = None
    context: str | None = None
    alternatives: list[Any] = Field(default_factory=list)
    assumptions: list[Any] = Field(default_factory=list)
    expected_outcomes: list[dict[str, Any]] = Field(default_factory=list)
    confidence: str | None = None
    confidence_reason: str | None = None
    reversibility: str | None = None
    status: str = "proposed"


@router.post("/decisions", status_code=201)
async def create_decision(body: DecisionIn, p: Principal = Depends(current)) -> dict[str, Any]:
    if body.company_id:
        check_company(p, body.company_id, write=True)
    return await dec.create(tenant_id=p.tenant_id, user_id=p.user_id, company_id=body.company_id, project_id=body.project_id, title=body.title,
                            context=body.context, alternatives=body.alternatives, assumptions=body.assumptions,
                            expected_outcomes=body.expected_outcomes, confidence=body.confidence, confidence_reason=body.confidence_reason,
                            reversibility=body.reversibility, status=body.status)


@router.patch("/decisions/{did}")
async def patch_decision(did: str, body: dict[str, Any], p: Principal = Depends(current)) -> dict[str, Any]:
    await dec.set_status(tenant_id=p.tenant_id, user_id=p.user_id, decision_id=did, status=body["status"], lessons=body.get("lessons"),
                         actual_outcomes=body.get("actual_outcomes"))
    return {"decision_id": did, "status": body["status"]}


@router.get("/predictions")
async def list_predictions(company_id: str | None = None, p: Principal = Depends(current)) -> dict[str, Any]:
    async with ptx(p) as conn:
        items = await rows(conn, "SELECT pr.*, d.title AS decision_title FROM predictions pr LEFT JOIN decisions d ON d.id = pr.decision_id "
                                 "WHERE (CAST(:c AS uuid) IS NULL OR pr.company_id = CAST(:c AS uuid)) ORDER BY pr.horizon_date", {"c": company_id})
    return {"items": items, "calibration": dec.calibration(items)}


@router.post("/predictions/{pid}/resolve")
async def resolve_prediction(pid: str, body: dict[str, Any], p: Principal = Depends(current)) -> dict[str, Any]:
    if "actual" not in body:
        raise ValidationFailed("actual is required")
    return await dec.resolve_prediction(tenant_id=p.tenant_id, user_id=p.user_id, prediction_id=pid, actual=float(body["actual"]))


@router.get("/decisions/{did}")
async def get_decision(did: str, p: Principal = Depends(current)) -> dict[str, Any]:
    async with ptx(p) as conn:
        d = await one(conn, "SELECT * FROM decisions WHERE id = :d", {"d": did})
        if not d:
            raise NotFound("decision not found")
        d["predictions"] = await rows(conn, "SELECT * FROM predictions WHERE decision_id = :d", {"d": did})
    return d
