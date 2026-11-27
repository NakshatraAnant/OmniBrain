"""Hybrid retrieval inside PostgreSQL (14.2.4): top-50 vector (pgvector HNSW, cosine) + top-50 full-text
(websearch_to_tsquery, ts_rank_cd) → Reciprocal Rank Fusion (k=60) → reranker → top-k with source identity,
scope and freshness. Scope filters are SQL parameters (company/project) AND enforced by RLS (defence in depth)."""

from __future__ import annotations

import logging
import re
from dataclasses import asdict, dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

from omnibrain.core.config import get_settings
from omnibrain.core.db import tenant_tx
from omnibrain.observability.tracing import span
from sqlalchemy import text

from .embeddings import get_embedder, to_pgvector

log = logging.getLogger("omnibrain.retrieval")

RRF_K = 60
_STOP = set("a an the of for and to in on is are was were be by with at or as what which who how does do did this that from "
            "it its into about under per vs than".split())


@dataclass
class Hit:
    chunk_id: str
    document_id: str
    doc_version: int
    collection: str
    text: str
    contextual_header: str
    section_path: str
    source: dict[str, Any]
    credibility: str
    licence: str
    company_id: str | None
    project_id: str | None
    score: float
    rrf: float
    vector_rank: int | None
    keyword_rank: int | None
    freshness: str
    fetched_at: str
    page: int | None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def query_terms(q: str) -> list[str]:
    return [t for t in re.findall(r"[a-z0-9][a-z0-9.\-₹%]*", q.lower()) if t not in _STOP and len(t) > 1]


def _rewrite(q: str) -> str:
    """Query understanding: expand common acronyms used across the blueprint."""
    ex = {"roas": "return on ad spend", "cac": "customer acquisition cost", "rrf": "reciprocal rank fusion",
          "rls": "row-level security", "sse": "server-sent events", "dcf": "discounted cash flow", "sla": "service level"}
    extra = [v for k, v in ex.items() if re.search(rf"\b{k}\b", q.lower())]
    return q + (" " + " ".join(extra) if extra else "")


def lexical_rerank(q: str, hits: list[Hit]) -> list[Hit]:
    terms = query_terms(q)
    ids = set(re.findall(r"\b(?:[A-Z]{2,4}-\d{3}|Table \d+|\d+\.\d+(?:\.\d+)?|AT-\d+|C[0-8])\b", q))
    for h in hits:
        body = (h.contextual_header + " " + h.text).lower()
        cov = sum(1 for t in set(terms) if t in body) / max(1, len(set(terms)))
        idb = sum(1 for i in ids if i.lower() in body) * 0.02
        stale = 0.85 if h.freshness == "stale" else 1.0
        h.score = (h.rrf + 0.02 * cov + idb) * stale
    return sorted(hits, key=lambda h: h.score, reverse=True)


_cross = None


def cross_encoder_rerank(q: str, hits: list[Hit]) -> list[Hit]:
    global _cross
    if _cross is None:
        from fastembed.rerank.cross_encoder import TextCrossEncoder

        _cross = TextCrossEncoder(model_name="Xenova/ms-marco-MiniLM-L-6-v2", cache_dir=str(get_settings().fastembed_cache))
    scores = list(_cross.rerank(q, [h.contextual_header + "\n" + h.text for h in hits]))
    for h, s in zip(hits, scores, strict=True):
        h.score = float(s) * (0.9 if h.freshness == "stale" else 1.0)
    return sorted(hits, key=lambda h: h.score, reverse=True)


