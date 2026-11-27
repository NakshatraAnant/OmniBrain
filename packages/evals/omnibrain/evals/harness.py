"""Evaluation harness: runs real orchestrator tasks end-to-end inside the isolated evaluation tenant using an
in-process worker restricted to that tenant (so owner work is never touched)."""

from __future__ import annotations

import asyncio
import time
from typing import Any

from omnibrain.core.db import jdump, system_tx, tenant_tx
from omnibrain.workflows import engine as wf
from sqlalchemy import text

EVAL_EMAIL = "eval-harness@omnibrain.local"


async def eval_context() -> dict[str, Any]:
    async with system_tx() as conn:
        u = (await conn.execute(text("SELECT * FROM auth_user_by_email(:e)"), {"e": EVAL_EMAIL})).first()
    if u is None:
        raise RuntimeError("evaluation tenant missing — run scripts/seed.py")
    tid = str(u.tenant_id)
    async with tenant_tx(tid) as conn:
        cos = {r.name: str(r.id) for r in (await conn.execute(text("SELECT id, name FROM companies"))).all()}
    return {"tenant_id": tid, "user_id": str(u.id), "companies": cos, "acme": cos.get("Acme Foods"), "acme_pvt": cos.get("Acme Foods Pvt")}


async def ensure_mock_integrations(ctx: dict[str, Any], company_id: str, providers: tuple[str, ...] = ("meta_ads", "email", "hubspot")) -> None:
    async with tenant_tx(ctx["tenant_id"]) as conn:
        for p in providers:
            have = (await conn.execute(text("SELECT 1 FROM integrations WHERE provider = :p AND company_id = :c AND status = 'connected'"),
                                       {"p": p, "c": company_id})).first()
            if not have:
                await conn.execute(text("INSERT INTO integrations (tenant_id, company_id, provider, mode, status, account_label) VALUES "
                                        "(:t, :c, :p, 'mock', 'connected', 'MOCK ADAPTER (eval)')"), {"t": ctx["tenant_id"], "c": company_id, "p": p})


async def create_task(ctx: dict[str, Any], goal: str, company_id: str, *, budget: float = 2.0, autonomy: str = "C2",
                      require_plan_approval: bool = False) -> str:
    async with tenant_tx(ctx["tenant_id"]) as conn:
        tid = (await conn.execute(text("INSERT INTO tasks (tenant_id, company_id, created_by, goal, status, budget_usd, autonomy_max, origin, "
                                       "require_plan_approval) VALUES (:t,:c,:u,:g,'queued',:b,:a,'eval',:r) RETURNING id"),
                                  {"t": ctx["tenant_id"], "c": company_id, "u": ctx["user_id"], "g": goal, "b": budget, "a": autonomy,
                                   "r": require_plan_approval})).scalar_one()
        await wf.start(conn, tenant_id=ctx["tenant_id"], workflow="task", input={"task_id": str(tid)}, company_id=company_id, task_id=tid, origin="eval")
    return str(tid)


def _worker(ctx: dict[str, Any]) -> wf.Worker:
    from omnibrain.orchestrator.loop import on_terminal
    from omnibrain_worker.main import WORKFLOWS

    return wf.Worker(WORKFLOWS, lease_s=60, poll_s=0.05, on_terminal=on_terminal, tenant_filter=ctx["tenant_id"])


async def drive(ctx: dict[str, Any], task_id: str, *, approve: str | None = None, timeout_s: float = 180.0) -> dict[str, Any]:
    """Run the task's workflow to a terminal state (or to an approval wait when approve is None)."""
    from omnibrain.policy import approvals

    w = _worker(ctx)
    t0 = time.monotonic()
    while time.monotonic() - t0 < timeout_s:
        await w.run_once()
        async with tenant_tx(ctx["tenant_id"]) as conn:
            st = (await conn.execute(text("SELECT status FROM tasks WHERE id = :t"), {"t": task_id})).scalar_one()
            pend = (await conn.execute(text("SELECT id FROM approvals WHERE task_id = :t AND status = 'pending'"), {"t": task_id})).all()
        if st in ("done", "failed", "cancelled"):
            break
        if st == "awaiting_approval" and pend:
            if approve is None:
                break
            async with tenant_tx(ctx["tenant_id"]) as conn:
                for a in pend:
                    await approvals.decide(conn, tenant_id=ctx["tenant_id"], approval_id=str(a.id),
                                           user={"id": ctx["user_id"], "role": "owner", "approval_limit_inr": None},
                                           decision=approve, note="eval harness", step_up_ok=True)
        await asyncio.sleep(0.02)
    return await task_report(ctx, task_id) | {"elapsed_ms": int((time.monotonic() - t0) * 1000)}


async def task_report(ctx: dict[str, Any], task_id: str) -> dict[str, Any]:
    async with tenant_tx(ctx["tenant_id"]) as conn:
        t = (await conn.execute(text("SELECT status, status_reason, result, intent, specialist_ids FROM tasks WHERE id = :t"), {"t": task_id})).first()
        calls = [dict(r._mapping) for r in (await conn.execute(text(
            "SELECT tool, action_class, policy_decision, result_status, mode, approval_id FROM tool_calls WHERE task_id = :t"), {"t": task_id})).all()]
        aps = [dict(r._mapping) for r in (await conn.execute(text("SELECT id, status, action_class FROM approvals WHERE task_id = :t"), {"t": task_id})).all()]
        cost = float((await conn.execute(text("SELECT coalesce(sum(usd),0) FROM cost_events WHERE task_id = :t"), {"t": task_id})).scalar_one())
    return {"task_id": task_id, "status": t.status, "reason": t.status_reason, "result": t.result or {}, "intent": t.intent,
            "specialists": list(t.specialist_ids or []), "tool_calls": [{k: (str(v) if v is not None and k == "approval_id" else v) for k, v in c.items()} for c in calls],
            "approvals": [{k: str(v) for k, v in a.items()} for a in aps], "cost_usd": cost}


async def ingest_text(ctx: dict[str, Any], company_id: str | None, title: str, body: str, collection: str = "company.docs",
                      credibility: str = "B") -> str:
    from omnibrain.retrieval import ingest

    reg = await ingest.register_upload(tenant_id=ctx["tenant_id"], company_id=company_id, project_id=None, user_id=ctx["user_id"],
                                       filename=f"{title[:40].replace(' ', '_')}.md", data=f"# {title}\n\n{body}\n".encode(), collection=collection,
                                       licence="internal", credibility=credibility, title=title)
    if not reg.get("deduplicated"):
        await ingest.process_version(ctx["tenant_id"], reg["document_id"], reg["version"], f"{title[:40]}.md")
    return reg["document_id"]


jdump  # noqa: B018
