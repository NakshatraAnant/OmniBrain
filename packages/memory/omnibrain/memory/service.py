"""Memory service (14.4 / 14.5): capture → consolidation (dedupe / supersede / flag conflict) → scoped retrieval with
labels → owner review/correction (new version supersedes old) → expiry/review jobs → deletion propagation.

Scope rules: a task in company X / project P may read user-scope memory, company X memory and project P memory.
Nothing else. Enforced by SQL predicates here AND by RLS company scope on the transaction (tenant_tx company_scope).
Conversation text is never auto-promoted to confirmed memory: extracted items start as 'candidate' (tentative)."""

from __future__ import annotations

import hashlib
import re
from datetime import UTC, datetime, timedelta
from typing import Any

from omnibrain.core import audit
from omnibrain.core.db import jdump, tenant_tx
from omnibrain.core.errors import Conflict, NotFound, ValidationFailed
from omnibrain.retrieval.embeddings import get_embedder, to_pgvector
from sqlalchemy import text

KIND_TO_TYPE = {"preference": "user", "metric": "company", "policy": "company", "fact": "semantic", "lesson": "knowledge",
                "procedure": "procedural", "event": "episodic"}
REVIEW_DAYS = {"metric": 90, "fact": 180, "policy": 180, "preference": 365, "lesson": 365, "procedure": 90, "event": 3650}


def normalise(statement: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"[^\w\s%₹.]", "", statement.lower())).strip()


def statement_hash(statement: str) -> str:
    return hashlib.sha256(normalise(statement).encode()).hexdigest()


def _subject(statement: str) -> str:
    """Subject key used to detect conflicting facts: text before the first verb-ish separator / number."""
    s = normalise(statement)
    m = re.split(r"\b(is|are|was|were|=|:|equals|of)\b|\d", s, maxsplit=1)
    return m[0].strip()[:80] if m else s[:80]


def _scope_fields(scope: str, company_id: str | None, project_id: str | None) -> tuple[str | None, str | None]:
    if scope == "user":
        return None, None
    if scope == "company":
        if not company_id:
            raise ValidationFailed("company scope requires company_id")
        return company_id, None
    if scope == "project":
        if not (company_id and project_id):
            raise ValidationFailed("project scope requires company_id and project_id")
        return company_id, project_id
    raise ValidationFailed("invalid scope")


