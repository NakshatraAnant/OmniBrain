"""Ingestion pipeline (14.2.2): acquire → validate → parse → clean/dedupe → chunk → enrich → embed → index →
contradiction check → publish version. Versions are immutable; re-ingestion supersedes previous chunks."""

from __future__ import annotations

import logging
import re
import uuid
from datetime import UTC, datetime
from typing import Any

from omnibrain.core import audit
from omnibrain.core.db import jdump, tenant_tx
from omnibrain.core.errors import NotFound
from omnibrain.core.storage import get_store, sha256
from sqlalchemy import text

from .chunking import chunk
from .embeddings import get_embedder, to_pgvector
from .parsers import parse

log = logging.getLogger("omnibrain.retrieval")

COLLECTION_TTL = {"curriculum": None, "frameworks": 90, "formulas": None, "regulation": 30, "platform_docs": 30,
                  "industry": 90, "company": None, "project": None, "research": 90}


def ttl_for(collection: str) -> int | None:
    return COLLECTION_TTL.get(collection.split(".")[0])


async def register_upload(*, tenant_id: str, company_id: str | None, project_id: str | None, user_id: str | None, filename: str,
                          data: bytes, collection: str, licence: str, credibility: str = "B", source_type: str = "upload",
                          source_uri: str | None = None, publisher: str | None = None, title: str | None = None,
                          jurisdiction: str | None = None, published_at: str | None = None,
                          document_id: str | None = None) -> dict[str, Any]:
    """Validate, dedupe by content hash, store the bytes, create document + version rows (status ingesting)."""
    from .parsers import validate

    mime = validate(filename, data)
    h = sha256(data)
    async with tenant_tx(tenant_id) as conn:
        if document_id is None:
            dup = (await conn.execute(text(
                "SELECT id, status, current_version FROM documents WHERE content_hash = :h AND collection = :c "
                "AND company_id IS NOT DISTINCT FROM :co AND status NOT IN ('deleted','failed')"),
                {"h": h, "c": collection, "co": company_id})).first()
            if dup:
                return {"document_id": str(dup.id), "status": dup.status, "deduplicated": True, "version": dup.current_version}
        uri = get_store().put(tenant_id, f"documents/{h[:2]}/{h}", data)
        if document_id is None:
            row = (await conn.execute(text(
                "INSERT INTO documents (tenant_id, company_id, project_id, collection, title, source_type, source_uri, publisher, licence, "
                "credibility, jurisdiction, status, content_hash, mime, size_bytes, published_at, freshness_ttl_days, created_by) "
                "VALUES (:t,:c,:p,:col,:title,:st,:uri,:pub,:lic,:cred,:jur,'ingesting',:h,:mime,:size,:pa,:ttl,:u) RETURNING id"),
                {"t": tenant_id, "c": company_id, "p": project_id, "col": collection, "title": title or filename, "st": source_type,
                 "uri": source_uri or f"upload://{filename}", "pub": publisher, "lic": licence, "cred": credibility, "jur": jurisdiction,
                 "h": h, "mime": mime, "size": len(data), "pa": published_at, "ttl": ttl_for(collection), "u": user_id})).first()
            document_id = str(row.id)
        else:
            exists = (await conn.execute(text("SELECT id FROM documents WHERE id = :d"), {"d": document_id})).first()
            if not exists:
                raise NotFound("document not found")
            await conn.execute(text("UPDATE documents SET status = 'ingesting', content_hash = :h, size_bytes = :s, updated_at = now(), "
                                    "fetched_at = now() WHERE id = :d"), {"h": h, "s": len(data), "d": document_id})
        ver = (await conn.execute(text("SELECT coalesce(max(version), 0) + 1 FROM document_versions WHERE document_id = :d"),
                                  {"d": document_id})).scalar_one()
        await conn.execute(text(
            "INSERT INTO document_versions (tenant_id, company_id, document_id, version, content_hash, storage_uri, status) "
            "VALUES (:t, :c, :d, :v, :h, :uri, 'ingesting')"),
            {"t": tenant_id, "c": company_id, "d": document_id, "v": ver, "h": h, "uri": uri})
        await audit.append(conn, tenant_id, f"user:{user_id}" if user_id else "system:ingest", "document.uploaded",
                           f"document:{document_id}", {"version": ver, "hash": h, "collection": collection, "licence": licence,
                                                       "size": len(data), "filename": filename})
    return {"document_id": document_id, "version": ver, "status": "ingesting", "deduplicated": False, "filename": filename}


