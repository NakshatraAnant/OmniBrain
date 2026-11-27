"""Operational read models: Main Dashboard, Agent Activity feed, Master Intelligence (plans, routing, budgets),
Specialist Directory, Evaluation results, notifications and Web Push subscriptions."""

from __future__ import annotations

import json
from typing import Any

from fastapi import APIRouter, Depends
from omnibrain.core.config import get_settings
from omnibrain.core.errors import NotFound
from omnibrain.models import get_router
from omnibrain.observability.cost import month_spend, month_start
from omnibrain.specialists import load_all
from pydantic import BaseModel
from sqlalchemy import text

from ..common import one, ptx, rows
from ..security import Principal, current, require_roles

router = APIRouter(prefix="/v1", tags=["ops"])


@router.get("/dashboard")
async def dashboard(p: Principal = Depends(current)) -> dict[str, Any]:
    async with ptx(p) as conn:
        companies = await rows(conn, "SELECT c.id, c.name, c.is_sample, c.industry_pack, "
                                     "(SELECT count(*) FROM tasks t WHERE t.company_id = c.id AND t.status NOT IN ('done','failed','cancelled')) AS active_tasks, "
                                     "(SELECT count(*) FROM approvals a WHERE a.company_id = c.id AND a.status = 'pending') AS pending_approvals, "
                                     "(SELECT coalesce(sum(usd),0) FROM cost_events ce WHERE ce.company_id = c.id AND ce.created_at >= :m) AS spend_usd "
                                     "FROM companies c WHERE c.status = 'active' ORDER BY c.name", {"m": month_start()})
        kpis = await rows(conn, "SELECT k.id, k.company_id, k.name, k.unit, k.target, k.direction, k.warn_pct, "
                                "(SELECT json_agg(json_build_object('d', o.observed_at, 'v', o.value) ORDER BY o.observed_at) FROM kpi_observations o WHERE o.kpi_id = k.id) AS series, "
                                "bool_or(o2.is_sample) AS is_sample FROM kpis k LEFT JOIN kpi_observations o2 ON o2.kpi_id = k.id GROUP BY k.id")
        exceptions = []
        for k in kpis:
            s = k["series"] or []
            if not s or k["target"] is None:
                continue
            last = float(s[-1]["v"])
            gap = (last - float(k["target"])) / float(k["target"]) * 100 if float(k["target"]) else 0
            bad = gap < -k["warn_pct"] if k["direction"] == "up" else gap > k["warn_pct"]
            if bad:
                exceptions.append({"kpi_id": k["id"], "company_id": k["company_id"], "name": k["name"], "last": last, "target": float(k["target"]),
                                   "gap_pct": round(gap, 1), "is_sample": k["is_sample"]})
        approvals = await rows(conn, "SELECT a.id, a.action_class, a.requested_action->>'summary' AS summary, a.expires_at, c.name AS company_name "
                                     "FROM approvals a LEFT JOIN companies c ON c.id = a.company_id WHERE a.status = 'pending' AND a.expires_at > now() "
                                     "ORDER BY a.expires_at LIMIT 10")
        running = await rows(conn, "SELECT t.id, t.goal, t.status, c.name AS company_name, t.updated_at FROM tasks t JOIN companies c ON c.id = t.company_id "
                                   "WHERE t.status NOT IN ('done','failed','cancelled') ORDER BY t.updated_at DESC LIMIT 10")
        alerts = await rows(conn, "SELECT id, kind, severity, title, body, link, created_at, read_at FROM notifications WHERE read_at IS NULL "
                                  "AND severity IN ('warning','critical') ORDER BY created_at DESC LIMIT 10")
        activity = await rows(conn, "SELECT actor, action, target, created_at FROM audit_events ORDER BY seq DESC LIMIT 12")
        total = await month_spend(conn, p.tenant_id, None)
        budget = await one(conn, "SELECT monthly_cap_usd FROM budgets WHERE company_id IS NULL")
        ks = await one(conn, "SELECT reason, activated_at FROM kill_switches WHERE active AND company_id IS NULL LIMIT 1")
        failed24 = (await conn.execute(text("SELECT count(*) FROM tasks WHERE status = 'failed' AND updated_at > now() - interval '24 hours'"))).scalar_one()
        parked = (await conn.execute(text("SELECT count(*) FROM workflow_runs WHERE status = 'failed' AND updated_at > now() - interval '24 hours'"))).scalar_one()
    return {"companies": companies, "kpis": kpis, "kpi_exceptions": exceptions, "pending_approvals": approvals, "running": running,
            "alerts": alerts, "recent_activity": activity, "spend": {"month_usd": float(total), "cap_usd": float(budget["monthly_cap_usd"]) if budget else None},
            "health": {"kill_switch": ks, "failed_tasks_24h": failed24, "parked_workflows_24h": parked, "model_mode": get_router().mode}}