async def capture(*, tenant_id: str, user_id: str, scope: str, statement: str, kind: str, company_id: str | None = None,
                  project_id: str | None = None, source_type: str = "user_stated", source_ref: str | None = None,
                  confidence: str = "tentative", value: Any = None, status: str = "candidate",
                  memory_type: str | None = None, valid_to: datetime | None = None) -> dict[str, Any]:
    company_id, project_id = _scope_fields(scope, company_id, project_id)
    statement = statement.strip()
    if not (3 <= len(statement) <= 1000):
        raise ValidationFailed("statement must be 3–1000 characters")
    h = statement_hash(statement)
    vec = to_pgvector(get_embedder().embed([statement])[0])
    async with tenant_tx(tenant_id) as conn:
        # 1. exact duplicate in the same scope → reinforce instead of duplicating
        dup = (await conn.execute(text(
            "SELECT id, confidence, status FROM memory_items WHERE statement_hash = :h AND scope = :s AND company_id IS NOT DISTINCT FROM :c "
            "AND project_id IS NOT DISTINCT FROM :p AND status IN ('candidate','active') AND deleted_at IS NULL"),
            {"h": h, "s": scope, "c": company_id, "p": project_id})).first()
        if dup:
            if confidence == "confirmed" and dup.confidence != "confirmed":
                await conn.execute(text("UPDATE memory_items SET confidence = 'confirmed', status = 'active', updated_at = now() WHERE id = :i"),
                                   {"i": str(dup.id)})
            return {"memory_id": str(dup.id), "outcome": "duplicate"}
        # 2. near-duplicate / conflict check within the same scope (semantic neighbours)
        near = (await conn.execute(text(
            "SELECT id, statement, confidence, lineage_id, version, embedding <=> CAST(:v AS vector) AS dist FROM memory_items "
            "WHERE scope = :s AND company_id IS NOT DISTINCT FROM :c AND project_id IS NOT DISTINCT FROM :p "
            "AND status IN ('candidate','active') AND deleted_at IS NULL ORDER BY embedding <=> CAST(:v AS vector) LIMIT 3"),
            {"v": vec, "s": scope, "c": company_id, "p": project_id})).all()
        outcome, supersedes, conflict_with = "created", None, None
        for n in near:
            if n.dist is not None and n.dist < 0.04:
                return {"memory_id": str(n.id), "outcome": "near_duplicate"}
            if _subject(n.statement) and _subject(n.statement) == _subject(statement) and normalise(n.statement) != normalise(statement):
                if confidence == "confirmed" and source_type in ("user_stated", "connector", "document"):
                    supersedes = n  # newer, confirmed, source-linked statement supersedes (14.4.3)
                else:
                    conflict_with = n
                break
        lineage = str(supersedes.lineage_id) if supersedes else None
        version = (supersedes.version + 1) if supersedes else 1
        review_at = datetime.now(UTC) + timedelta(days=REVIEW_DAYS.get(kind, 180))
        row = (await conn.execute(text(
            "INSERT INTO memory_items (tenant_id, owner_user_id, scope, company_id, project_id, memory_type, kind, statement, value, "
            "source_type, source_ref, confidence, status, version, lineage_id, review_at, valid_to, statement_hash, embedding) "
            "VALUES (:t,:u,:s,:c,:p,:mt,:k,:st,CAST(:val AS jsonb),:srct,:srcr,:conf,:status,:ver,coalesce(CAST(:lin AS uuid), gen_random_uuid()),"
            ":rev,:vt,:h,CAST(:emb AS vector)) RETURNING id"),
            {"t": tenant_id, "u": user_id, "s": scope, "c": company_id, "p": project_id,
             "mt": memory_type or ({"user": "user", "company": "company", "project": "project"}[scope] if kind in ("preference", "metric", "policy")
                                   else KIND_TO_TYPE.get(kind, "semantic")),
             "k": kind, "st": statement, "val": jdump(value) if value is not None else None, "srct": source_type, "srcr": source_ref,
             "conf": confidence, "status": "active" if confidence == "confirmed" else status, "ver": version, "lin": lineage,
             "rev": review_at, "vt": valid_to, "h": h, "emb": vec})).first()
        mid = str(row.id)
        if supersedes:
            await conn.execute(text("UPDATE memory_items SET status = 'superseded', superseded_by = :n, updated_at = now() WHERE id = :o"),
                               {"n": mid, "o": str(supersedes.id)})
            outcome = "superseded_previous"
        if conflict_with:
            outcome = "conflict_flagged"
            await conn.execute(text(
                "INSERT INTO notifications (tenant_id, company_id, kind, severity, title, body, link) VALUES "
                "(:t, :c, 'memory_conflict', 'warning', 'Memory conflict needs review', :b, '/memory?tab=review')"),
                {"t": tenant_id, "c": company_id, "b": f"New: “{statement[:120]}” vs existing: “{conflict_with.statement[:120]}”"})
        await audit.append(conn, tenant_id, f"user:{user_id}" if source_type == "user_stated" else "system:memory", "memory.captured",
                           f"memory:{mid}", {"scope": scope, "company_id": company_id, "project_id": project_id, "kind": kind,
                                             "outcome": outcome, "source_type": source_type, "source_ref": source_ref})
    return {"memory_id": mid, "outcome": outcome, "conflict_with": str(conflict_with.id) if conflict_with else None}


