"""Local load test (blueprint: "measure p50/p95/p99 latency, throughput, error rate, saturation").

Runs against the locally running stack as the isolated evaluation tenant (owner data is never touched):
  phase 1  read mix      — dashboard / tasks / approvals / documents / memory / notifications at rising concurrency
  phase 2  search        — hybrid retrieval (embedding + SQL + RRF), kept under the per-user 60/min rate limit
  phase 3  task pipeline — N tasks submitted, time until the durable worker finishes each (mock model mode)

The blueprint sets no numeric latency budget, so this reports measurements only; it asserts nothing.
Single developer laptop, one API process, one worker — numbers are not a capacity statement for production.

    python scripts/load_test.py [--tasks 15] [--out reports/load_test.json]
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import statistics
import subprocess
import sys
import time
import uuid
from pathlib import Path
from typing import Any

import httpx

ROOT = Path(__file__).resolve().parents[1]
API = os.environ.get("OMNIBRAIN_TEST_API", "http://127.0.0.1:8000")
EVAL = "eval-harness@omnibrain.local"
READS = ["/v1/dashboard", "/v1/tasks", "/v1/approvals", "/v1/documents", "/v1/memory", "/v1/notifications"]
QUERIES = ["kill switch behaviour", "approval expiry for C5 actions", "audit hash chain", "retrieval reciprocal rank fusion",
           "bridge mutual TLS enrolment", "memory decay and contradictions", "sandbox network egress", "specialist competency levels"]


def pct(xs: list[float], p: float) -> float:
    if not xs:
        return float("nan")
    s = sorted(xs)
    i = min(len(s) - 1, max(0, round(p / 100 * (len(s) - 1))))
    return round(s[i], 1)


def summary(lat: list[float], errors: int, wall: float, extra: dict[str, Any] | None = None) -> dict[str, Any]:
    n = len(lat) + errors
    return {"requests": n, "ok": len(lat), "errors": errors, "error_rate": round(errors / n, 4) if n else 0.0,
            "throughput_rps": round(n / wall, 1) if wall else 0.0, "p50_ms": pct(lat, 50), "p95_ms": pct(lat, 95),
            "p99_ms": pct(lat, 99), "mean_ms": round(statistics.fmean(lat), 1) if lat else None, "wall_s": round(wall, 2), **(extra or {})}


async def login(c: httpx.AsyncClient) -> str:
    r = await c.post("/v1/auth/dev-login", json={"email": EVAL})
    r.raise_for_status()
    return r.json()["csrf_token"]


async def read_mix(c: httpx.AsyncClient, concurrency: int, total: int) -> dict[str, Any]:
    lat: list[float] = []
    errors = 0
    statuses: dict[int, int] = {}
    sem = asyncio.Semaphore(concurrency)

    async def one(i: int) -> None:
        nonlocal errors
        async with sem:
            t = time.perf_counter()
            try:
                r = await c.get(READS[i % len(READS)])
                statuses[r.status_code] = statuses.get(r.status_code, 0) + 1
                if r.status_code == 200:
                    lat.append((time.perf_counter() - t) * 1000)
                else:
                    errors += 1
            except httpx.HTTPError:
                errors += 1

    t0 = time.perf_counter()
    await asyncio.gather(*(one(i) for i in range(total)))
    return summary(lat, errors, time.perf_counter() - t0, {"concurrency": concurrency, "statuses": statuses})


async def search(c: httpx.AsyncClient, company_id: str, n: int, concurrency: int) -> dict[str, Any]:
    lat: list[float] = []
    errors = 0
    sem = asyncio.Semaphore(concurrency)

    async def one(i: int) -> None:
        nonlocal errors
        async with sem:
            t = time.perf_counter()
            r = await c.get("/v1/search", params={"q": QUERIES[i % len(QUERIES)], "company_id": company_id, "k": 10})
            if r.status_code == 200:
                lat.append((time.perf_counter() - t) * 1000)
            else:
                errors += 1

    t0 = time.perf_counter()
    await asyncio.gather(*(one(i) for i in range(n)))
    return summary(lat, errors, time.perf_counter() - t0, {"concurrency": concurrency})


async def pipeline(c: httpx.AsyncClient, csrf: str, company_id: str, n: int) -> dict[str, Any]:
    submit: list[float] = []
    ids: list[str] = []
    t0 = time.perf_counter()
    for i in range(n):
        t = time.perf_counter()
        r = await c.post("/v1/tasks", json={"goal": f"Load test {i}: what does the blueprint say about the kill switch?",
                                           "company_id": company_id},
                         headers={"X-CSRF-Token": csrf, "Idempotency-Key": str(uuid.uuid4())})
        r.raise_for_status()
        submit.append((time.perf_counter() - t) * 1000)
        ids.append(r.json()["task_id"])
    started = {tid: time.perf_counter() for tid in ids}
    done: dict[str, float] = {}
    final: dict[str, str] = {}
    deadline = time.perf_counter() + 300
    while len(done) < len(ids) and time.perf_counter() < deadline:
        for tid in ids:
            if tid in done:
                continue
            st = (await c.get(f"/v1/tasks/{tid}")).json().get("status")
            if st in ("done", "failed", "cancelled", "awaiting_approval", "needs_input"):
                done[tid] = (time.perf_counter() - started[tid]) * 1000
                final[tid] = st
        await asyncio.sleep(0.5)
    wall = time.perf_counter() - t0
    e2e = list(done.values())
    outcomes: dict[str, int] = {}
    for st in final.values():
        outcomes[st] = outcomes.get(st, 0) + 1
    return {"tasks": n, "finished": len(done), "timed_out": n - len(done), "outcomes": outcomes,
            "submit_p50_ms": pct(submit, 50), "submit_p95_ms": pct(submit, 95),
            "completion_p50_ms": pct(e2e, 50), "completion_p95_ms": pct(e2e, 95), "completion_max_ms": pct(e2e, 100),
            "tasks_per_min": round(len(done) / wall * 60, 1), "wall_s": round(wall, 1), "task_ids": ids}


async def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--tasks", type=int, default=15)
    ap.add_argument("--out", default=str(ROOT / "reports" / "load_test.json"))
    a = ap.parse_args()
    async with httpx.AsyncClient(base_url=API, timeout=120, limits=httpx.Limits(max_connections=100)) as c:
        csrf = await login(c)
        companies = (await c.get("/v1/companies")).json()
        company = next(x for x in companies if x["name"] == "Acme Foods")["id"]
        for path in READS:  # warm caches / connection pool once so phase 1 measures steady state
            await c.get(path)
        result: dict[str, Any] = {"api": API, "tenant": "evaluation", "measured_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
                                  "environment": "single laptop: 1 API process (uvicorn), 1 worker, local Postgres 16, mock model mode",
                                  "read_mix": []}
        for conc in (1, 10, 25, 50):
            res = await read_mix(c, conc, 300)
            result["read_mix"].append(res)
            print(f"read mix  c={conc:<3} {res['throughput_rps']:>6} rps  p50 {res['p50_ms']:>7} ms  p95 {res['p95_ms']:>7} ms  "
                  f"p99 {res['p99_ms']:>7} ms  errors {res['errors']}")
        res = await search(c, company, 40, 5)
        result["search"] = res
        print(f"search    c=5   {res['throughput_rps']:>6} rps  p50 {res['p50_ms']:>7} ms  p95 {res['p95_ms']:>7} ms  errors {res['errors']}")
        # the dev worker is pinned to the owner tenant (.env OMNIBRAIN_WORKER_TENANT); run a dedicated eval-tenant worker
        tenant = (await c.get("/v1/auth/me")).json()["tenant_id"]
        env = {**os.environ, "OMNIBRAIN_WORKER_TENANT": tenant, "OMNIBRAIN_WORKER_MAINTENANCE": "0", "OMNIBRAIN_LOG_LEVEL": "WARNING"}
        worker = await asyncio.to_thread(
            subprocess.Popen, [sys.executable, "-m", "omnibrain_worker.main"], cwd=ROOT, env=env,  # noqa: S603 - fixed argv
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        try:
            res = await pipeline(c, csrf, company, a.tasks)
        finally:
            worker.terminate()
            await asyncio.to_thread(worker.wait, 20)
        result["task_pipeline"] = res
        print(f"pipeline  {res['finished']}/{res['tasks']} finished {res['outcomes']}  submit p95 {res['submit_p95_ms']} ms  "
              f"completion p50 {res['completion_p50_ms']} ms  p95 {res['completion_p95_ms']} ms  {res['tasks_per_min']} tasks/min")
    await asyncio.to_thread(Path(a.out).write_text, json.dumps(result, indent=2), encoding="utf-8")
    print(f"wrote {a.out}")


if __name__ == "__main__":
    if sys.platform == "win32":
        asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())
    asyncio.run(main())