async def process_version(tenant_id: str, document_id: str, version: int, filename: str | None = None) -> dict[str, Any]:
    async with tenant_tx(tenant_id) as conn:
        d = (await conn.execute(text("SELECT * FROM documents WHERE id = :d"), {"d": document_id})).first()
        v = (await conn.execute(text("SELECT * FROM document_versions WHERE document_id = :d AND version = :v"),
                                {"d": document_id, "v": version})).first()
    if d is None or v is None:
        raise NotFound("document version not found")
    try:
        data = get_store().get(v.storage_uri, tenant_id)
        fname = filename or (d.source_uri or "").replace("upload://", "") or f"doc.{(d.mime or 'text/plain').split('/')[-1]}"
        if "." not in fname:
            fname += {"application/pdf": ".pdf", "text/markdown": ".md", "text/plain": ".txt"}.get(d.mime, ".txt")
        parsed = parse(fname, data)
        chunks = chunk(parsed)
        if not chunks:
            raise ValueError("document produced no chunks")
        emb = get_embedder()
        vectors: list[list[float]] = []
        for i in range(0, len(chunks), 64):
            batch = chunks[i:i + 64]
            vectors += emb.embed([f"{c.contextual_header}\n{c.text}" for c in batch])
    except Exception as e:  # noqa: BLE001 - parse failures are surfaced with reason (Knowledge Library error state)
        async with tenant_tx(tenant_id) as conn:
            await conn.execute(text("UPDATE document_versions SET status = 'failed', error = :e WHERE id = :v"),
                               {"e": f"{type(e).__name__}: {e}"[:1000], "v": str(v.id)})
            await conn.execute(text("UPDATE documents SET status = CASE WHEN current_version = 0 THEN 'failed' ELSE 'ready' END, "
                                    "error = :e, updated_at = now() WHERE id = :d"), {"e": f"{type(e).__name__}: {e}"[:1000], "d": document_id})
        return {"status": "failed", "error": str(e)}

    source = {"type": d.source_type, "uri": d.source_uri, "title": parsed.title if d.title.endswith(tuple(".docx .pdf .md .txt".split()))
              else d.title, "publisher": d.publisher, "published_at": str(d.published_at) if d.published_at else None,
              "fetched_at": d.fetched_at.isoformat(), "credibility": d.credibility, "licence": d.licence}
    visibility = "project" if d.project_id else ("company" if d.company_id else "system")
    async with tenant_tx(tenant_id) as conn:
        old_ids = [r.id for r in (await conn.execute(text(
            "SELECT id FROM chunks WHERE document_id = :d AND status = 'active'"), {"d": document_id})).all()]
        new_ids: list[str] = []
        for c, vec in zip(chunks, vectors, strict=True):
            cid = str(uuid.uuid4())
            new_ids.append(cid)
            await conn.execute(text(
                "INSERT INTO chunks (id, tenant_id, company_id, project_id, document_id, doc_version, collection, seq, section_path, element, "
                "competency_ids, contextual_header, text, summary, tokens, hash, page, visibility, source, credibility, licence, jurisdiction, "
                "freshness_ttl_days, fetched_at, embedding, embedding_model) VALUES (:id,:t,:c,:p,:d,:v,:col,:seq,:sp,:el,:comp,:hdr,:txt,:sum,"
                ":tok,:h,:pg,:vis,CAST(:src AS jsonb),:cred,:lic,:jur,:ttl,:fa,CAST(:emb AS vector),:em)"),
                {"id": cid, "t": tenant_id, "c": str(d.company_id) if d.company_id else None,
                 "p": str(d.project_id) if d.project_id else None, "d": document_id, "v": version, "col": d.collection, "seq": c.seq,
                 "sp": c.section_path, "el": c.element, "comp": c.competency_ids, "hdr": c.contextual_header, "txt": c.text,
                 "sum": c.summary, "tok": c.tokens, "h": c.hash, "pg": c.page, "vis": visibility, "src": jdump(source),
                 "cred": d.credibility, "lic": d.licence, "jur": d.jurisdiction, "ttl": d.freshness_ttl_days, "fa": d.fetched_at,
                 "emb": to_pgvector(vec), "em": emb.name})
        if old_ids:
            await conn.execute(text("UPDATE chunks SET status = 'superseded' WHERE id = ANY(:ids)"), {"ids": old_ids})
            await conn.execute(text("UPDATE document_versions SET status = 'superseded' WHERE document_id = :d AND version < :v"),
                               {"d": document_id, "v": version})
        await conn.execute(text("UPDATE document_versions SET status = 'ready', chunk_count = :n, parser = :p, stats = CAST(:s AS jsonb) "
                                "WHERE id = :id"), {"n": len(chunks), "p": parsed.parser, "s": jdump(parsed.stats), "id": str(v.id)})
        await conn.execute(text("UPDATE documents SET status = 'ready', current_version = :v, error = NULL, updated_at = now(), "
                                "title = CASE WHEN title LIKE '%.%' THEN :title ELSE title END WHERE id = :d"),
                           {"v": version, "d": document_id, "title": parsed.title})
        contradictions = await detect_contradictions(conn, tenant_id, d.company_id, new_ids)
        await audit.append(conn, tenant_id, "system:ingest", "document.ingested", f"document:{document_id}",
                           {"version": version, "chunks": len(chunks), "embedding_model": emb.name, "contradictions": contradictions})
    return {"status": "ready", "chunks": len(chunks), "version": version, "embedding_model": emb.name, "contradictions": contradictions}