async def retrieve(*, tenant_id: str, query: str, company_id: str | None, project_id: str | None, k: int = 8,
                   for_external: bool = False, include_candidates: bool = False) -> list[dict[str, Any]]:
    """Scoped retrieval ranked by relevance, confidence and recency; labelled for context injection (14.4.3)."""
    vec = to_pgvector(get_embedder().embed([query], query=True)[0])
    statuses = ["active"] + (["candidate"] if include_candidates else [])
    # RLS: restrict the transaction to the task's company (and tenant-level rows), so other companies are invisible.
    scope = [company_id] if company_id else ""
    async with tenant_tx(tenant_id, scope) as conn:
        rows = (await conn.execute(text(
            "SELECT id, scope, company_id, project_id, kind, memory_type, statement, confidence, source_type, source_ref, created_at, "
            "updated_at, review_at, valid_to, allow_external, (embedding <=> CAST(:v AS vector)) AS dist, "
            "ts_rank_cd(tsv, plainto_tsquery('english', :q)) AS kw FROM memory_items "
            "WHERE deleted_at IS NULL AND status = ANY(:st) AND (valid_to IS NULL OR valid_to > now()) AND ("
            "  scope = 'user' OR (scope = 'company' AND company_id = CAST(:c AS uuid)) "
            "  OR (scope = 'project' AND company_id = CAST(:c AS uuid) AND project_id = CAST(:p AS uuid))) "
            "ORDER BY embedding <=> CAST(:v AS vector) LIMIT 40"),
            {"v": vec, "q": query, "st": statuses, "c": company_id, "p": project_id})).all()
    conf_w = {"confirmed": 1.0, "likely": 0.8, "tentative": 0.6}
    now = datetime.now(UTC)
    out = []
    for r in rows:
        if for_external and r.scope == "user" and not r.allow_external:
            continue  # private owner memory excluded from external-communication tasks (14.2.9)
        age_days = (now - (r.updated_at or r.created_at)).days
        rel = max(0.0, 1 - float(r.dist or 1)) + 0.3 * float(r.kw or 0)
        score = rel * conf_w[r.confidence] * (0.9 if age_days > 180 else 1.0)
        review_due = r.review_at is not None and r.review_at < now
        label = f"[{r.scope} memory, {r.confidence}, {(r.updated_at or r.created_at).date().isoformat()}{', review due' if review_due else ''}]"
        out.append({"memory_id": str(r.id), "scope": r.scope, "company_id": str(r.company_id) if r.company_id else None,
                    "project_id": str(r.project_id) if r.project_id else None, "kind": r.kind, "memory_type": r.memory_type,
                    "statement": r.statement, "confidence": r.confidence, "source_type": r.source_type, "source_ref": r.source_ref,
                    "label": label, "score": round(score, 4), "review_due": review_due})
    out.sort(key=lambda x: x["score"], reverse=True)
    return out[:k]


async def update(*, tenant_id: str, user_id: str, memory_id: str, if_match_version: int | None, statement: str | None = None,
                 value: Any = None, confidence: str | None = None, valid_to: datetime | None = None) -> dict[str, Any]:
    """Correction creates a new version that supersedes the old one (14.4.3). If-Match version check (17.15.8)."""
    async with tenant_tx(tenant_id) as conn:
        cur = (await conn.execute(text("SELECT * FROM memory_items WHERE id = :i AND deleted_at IS NULL FOR UPDATE"), {"i": memory_id})).first()
        if cur is None:
            raise NotFound("memory item not found")
        if if_match_version is not None and cur.version != if_match_version:
            raise Conflict("version mismatch", {"current_version": cur.version})
        if cur.status == "superseded":
            raise Conflict("memory item already superseded", {"superseded_by": str(cur.superseded_by)})
        new_statement = statement.strip() if statement else cur.statement
        vec = to_pgvector(get_embedder().embed([new_statement])[0]) if statement else None
        row = (await conn.execute(text(
            "INSERT INTO memory_items (tenant_id, owner_user_id, scope, company_id, project_id, memory_type, kind, statement, value, source_type, "
            "source_ref, confidence, status, version, lineage_id, valid_from, valid_to, review_at, statement_hash, allow_external, embedding) "
            "SELECT tenant_id, :u, scope, company_id, project_id, memory_type, kind, :st, coalesce(CAST(:val AS jsonb), value), 'user_stated', "
            "'correction:' || id::text, coalesce(:conf, 'confirmed'), 'active', version + 1, lineage_id, valid_from, coalesce(:vt, valid_to), "
            "now() + interval '180 days', :h, allow_external, coalesce(CAST(:emb AS vector), embedding) FROM memory_items WHERE id = :i RETURNING id, version"),
            {"u": user_id, "st": new_statement, "val": jdump(value) if value is not None else None, "conf": confidence, "vt": valid_to,
             "h": statement_hash(new_statement), "emb": vec, "i": memory_id})).first()
        await conn.execute(text("UPDATE memory_items SET status = 'superseded', superseded_by = :n, updated_at = now() WHERE id = :i"),
                           {"n": str(row.id), "i": memory_id})
        await audit.append(conn, tenant_id, f"user:{user_id}", "memory.corrected", f"memory:{memory_id}",
                           {"new_id": str(row.id), "new_version": row.version})
    return {"memory_id": str(row.id), "version": row.version, "supersedes": memory_id}


