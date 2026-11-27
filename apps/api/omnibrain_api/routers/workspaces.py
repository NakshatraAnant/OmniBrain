"""Companies, projects, goals and KPIs (Company / Project Workspace screens)."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends
from omnibrain.core import audit
from omnibrain.core.db import jdump
from omnibrain.core.errors import Conflict, NotFound
from pydantic import BaseModel, Field
from sqlalchemy import text

from ..common import one, ptx, rows
from ..security import Principal, check_company, current, require_roles

router = APIRouter(prefix="/v1", tags=["workspaces"])


class CompanyIn(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    industry_pack: str | None = None
    currency: str = Field(default="INR", min_length=3, max_length=3)
    fiscal_year_start: int = Field(default=4, ge=1, le=12)
    profile: dict[str, Any] = Field(default_factory=dict)
    settings: dict[str, Any] = Field(default_factory=dict)


class CompanyPatch(BaseModel):
    name: str | None = None
    industry_pack: str | None = None
    currency: str | None = None
    fiscal_year_start: int | None = None
    profile: dict[str, Any] | None = None
    settings: dict[str, Any] | None = None
    status: str | None = None


@router.get("/companies")
async def list_companies(p: Principal = Depends(current)) -> list[dict[str, Any]]:
    async with ptx(p) as conn:
        return await rows(conn, "SELECT c.*, (SELECT count(*) FROM projects pr WHERE pr.company_id = c.id) AS project_count, "
                                "(SELECT count(*) FROM tasks t WHERE t.company_id = c.id AND t.status NOT IN ('done','failed','cancelled')) AS active_tasks "
                                "FROM companies c WHERE c.status <> 'deleting' ORDER BY c.name")


@router.post("/companies", status_code=201)
async def create_company(body: CompanyIn, p: Principal = Depends(require_roles("owner", "admin"))) -> dict[str, Any]:
    async with ptx(p) as conn:
        exists = await one(conn, "SELECT id FROM companies WHERE name = :n", {"n": body.name})
        if exists:
            raise Conflict("a company with this name exists")
        c = await one(conn, "INSERT INTO companies (tenant_id, name, industry_pack, currency, fiscal_year_start, profile, settings) "
                            "VALUES (:t, :n, :i, :cur, :f, CAST(:p AS jsonb), CAST(:s AS jsonb)) RETURNING *",
                      {"t": p.tenant_id, "n": body.name, "i": body.industry_pack, "cur": body.currency.upper(), "f": body.fiscal_year_start,
                       "p": jdump(body.profile), "s": jdump(body.settings)})
        await audit.append(conn, p.tenant_id, f"user:{p.user_id}", "company.created", f"company:{c['id']}", {"name": body.name})
    return c


@router.get("/companies/{cid}")
async def get_company(cid: str, p: Principal = Depends(current)) -> dict[str, Any]:
    check_company(p, cid)
    async with ptx(p) as conn:
        c = await one(conn, "SELECT * FROM companies WHERE id = :c", {"c": cid})
        if not c:
            raise NotFound("company not found")
        c["goals"] = await rows(conn, "SELECT * FROM goals WHERE company_id = :c ORDER BY created_at", {"c": cid})
        c["projects"] = await rows(conn, "SELECT * FROM projects WHERE company_id = :c ORDER BY status, name", {"c": cid})
        c["kpis"] = await rows(conn, "SELECT k.*, (SELECT json_agg(json_build_object('d', o.observed_at, 'v', o.value, 'sample', o.is_sample) "
                                     "ORDER BY o.observed_at) FROM kpi_observations o WHERE o.kpi_id = k.id) AS series FROM kpis k WHERE company_id = :c "
                                     "ORDER BY name", {"c": cid})
        c["memory_summary"] = await one(conn, "SELECT count(*) FILTER (WHERE status='active') AS active, count(*) FILTER (WHERE status='candidate') "
                                              "AS candidates FROM memory_items WHERE company_id = :c AND deleted_at IS NULL", {"c": cid})
        c["integrations"] = await rows(conn, "SELECT id, provider, mode, status, scopes FROM integrations WHERE company_id = :c AND status <> 'revoked'",
                                       {"c": cid})
        c["documents"] = await one(conn, "SELECT count(*) AS n FROM documents WHERE company_id = :c AND status = 'ready'", {"c": cid})
    return c


@router.patch("/companies/{cid}")
async def patch_company(cid: str, body: CompanyPatch, p: Principal = Depends(current)) -> dict[str, Any]:
    check_company(p, cid, write=True)
    fields = body.model_dump(exclude_none=True)
    sets, params = [], {"c": cid}
    for k, v in fields.items():
        if k in ("profile", "settings"):
            sets.append(f"{k} = {k} || CAST(:{k} AS jsonb)")
            params[k] = jdump(v)
        else:
            sets.append(f"{k} = :{k}")
            params[k] = v
    if not sets:
        return await get_company(cid, p)
    async with ptx(p) as conn:
        c = await one(conn, f"UPDATE companies SET {', '.join(sets)} WHERE id = :c RETURNING *", params)  # nosec B608 - column names come from the fixed CompanyPatch field set; values bound
        if not c:
            raise NotFound("company not found")
        await audit.append(conn, p.tenant_id, f"user:{p.user_id}", "company.updated", f"company:{cid}", {"fields": sorted(fields)})
    return c


class GoalIn(BaseModel):
    title: str
    metric: str | None = None
    target: float | None = None
    due_date: str | None = None


@router.post("/companies/{cid}/goals", status_code=201)
async def add_goal(cid: str, body: GoalIn, p: Principal = Depends(current)) -> dict[str, Any]:
    check_company(p, cid, write=True)
    async with ptx(p) as conn:
        return await one(conn, "INSERT INTO goals (tenant_id, company_id, title, metric, target, due_date) VALUES (:t,:c,:ti,:m,:ta,CAST(:d AS date)) RETURNING *",
                         {"t": p.tenant_id, "c": cid, "ti": body.title, "m": body.metric, "ta": body.target, "d": body.due_date})


@router.patch("/goals/{gid}")
async def patch_goal(gid: str, body: dict[str, Any], p: Principal = Depends(current)) -> dict[str, Any]:
    async with ptx(p) as conn:
        g = await one(conn, "UPDATE goals SET status = coalesce(:s, status), title = coalesce(:t, title) WHERE id = :g RETURNING *",
                      {"s": body.get("status"), "t": body.get("title"), "g": gid})
    if not g:
        raise NotFound("goal not found")
    return g


class KpiIn(BaseModel):
    name: str
    unit: str | None = None
    target: float | None = None
    direction: str = "up"
    warn_pct: float = 10


@router.post("/companies/{cid}/kpis", status_code=201)
async def add_kpi(cid: str, body: KpiIn, p: Principal = Depends(current)) -> dict[str, Any]:
    check_company(p, cid, write=True)
    async with ptx(p) as conn:
        return await one(conn, "INSERT INTO kpis (tenant_id, company_id, name, unit, target, direction, warn_pct) VALUES (:t,:c,:n,:u,:ta,:d,:w) RETURNING *",
                         {"t": p.tenant_id, "c": cid, "n": body.name, "u": body.unit, "ta": body.target, "d": body.direction, "w": body.warn_pct})


class ObsIn(BaseModel):
    observed_at: str
    value: float


@router.post("/kpis/{kid}/observations", status_code=201)
async def add_obs(kid: str, body: ObsIn, p: Principal = Depends(current)) -> dict[str, Any]:
    async with ptx(p) as conn:
        k = await one(conn, "SELECT company_id FROM kpis WHERE id = :k", {"k": kid})
        if not k:
            raise NotFound("kpi not found")
        check_company(p, k["company_id"], write=True)
        return await one(conn, "INSERT INTO kpi_observations (tenant_id, company_id, kpi_id, observed_at, value, source_ref) VALUES "
                               "(:t,:c,:k,CAST(:d AS date),:v,'manual') ON CONFLICT (kpi_id, observed_at) DO UPDATE SET value = EXCLUDED.value RETURNING *",
                         {"t": p.tenant_id, "c": k["company_id"], "k": kid, "d": body.observed_at, "v": body.value})


class ProjectIn(BaseModel):
    company_id: str
    name: str = Field(min_length=1, max_length=120)
    goal: str | None = None


@router.get("/projects")
async def list_projects(company_id: str | None = None, p: Principal = Depends(current)) -> list[dict[str, Any]]:
    async with ptx(p) as conn:
        return await rows(conn, "SELECT pr.*, c.name AS company_name FROM projects pr JOIN companies c ON c.id = pr.company_id "
                                "WHERE (CAST(:c AS uuid) IS NULL OR pr.company_id = CAST(:c AS uuid)) ORDER BY pr.updated_at DESC", {"c": company_id})


@router.post("/projects", status_code=201)
async def create_project(body: ProjectIn, p: Principal = Depends(current)) -> dict[str, Any]:
    check_company(p, body.company_id, write=True)
    async with ptx(p) as conn:
        pr = await one(conn, "INSERT INTO projects (tenant_id, company_id, name, goal) VALUES (:t,:c,:n,:g) RETURNING *",
                       {"t": p.tenant_id, "c": body.company_id, "n": body.name, "g": body.goal})
        await audit.append(conn, p.tenant_id, f"user:{p.user_id}", "project.created", f"project:{pr['id']}", {"company_id": body.company_id})
    return pr


@router.get("/projects/{pid}")
async def get_project(pid: str, p: Principal = Depends(current)) -> dict[str, Any]:
    async with ptx(p) as conn:
        pr = await one(conn, "SELECT pr.*, c.name AS company_name FROM projects pr JOIN companies c ON c.id = pr.company_id WHERE pr.id = :p", {"p": pid})
        if not pr:
            raise NotFound("project not found")
        check_company(p, pr["company_id"])
        pr["tasks"] = await rows(conn, "SELECT id, goal, status, status_reason, intent, assignee, created_at, updated_at FROM tasks "
                                       "WHERE project_id = :p ORDER BY created_at DESC LIMIT 200", {"p": pid})
        pr["artifacts"] = await rows(conn, "SELECT id, title, kind, mime, hash, size_bytes, is_draft, created_at, task_id FROM artifacts "
                                           "WHERE project_id = :p AND deleted_at IS NULL ORDER BY created_at DESC", {"p": pid})
        pr["decisions"] = await rows(conn, "SELECT id, title, status, confidence, decided_at, created_at FROM decisions WHERE project_id = :p "
                                           "ORDER BY created_at DESC", {"p": pid})
    return pr


@router.patch("/projects/{pid}")
async def patch_project(pid: str, body: dict[str, Any], p: Principal = Depends(current)) -> dict[str, Any]:
    if body.get("status") and body["status"] not in ("active", "paused", "archived"):
        raise Conflict("invalid status")
    async with ptx(p) as conn:
        cur = await one(conn, "SELECT company_id FROM projects WHERE id = :p", {"p": pid})
        if not cur:
            raise NotFound("project not found")
        check_company(p, cur["company_id"], write=True)
        pr = await one(conn, "UPDATE projects SET status = coalesce(:s, status), goal = coalesce(:g, goal), name = coalesce(:n, name), "
                             "updated_at = now() WHERE id = :p RETURNING *", {"s": body.get("status"), "g": body.get("goal"), "n": body.get("name"), "p": pid})
        await audit.append(conn, p.tenant_id, f"user:{p.user_id}", "project.updated", f"project:{pid}", {"fields": sorted(body)})
    return pr


@router.post("/projects/{pid}/attachments", status_code=201)
async def attach(pid: str, body: dict[str, Any], p: Principal = Depends(current)) -> dict[str, Any]:
    """Attach an uploaded document to a project (moves it into the project's collection scope)."""
    async with ptx(p) as conn:
        pr = await one(conn, "SELECT company_id FROM projects WHERE id = :p", {"p": pid})
        if not pr:
            raise NotFound("project not found")
        check_company(p, pr["company_id"], write=True)
        n = (await conn.execute(text("UPDATE documents SET project_id = :p WHERE id = :d AND company_id = :c"),
                                {"p": pid, "d": body["document_id"], "c": pr["company_id"]})).rowcount
        await conn.execute(text("UPDATE chunks SET project_id = :p WHERE document_id = :d"), {"p": pid, "d": body["document_id"]})
    if not n:
        raise NotFound("document not found in this company")
    return {"project_id": pid, "document_id": body["document_id"]}
