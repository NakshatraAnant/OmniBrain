"""Governance: policies (versioned, simulate), tool registry (enable/disable, contracts, health), kill switch,
audit log (filter, export, hash-chain verify), costs & budgets, export and deletion requests, settings, system mode."""

from __future__ import annotations

import io
import json
import zipfile
from datetime import UTC, datetime
from typing import Any

from fastapi import APIRouter, Depends, Query
from fastapi.responses import Response
from omnibrain.core import audit
from omnibrain.core.config import get_settings
from omnibrain.core.db import jdump
from omnibrain.core.errors import NotFound, ValidationFailed
from omnibrain.core.storage import get_store
from omnibrain.models import get_router
from omnibrain.observability.cost import month_spend, month_start
from omnibrain.policy.action_classes import DESCRIPTIONS, PERMISSION_MATRIX
from omnibrain.policy.engine import PolicyContext
from omnibrain.policy.store import (
    activate_kill_switch,
    active_policy,
    kill_switch_active,
    release_kill_switch,
    save_version,
)
from omnibrain.tools import registry
from omnibrain.tools.connectors.base import PROVIDERS
from pydantic import BaseModel, Field
from sqlalchemy import text

from ..common import clean, one, ptx, rows
from ..security import Principal, check_company, current, require_roles, require_step_up

router = APIRouter(prefix="/v1", tags=["governance"])


# ---- policies --------------------------------------------------------------------------------------------------------
@router.get("/policies")
async def get_policies(company_id: str | None = None, p: Principal = Depends(current)) -> dict[str, Any]:
    async with ptx(p) as conn:
        eng = await active_policy(conn, p.tenant_id, company_id)
        history = await rows(conn, "SELECT id, company_id, name, version, active, source_hash, note, created_by, created_at FROM policies "
                                   "ORDER BY created_at DESC LIMIT 50")
    return {"active": eng.doc, "version": eng.version, "history": history, "matrix": PERMISSION_MATRIX,
            "action_classes": {k: {"name": v[0], "default": v[1], "reversibility": v[2]} for k, v in DESCRIPTIONS.items()},
            "max_enabled_action_class": get_settings().max_enabled_action_class}


class PolicyPut(BaseModel):
    policy: dict[str, Any]
    company_id: str | None = None
    note: str | None = None


@router.put("/policies")
async def put_policy(body: PolicyPut, p: Principal = Depends(require_roles("owner", "admin"))) -> dict[str, Any]:
    doc = body.policy
    if not isinstance(doc.get("rules"), list) or "defaults" not in doc:
        raise ValidationFailed("policy must contain defaults and rules")
    from omnibrain.policy.engine import PolicyEngine

    eng = PolicyEngine(doc)  # validate rules compile against a probe context
    for ac in ("C0", "C3", "C5"):
        eng.evaluate(PolicyContext("probe", ac, {}, "growth", p.tenant_id, None))
    async with ptx(p) as conn:
        v = await save_version(conn, p.tenant_id, p.user_id, doc, body.company_id, body.note)
    return {"version": v}


class SimIn(BaseModel):
    tool: str
    args: dict[str, Any] = Field(default_factory=dict)
    context: dict[str, Any] = Field(default_factory=dict)


