"""Append-only, per-tenant hash-chained audit log (ADR-008, 17.8).

The chain hash is computed inside Postgres (audit_append) under a per-tenant advisory lock; verification
recomputes it independently here so a tampered row, a deleted row or a re-ordered row is detected.
"""

from __future__ import annotations

import hashlib
import json
import uuid
from datetime import UTC, datetime
from typing import Any

from omnibrain.observability.redaction import redact
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection


def canonical(details: dict[str, Any]) -> str:
    return json.dumps(redact(details), sort_keys=True, separators=(",", ":"), default=str, ensure_ascii=False)


async def append(conn: AsyncConnection, tenant_id: uuid.UUID | str, actor: str, action: str,
                 target: str | None = None, details: dict[str, Any] | None = None) -> int:
    res = await conn.execute(
        text("SELECT audit_append(:t, :a, :ac, :tg, :d)"),
        {"t": str(tenant_id), "a": actor, "ac": action, "tg": target, "d": canonical(details or {})},
    )
    return int(res.scalar_one())


def _ts(dt: datetime) -> str:
    return dt.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def compute_hash(prev: str | None, tenant_id: str, seq: int, actor: str, action: str, target: str | None,
                 details_hash: str, created_at: datetime) -> str:
    payload = "|".join([prev or "GENESIS", tenant_id, str(seq), actor, action, target or "", details_hash, _ts(created_at)])
    return hashlib.sha256(payload.encode()).hexdigest()


async def verify_chain(conn: AsyncConnection, tenant_id: uuid.UUID | str) -> dict[str, Any]:
    """Walk the tenant's chain in seq order. Returns {ok, checked, failures:[...]} — failures are surfaced in the UI."""
    rows = (await conn.execute(
        text("SELECT id, seq, actor, action, target, details, details_hash, prev_hash, hash, created_at "
             "FROM audit_events WHERE tenant_id = :t ORDER BY seq"), {"t": str(tenant_id)})).all()
    failures: list[dict[str, Any]] = []
    prev: str | None = None
    expected_seq = 1
    for r in rows:
        m = r._mapping
        if m["seq"] != expected_seq:
            failures.append({"seq": m["seq"], "id": m["id"], "problem": f"sequence gap (expected {expected_seq})"})
            expected_seq = m["seq"]
        if hashlib.sha256(m["details"].encode()).hexdigest() != m["details_hash"]:
            failures.append({"seq": m["seq"], "id": m["id"], "problem": "details do not match details_hash"})
        if m["prev_hash"] != prev:
            failures.append({"seq": m["seq"], "id": m["id"], "problem": "prev_hash does not link to previous event"})
        recomputed = compute_hash(m["prev_hash"], str(tenant_id), m["seq"], m["actor"], m["action"], m["target"],
                                  m["details_hash"], m["created_at"])
        if recomputed != m["hash"]:
            failures.append({"seq": m["seq"], "id": m["id"], "problem": "hash mismatch (row altered)"})
        prev = m["hash"]
        expected_seq += 1
    return {"ok": not failures, "checked": len(rows), "failures": failures[:50], "head": prev,
            "verified_at": datetime.now(UTC).isoformat()}
