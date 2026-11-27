"""Task state machine (17.18): queued → planning → (awaiting_approval ↔ running) → verifying → done;
failed and cancelled reachable from every non-terminal state."""

from __future__ import annotations

from typing import Any

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection

from .db import jdump
from .errors import Conflict

TERMINAL = {"done", "failed", "cancelled"}
TRANSITIONS: dict[str, set[str]] = {
    "queued": {"planning"},
    "planning": {"awaiting_approval", "running"},
    "awaiting_approval": {"running", "planning"},
    "running": {"awaiting_approval", "verifying"},
    "verifying": {"running", "done"},
}
for _s in TRANSITIONS:
    TRANSITIONS[_s] |= {"failed", "cancelled"}


def can_transition(src: str, dst: str) -> bool:
    return dst in TRANSITIONS.get(src, set())


async def transition(conn: AsyncConnection, task_id: Any, dst: str, reason: str | None = None) -> str:
    row = (await conn.execute(text("SELECT status FROM tasks WHERE id = :id FOR UPDATE"), {"id": str(task_id)})).first()
    if row is None:
        raise Conflict("task not found")
    src = row.status
    if src == dst:
        return src
    if not can_transition(src, dst):
        raise Conflict(f"illegal task transition {src} → {dst}", {"from": src, "to": dst})
    await conn.execute(text(
        "UPDATE tasks SET status = :s, status_reason = coalesce(:r, status_reason), updated_at = now(), "
        "started_at = CASE WHEN :s = 'planning' AND started_at IS NULL THEN now() ELSE started_at END, "
        "ended_at = CASE WHEN :s IN ('done','failed','cancelled') THEN now() ELSE ended_at END WHERE id = :id"),
        {"s": dst, "r": reason, "id": str(task_id)})
    await emit(conn, task_id, "status", {"from": src, "to": dst, "reason": reason})
    return src


async def emit(conn: AsyncConnection, task_id: Any, type_: str, data: dict[str, Any]) -> int:
    r = await conn.execute(text(
        "INSERT INTO task_events (tenant_id, company_id, task_id, type, data) "
        "SELECT tenant_id, company_id, id, :ty, CAST(:d AS jsonb) FROM tasks WHERE id = :id RETURNING id"),
        {"ty": type_, "d": jdump(data), "id": str(task_id)})
    return int(r.scalar_one())