@router.post("/policies/simulate")
async def simulate(body: SimIn, p: Principal = Depends(require_roles("owner", "admin"))) -> dict[str, Any]:
    t = registry.get(body.tool)
    if t is None:
        raise NotFound(f"unknown tool {body.tool}")
    c = body.context
    company_id = c.get("company_id")
    async with ptx(p) as conn:
        eng = await active_policy(conn, p.tenant_id, company_id)
        ks = await kill_switch_active(conn, p.tenant_id, company_id)
        en = (await conn.execute(text("SELECT enabled FROM tool_settings WHERE tool = :n"), {"n": t.name})).scalar_one_or_none()
        await audit.append(conn, p.tenant_id, f"user:{p.user_id}", "policy.simulated", f"tool:{t.name}", {"context": c})
    d = eng.evaluate(PolicyContext(tool=t.name, action_class=t.action_class, args=body.args, specialist_id=c.get("specialist", "growth"),
                                   tenant_id=p.tenant_id, company_id=company_id,
                                   task={"company_id": company_id, "autonomy_max": c.get("autonomy_max", "C8"), "origin": c.get("origin", "user"),
                                         "influenced_by_untrusted_content": bool(c.get("influenced_by_untrusted_content"))},
                                   company=c.get("company", {}), tool_enabled=t.implemented and (en if en is not None else True),
                                   channel=t.channel, kill_switch_active=ks, writes_today=int(c.get("writes_today", 0)),
                                   usual_volume=c.get("usual_volume"), planned_volume=c.get("planned_volume")))
    return {"decision": d.decision, "rule_ids": d.rule_ids, "reasons": d.reasons, "action_class": t.action_class,
            "approval_ttl_hours": d.approval_ttl_hours, "policy_version": d.policy_version}


# ---- tools -----------------------------------------------------------------------------------------------------------
@router.get("/tools")
async def tools(p: Principal = Depends(current)) -> list[dict[str, Any]]:
    async with ptx(p) as conn:
        settings = {r["tool"]: r for r in await rows(conn, "SELECT tool, enabled, note, updated_at FROM tool_settings")}
        stats = {r["tool"]: r for r in await rows(conn, "SELECT tool, count(*) AS calls, count(*) FILTER (WHERE result_status = 'error') AS errors, "
                                                        "avg(latency_ms) AS avg_latency_ms, max(created_at) AS last_used FROM tool_calls "
                                                        "WHERE created_at > now() - interval '7 days' GROUP BY tool")}
    out = []
    flag = get_settings().max_enabled_action_class
    for t in registry.all_tools(include_test=get_settings().is_dev):
        s = settings.get(t.name, {})
        st = stats.get(t.name, {})
        enabled = t.implemented and s.get("enabled", True) and t.action_class <= flag
        err_rate = (st.get("errors", 0) / st["calls"]) if st.get("calls") else 0
        health = "disabled" if not enabled else ("degraded" if err_rate > 0.2 else "healthy")
        out.append(t.public() | {"enabled": enabled, "health": health, "calls_7d": st.get("calls", 0), "errors_7d": st.get("errors", 0),
                                 "avg_latency_ms": st.get("avg_latency_ms"), "last_used": clean(st.get("last_used")),
                                 "disabled_reason": None if enabled else ("not implemented in v1" if not t.implemented else
                                                                          ("feature flag" if t.action_class > flag else s.get("note") or "disabled by owner")),
                                 "granted_to": [sid for sid, row in PERMISSION_MATRIX.items() if row.get(t.action_class) != "N"]})
    return out


@router.patch("/tools/{name}")
async def toggle_tool(name: str, body: dict[str, Any], p: Principal = Depends(require_roles("owner", "admin"))) -> dict[str, Any]:
    if registry.get(name) is None:
        raise NotFound("unknown tool")
    enabled = bool(body.get("enabled"))
    async with ptx(p) as conn:
        await conn.execute(text("INSERT INTO tool_settings (tenant_id, tool, enabled, note, updated_by) VALUES (:t,:n,:e,:note,:u) "
                                "ON CONFLICT (tenant_id, tool) DO UPDATE SET enabled = :e, note = :note, updated_by = :u, updated_at = now()"),
                           {"t": p.tenant_id, "n": name, "e": enabled, "note": body.get("note"), "u": p.user_id})
        await audit.append(conn, p.tenant_id, f"user:{p.user_id}", "tool.enabled" if enabled else "tool.disabled", f"tool:{name}", {})
    return {"tool": name, "enabled": enabled}


