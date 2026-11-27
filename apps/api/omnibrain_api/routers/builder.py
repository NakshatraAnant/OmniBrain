"""Workflow Builder (17.7.14): versioned workflow/playbook definitions (trigger → steps → gates → approvals),
validation, dry run (policy simulation of every step, no side effects), publish, run, schedules."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

from fastapi import APIRouter, Depends
from omnibrain.core import audit
from omnibrain.core.db import jdump
from omnibrain.core.errors import Conflict, NotFound, ValidationFailed
from omnibrain.policy.engine import PolicyContext
from omnibrain.policy.store import active_policy, kill_switch_active
from omnibrain.tools import registry
from omnibrain.workflows import engine as wf
from pydantic import BaseModel, Field

from ..common import one, ptx, rows
from ..security import Principal, check_company, current, require_roles

router = APIRouter(prefix="/v1/workflows", tags=["workflows"])

TEMPLATES = [
    {"name": "Weekly portfolio review", "source_playbook": "17.6.9 Managing multiple businesses",
     "spec": {"trigger": {"type": "schedule", "interval_minutes": 10080},
              "steps": [{"id": "n1", "type": "tool", "tool": "knowledge.search", "args": {"query": "weekly KPI review", "k": 8}, "specialist": "analytics"},
                        {"id": "n2", "type": "task", "goal": "Summarise this week's KPIs, exceptions and pending approvals", "specialist": "delivery"},
                        {"id": "n3", "type": "gate", "condition": "verification_passed"},
                        {"id": "n4", "type": "tool", "tool": "task.create", "args": {"goal": "Follow up on KPI exceptions"}, "specialist": "delivery"}]}},
    {"name": "Campaign launch (paused drafts → approval)", "source_playbook": "17.6.3 Building a marketing campaign",
     "spec": {"trigger": {"type": "manual"},
              "steps": [{"id": "n1", "type": "tool", "tool": "compute.calculator", "args": {"calculator": "break_even_roas", "params": {"cm_ratio": 0.45}},
                         "specialist": "growth"},
                        {"id": "n2", "type": "tool", "tool": "ads.create_campaign_draft", "args": {"platform": "meta", "objective": "sales",
                                                                                                 "daily_budget_inr": 5000, "name": "Festive prospecting"},
                         "specialist": "growth"},
                        {"id": "n3", "type": "approval", "summary": "Owner approves activation"},
                        {"id": "n4", "type": "tool", "tool": "ads.activate_campaign", "args": {"platform": "meta", "draft_id": "{{n2.draft_id}}"},
                         "specialist": "growth"}]}},
    {"name": "Monthly cash runway check", "source_playbook": "Vol IV 13-week cash",
     "spec": {"trigger": {"type": "schedule", "interval_minutes": 43200},
              "steps": [{"id": "n1", "type": "tool", "tool": "accounting.read", "args": {"report": "balance_sheet"}, "specialist": "finance"},
                        {"id": "n2", "type": "task", "goal": "Compute runway from the latest balance sheet and flag if below 9 months", "specialist": "finance"}]}},
]


def validate_spec(spec: dict[str, Any]) -> list[dict[str, Any]]:
    errs = []
    steps = spec.get("steps")
    if not isinstance(steps, list) or not steps:
        return [{"node": None, "error": "workflow needs at least one step"}]
    ids = set()
    for s in steps:
        sid = s.get("id")
        if not sid or sid in ids:
            errs.append({"node": sid, "error": "missing or duplicate node id"})
        ids.add(sid)
        t = s.get("type")
        if t not in ("tool", "task", "gate", "approval"):
            errs.append({"node": sid, "error": f"unknown node type {t}"})
        if t == "tool":
            c = registry.get(s.get("tool", ""))
            if c is None:
                errs.append({"node": sid, "error": f"unknown tool {s.get('tool')}"})
            else:
                args = {k: v for k, v in (s.get("args") or {}).items() if not (isinstance(v, str) and v.startswith("{{"))}
                req = [r for r in c.input_schema.get("required", []) if r not in args and r != "company_id"
                       and not any(isinstance(v, str) and v.startswith("{{") for k, v in (s.get("args") or {}).items() if k == r)]
                if req:
                    errs.append({"node": sid, "error": f"missing required args: {req}"})
        if t == "task" and not s.get("goal"):
            errs.append({"node": sid, "error": "task node needs a goal"})
    trig = spec.get("trigger", {})
    if trig.get("type") == "schedule" and int(trig.get("interval_minutes", 0)) < 5:
        errs.append({"node": "trigger", "error": "schedule interval must be >= 5 minutes"})
    return errs


@router.get("/templates")
async def templates(p: Principal = Depends(current)) -> list[dict[str, Any]]:
    return TEMPLATES


@router.get("")
async def list_defs(p: Principal = Depends(current)) -> list[dict[str, Any]]:
    async with ptx(p) as conn:
        return await rows(conn, "SELECT d.*, c.name AS company_name, (SELECT count(*) FROM schedules s WHERE s.workflow_definition_id = d.id) AS schedules "
                                "FROM workflow_definitions d LEFT JOIN companies c ON c.id = d.company_id ORDER BY d.name, d.version DESC")


class DefIn(BaseModel):
    name: str = Field(min_length=2, max_length=120)
    company_id: str | None = None
    description: str | None = None
    spec: dict[str, Any]
    source_playbook: str | None = None


@router.post("", status_code=201)
async def create_def(body: DefIn, p: Principal = Depends(current)) -> dict[str, Any]:
    check_company(p, body.company_id, write=True)
    errs = validate_spec(body.spec)
    async with ptx(p) as conn:
        v = (await one(conn, "SELECT coalesce(max(version), 0) + 1 AS v FROM workflow_definitions WHERE name = :n", {"n": body.name}))["v"]
        d = await one(conn, "INSERT INTO workflow_definitions (tenant_id, company_id, name, description, version, status, spec, source_playbook, created_by) "
                            "VALUES (:t,:c,:n,:d,:v,'draft',CAST(:s AS jsonb),:sp,:u) RETURNING *",
                      {"t": p.tenant_id, "c": body.company_id, "n": body.name, "d": body.description, "v": v, "s": jdump(body.spec),
                       "sp": body.source_playbook, "u": p.user_id})
    return d | {"validation_errors": errs}


@router.put("/{did}")
async def update_def(did: str, body: DefIn, p: Principal = Depends(current)) -> dict[str, Any]:
    async with ptx(p) as conn:
        d = await one(conn, "SELECT * FROM workflow_definitions WHERE id = :d", {"d": did})
        if not d:
            raise NotFound("workflow not found")
        if d["status"] == "published":
            raise Conflict("published versions are immutable — create a new version")
        out = await one(conn, "UPDATE workflow_definitions SET spec = CAST(:s AS jsonb), description = :de, company_id = :c WHERE id = :d RETURNING *",
                        {"s": jdump(body.spec), "de": body.description, "c": body.company_id, "d": did})
    return out | {"validation_errors": validate_spec(body.spec)}


@router.post("/{did}/dry-run")
async def dry_run(did: str, p: Principal = Depends(current)) -> dict[str, Any]:
    async with ptx(p) as conn:
        d = await one(conn, "SELECT * FROM workflow_definitions WHERE id = :d", {"d": did})
        if not d:
            raise NotFound("workflow not found")
        eng = await active_policy(conn, p.tenant_id, d["company_id"])
        ks = await kill_switch_active(conn, p.tenant_id, d["company_id"])
    errs = validate_spec(d["spec"])
    results = []
    for s in d["spec"].get("steps", []):
        if s.get("type") == "tool" and registry.get(s.get("tool", "")):
            t = registry.get(s["tool"])
            dec = eng.evaluate(PolicyContext(tool=t.name, action_class=t.action_class, args=s.get("args") or {}, specialist_id=s.get("specialist", "delivery"),
                                             tenant_id=p.tenant_id, company_id=d["company_id"], task={"origin": "workflow", "autonomy_max": "C8"},
                                             tool_enabled=t.implemented, channel=t.channel, kill_switch_active=ks))
            results.append({"node": s["id"], "tool": t.name, "action_class": t.action_class, "decision": dec.decision, "reasons": dec.reasons})
        elif s.get("type") == "approval":
            results.append({"node": s["id"], "decision": "require_approval", "reasons": ["explicit approval node"]})
        else:
            results.append({"node": s["id"], "decision": "allow" if s.get("type") != "task" else "runs orchestrator task (C0–C2 autonomous)",
                            "reasons": []})
    return {"validation_errors": errs, "steps": results, "side_effects": "none (dry run evaluates policy only)"}


@router.post("/{did}/publish")
async def publish(did: str, p: Principal = Depends(require_roles("owner", "admin"))) -> dict[str, Any]:
    async with ptx(p) as conn:
        d = await one(conn, "SELECT * FROM workflow_definitions WHERE id = :d", {"d": did})
        if not d:
            raise NotFound("workflow not found")
        errs = validate_spec(d["spec"])
        if errs:
            raise ValidationFailed("fix validation errors before publishing", {"errors": errs})
        await conn.execute(__import__("sqlalchemy").text("UPDATE workflow_definitions SET status = 'archived' WHERE name = :n AND status = 'published'"),
                           {"n": d["name"]})
        out = await one(conn, "UPDATE workflow_definitions SET status = 'published', published_at = now() WHERE id = :d RETURNING *", {"d": did})
        trig = d["spec"].get("trigger", {})
        if trig.get("type") == "schedule" and d["company_id"]:
            await conn.execute(__import__("sqlalchemy").text(
                "INSERT INTO schedules (tenant_id, company_id, name, workflow_definition_id, interval_minutes, next_run_at, created_by) "
                "VALUES (:t,:c,:n,:d,:i,:nx,:u)"), {"t": p.tenant_id, "c": d["company_id"], "n": d["name"], "d": did,
                                                   "i": int(trig["interval_minutes"]), "nx": datetime.now(UTC) + timedelta(minutes=int(trig["interval_minutes"])),
                                                   "u": p.user_id})
        await audit.append(conn, p.tenant_id, f"user:{p.user_id}", "workflow.published", f"workflow:{did}", {"name": d["name"], "version": d["version"]})
    return out


@router.post("/{did}/run", status_code=201)
async def run(did: str, body: dict[str, Any] | None = None, p: Principal = Depends(current)) -> dict[str, Any]:
    async with ptx(p) as conn:
        d = await one(conn, "SELECT * FROM workflow_definitions WHERE id = :d", {"d": did})
        if not d or d["status"] != "published":
            raise Conflict("only published workflows can run")
        company = (body or {}).get("company_id") or d["company_id"]
        check_company(p, company, write=True)
        t = await one(conn, "INSERT INTO tasks (tenant_id, company_id, created_by, goal, status, origin) VALUES (:t,:c,:u,:g,'queued','workflow') RETURNING id",
                      {"t": p.tenant_id, "c": company, "u": p.user_id, "g": f"Workflow: {d['name']} v{d['version']}"})
        rid = await wf.start(conn, tenant_id=p.tenant_id, workflow="playbook", company_id=company, task_id=t["id"], origin="workflow",
                             input={"definition_id": did, "task_id": t["id"]})
    return {"task_id": t["id"], "run_id": rid}


@router.get("/schedules")
async def schedules(p: Principal = Depends(current)) -> list[dict[str, Any]]:
    async with ptx(p) as conn:
        return await rows(conn, "SELECT s.*, c.name AS company_name, d.name AS workflow_name FROM schedules s JOIN companies c ON c.id = s.company_id "
                                "LEFT JOIN workflow_definitions d ON d.id = s.workflow_definition_id ORDER BY s.next_run_at")


@router.patch("/schedules/{sid}")
async def patch_schedule(sid: str, body: dict[str, Any], p: Principal = Depends(require_roles("owner", "admin"))) -> dict[str, Any]:
    async with ptx(p) as conn:
        s = await one(conn, "UPDATE schedules SET enabled = coalesce(:e, enabled) WHERE id = :s RETURNING *", {"e": body.get("enabled"), "s": sid})
    if not s:
        raise NotFound("schedule not found")
    return s