async def search(*, tenant_id: str, query: str, company_id: str | None, project_id: str | None = None,
                 collections: list[str] | None = None, k: int = 10, include_inactive: bool = False, all_companies: bool = False,
                 reranker: str | None = None, task_id: str | None = None, company_scope: Any = "*") -> list[Hit]:
    q = _rewrite(query.strip())
    if not q:
        return []
    async with span("retrieval.search", "retrieval", tenant_id=tenant_id, company_id=company_id, task_id=task_id,
                    persist=task_id is not None, **{"retrieval.k": k}) as sp:
        qvec = to_pgvector(get_embedder().embed([q], query=True)[0])
        def filt(a: str) -> str:
            parts = [f"(:all_co OR {a}company_id IS NULL OR {a}company_id = CAST(:cid AS uuid))",
                     f"({a}project_id IS NULL OR {a}project_id = CAST(:pid AS uuid))"]
            if not include_inactive:
                parts.append(f"{a}status = 'active'")
            if collections:
                parts.append(f"{a}collection = ANY(:cols)")
            return " AND ".join(parts)

        params = {"q": qvec, "qt": q, "cid": company_id, "pid": project_id, "cols": collections or [], "all_co": all_companies}
        # bandit B608: the f-string interpolates only constant filter fragments and RRF_K; all values are bound parameters
        sql = f"""
        WITH v AS (
          SELECT id, row_number() OVER (ORDER BY embedding <=> CAST(:q AS vector)) AS r
          FROM chunks WHERE {filt('')} AND embedding IS NOT NULL ORDER BY embedding <=> CAST(:q AS vector) LIMIT 50),
        kq AS (SELECT CAST(replace(CAST(plainto_tsquery('english', :qt) AS text), '&', '|') AS tsquery) AS oq),
        kw AS (
          SELECT c.id, row_number() OVER (ORDER BY ts_rank_cd(c.tsv, kq.oq, 32) DESC) AS r
          FROM chunks c, kq WHERE {filt('c.')} AND c.tsv @@ kq.oq
          ORDER BY ts_rank_cd(c.tsv, kq.oq, 32) DESC LIMIT 50),
        fused AS (
          SELECT id, sum(1.0 / ({RRF_K} + r)) AS rrf FROM (SELECT id, r FROM v UNION ALL SELECT id, r FROM kw) u GROUP BY id)
        SELECT c.id, c.document_id, c.doc_version, c.collection, c.text, c.contextual_header, c.section_path, c.source, c.credibility,
               c.licence, c.company_id, c.project_id, c.fetched_at, c.freshness_ttl_days, c.page, f.rrf,
               (SELECT r FROM v WHERE v.id = c.id) AS vr, (SELECT r FROM kw WHERE kw.id = c.id) AS kr
        FROM fused f JOIN chunks c ON c.id = f.id ORDER BY f.rrf DESC LIMIT 40"""  # nosec B608
        async with tenant_tx(tenant_id, company_scope) as conn:
            await conn.execute(text("SET LOCAL hnsw.ef_search = 200"))
            # pgvector < 0.8 has no iterative scans (ef_search still applies). A failed statement aborts the whole Postgres
            # transaction, so try it inside a savepoint; swallowing the error alone would break the search query below.
            try:
                async with conn.begin_nested():
                    await conn.execute(text("SET LOCAL hnsw.iterative_scan = relaxed_order"))
            except Exception as e:  # noqa: BLE001
                log.debug("hnsw.iterative_scan unavailable: %s", e)
            rows = (await conn.execute(text(sql), params)).all()
        now = datetime.now(UTC)
        hits = []
        for r in rows:
            stale = bool(r.freshness_ttl_days) and r.fetched_at + timedelta(days=r.freshness_ttl_days) < now
            hits.append(Hit(str(r.id), str(r.document_id), r.doc_version, r.collection, r.text, r.contextual_header, r.section_path,
                            r.source or {}, r.credibility, r.licence, str(r.company_id) if r.company_id else None,
                            str(r.project_id) if r.project_id else None, float(r.rrf), float(r.rrf), r.vr, r.kr,
                            "stale" if stale else "fresh", r.fetched_at.isoformat(), r.page))
        mode = reranker or get_settings().reranker
        if mode == "cross_encoder" and hits:
            hits = cross_encoder_rerank(query, hits)
        elif mode == "lexical":
            hits = lexical_rerank(query, hits)
        sp.set(**{"retrieval.results": len(hits[:k]), "retrieval.reranker": mode,
                  "retrieval.top_ids": ",".join(h.chunk_id[:8] for h in hits[:k])})
        return hits[:k]
