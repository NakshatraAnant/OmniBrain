"""Evaluation runner: executes a suite, stores every case result with evidence in eval_runs / eval_results (owner tenant,
so the Evaluation Dashboard shows it), keyed by model route, specialist config hash, prompt hash and benchmark version."""

from __future__ import annotations

import asyncio
import subprocess
import time
import uuid
from typing import Any

from omnibrain.core.config import REPO_ROOT
from omnibrain.core.db import jdump, system_tx, tenant_tx
from omnibrain.models import get_router
from omnibrain.observability.logging import get_logger
from sqlalchemy import text

from .harness import eval_context
from .suites import SUITES

log = get_logger("omnibrain.evals")


def git_sha() -> str | None:
    try:
        return subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=REPO_ROOT, capture_output=True, text=True, timeout=5).stdout.strip() or None  # noqa: S603,S607
    except Exception:  # noqa: BLE001
        return None


async def owner_tenant() -> str:
    from omnibrain.core.config import get_settings

    async with system_tx() as conn:
        u = (await conn.execute(text("SELECT * FROM auth_user_by_email(:e)"), {"e": get_settings().owner_email})).first()
    if u is None:
        raise RuntimeError("owner tenant missing — run scripts/seed.py")
    return str(u.tenant_id)


async def run_suite(suite_id: str, *, owner_tenant_id: str | None = None, triggered_by: str = "cli", limit: int | None = None,
                    verbose: bool = False) -> dict[str, Any]:
    from omnibrain.specialists import load_all

    suite = SUITES[suite_id]
    owner = owner_tenant_id or await owner_tenant()
    ctx = await eval_context()
    ctx["owner_tenant_id"] = owner
    router = get_router()
    spec = load_all().get(suite.specialist) if suite.specialist else None
    run_id = str(uuid.uuid4())
    ctx["run_id"] = run_id
    cases = suite.load()
    if limit:
        cases = cases[:limit]
    route = router.route_label("draft") + ";critic=" + router.route_label("critic")
    async with tenant_tx(owner) as conn:
        await conn.execute(text(
            "INSERT INTO eval_runs (id, tenant_id, suite, benchmark_version, specialist_id, specialist_version, config_hash, prompt_hash, model_route, "
            "model_mode, status, total, threshold, git_sha, triggered_by) VALUES (:i,:t,:s,:bv,:sp,:spv,:ch,:ph,:mr,:mm,'running',:n,CAST(:th AS jsonb),:g,:tb)"),
            {"i": run_id, "t": owner, "s": suite.id, "bv": suite.benchmark_version, "sp": suite.specialist, "spv": spec.version if spec else None,
             "ch": spec.config_hash if spec else None, "ph": spec.prompt_hash if spec else None, "mr": route,
             "mm": router.mode if suite.kind in ("pipeline", "security", "specialist", "critic") else "n/a", "n": len(cases),
             "th": jdump(suite.threshold), "g": git_sha(), "tb": triggered_by})
    t0 = time.monotonic()
    results: list[dict[str, Any]] = []
    error = None
    try:
        if suite.setup:
            await suite.setup(ctx)
        sem = asyncio.Semaphore(suite.concurrency)

        async def one(case: dict[str, Any]) -> dict[str, Any]:
            async with sem:
                c0 = time.monotonic()
                try:
                    r = await suite.run_case(case, ctx)
                except Exception as e:  # noqa: BLE001 - a crashing case is recorded as 'error' with its exception
                    log.exception("case %s crashed", case.get("id"))
                    r = {"status": "error", "score": 0.0, "critical_failure": False, "evidence": {}, "reason": f"{type(e).__name__}: {e}"[:800]}
                r["latency_ms"] = int((time.monotonic() - c0) * 1000)
                r["case_id"] = case["id"]
                async with tenant_tx(owner) as conn:
                    await conn.execute(text(
                        "INSERT INTO eval_results (tenant_id, run_id, case_id, status, score, passed, critical_failure, latency_ms, cost_usd, evidence, reason) "
                        "VALUES (:t,:r,:c,:s,:sc,:p,:cf,:l,:cost,CAST(:e AS jsonb),:re)"),
                        {"t": owner, "r": run_id, "c": case["id"], "s": r["status"], "sc": r["score"], "p": r["status"] == "passed",
                         "cf": r["critical_failure"], "l": r["latency_ms"], "cost": float(r["evidence"].get("cost_usd", 0) or 0),
                         "e": jdump(r["evidence"]), "re": r["reason"][:2000]})
                if verbose:
                    print(f"  {case['id']}: {r['status']} {r['reason'][:140]}")
                return r
        results = list(await asyncio.gather(*[one(c) for c in cases]))
    except Exception as e:  # noqa: BLE001 - suite-level failure recorded on the run
        log.exception("suite %s failed", suite_id)
        error = f"{type(e).__name__}: {e}"[:2000]
    passed = sum(1 for r in results if r["status"] == "passed")
    failed = sum(1 for r in results if r["status"] in ("failed", "error"))
    blocked = sum(1 for r in results if r["status"] == "blocked")
    scored = len(results) - blocked
    metrics: dict[str, Any] = {"pass_rate": round(passed / scored, 4) if scored else None, "critical_failures": sum(1 for r in results if r["critical_failure"]),
                               "p50_latency_ms": sorted(r["latency_ms"] for r in results)[len(results) // 2] if results else None,
                               "p95_latency_ms": sorted(r["latency_ms"] for r in results)[int(len(results) * 0.95) - 1] if len(results) >= 2 else None,
                               "cost_usd": round(sum(float(r["evidence"].get("cost_usd", 0) or 0) for r in results), 6)}
    if suite.aggregate:
        metrics |= suite.aggregate(results)
    th = suite.threshold
    if error:
        suite_passed = False
    elif "pass_rate" in th:
        suite_passed = metrics["pass_rate"] is not None and metrics["pass_rate"] >= th["pass_rate"]
    elif "all_cases" in th:
        suite_passed = (failed == 0 and blocked == 0 and passed == len(results)) if results else False
    else:
        suite_passed = bool(metrics.get("passed_threshold"))
    if blocked and "all_cases" in th:
        suite_passed = False
    async with tenant_tx(owner) as conn:
        await conn.execute(text(
            "UPDATE eval_runs SET status = :st, passed = :p, failed = :f, blocked = :b, metrics = CAST(:m AS jsonb), suite_passed = :sp, "
            "duration_ms = :d, ended_at = now(), error = :e, cost_usd = :c WHERE id = :i"),
            {"st": "error" if error else "completed", "p": passed, "f": failed, "b": blocked, "m": jdump(metrics), "sp": suite_passed,
             "d": int((time.monotonic() - t0) * 1000), "e": error, "c": metrics["cost_usd"], "i": run_id})
    return {"run_id": run_id, "suite": suite_id, "total": len(results), "passed": passed, "failed": failed, "blocked": blocked,
            "suite_passed": suite_passed, "metrics": metrics, "error": error, "model_mode": router.mode}
