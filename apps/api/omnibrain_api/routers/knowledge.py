"""Knowledge Library (17.15.6/7): upload (content-hash dedupe), versions, re-ingest, retire, delete, hybrid search,
contradictions queue, collections."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, File, Form, Query, UploadFile
from omnibrain.core import audit
from omnibrain.core.errors import Conflict, NotFound, PayloadTooLarge
from omnibrain.retrieval import ingest
from omnibrain.retrieval.parsers import MAX_BYTES
from omnibrain.retrieval.search import search as hybrid
from omnibrain.workflows import engine as wf
from sqlalchemy import text

from ..common import one, ptx, rows
from ..security import Principal, check_company, current, rate_limit

router = APIRouter(prefix="/v1", tags=["knowledge"])
LICENCES = {"internal", "owned", "cc-by", "cc-by-sa", "public-domain", "copyright-quote-limited", "licensed-private"}


@router.post("/documents", status_code=202, dependencies=[Depends(rate_limit("documents.upload", 20, 3600))])
async def upload(file: UploadFile = File(...), collection: str = Form(...), company_id: str | None = Form(None),
                 project_id: str | None = Form(None), licence: str = Form("internal"), credibility: str = Form("B"),
                 title: str | None = Form(None), publisher: str | None = Form(None), jurisdiction: str | None = Form(None),
                 p: Principal = Depends(current)) -> dict[str, Any]:
    check_company(p, company_id, write=True)
    if licence not in LICENCES:
        raise Conflict(f"licence must be one of {sorted(LICENCES)}")
    data = await file.read(MAX_BYTES + 1)
    if len(data) > MAX_BYTES:
        raise PayloadTooLarge("file exceeds 25 MB")
    reg = await ingest.register_upload(tenant_id=p.tenant_id, company_id=company_id, project_id=project_id, user_id=p.user_id,
                                       filename=file.filename or "upload.txt", data=data, collection=collection, licence=licence,
                                       credibility=credibility, title=title, publisher=publisher, jurisdiction=jurisdiction)
    if not reg.get("deduplicated"):
        async with ptx(p) as conn:
            await wf.start(conn, tenant_id=p.tenant_id, workflow="ingest", company_id=company_id,
                           input={"document_id": reg["document_id"], "version": reg["version"], "filename": file.filename})
    return reg


@router.get("/documents")
async def list_docs(collection: str | None = None, company_id: str | None = None, status: str | None = None, q: str | None = None,
                    p: Principal = Depends(current)) -> list[dict[str, Any]]:
    async with ptx(p) as conn:
        return await rows(conn, "SELECT d.id, d.title, d.collection, d.company_id, d.project_id, d.status, d.current_version, d.licence, "
                                "d.credibility, d.source_type, d.source_uri, d.mime, d.size_bytes, d.fetched_at, d.freshness_ttl_days, d.error, "
                                "d.created_at, d.updated_at, (d.freshness_ttl_days IS NOT NULL AND d.fetched_at + make_interval(days => d.freshness_ttl_days) < now()) AS stale, "
                                "(SELECT count(*) FROM chunks c WHERE c.document_id = d.id AND c.status = 'active') AS chunks "
                                "FROM documents d WHERE d.status <> 'deleted' AND (CAST(:col AS text) IS NULL OR d.collection = :col) "
                                "AND (CAST(:c AS uuid) IS NULL OR d.company_id = CAST(:c AS uuid) OR d.company_id IS NULL) "
                                "AND (CAST(:s AS text) IS NULL OR d.status = :s) AND (CAST(:q AS text) IS NULL OR d.title ILIKE '%' || :q || '%') "
                                "ORDER BY d.updated_at DESC LIMIT 500", {"col": collection, "c": company_id, "s": status, "q": q})


@router.get("/documents/{did}")
async def get_doc(did: str, p: Principal = Depends(current)) -> dict[str, Any]:
    async with ptx(p) as conn:
        d = await one(conn, "SELECT * FROM documents WHERE id = :d", {"d": did})
        if not d:
            raise NotFound("document not found")
        d["preview"] = await rows(conn, "SELECT id, seq, section_path, element, tokens, left(text, 600) AS text, credibility, status, page "
                                        "FROM chunks WHERE document_id = :d AND doc_version = :v ORDER BY seq LIMIT 40",
                                  {"d": did, "v": d["current_version"]})
    return d


@router.get("/documents/{did}/versions")
async def versions(did: str, p: Principal = Depends(current)) -> list[dict[str, Any]]:
    async with ptx(p) as conn:
        return await rows(conn, "SELECT id, version, content_hash, parser, status, chunk_count, stats, error, created_at FROM document_versions "
                                "WHERE document_id = :d ORDER BY version DESC", {"d": did})


@router.post("/documents/{did}/reingest", status_code=202)
async def reingest(did: str, file: UploadFile | None = File(None), p: Principal = Depends(current)) -> dict[str, Any]:
    async with ptx(p) as conn:
        d = await one(conn, "SELECT * FROM documents WHERE id = :d", {"d": did})
    if not d:
        raise NotFound("document not found")
    check_company(p, d["company_id"], write=True)
    if file is not None:
        data = await file.read(MAX_BYTES + 1)
        reg = await ingest.register_upload(tenant_id=p.tenant_id, company_id=d["company_id"], project_id=d["project_id"], user_id=p.user_id,
                                           filename=file.filename or "upload.txt", data=data, collection=d["collection"], licence=d["licence"],
                                           credibility=d["credibility"], document_id=did)
        version, fname = reg["version"], file.filename
    else:
        version, fname = d["current_version"], None
    async with ptx(p) as conn:
        await wf.start(conn, tenant_id=p.tenant_id, workflow="ingest", company_id=d["company_id"],
                       input={"document_id": did, "version": version, "filename": fname})
    return {"document_id": did, "version": version, "status": "ingesting"}


@router.post("/documents/{did}/retire")
async def retire(did: str, p: Principal = Depends(current)) -> dict[str, Any]:
    async with ptx(p) as conn:
        d = await one(conn, "SELECT company_id FROM documents WHERE id = :d", {"d": did})
    if not d:
        raise NotFound("document not found")
    check_company(p, d["company_id"], write=True)
    await ingest.retire(p.tenant_id, p.user_id, did)
    return {"document_id": did, "status": "retired"}


@router.delete("/documents/{did}")
async def delete_doc(did: str, confirm: str = Query(...), p: Principal = Depends(current)) -> dict[str, Any]:
    if confirm != did:
        raise Conflict("pass ?confirm=<document_id> to confirm permanent deletion")
    async with ptx(p) as conn:
        d = await one(conn, "SELECT company_id FROM documents WHERE id = :d", {"d": did})
    if not d:
        raise NotFound("document not found")
    check_company(p, d["company_id"], write=True)
    return await ingest.hard_delete(p.tenant_id, p.user_id, did)


@router.get("/search", dependencies=[Depends(rate_limit("search", 60, 60))])
async def search(q: str = Query(min_length=1, max_length=1000), company_id: str | None = None, project_id: str | None = None,
                 collections: list[str] | None = Query(None), k: int = Query(10, ge=1, le=50), p: Principal = Depends(current)) -> list[dict[str, Any]]:
    check_company(p, company_id)
    hits = await hybrid(tenant_id=p.tenant_id, query=q, company_id=company_id, project_id=project_id, collections=collections, k=k,
                        company_scope=[company_id] if company_id else "")
    async with ptx(p) as conn:
        await audit.append(conn, p.tenant_id, f"user:{p.user_id}", "search.query", None,
                           {"query_hash": __import__("hashlib").sha256(q.encode()).hexdigest()[:16], "result_ids": [h.chunk_id[:8] for h in hits]})
    return [{"chunk_id": h.chunk_id, "text": h.text, "source": h.source | {"document_id": h.document_id, "section_path": h.section_path,
             "collection": h.collection, "doc_version": h.doc_version, "page": h.page}, "score": round(h.score, 5), "freshness": h.freshness,
             "credibility": h.credibility, "vector_rank": h.vector_rank, "keyword_rank": h.keyword_rank, "company_id": h.company_id} for h in hits]


@router.get("/contradictions")
async def contradictions(status: str = "open", p: Principal = Depends(current)) -> list[dict[str, Any]]:
    async with ptx(p) as conn:
        return await rows(conn, "SELECT x.*, a.text AS a_text, a.contextual_header AS a_header, b.text AS b_text, b.contextual_header AS b_header "
                                "FROM contradictions x JOIN chunks a ON a.id = x.chunk_a JOIN chunks b ON b.id = x.chunk_b WHERE x.status = :s "
                                "ORDER BY x.created_at DESC LIMIT 200", {"s": status})


@router.post("/contradictions/{xid}/resolve")
async def resolve(xid: str, body: dict[str, Any], p: Principal = Depends(current)) -> dict[str, Any]:
    action = body.get("action")
    async with ptx(p) as conn:
        x = await one(conn, "SELECT * FROM contradictions WHERE id = :x", {"x": xid})
        if not x:
            raise NotFound("contradiction not found")
        if action == "dismiss":
            await conn.execute(text("UPDATE contradictions SET status = 'dismissed', resolution = :r, resolved_at = now() WHERE id = :x"),
                               {"r": body.get("note"), "x": xid})
        elif action == "prefer":
            win = body.get("winner_chunk")
            lose = x["chunk_b"] if win == x["chunk_a"] else x["chunk_a"]
            await conn.execute(text("UPDATE chunks SET status = 'superseded', superseded_by = :w WHERE id = :l"), {"w": win, "l": lose})
            await conn.execute(text("UPDATE contradictions SET status = 'resolved', winner_chunk = :w, resolution = :r, resolved_at = now() WHERE id = :x"),
                               {"w": win, "r": body.get("note"), "x": xid})
        else:
            raise Conflict("action must be dismiss or prefer")
        await audit.append(conn, p.tenant_id, f"user:{p.user_id}", "contradiction.resolved", f"contradiction:{xid}", {"action": action})
    return {"id": xid, "status": "dismissed" if action == "dismiss" else "resolved"}


@router.get("/collections")
async def collections(p: Principal = Depends(current)) -> list[dict[str, Any]]:
    async with ptx(p) as conn:
        return await rows(conn, "SELECT collection AS name, count(*) AS documents, count(*) FILTER (WHERE status = 'ready') AS ready, "
                                "count(*) FILTER (WHERE status = 'retired') AS retired, max(updated_at) AS updated_at FROM documents "
                                "WHERE status <> 'deleted' GROUP BY collection ORDER BY collection")