# ---- kill switch -----------------------------------------------------------------------------------------------------
class KillIn(BaseModel):
    scope: str = "global"
    reason: str = Field(min_length=3)


@router.get("/killswitch")
async def ks_status(p: Principal = Depends(current)) -> list[dict[str, Any]]:
    async with ptx(p) as conn:
        return await rows(conn, "SELECT k.*, c.name AS company_name FROM kill_switches k LEFT JOIN companies c ON c.id = k.company_id "
                                "ORDER BY k.activated_at DESC LIMIT 20")


@router.post("/killswitch")
async def killswitch(body: KillIn, p: Principal = Depends(require_roles("owner"))) -> dict[str, Any]:
    if p.auth_method == "passkey" or not get_settings().dev_login_enabled:
        require_step_up(p)
    company = None if body.scope == "global" else body.scope
    async with ptx(p) as conn:
        return await activate_kill_switch(conn, p.tenant_id, p.user_id, company, body.reason)


@router.delete("/killswitch")
async def release(scope: str = "global", p: Principal = Depends(require_roles("owner"))) -> dict[str, Any]:
    if p.auth_method == "passkey" or not get_settings().dev_login_enabled:
        require_step_up(p)
    async with ptx(p) as conn:
        n = await release_kill_switch(conn, p.tenant_id, p.user_id, None if scope == "global" else scope)
    return {"released": n}


# ---- audit -----------------------------------------------------------------------------------------------------------
@router.get("/audit")
async def audit_list(action: str | None = None, actor: str | None = None, target: str | None = None, since: str | None = None,
                     limit: int = Query(100, le=500), before_seq: int | None = None, p: Principal = Depends(current)) -> dict[str, Any]:
    async with ptx(p) as conn:
        items = await rows(conn, "SELECT id, seq, actor, action, target, details, details_hash, prev_hash, hash, created_at FROM audit_events "
                                 "WHERE (CAST(:a AS text) IS NULL OR action ILIKE :a || '%') AND (CAST(:ac AS text) IS NULL OR actor ILIKE '%' || :ac || '%') "
                                 "AND (CAST(:t AS text) IS NULL OR target ILIKE '%' || :t || '%') AND (CAST(:s AS timestamptz) IS NULL OR created_at >= CAST(:s AS timestamptz)) "
                                 "AND (CAST(:b AS bigint) IS NULL OR seq < :b) ORDER BY seq DESC LIMIT :l",
                           {"a": action, "ac": actor, "t": target, "s": since, "b": before_seq, "l": limit})
    for i in items:
        try:
            i["details"] = json.loads(i["details"])
        except (TypeError, json.JSONDecodeError):
            pass
    return {"items": items}


@router.get("/audit/verify")
async def audit_verify(p: Principal = Depends(current)) -> dict[str, Any]:
    async with ptx(p) as conn:
        return await audit.verify_chain(conn, p.tenant_id)


@router.get("/audit/export")
async def audit_export(p: Principal = Depends(require_roles("owner", "admin", "auditor"))) -> Response:
    async with ptx(p) as conn:
        items = await rows(conn, "SELECT seq, actor, action, target, details, details_hash, prev_hash, hash, created_at FROM audit_events ORDER BY seq")
        await audit.append(conn, p.tenant_id, f"user:{p.user_id}", "audit.exported", None, {"rows": len(items)})
    body = "\n".join(json.dumps(i, default=str) for i in items)
    return Response(body, media_type="application/x-ndjson", headers={"Content-Disposition": "attachment; filename=audit.ndjson"})


