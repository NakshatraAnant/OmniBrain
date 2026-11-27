"""Evaluation API: suites catalogue, run a suite (background), results, history, failure explorer, comparisons."""

from __future__ import annotations

import asyncio
from typing import Any

from fastapi import APIRouter, Depends
from omnibrain.core.errors import NotFound, ValidationFailed
from pydantic import BaseModel

from ..common import one, ptx, rows
from ..security import Principal, current, require_roles

router = APIRouter(prefix="/v1/evals", tags=["evals"])
_running: dict[str, asyncio.Task[Any]] = {}


@router.get("/suites")
async def suites(p: Principal = Depends(current)) -> list[dict[str, Any]]:
    from omnibrain.evals.suites import SUITES

    async with ptx(p) as conn:
        last = {r["suite"]: r for r in await rows(conn, "SELECT DISTINCT ON (suite) suite, id, status, total, passed, failed, blocked, suite_passed, "
                                                        "metrics, model_route, model_mode, started_at, ended_at, duration_ms, cost_usd FROM eval_runs "
                                                        "ORDER BY suite, started_at DESC")}
    return [s.public() | {"last_run": last.get(s.id), "running": s.id in _running and not _running[s.id].done()} for s in SUITES.values()]


class RunIn(BaseModel):
    suite: str
    limit: int | None = None


@router.post("/run", status_code=202)
async def run(body: RunIn, p: Principal = Depends(require_roles("owner", "admin"))) -> dict[str, Any]:
    from omnibrain.evals.runner import run_suite
    from omnibrain.evals.suites import SUITES

    if body.suite not in SUITES:
        raise ValidationFailed(f"unknown suite {body.suite}")
    if body.suite in _running and not _running[body.suite].done():
        return {"status": "already_running", "suite": body.suite}
    _running[body.suite] = asyncio.create_task(run_suite(body.suite, owner_tenant_id=p.tenant_id, triggered_by=f"user:{p.user_id}", limit=body.limit))
    return {"status": "started", "suite": body.suite}


@router.get("/results")
async def results(suite: str | None = None, specialist: str | None = None, p: Principal = Depends(current)) -> list[dict[str, Any]]:
    async with ptx(p) as conn:
        return await rows(conn, "SELECT id, suite, benchmark_version, specialist_id, specialist_version, config_hash, prompt_hash, model_route, model_mode, "
                                "status, total, passed, failed, blocked, metrics, threshold, suite_passed, cost_usd, duration_ms, git_sha, triggered_by, "
                                "error, started_at, ended_at FROM eval_runs WHERE (CAST(:s AS text) IS NULL OR suite = :s) "
                                "AND (CAST(:sp AS text) IS NULL OR specialist_id = :sp) ORDER BY started_at DESC LIMIT 200", {"s": suite, "sp": specialist})


@router.get("/runs/{rid}")
async def run_detail(rid: str, status: str | None = None, p: Principal = Depends(current)) -> dict[str, Any]:
    async with ptx(p) as conn:
        r = await one(conn, "SELECT * FROM eval_runs WHERE id = :r", {"r": rid})
        if not r:
            raise NotFound("run not found")
        r["results"] = await rows(conn, "SELECT case_id, status, score, passed, critical_failure, latency_ms, cost_usd, reason, evidence FROM eval_results "
                                        "WHERE run_id = :r AND (CAST(:s AS text) IS NULL OR status = :s) ORDER BY status DESC, case_id", {"r": rid, "s": status})
    return r


@router.get("/compare")
async def compare(suite: str, p: Principal = Depends(current)) -> list[dict[str, Any]]:
    """Compare runs of one suite across model routes / config versions (regression tracking)."""
    async with ptx(p) as conn:
        return await rows(conn, "SELECT model_route, config_hash, count(*) AS runs, max(started_at) AS last, avg(passed::numeric / nullif(total - blocked, 0)) AS pass_rate, "
                                "avg(duration_ms) AS avg_ms, avg(cost_usd) AS avg_cost FROM eval_runs WHERE suite = :s AND status = 'completed' "
                                "GROUP BY model_route, config_hash ORDER BY last DESC", {"s": suite})
