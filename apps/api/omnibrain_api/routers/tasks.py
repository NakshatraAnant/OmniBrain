"""Tasks (17.15.1–17.15.3): create with Idempotency-Key, read, list/filter, SSE events with Last-Event-ID replay,
cancel (state machine), retry, reassign, trace."""

from __future__ import annotations

import asyncio
import json
from typing import Any

from fastapi import APIRouter, Depends, Header, Query, Request
from fastapi.responses import JSONResponse, StreamingResponse
from omnibrain.core import audit
from omnibrain.core.db import tenant_tx
from omnibrain.core.errors import Conflict, NotFound, RateLimited
from omnibrain.core.task_state import TERMINAL, emit
from omnibrain.workflows import engine as wf
from pydantic import BaseModel, Field
from sqlalchemy import text

from ..common import clean, one, ptx, rows
from ..security import Principal, check_company, current, idempotency_lookup, idempotency_store, rate_limit

router = APIRouter(prefix="/v1/tasks", tags=["tasks"])


class TaskIn(BaseModel):
    goal: str = Field(min_length=3, max_length=8000)
    company_id: str
    project_id: str | None = None
    attachments: list[str] = Field(default_factory=list)
    budget_usd: float | None = Field(default=None, ge=0.0, le=500)
    autonomy_max: str | None = Field(default=None, pattern="^C[0-8]$")
    require_plan_approval: bool = False


async def start_task(conn: Any, p: Principal, body: TaskIn, idem: str | None, origin: str = "user") -> dict[str, Any]:
    t = await one(conn, "INSERT INTO tasks (tenant_id, company_id, project_id, created_by, goal, status, budget_usd, autonomy_max, "
                        "require_plan_approval, origin, idempotency_key, attachments) VALUES (:t,:c,:p,:u,:g,'queued',coalesce(:b, 2.00),"
                        "coalesce(:a,'C2'),:rpa,:o,:k,CAST(:att AS uuid[])) RETURNING id, status, created_at",
                  {"t": p.tenant_id, "c": body.company_id, "p": body.project_id, "u": p.user_id, "g": body.goal, "b": body.budget_usd,
                   "a": body.autonomy_max, "rpa": body.require_plan_approval, "o": origin, "k": idem, "att": body.attachments})
    await wf.start(conn, tenant_id=p.tenant_id, workflow="task", input={"task_id": t["id"]}, company_id=body.company_id,
                   task_id=t["id"], origin=origin)
    await emit(conn, t["id"], "queued", {"goal": body.goal[:300]})
    await audit.append(conn, p.tenant_id, f"user:{p.user_id}", "task.created", f"task:{t['id']}",
                       {"company_id": body.company_id, "project_id": body.project_id, "request_hash": __import__("hashlib").sha256(
                           body.goal.encode()).hexdigest()[:16], "autonomy_max": body.autonomy_max or "C2"})
    from omnibrain.orchestrator.interpret import interpret
    from omnibrain.orchestrator.planner import annotate, heuristic_plan

    preview = annotate(heuristic_plan(body.goal, interpret(body.goal)))
    return {"task_id": t["id"], "status": "queued", "plan_preview": {"summary": preview["summary"],
            "steps": [{k: s.get(k) for k in ("id", "kind", "specialist", "tool", "purpose", "action_class")} for s in preview["steps"]]}}


@router.post("", status_code=201, dependencies=[Depends(rate_limit("tasks.create", 30, 60))])
async def create_task(body: TaskIn, idempotency_key: str | None = Header(default=None), p: Principal = Depends(current)) -> Any:
    check_company(p, body.company_id, write=True)
    prior = await idempotency_lookup(p, "tasks.create", idempotency_key, body.model_dump())
    if prior:
        return JSONResponse(prior["response"], status_code=prior["status_code"], headers={"Idempotent-Replay": "true"})
    async with ptx(p) as conn:
        if body.project_id:
            pr = await one(conn, "SELECT company_id FROM projects WHERE id = :p", {"p": body.project_id})
            if not pr or pr["company_id"] != body.company_id:
                raise Conflict("project does not belong to this company")
        out = await start_task(conn, p, body, idempotency_key)
        await idempotency_store(conn, p, "tasks.create", idempotency_key, body.model_dump(), out, 201)
    return out