# ---- costs -----------------------------------------------------------------------------------------------------------
@router.get("/costs")
async def costs(p: Principal = Depends(current)) -> dict[str, Any]:
    async with ptx(p) as conn:
        m = month_start()
        by_company = await rows(conn, "SELECT c.id, c.name, coalesce(sum(ce.usd),0) AS usd, coalesce(sum(ce.usd) FILTER (WHERE ce.simulated),0) AS simulated_usd, "
                                      "(SELECT monthly_cap_usd FROM budgets b WHERE b.company_id = c.id) AS cap_usd FROM companies c "
                                      "LEFT JOIN cost_events ce ON ce.company_id = c.id AND ce.created_at >= :m GROUP BY c.id ORDER BY usd DESC", {"m": m})
        by_kind = await rows(conn, "SELECT kind, coalesce(sum(usd),0) AS usd, count(*) AS events FROM cost_events WHERE created_at >= :m GROUP BY kind", {"m": m})
        by_model = await rows(conn, "SELECT model, coalesce(sum(usd),0) AS usd, sum(units) AS tokens, count(*) AS calls FROM cost_events "
                                    "WHERE kind = 'model' AND created_at >= :m GROUP BY model ORDER BY usd DESC", {"m": m})
        by_specialist = await rows(conn, "SELECT coalesce(specialist_id, 'unattributed') AS specialist, coalesce(sum(usd),0) AS usd FROM cost_events "
                                         "WHERE created_at >= :m GROUP BY 1 ORDER BY usd DESC", {"m": m})
        top_tasks = await rows(conn, "SELECT t.id, t.goal, c.name AS company_name, coalesce(sum(ce.usd),0) AS usd FROM cost_events ce JOIN tasks t ON t.id = ce.task_id "
                                     "JOIN companies c ON c.id = t.company_id WHERE ce.created_at >= :m GROUP BY t.id, c.name ORDER BY usd DESC LIMIT 10", {"m": m})
        daily = await rows(conn, "SELECT date_trunc('day', created_at)::date AS day, sum(usd) AS usd FROM cost_events WHERE created_at >= :m GROUP BY 1 ORDER BY 1", {"m": m})
        tb = await one(conn, "SELECT monthly_cap_usd, hard_cap, alert_thresholds FROM budgets WHERE company_id IS NULL")
        total = await month_spend(conn, p.tenant_id, None)
        alerts = await rows(conn, "SELECT a.*, c.name AS company_name FROM budget_alerts a LEFT JOIN companies c ON c.id = a.company_id "
                                  "WHERE a.month = :m ORDER BY a.created_at DESC", {"m": m})
        model_calls = (await conn.execute(text("SELECT count(*) FROM model_calls WHERE created_at >= :m"), {"m": m})).scalar_one()
        metered = (await conn.execute(text("SELECT count(*) FROM cost_events WHERE kind = 'model' AND created_at >= :m"), {"m": m})).scalar_one()
    cap = float(tb["monthly_cap_usd"]) if tb else None
    state = "normal" if not cap else ("capped" if float(total) >= cap else "warning" if float(total) >= 0.8 * cap else "normal")
    return {"month": m.isoformat(), "total_usd": float(total), "tenant_budget": tb, "state": state, "by_company": by_company, "by_kind": by_kind,
            "by_model": by_model, "by_specialist": by_specialist, "top_tasks": top_tasks, "daily": daily, "alerts": alerts,
            "metering_gap": {"model_calls": model_calls, "metered_model_events": metered, "ok": model_calls == metered},
            "model_mode": get_router().mode}


class BudgetIn(BaseModel):
    company_id: str | None = None
    monthly_cap_usd: float = Field(ge=0)
    hard_cap: bool = True
    alert_thresholds: list[int] = Field(default_factory=lambda: [50, 80, 100])


@router.put("/budgets")
async def put_budget(body: BudgetIn, p: Principal = Depends(require_roles("owner", "admin"))) -> dict[str, Any]:
    async with ptx(p) as conn:
        await conn.execute(text("DELETE FROM budgets WHERE company_id IS NOT DISTINCT FROM :c"), {"c": body.company_id})
        b = await one(conn, "INSERT INTO budgets (tenant_id, company_id, monthly_cap_usd, hard_cap, alert_thresholds) VALUES (:t,:c,:cap,:h,:a) RETURNING *",
                      {"t": p.tenant_id, "c": body.company_id, "cap": body.monthly_cap_usd, "h": body.hard_cap, "a": body.alert_thresholds})
        await audit.append(conn, p.tenant_id, f"user:{p.user_id}", "budget.set", f"company:{body.company_id}" if body.company_id else "tenant",
                           {"cap_usd": body.monthly_cap_usd, "hard": body.hard_cap})
    return b


