"""Durable approval service (17.15.4/5, 17.18 approval waits). Approvals carry what/why/impact/reversibility/provenance
and expire (24 h for C3–C4, 72 h for C5–C8 by default). Decisions are recorded exactly once (unique constraint)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

from omnibrain.core import audit
from omnibrain.core.db import jdump
from omnibrain.core.errors import Conflict, Forbidden, NotFound, StepUpRequired
from omnibrain.core.task_state import emit
from omnibrain.workflows.engine import signal
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncConnection

from .action_classes import rank


async def create(conn: AsyncConnection, *, tenant_id: Any, company_id: Any, task_id: Any, kind: str, action_class: str,
                 requested_action: dict[str, Any], impact: dict[str, Any], reversibility: str, provenance: dict[str, Any],
                 why: str, ttl_hours: int, approval_id: str | None = None) -> dict[str, Any]:
    expires = datetime.now(UTC) + timedelta(hours=ttl_hours)
    row = (await conn.execute(text(
        "INSERT INTO approvals (id, tenant_id, company_id, task_id, kind, action_class, requested_action, impact, reversibility, "
        "provenance, why, status, expires_at) VALUES (coalesce(CAST(:id AS uuid), gen_random_uuid()), :t, :c, :task, :k, :ac, "
        "CAST(:ra AS jsonb), CAST(:im AS jsonb), :rev, CAST(:prov AS jsonb), :why, 'pending', :exp) "
        "ON CONFLICT (id) DO UPDATE SET id = EXCLUDED.id RETURNING id, expires_at, status"),
        {"id": approval_id, "t": str(tenant_id), "c": str(company_id) if company_id else None, "task": str(task_id), "k": kind,
         "ac": action_class, "ra": jdump(requested_action), "im": jdump(impact), "rev": reversibility, "prov": jdump(provenance),
         "why": why, "exp": expires})).first()
    await emit(conn, task_id, "approval_required", {"approval_id": str(row.id), "action_class": action_class, "kind": kind,
                                                    "action": requested_action, "impact": impact, "reversibility": reversibility,
                                                    "expires_at": row.expires_at.isoformat()})
    await conn.execute(text(
        "INSERT INTO notifications (tenant_id, company_id, kind, severity, title, body, link) VALUES "
        "(:t, :c, 'approval_required', 'warning', :title, :body, :link)"),
        {"t": str(tenant_id), "c": str(company_id) if company_id else None,
         "title": f"Approval needed ({action_class}): {requested_action.get('summary') or requested_action.get('tool', kind)}",
         "body": why[:300], "link": f"/approvals?id={row.id}"})
    await audit.append(conn, tenant_id, "system:policy", "approval.requested", f"approval:{row.id}",
                       {"task_id": str(task_id), "action_class": action_class, "kind": kind, "tool": requested_action.get("tool")})
    return {"id": str(row.id), "expires_at": row.expires_at, "status": row.status}


async def decide(conn: AsyncConnection, *, tenant_id: Any, approval_id: Any, user: dict[str, Any], decision: str,
                 note: str | None = None, modification: dict[str, Any] | None = None, step_up_ok: bool = False) -> dict[str, Any]:
    if decision not in ("approve", "reject", "modify"):
        raise Conflict("invalid decision")
    ap = (await conn.execute(text("SELECT * FROM approvals WHERE id = :id FOR UPDATE"), {"id": str(approval_id)})).first()
    if ap is None:
        raise NotFound("approval not found")
    if ap.status != "pending":
        raise Conflict(f"approval already {ap.status}", {"status": ap.status})
    if ap.expires_at <= datetime.now(UTC):
        await expire_one(conn, tenant_id, ap)
        raise Conflict("approval expired", {"status": "expired"})
    if user.get("role") not in ("owner", "admin", "approver"):
        raise Forbidden("approver role required")
    amount = (ap.impact or {}).get("amount_inr")
    limit = user.get("approval_limit_inr")
    if amount is not None and limit is not None and float(amount) > float(limit):
        raise Forbidden("amount exceeds your approval limit", {"limit_inr": float(limit), "amount_inr": float(amount)})
    if rank(ap.action_class) >= 5 and not step_up_ok:
        raise StepUpRequired("C5–C8 approvals require recent passkey re-authentication")
    try:
        async with conn.begin_nested():
            await conn.execute(text(
                "INSERT INTO approval_decisions (tenant_id, approval_id, decision, user_id, note) VALUES (:t, :a, :d, :u, :n)"),
                {"t": str(tenant_id), "a": str(approval_id), "d": decision, "u": str(user["id"]), "n": note})
    except IntegrityError as e:
        raise Conflict("decision already recorded") from e
    status = "rejected" if decision == "reject" else "approved"
    await conn.execute(text(
        "UPDATE approvals SET status = :s, decided_by = :u, decided_at = now(), decision_note = :n, modification = CAST(:m AS jsonb) "
        "WHERE id = :id"), {"s": status, "u": str(user["id"]), "n": note, "m": jdump(modification) if modification else None,
                            "id": str(approval_id)})
    run = (await conn.execute(text(
        "SELECT id FROM workflow_runs WHERE task_id = :t AND status NOT IN ('completed','failed','cancelled') ORDER BY created_at DESC LIMIT 1"),
        {"t": str(ap.task_id)})).first()
    if run is not None:
        await signal(conn, tenant_id=tenant_id, run_id=run.id, name=f"approval:{approval_id}",
                     payload={"decision": decision, "status": status, "modification": modification, "by": str(user["id"])})
    await emit(conn, ap.task_id, "approval_decided", {"approval_id": str(approval_id), "status": status, "decision": decision})
    await audit.append(conn, tenant_id, f"user:{user['id']}", f"approval.{status}", f"approval:{approval_id}",
                       {"task_id": str(ap.task_id), "decision": decision, "note": note, "modification": modification,
                        "action_class": ap.action_class})
    return {"approval_id": str(approval_id), "status": status}


async def expire_one(conn: AsyncConnection, tenant_id: Any, ap: Any) -> None:
    await conn.execute(text("UPDATE approvals SET status = 'expired' WHERE id = :id AND status = 'pending'"), {"id": str(ap.id)})
    await conn.execute(text(
        "INSERT INTO approval_decisions (tenant_id, approval_id, decision, note) VALUES (:t, :a, 'expire', 'expired') "
        "ON CONFLICT (approval_id) DO NOTHING"), {"t": str(tenant_id), "a": str(ap.id)})
    run = (await conn.execute(text(
        "SELECT id FROM workflow_runs WHERE task_id = :t AND status NOT IN ('completed','failed','cancelled') ORDER BY created_at DESC LIMIT 1"),
        {"t": str(ap.task_id)})).first()
    if run is not None:  # wake the durable wait so the task fails safely now, not at its original timer
        await signal(conn, tenant_id=tenant_id, run_id=run.id, name=f"approval:{ap.id}", payload={"status": "expired"})
    await audit.append(conn, tenant_id, "system:approvals", "approval.expired", f"approval:{ap.id}", {"task_id": str(ap.task_id)})


async def expire_due(conn: AsyncConnection, tenant_id: Any) -> int:
    rows = (await conn.execute(text(
        "SELECT * FROM approvals WHERE tenant_id = :t AND status = 'pending' AND expires_at <= now() FOR UPDATE SKIP LOCKED"),
        {"t": str(tenant_id)})).all()
    for ap in rows:
        await expire_one(conn, tenant_id, ap)
        run = (await conn.execute(text(
            "SELECT id FROM workflow_runs WHERE task_id = :t AND status = 'waiting' ORDER BY created_at DESC LIMIT 1"),
            {"t": str(ap.task_id)})).first()
        if run:
            await conn.execute(text("UPDATE workflow_runs SET status = 'pending', next_run_at = now() WHERE id = :r"), {"r": str(run.id)})
    return len(rows)