@router.get("/activity")
async def activity(action_class: str | None = None, specialist: str | None = None, company_id: str | None = None, limit: int = 100,
                   p: Principal = Depends(current)) -> dict[str, Any]:
    async with ptx(p) as conn:
        feed = await rows(conn, "SELECT tc.id, tc.created_at, tc.tool, tc.action_class, tc.specialist_id, tc.policy_decision, tc.result_status, tc.mode, "
                                "tc.latency_ms, tc.task_id, tc.company_id, c.name AS company_name, t.goal AS task_goal FROM tool_calls tc "
                                "LEFT JOIN companies c ON c.id = tc.company_id LEFT JOIN tasks t ON t.id = tc.task_id "
                                "WHERE (CAST(:ac AS text) IS NULL OR tc.action_class = :ac) AND (CAST(:sp AS text) IS NULL OR tc.specialist_id = :sp) "
                                "AND (CAST(:c AS uuid) IS NULL OR tc.company_id = CAST(:c AS uuid)) ORDER BY tc.created_at DESC LIMIT :l",
                          {"ac": action_class, "sp": specialist, "c": company_id, "l": min(limit, 300)})
        running = await rows(conn, "SELECT r.id, r.workflow, r.status, r.wait_reason, r.task_id, r.lease_owner, r.updated_at, t.goal FROM workflow_runs r "
                                   "LEFT JOIN tasks t ON t.id = r.task_id WHERE r.status IN ('running','waiting','pending','paused') ORDER BY r.updated_at DESC")
        # anomalies: denied/blocked calls, error bursts, and > 3x usual volume per tool in the last hour
        anomalies = await rows(conn, "WITH h AS (SELECT tool, count(*) AS n FROM tool_calls WHERE created_at > now() - interval '1 hour' GROUP BY tool), "
                                     "d AS (SELECT tool, count(*) / 24.0 AS avg FROM tool_calls WHERE created_at > now() - interval '1 day' GROUP BY tool) "
                                     "SELECT h.tool, h.n AS last_hour, round(d.avg, 2) AS hourly_avg FROM h JOIN d USING (tool) WHERE h.n > 3 * greatest(d.avg, 1)")
        denied = await rows(conn, "SELECT tool, action_class, specialist_id, policy_reasons, created_at, task_id FROM tool_calls WHERE policy_decision = 'deny' "
                                  "ORDER BY created_at DESC LIMIT 20")
    return {"feed": feed, "running": running, "anomalies": anomalies, "denied": denied}


@router.post("/workflow-runs/{rid}/pause")
async def pause_run(rid: str, p: Principal = Depends(require_roles("owner", "admin"))) -> dict[str, Any]:
    async with ptx(p) as conn:
        n = (await conn.execute(text("UPDATE workflow_runs SET status = 'paused', wait_reason = 'paused_by_owner', updated_at = now() "
                                     "WHERE id = :r AND status IN ('pending','waiting')"), {"r": rid})).rowcount
    return {"paused": bool(n), "note": None if n else "run is executing an activity; it pauses at the next boundary via the kill switch"}


@router.post("/workflow-runs/{rid}/resume")
async def resume_run(rid: str, p: Principal = Depends(require_roles("owner", "admin"))) -> dict[str, Any]:
    async with ptx(p) as conn:
        n = (await conn.execute(text("UPDATE workflow_runs SET status = 'pending', wait_reason = NULL, next_run_at = now() WHERE id = :r AND "
                                     "status = 'paused' AND wait_reason = 'paused_by_owner'"), {"r": rid})).rowcount
    return {"resumed": bool(n)}


@router.get("/intelligence")
async def intelligence(p: Principal = Depends(current)) -> dict[str, Any]:
    async with ptx(p) as conn:
        plans = await rows(conn, "SELECT t.id, t.goal, t.status, t.intent, t.specialist_ids, t.plan, t.budget_usd, t.company_id, c.name AS company_name, "
                                 "(SELECT coalesce(sum(usd),0) FROM cost_events ce WHERE ce.task_id = t.id) AS spent_usd, "
                                 "(SELECT data FROM task_events e WHERE e.task_id = t.id AND e.type = 'plan' ORDER BY id DESC LIMIT 1) AS plan_event "
                                 "FROM tasks t JOIN companies c ON c.id = t.company_id WHERE t.plan IS NOT NULL ORDER BY t.created_at DESC LIMIT 40")
        budgets = await rows(conn, "SELECT b.*, c.name AS company_name FROM budgets b LEFT JOIN companies c ON c.id = b.company_id")
    for pl in plans:
        pe = pl.pop("plan_event") or {}
        pl["routing"] = pe.get("routing") if isinstance(pe, dict) else None
    return {"plans": plans, "budgets": budgets, "models": get_router().describe()}