async def review(*, tenant_id: str, user_id: str, memory_id: str, action: str) -> dict[str, Any]:
    if action not in ("confirm", "reject"):
        raise ValidationFailed("action must be confirm or reject")
    async with tenant_tx(tenant_id) as conn:
        n = (await conn.execute(text(
            "UPDATE memory_items SET status = :s, confidence = CASE WHEN :s = 'active' THEN 'confirmed' ELSE confidence END, "
            "updated_at = now(), review_at = now() + interval '180 days' WHERE id = :i AND deleted_at IS NULL AND status IN ('candidate','active')"),
            {"s": "active" if action == "confirm" else "rejected", "i": memory_id})).rowcount
        if not n:
            raise NotFound("memory item not reviewable")
        await audit.append(conn, tenant_id, f"user:{user_id}", f"memory.{action}ed", f"memory:{memory_id}", {})
    return {"memory_id": memory_id, "status": "active" if action == "confirm" else "rejected"}


async def delete(*, tenant_id: str, user_id: str, memory_id: str) -> dict[str, Any]:
    """Soft delete now (excluded from retrieval immediately, embedding nulled); the propagation job hard-deletes the row,
    its prior versions and derived summaries within 24 h and writes a deletion certificate (no content)."""
    async with tenant_tx(tenant_id) as conn:
        cur = (await conn.execute(text("SELECT id, lineage_id, company_id FROM memory_items WHERE id = :i AND deleted_at IS NULL"),
                                  {"i": memory_id})).first()
        if cur is None:
            raise NotFound("memory item not found")
        await conn.execute(text(
            "UPDATE memory_items SET deleted_at = now(), status = 'deleted', embedding = NULL, updated_at = now() WHERE lineage_id = :l"),
            {"l": str(cur.lineage_id)})
        req = (await conn.execute(text(
            "INSERT INTO deletion_requests (tenant_id, company_id, kind, target_id, requested_by) VALUES (:t, :c, 'memory', :i, :u) RETURNING id"),
            {"t": tenant_id, "c": str(cur.company_id) if cur.company_id else None, "i": memory_id, "u": user_id})).first()
        await audit.append(conn, tenant_id, f"user:{user_id}", "memory.deletion_requested", f"memory:{memory_id}",
                           {"deletion_request": str(req.id), "lineage": str(cur.lineage_id)})
    return {"memory_id": memory_id, "status": "deleted", "deletion_request_id": str(req.id), "hard_delete_due_within_hours": 24}


async def propagate_deletions(tenant_id: str) -> int:
    """Deletion job: hard-delete soft-deleted memory lineages (row + embeddings + FTS index entries) and complete requests."""
    done = 0
    async with tenant_tx(tenant_id) as conn:
        reqs = (await conn.execute(text(
            "SELECT id, target_id, kind FROM deletion_requests WHERE status = 'pending' AND kind = 'memory' FOR UPDATE SKIP LOCKED"))).all()
        for r in reqs:
            lin = (await conn.execute(text("SELECT lineage_id FROM memory_items WHERE id = :i"), {"i": str(r.target_id)})).first()
            n = 0
            if lin:
                await conn.execute(text("UPDATE memory_items SET superseded_by = NULL WHERE superseded_by IN "
                                        "(SELECT id FROM memory_items WHERE lineage_id = :l)"), {"l": str(lin.lineage_id)})
                n = (await conn.execute(text("DELETE FROM memory_items WHERE lineage_id = :l"), {"l": str(lin.lineage_id)})).rowcount
            cert = {"kind": "memory", "target_id": str(r.target_id), "rows_deleted": n, "embeddings_deleted": n,
                    "completed_at": datetime.now(UTC).isoformat(), "backups": "expire per retention schedule"}
            await conn.execute(text("UPDATE deletion_requests SET status = 'completed', completed_at = now(), certificate = CAST(:c AS jsonb) WHERE id = :i"),
                               {"c": jdump(cert), "i": str(r.id)})
            await audit.append(conn, tenant_id, "system:deletion", "memory.deleted", f"memory:{r.target_id}", cert)
            done += 1
    return done


async def expire_and_flag(tenant_id: str) -> dict[str, int]:
    async with tenant_tx(tenant_id) as conn:
        expired = (await conn.execute(text(
            "UPDATE memory_items SET status = 'superseded', updated_at = now() WHERE status = 'active' AND valid_to IS NOT NULL AND valid_to < now()"))).rowcount
        due = (await conn.execute(text("SELECT count(*) FROM memory_items WHERE status = 'active' AND review_at < now()"))).scalar_one()
    return {"expired": expired or 0, "review_due": int(due)}
