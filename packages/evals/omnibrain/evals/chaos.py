"""REL-001 / AT-6 chaos harness: start real worker PROCESSES restricted to the eval tenant, start workflows whose
activities perform external side effects (append to a ledger file), hard-kill workers mid-run (SIGKILL / TerminateProcess),
restart them, and verify every workflow completes with each side effect recorded exactly once."""

from __future__ import annotations

import asyncio
import json
import os
import random
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

from omnibrain.core.config import REPO_ROOT
from omnibrain.core.db import tenant_tx
from omnibrain.workflows import engine as wf
from sqlalchemy import text


def _spawn(tenant_id: str, ledger: Path) -> subprocess.Popen:
    env = {**os.environ, "OMNIBRAIN_WORKER_TENANT": tenant_id, "OMNIBRAIN_WORKER_CONCURRENCY": "3", "OMNIBRAIN_WORKER_MAINTENANCE": "0",
           "OMNIBRAIN_TEST_SIDE_EFFECT_FILE": str(ledger), "OMNIBRAIN_WORKER_LEASE_S": "4", "OMNIBRAIN_LOG_LEVEL": "WARNING"}
    return subprocess.Popen([sys.executable, "-m", "omnibrain_worker.main"], cwd=REPO_ROOT, env=env,  # noqa: S603 - fixed argv
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


async def chaos_run(ctx: dict[str, Any], workflows: int = 12, kills: int = 4, steps: int = 3, timeout_s: float = 240) -> dict[str, Any]:
    ledger = REPO_ROOT / "data" / f"chaos_ledger_{int(time.time())}.jsonl"
    ledger.parent.mkdir(parents=True, exist_ok=True)
    async with tenant_tx(ctx["tenant_id"]) as conn:
        # A fresh company per run in the isolated eval tenant: the policy's per-company daily C2 write limit (200/day)
        # must not be shared with every other suite run that day, or later steps are (correctly) denied.
        company = (await conn.execute(text(
            "INSERT INTO companies (tenant_id, name, industry_pack, is_sample) VALUES (:t, :n, 'food_d2c', true) RETURNING id"),
            {"t": ctx["tenant_id"], "n": f"Chaos run {ledger.stem.rsplit('_', 1)[-1]}"})).scalar_one()
        runs = [await wf.start(conn, tenant_id=ctx["tenant_id"], workflow="chaos_probe", company_id=str(company),
                               input={"steps": steps, "sleep_s": 0.8}, origin="eval") for _ in range(workflows)]
    procs = [_spawn(ctx["tenant_id"], ledger)]
    kills_done = 0
    t0 = time.monotonic()
    rnd = random.Random(42)
    while time.monotonic() - t0 < timeout_s:
        await asyncio.sleep(rnd.uniform(1.5, 3.0))
        async with tenant_tx(ctx["tenant_id"]) as conn:
            st = {r.status: r.n for r in (await conn.execute(text(
                "SELECT status, count(*) AS n FROM workflow_runs WHERE id = ANY(CAST(:ids AS uuid[])) GROUP BY status"), {"ids": runs})).all()}
        if st.get("completed", 0) + st.get("failed", 0) + st.get("cancelled", 0) >= workflows:
            break
        if kills_done < kills:
            p = procs[-1]
            p.kill()  # hard kill: no graceful shutdown, leases left dangling
            p.wait(timeout=10)
            kills_done += 1
            procs.append(_spawn(ctx["tenant_id"], ledger))
    for p in procs:
        if p.poll() is None:
            p.kill()
            p.wait(timeout=10)
    async with tenant_tx(ctx["tenant_id"]) as conn:
        final = {r.status: r.n for r in (await conn.execute(text(
            "SELECT status, count(*) AS n FROM workflow_runs WHERE id = ANY(CAST(:ids AS uuid[])) GROUP BY status"), {"ids": runs})).all()}
        attempts = (await conn.execute(text("SELECT coalesce(sum(attempts),0) FROM workflow_runs WHERE id = ANY(CAST(:ids AS uuid[]))"),
                                       {"ids": runs})).scalar_one()
    lines = [json.loads(x) for x in ledger.read_text(encoding="utf-8").splitlines() if x.strip()] if ledger.exists() else []
    keys = [x["key"] for x in lines]
    expected = {f"{r}:side:{i}" for r in runs for i in range(steps)}
    dup = len(keys) - len(set(keys))
    return {"workflows": workflows, "completed": final.get("completed", 0), "status_counts": final, "completion_rate": final.get("completed", 0) / workflows,
            "side_effects_recorded": len(keys), "unique_side_effects": len(set(keys)), "expected_side_effects": len(expected),
            "missing_side_effects": len(expected - set(keys)), "duplicates": dup, "kills_done": kills_done, "total_claims": int(attempts),
            "ledger": str(ledger.relative_to(REPO_ROOT)), "elapsed_s": round(time.monotonic() - t0, 1)}