@router.patch("/tasks/{tid}/budget")
async def change_task_budget(tid: str, body: dict[str, Any], p: Principal = Depends(require_roles("owner", "admin"))) -> dict[str, Any]:
    async with ptx(p) as conn:
        t = await one(conn, "UPDATE tasks SET budget_usd = :b, updated_at = now() WHERE id = :t AND status NOT IN ('done','failed','cancelled') "
                            "RETURNING id, budget_usd", {"b": float(body["budget_usd"]), "t": tid})
    if not t:
        raise NotFound("active task not found")
    return t


@router.get("/specialists")
async def specialists(p: Principal = Depends(current)) -> list[dict[str, Any]]:
    from omnibrain.evals.levels import compute_levels

    lv = await compute_levels(p.tenant_id)
    return [s.summary() | {"level": lv.get(s.id)} for s in sorted(load_all().values(), key=lambda s: s.config["catalogue_no"])]


@router.get("/specialists/{sid}")
async def specialist(sid: str, p: Principal = Depends(current)) -> dict[str, Any]:
    from omnibrain.evals.levels import compute_levels

    sp = load_all().get(sid)
    if not sp:
        raise NotFound("specialist not found")
    lv = await compute_levels(p.tenant_id)
    async with ptx(p) as conn:
        history = await rows(conn, "SELECT id, suite, status, total, passed, failed, blocked, suite_passed, model_route, model_mode, config_hash, "
                                   "started_at, ended_at, metrics FROM eval_runs WHERE specialist_id = :s ORDER BY started_at DESC LIMIT 50", {"s": sid})
    return sp.summary() | {"config": sp.config, "prompt": sp.prompt, "level": lv.get(sid), "eval_history": history}


@router.get("/notifications")
async def notifications(p: Principal = Depends(current)) -> list[dict[str, Any]]:
    async with ptx(p) as conn:
        return await rows(conn, "SELECT * FROM notifications ORDER BY created_at DESC LIMIT 100")


@router.post("/notifications/{nid}/read")
async def read_notification(nid: str, p: Principal = Depends(current)) -> dict[str, Any]:
    async with ptx(p) as conn:
        await conn.execute(text("UPDATE notifications SET read_at = now() WHERE id = :n"), {"n": nid})
    return {"id": nid}


@router.post("/notifications/read-all")
async def read_all(p: Principal = Depends(current)) -> dict[str, Any]:
    async with ptx(p) as conn:
        n = (await conn.execute(text("UPDATE notifications SET read_at = now() WHERE read_at IS NULL"))).rowcount
    return {"marked": n}


@router.get("/push/vapid")
async def vapid(p: Principal = Depends(current)) -> dict[str, Any]:
    s = get_settings()
    return {"public_key": s.vapid_public_key, "configured": bool(s.vapid_public_key and s.vapid_private_key)}


class PushSub(BaseModel):
    endpoint: str
    keys: dict[str, str]


@router.post("/push/subscribe", status_code=201)
async def subscribe(body: PushSub, p: Principal = Depends(current)) -> dict[str, Any]:
    async with ptx(p) as conn:
        await conn.execute(text("INSERT INTO push_subscriptions (tenant_id, user_id, endpoint, p256dh, auth) VALUES (:t,:u,:e,:k,:a) "
                                "ON CONFLICT (endpoint) DO UPDATE SET p256dh = EXCLUDED.p256dh, auth = EXCLUDED.auth"),
                           {"t": p.tenant_id, "u": p.user_id, "e": body.endpoint, "k": body.keys.get("p256dh", ""), "a": body.keys.get("auth", "")})
    return {"status": "subscribed"}


@router.post("/push/test")
async def push_test(p: Principal = Depends(current)) -> dict[str, Any]:
    from omnibrain_worker.push import send_push

    return await send_push(p.tenant_id, p.user_id, {"title": "OMNIBRAIN test notification", "body": "Push is working.", "url": "/approvals"})


json  # noqa: B018