@router.get("")
async def list_tasks(status: str | None = None, company_id: str | None = None, project_id: str | None = None, q: str | None = None,
                     limit: int = Query(50, le=200), offset: int = 0, p: Principal = Depends(current)) -> dict[str, Any]:
    params = {"s": status, "c": company_id, "pr": project_id, "q": f"%{q}%" if q else None, "l": limit, "o": offset}
    where = ("(CAST(:s AS text) IS NULL OR t.status = :s OR (:s = 'waiting' AND t.status = 'awaiting_approval') OR "
             "(:s = 'active' AND t.status NOT IN ('done','failed','cancelled'))) AND (CAST(:c AS uuid) IS NULL OR t.company_id = CAST(:c AS uuid)) "
             "AND (CAST(:pr AS uuid) IS NULL OR t.project_id = CAST(:pr AS uuid)) AND (CAST(:q AS text) IS NULL OR t.goal ILIKE :q)")
    async with ptx(p) as conn:
        items = await rows(conn, f"SELECT t.id, t.goal, t.status, t.status_reason, t.intent, t.company_id, c.name AS company_name, t.project_id, "  # nosec B608 - `where` is a constant predicate; values are bound
                                 f"t.specialist_ids, t.budget_usd, t.autonomy_max, t.assignee, t.origin, t.created_at, t.updated_at, t.ended_at, "
                                 f"(SELECT coalesce(sum(usd),0) FROM cost_events ce WHERE ce.task_id = t.id) AS cost_usd "
                                 f"FROM tasks t JOIN companies c ON c.id = t.company_id WHERE {where} ORDER BY t.created_at DESC LIMIT :l OFFSET :o", params)
        total = (await conn.execute(text(f"SELECT count(*) FROM tasks t WHERE {where}"), params)).scalar_one()  # nosec B608 - constant predicate, bound values
        counts = await rows(conn, "SELECT status, count(*) AS n FROM tasks GROUP BY status")
    return {"items": items, "total": total, "counts": {c["status"]: c["n"] for c in counts}}


@router.get("/{tid}")
async def get_task(tid: str, p: Principal = Depends(current)) -> dict[str, Any]:
    async with ptx(p) as conn:
        t = await one(conn, "SELECT t.*, c.name AS company_name FROM tasks t JOIN companies c ON c.id = t.company_id WHERE t.id = :t", {"t": tid})
        if not t:
            raise NotFound("task not found")
        t["steps"] = await rows(conn, "SELECT s.seq, s.kind, s.name, s.specialist_id, s.status, s.error, s.started_at, s.ended_at, s.output_ref, "
                                      "s.detail FROM steps s WHERE s.task_id = :t ORDER BY s.task_run_id, s.seq", {"t": tid})
        t["approvals"] = await rows(conn, "SELECT id, kind, action_class, status, requested_action, impact, reversibility, provenance, why, "
                                          "expires_at, decided_at, decision_note FROM approvals WHERE task_id = :t ORDER BY created_at", {"t": tid})
        t["cost_usd"] = float((await conn.execute(text("SELECT coalesce(sum(usd),0) FROM cost_events WHERE task_id = :t"), {"t": tid})).scalar_one())
        t["runs"] = await rows(conn, "SELECT id, workflow, status, wait_reason, attempts, error, created_at, updated_at FROM workflow_runs "
                                     "WHERE task_id = :t ORDER BY created_at", {"t": tid})
    return t


@router.get("/{tid}/trace")
async def trace(tid: str, p: Principal = Depends(current)) -> dict[str, Any]:
    async with ptx(p) as conn:
        if not await one(conn, "SELECT id FROM tasks WHERE id = :t", {"t": tid}):
            raise NotFound("task not found")
        spans = await rows(conn, "SELECT * FROM trace_spans WHERE task_id = :t ORDER BY started_at", {"t": tid})
        tools = await rows(conn, "SELECT id, tool, tool_version, specialist_id, action_class, policy_decision, policy_rule_ids, policy_reasons, "
                                 "approval_id, result_status, mode, latency_ms, error, args_redacted, created_at FROM tool_calls WHERE task_id = :t "
                                 "ORDER BY created_at", {"t": tid})
        models = await rows(conn, "SELECT * FROM model_calls WHERE task_id = :t ORDER BY created_at", {"t": tid})
        acts = await rows(conn, "SELECT a.activity_key, a.kind, a.status, a.attempts, a.side_effect, a.started_at, a.ended_at, a.error "
                                "FROM workflow_activities a JOIN workflow_runs r ON r.id = a.run_id WHERE r.task_id = :t ORDER BY a.started_at", {"t": tid})
        costs = await rows(conn, "SELECT kind, model, tool, units, usd, simulated, created_at FROM cost_events WHERE task_id = :t ORDER BY created_at", {"t": tid})
    return {"spans": spans, "tool_calls": tools, "model_calls": models, "activities": acts, "costs": costs}