_NUM = re.compile(r"(?P<num>\d+(?:\.\d+)?)\s?(?P<unit>%|percent|crore|lakh|days|months)")
_STOP = {"the", "a", "an", "of", "for", "and", "to", "in", "on", "is", "are", "with", "by", "at", "or", "be", "as", "that", "this"}


def _claims(t: str) -> dict[str, set[str]]:
    """subject (4 preceding content words) -> numeric values with unit."""
    out: dict[str, set[str]] = {}
    for m in _NUM.finditer(t):
        words = [w for w in re.findall(r"[a-z]+", t[max(0, m.start() - 80):m.start()].lower()) if w not in _STOP][-4:]
        if len(words) >= 2:
            out.setdefault(" ".join(words), set()).add(m.group("num") + m.group("unit"))
    return out


async def detect_contradictions(conn: Any, tenant_id: str, company_id: Any, chunk_ids: list[str], limit: int = 25) -> int:
    """For new chunks, compare numeric claims with near-neighbour chunks from *other* documents (14.2.6)."""
    found = 0
    for cid in chunk_ids[:400]:
        me = (await conn.execute(text("SELECT id, document_id, text, embedding FROM chunks WHERE id = :i"), {"i": cid})).first()
        mine = _claims(me.text)
        if not mine:
            continue
        neigh = (await conn.execute(text(
            "SELECT id, text FROM chunks WHERE status = 'active' AND document_id <> :d AND company_id IS NOT DISTINCT FROM :c "
            "AND embedding <=> (SELECT embedding FROM chunks WHERE id = :i) < 0.12 ORDER BY embedding <=> (SELECT embedding FROM chunks WHERE id = :i) LIMIT 3"),
            {"d": str(me.document_id), "c": str(company_id) if company_id else None, "i": cid})).all()
        for n in neigh:
            theirs = _claims(n.text)
            for subj, vals in mine.items():
                if subj in theirs and vals.isdisjoint(theirs[subj]):
                    a, b = sorted([cid, str(n.id)])
                    r = await conn.execute(text(
                        "INSERT INTO contradictions (tenant_id, company_id, chunk_a, chunk_b, subject, description) VALUES "
                        "(:t, :c, :a, :b, :s, :desc) ON CONFLICT (chunk_a, chunk_b) DO NOTHING RETURNING id"),
                        {"t": tenant_id, "c": str(company_id) if company_id else None, "a": a, "b": b, "s": subj,
                         "desc": f"'{subj}': {sorted(vals)} vs {sorted(theirs[subj])}"})
                    if r.first():
                        found += 1
                    break
            if found >= limit:
                return found
    return found


async def retire(tenant_id: str, user_id: str, document_id: str) -> None:
    async with tenant_tx(tenant_id) as conn:
        await conn.execute(text("UPDATE documents SET status = 'retired', retired_at = now(), updated_at = now() WHERE id = :d"),
                           {"d": document_id})
        await conn.execute(text("UPDATE chunks SET status = 'retired' WHERE document_id = :d AND status = 'active'"), {"d": document_id})
        await audit.append(conn, tenant_id, f"user:{user_id}", "document.retired", f"document:{document_id}", {})


async def hard_delete(tenant_id: str, user_id: str | None, document_id: str) -> dict[str, Any]:
    """Deletion propagation: chunks + embeddings, versions, stored objects, contradiction links. Logged without content."""
    async with tenant_tx(tenant_id) as conn:
        vers = (await conn.execute(text("SELECT storage_uri FROM document_versions WHERE document_id = :d"), {"d": document_id})).all()
        n_chunks = (await conn.execute(text("DELETE FROM chunks WHERE document_id = :d"), {"d": document_id})).rowcount
        await conn.execute(text("DELETE FROM document_versions WHERE document_id = :d"), {"d": document_id})
        await conn.execute(text("UPDATE documents SET status = 'deleted', deleted_at = now(), title = '[deleted]', source_uri = NULL, "
                                "content_hash = NULL WHERE id = :d"), {"d": document_id})
        for v in vers:
            try:
                get_store().delete(v.storage_uri, tenant_id)
            except Exception as e:  # noqa: BLE001 - shared content-addressed object may already be gone
                log.warning("object %s not deleted for document %s: %s", v.storage_uri, document_id, e)
        cert = {"document_id": document_id, "chunks_deleted": n_chunks, "versions_deleted": len(vers),
                "completed_at": datetime.now(UTC).isoformat()}
        await audit.append(conn, tenant_id, f"user:{user_id}" if user_id else "system:deletion", "document.deleted",
                           f"document:{document_id}", cert)
    return cert
