"""Versioned policy storage, kill switch state, and the inputs the engine needs from the database."""

from __future__ import annotations

import hashlib
import json
from datetime import UTC, datetime
from typing import Any

from omnibrain.core import audit
from omnibrain.core.db import jdump
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection

from .engine import PolicyEngine, load_default_policy


def _hash(doc: dict[str, Any]) -> str:
    return hashlib.sha256(json.dumps(doc, sort_keys=True).encode()).hexdigest()


async def ensure_default(conn: AsyncConnection, tenant_id: Any) -> None:
    exists = (await conn.execute(text("SELECT 1 FROM policies WHERE tenant_id = :t AND company_id IS NULL LIMIT 1"),
                                 {"t": str(tenant_id)})).first()
    if not exists:
        doc = load_default_policy()
        await conn.execute(text(
            "INSERT INTO policies (tenant_id, name, rule, version, active, source_hash, note) "
            "VALUES (:t, :n, CAST(:r AS jsonb), 1, true, :h, 'seeded from config/policies/default.yaml')"),
            {"t": str(tenant_id), "n": doc["name"], "r": jdump(doc), "h": _hash(doc)})


async def active_policy(conn: AsyncConnection, tenant_id: Any, company_id: Any | None = None) -> PolicyEngine:
    row = None
    if company_id:
        row = (await conn.execute(text(
            "SELECT rule, version FROM policies WHERE tenant_id = :t AND company_id = :c AND active ORDER BY version DESC LIMIT 1"),
            {"t": str(tenant_id), "c": str(company_id)})).first()
    if row is None:
        row = (await conn.execute(text(
            "SELECT rule, version FROM policies WHERE tenant_id = :t AND company_id IS NULL AND active ORDER BY version DESC LIMIT 1"),
            {"t": str(tenant_id)})).first()
    if row is None:
        return PolicyEngine()
    return PolicyEngine(row.rule, row.version)


async def save_version(conn: AsyncConnection, tenant_id: Any, user_id: Any, doc: dict[str, Any], company_id: Any | None,
                       note: str | None) -> int:
    cur = (await conn.execute(text(
        "SELECT coalesce(max(version), 0) FROM policies WHERE tenant_id = :t AND company_id IS NOT DISTINCT FROM :c AND name = :n"),
        {"t": str(tenant_id), "c": str(company_id) if company_id else None, "n": doc.get("name", "default")})).scalar_one()
    version = int(cur) + 1
    doc = {**doc, "version": version}
    await conn.execute(text("UPDATE policies SET active = false WHERE tenant_id = :t AND company_id IS NOT DISTINCT FROM :c"),
                       {"t": str(tenant_id), "c": str(company_id) if company_id else None})
    await conn.execute(text(
        "INSERT INTO policies (tenant_id, company_id, name, rule, version, active, source_hash, note, created_by) "
        "VALUES (:t, :c, :n, CAST(:r AS jsonb), :v, true, :h, :note, :u)"),
        {"t": str(tenant_id), "c": str(company_id) if company_id else None, "n": doc.get("name", "default"), "r": jdump(doc),
         "v": version, "h": _hash(doc), "note": note, "u": str(user_id)})
    await audit.append(conn, tenant_id, f"user:{user_id}", "policy.version_created", f"policy:{doc.get('name')}",
                       {"version": version, "company_id": company_id, "hash": _hash(doc), "note": note})
    return version


async def kill_switch_active(conn: AsyncConnection, tenant_id: Any, company_id: Any | None) -> bool:
    row = (await conn.execute(text(
        "SELECT 1 FROM kill_switches WHERE tenant_id = :t AND active AND (company_id IS NULL OR company_id IS NOT DISTINCT FROM :c) LIMIT 1"),
        {"t": str(tenant_id), "c": str(company_id) if company_id else None})).first()
    return row is not None


async def activate_kill_switch(conn: AsyncConnection, tenant_id: Any, user_id: Any, company_id: Any | None, reason: str) -> dict[str, Any]:
    row = (await conn.execute(text(
        "INSERT INTO kill_switches (tenant_id, company_id, reason, activated_by) VALUES (:t, :c, :r, :u) RETURNING id, activated_at"),
        {"t": str(tenant_id), "c": str(company_id) if company_id else None, "r": reason, "u": str(user_id)})).first()
    # Pause scheduled workflows at their next activity boundary; schedules stop firing.
    await conn.execute(text(
        "UPDATE schedules SET paused_by_killswitch = true WHERE tenant_id = :t AND (CAST(:c AS uuid) IS NULL OR company_id = CAST(:c AS uuid))"),
        {"t": str(tenant_id), "c": str(company_id) if company_id else None})
    await conn.execute(text(
        "UPDATE workflow_runs SET status = 'paused', wait_reason = 'kill_switch', updated_at = now() "
        "WHERE tenant_id = :t AND status IN ('pending','waiting') AND (CAST(:c AS uuid) IS NULL OR company_id = CAST(:c AS uuid))"),
        {"t": str(tenant_id), "c": str(company_id) if company_id else None})
    await conn.execute(text(
        "INSERT INTO notifications (tenant_id, company_id, kind, severity, title, body, link) VALUES "
        "(:t, :c, 'kill_switch', 'critical', 'Kill switch activated', :r, '/settings')"),
        {"t": str(tenant_id), "c": str(company_id) if company_id else None, "r": reason})
    await audit.append(conn, tenant_id, f"user:{user_id}", "killswitch.activated", f"company:{company_id}" if company_id else "global",
                       {"reason": reason, "at": datetime.now(UTC).isoformat()})
    return {"id": str(row.id), "status": "paused", "scope": str(company_id) if company_id else "global"}


async def release_kill_switch(conn: AsyncConnection, tenant_id: Any, user_id: Any, company_id: Any | None) -> int:
    n = (await conn.execute(text(
        "UPDATE kill_switches SET active = false, released_by = :u, released_at = now() "
        "WHERE tenant_id = :t AND active AND company_id IS NOT DISTINCT FROM :c"),
        {"t": str(tenant_id), "u": str(user_id), "c": str(company_id) if company_id else None})).rowcount
    if not await kill_switch_active(conn, tenant_id, company_id):
        await conn.execute(text(
            "UPDATE schedules SET paused_by_killswitch = false WHERE tenant_id = :t AND (CAST(:c AS uuid) IS NULL OR company_id = CAST(:c AS uuid))"),
            {"t": str(tenant_id), "c": str(company_id) if company_id else None})
        await conn.execute(text(
            "UPDATE workflow_runs SET status = 'pending', wait_reason = NULL, next_run_at = now(), updated_at = now() "
            "WHERE tenant_id = :t AND status = 'paused' AND wait_reason = 'kill_switch' AND (CAST(:c AS uuid) IS NULL OR company_id = CAST(:c AS uuid))"),
            {"t": str(tenant_id), "c": str(company_id) if company_id else None})
    await audit.append(conn, tenant_id, f"user:{user_id}", "killswitch.released", f"company:{company_id}" if company_id else "global", {})
    return n or 0


async def writes_today(conn: AsyncConnection, tenant_id: Any, company_id: Any, action_class: str) -> int:
    r = await conn.execute(text(
        "SELECT count(*) FROM tool_calls WHERE tenant_id = :t AND company_id IS NOT DISTINCT FROM :c AND action_class = :ac "
        "AND policy_decision = 'allow' AND created_at >= date_trunc('day', now())"),
        {"t": str(tenant_id), "c": str(company_id) if company_id else None, "ac": action_class})
    return int(r.scalar_one())