@router.get("/{tid}/events")
async def events(tid: str, request: Request, last_event_id: str | None = Header(default=None), p: Principal = Depends(current)) -> StreamingResponse:
    async with ptx(p) as conn:
        t = await one(conn, "SELECT id, company_id FROM tasks WHERE id = :t", {"t": tid})
    if not t:
        raise NotFound("task not found")
    key = f"sse:{p.user_id}"
    active = _streams.get(key, 0)
    if active >= 10:
        raise RateLimited("10 concurrent streams per user")
    start = int(last_event_id) if last_event_id and last_event_id.isdigit() else int(request.query_params.get("after", "0") or 0)

    async def gen():  # noqa: ANN202
        _streams[key] = _streams.get(key, 0) + 1
        cursor = start
        idle = 0
        try:
            yield "retry: 2000\n\n"
            while True:
                if await request.is_disconnected():
                    break
                async with tenant_tx(p.tenant_id, p.company_scope()) as conn:
                    evs = (await conn.execute(text("SELECT id, type, data, created_at FROM task_events WHERE task_id = :t AND id > :c ORDER BY id LIMIT 200"),
                                              {"t": tid, "c": cursor})).all()
                    status = (await conn.execute(text("SELECT status FROM tasks WHERE id = :t"), {"t": tid})).scalar_one()
                for e in evs:
                    cursor = e.id
                    yield f"id: {e.id}\nevent: {e.type}\ndata: {json.dumps(clean({'type': e.type, 'data': e.data, 'at': e.created_at}))}\n\n"
                if not evs:
                    idle += 1
                    if status in TERMINAL and idle > 2:
                        yield f"event: end\ndata: {json.dumps({'status': status})}\n\n"
                        break
                    if idle % 30 == 0:
                        yield ": keepalive\n\n"
                await asyncio.sleep(0.4)
        finally:
            _streams[key] = max(0, _streams.get(key, 1) - 1)
    return StreamingResponse(gen(), media_type="text/event-stream", headers={"Cache-Control": "no-cache, no-transform", "X-Accel-Buffering": "no"})


_streams: dict[str, int] = {}


class CancelIn(BaseModel):
    reason: str | None = None


@router.post("/{tid}/cancel")
async def cancel(tid: str, body: CancelIn | None = None, p: Principal = Depends(current)) -> dict[str, Any]:
    async with ptx(p) as conn:
        t = await one(conn, "SELECT id, status, company_id, created_by FROM tasks WHERE id = :t FOR UPDATE", {"t": tid})
        if not t:
            raise NotFound("task not found")
        check_company(p, t["company_id"], write=True)
        if t["status"] in TERMINAL:
            raise Conflict(f"task already {t['status']}")
        runs = await rows(conn, "SELECT id, status FROM workflow_runs WHERE task_id = :t AND status NOT IN ('completed','failed','cancelled')", {"t": tid})
        reason = (body.reason if body else None) or "cancelled by owner"
        for r in runs:
            await wf.signal(conn, tenant_id=p.tenant_id, run_id=r["id"], name="cancel", payload={"reason": reason})
        if not runs:
            from omnibrain.core.task_state import transition

            await transition(conn, tid, "cancelled", reason)
        await emit(conn, tid, "cancelling", {"reason": reason})
        await audit.append(conn, p.tenant_id, f"user:{p.user_id}", "task.cancel_requested", f"task:{tid}", {"reason": reason})
    return {"status": "cancelling"}


@router.post("/{tid}/retry", status_code=201)
async def retry(tid: str, p: Principal = Depends(current)) -> dict[str, Any]:
    async with ptx(p) as conn:
        t = await one(conn, "SELECT * FROM tasks WHERE id = :t", {"t": tid})
        if not t:
            raise NotFound("task not found")
        check_company(p, t["company_id"], write=True)
        if t["status"] not in ("failed", "cancelled"):
            raise Conflict("only failed or cancelled tasks can be retried")
        out = await start_task(conn, p, TaskIn(goal=t["goal"], company_id=t["company_id"], project_id=t["project_id"],
                                               budget_usd=float(t["budget_usd"]), autonomy_max=t["autonomy_max"]), None)
        await conn.execute(text("UPDATE tasks SET parent_task_id = :p WHERE id = :n"), {"p": tid, "n": out["task_id"]})
    return out | {"retry_of": tid}


@router.patch("/{tid}")
async def patch_task(tid: str, body: dict[str, Any], p: Principal = Depends(current)) -> dict[str, Any]:
    async with ptx(p) as conn:
        t = await one(conn, "SELECT company_id FROM tasks WHERE id = :t", {"t": tid})
        if not t:
            raise NotFound("task not found")
        check_company(p, t["company_id"], write=True)
        out = await one(conn, "UPDATE tasks SET assignee = coalesce(:a, assignee), project_id = coalesce(CAST(:pr AS uuid), project_id), "
                              "updated_at = now() WHERE id = :t RETURNING id, assignee, project_id", {"a": body.get("assignee"), "pr": body.get("project_id"), "t": tid})
        await audit.append(conn, p.tenant_id, f"user:{p.user_id}", "task.updated", f"task:{tid}", {"fields": sorted(body)})
    return out