# ---- export & deletion -----------------------------------------------------------------------------------------------
@router.post("/export")
async def export(body: dict[str, Any] | None = None, p: Principal = Depends(require_roles("owner"))) -> Response:
    company_id = (body or {}).get("company_id")
    if company_id:
        check_company(p, company_id)
    buf = io.BytesIO()
    async with ptx(p) as conn:
        tables = {"companies": "SELECT * FROM companies", "projects": "SELECT * FROM projects", "tasks": "SELECT * FROM tasks",
                  "decisions": "SELECT * FROM decisions", "predictions": "SELECT * FROM predictions",
                  "memory_items": "SELECT id, scope, company_id, project_id, kind, statement, confidence, status, version, created_at FROM memory_items WHERE deleted_at IS NULL",
                  "documents": "SELECT id, title, collection, company_id, licence, status, current_version, created_at FROM documents WHERE status <> 'deleted'",
                  "artifacts": "SELECT id, title, kind, company_id, task_id, hash, created_at FROM artifacts WHERE deleted_at IS NULL",
                  "approvals": "SELECT * FROM approvals", "audit_events": "SELECT * FROM audit_events ORDER BY seq"}
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
            counts = {}
            for name, sql in tables.items():
                data = await rows(conn, sql)
                if company_id:
                    data = [d for d in data if d.get("company_id") in (company_id, None) or name == "audit_events"]
                counts[name] = len(data)
                z.writestr(f"{name}.json", json.dumps(data, default=str, indent=1))
            z.writestr("manifest.json", json.dumps({"exported_at": datetime.now(UTC).isoformat(), "tenant_id": p.tenant_id,
                                                    "company_id": company_id, "counts": counts}, indent=1))
        await audit.append(conn, p.tenant_id, f"user:{p.user_id}", "data.exported", f"company:{company_id}" if company_id else "tenant", counts)
    return Response(buf.getvalue(), media_type="application/zip", headers={"Content-Disposition": "attachment; filename=omnibrain-export.zip"})


@router.post("/delete-request", status_code=202)
async def delete_request(body: dict[str, Any], p: Principal = Depends(require_roles("owner"))) -> dict[str, Any]:
    kind = body.get("kind")
    target = body.get("target_id")
    if kind not in ("memory", "document", "company", "project"):
        raise ValidationFailed("kind must be memory, document, company or project")
    if body.get("confirm") != f"delete {kind} {target}":
        raise ValidationFailed(f"confirm must read exactly: 'delete {kind} {target}'")
    if kind == "memory":
        from omnibrain.memory.service import delete

        return await delete(tenant_id=p.tenant_id, user_id=p.user_id, memory_id=target)
    if kind == "document":
        from omnibrain.retrieval.ingest import hard_delete

        cert = await hard_delete(p.tenant_id, p.user_id, target)
        async with ptx(p) as conn:
            await conn.execute(text("INSERT INTO deletion_requests (tenant_id, kind, target_id, status, requested_by, completed_at, certificate) "
                                    "VALUES (:t, 'document', :i, 'completed', :u, now(), CAST(:c AS jsonb))"),
                               {"t": p.tenant_id, "i": target, "u": p.user_id, "c": jdump(cert)})
        return {"status": "completed", "certificate": cert}
    async with ptx(p) as conn:
        if kind == "company":
            await conn.execute(text("UPDATE companies SET status = 'deleting' WHERE id = :i"), {"i": target})
        req = await one(conn, "INSERT INTO deletion_requests (tenant_id, company_id, kind, target_id, requested_by) VALUES "
                              "(:t, CASE WHEN :k = 'company' THEN CAST(:i AS uuid) END, :k, :i, :u) RETURNING id, due_by",
                        {"t": p.tenant_id, "k": kind, "i": target, "u": p.user_id})
        await audit.append(conn, p.tenant_id, f"user:{p.user_id}", "deletion.requested", f"{kind}:{target}", {"request": req["id"]})
    return {"status": "pending", **req}


@router.get("/deletion-requests")
async def deletion_requests(p: Principal = Depends(current)) -> list[dict[str, Any]]:
    async with ptx(p) as conn:
        return await rows(conn, "SELECT * FROM deletion_requests ORDER BY requested_at DESC LIMIT 200")


# ---- settings & system -----------------------------------------------------------------------------------------------
@router.get("/settings")
async def get_settings_api(p: Principal = Depends(current)) -> dict[str, Any]:
    async with ptx(p) as conn:
        kv = {r["key"]: r["value"] for r in await rows(conn, "SELECT key, value FROM settings")}
    s = get_settings()
    return {"tenant": kv, "models": get_router().describe(), "retention": kv.get("retention", {"traces_months": 12, "web_fetch_days": 90,
                                                                                                "artifacts": "until deleted"}),
            "security": {"session_idle_minutes": s.session_idle_minutes, "session_absolute_hours": s.session_absolute_hours,
                         "dev_login_enabled": s.dev_login_enabled, "step_up_window_minutes": s.step_up_window_minutes,
                         "egress_allowlist": s.egress_allowlist.split(","), "max_enabled_action_class": s.max_enabled_action_class},
            "embedding": {"provider": s.embedding_provider, "model": s.embedding_model, "reranker": s.reranker}}


@router.put("/settings/{key}")
async def put_setting(key: str, body: dict[str, Any], p: Principal = Depends(require_roles("owner", "admin"))) -> dict[str, Any]:
    if key not in ("retention", "notifications", "digest", "display"):
        raise ValidationFailed("unknown settings section")
    async with ptx(p) as conn:
        await conn.execute(text("INSERT INTO settings (tenant_id, key, value) VALUES (:t, :k, CAST(:v AS jsonb)) ON CONFLICT (tenant_id, key) "
                                "DO UPDATE SET value = EXCLUDED.value, updated_at = now()"), {"t": p.tenant_id, "k": key, "v": jdump(body)})
        await audit.append(conn, p.tenant_id, f"user:{p.user_id}", "settings.updated", f"settings:{key}", body)
    return {"key": key, "value": body}


@router.get("/system")
async def system(p: Principal = Depends(current)) -> dict[str, Any]:
    import asyncio

    from omnibrain.retrieval.embeddings import get_embedder

    s = get_settings()
    embedder = await asyncio.to_thread(get_embedder)  # first call loads the model: never block the event loop on it
    sandbox = {"status": "unreachable"}
    try:
        from omnibrain.tools.sandbox_client import health

        sandbox = await health()
    except Exception as e:  # noqa: BLE001 - reported as health state
        sandbox = {"status": "unreachable", "error": type(e).__name__}
    async with ptx(p) as conn:
        ks = await kill_switch_active(conn, p.tenant_id, None)
        workers = await rows(conn, "SELECT status, count(*) AS n FROM workflow_runs GROUP BY status")
    providers = {k: v.public() for k, v in PROVIDERS.items()}
    return {"env": s.env, "model": get_router().describe(), "embedding": embedder.name, "sandbox": sandbox, "kill_switch_global": ks,
            "workflows": {w["status"]: w["n"] for w in workers}, "web_search": s.web_search_provider, "providers": providers,
            "object_store": s.object_store, "dev_login_enabled": s.dev_login_enabled,
            "push": {"vapid_configured": bool(s.vapid_public_key and s.vapid_private_key)}}


get_store  # noqa: B018
