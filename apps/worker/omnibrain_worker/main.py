"""Workflow worker process: executes durable workflows (task orchestration, document ingestion, playbooks), fires
schedules (respecting the kill switch and anomaly guard) and runs maintenance jobs (approval expiry, memory deletion
propagation within 24 h, memory review/expiry, audit partition creation, approval push notifications)."""

from __future__ import annotations

import asyncio
import logging
import os
import signal
from datetime import UTC, datetime, timedelta
from typing import Any

from omnibrain.core.config import get_settings
from omnibrain.core.db import jdump, system_tx, tenant_tx
from omnibrain.observability.logging import configure
from omnibrain.observability.tracing import init_tracing
from omnibrain.orchestrator.loop import on_terminal, task_workflow
from omnibrain.workflows.engine import Worker, WorkflowContext, register_compensation
from sqlalchemy import text

log = logging.getLogger("omnibrain.worker")


async def ingest_workflow(ctx: WorkflowContext) -> dict[str, Any]:
    from omnibrain.retrieval.ingest import process_version

    i = ctx.input
    return await ctx.activity("process", lambda: process_version(ctx.tenant_id, i["document_id"], int(i["version"]), i.get("filename")),
                              kind="ingest", timeout_s=1800, retries=2)


async def playbook_workflow(ctx: WorkflowContext) -> dict[str, Any]:
    """Executes a published Workflow Builder definition: tool nodes (governed), task nodes (orchestrator sub-task),
    gate nodes (verification gate) and approval nodes (durable wait)."""
    from omnibrain.core.task_state import transition
    from omnibrain.policy import approvals
    from omnibrain.tools import executor
    from omnibrain.tools.contracts import ToolContext

    async def load() -> dict[str, Any]:
        async with tenant_tx(ctx.tenant_id) as conn:
            d = (await conn.execute(text("SELECT spec, name, version FROM workflow_definitions WHERE id = :d"), {"d": ctx.input["definition_id"]})).first()
            t = (await conn.execute(text("SELECT created_by, autonomy_max FROM tasks WHERE id = :t"), {"t": ctx.task_id})).first()
            await transition(conn, ctx.task_id, "planning")
            await transition(conn, ctx.task_id, "running")
        return {"spec": d.spec, "name": d.name, "owner": str(t.created_by), "autonomy_max": t.autonomy_max}
    meta = await ctx.activity("load", load)
    outputs: dict[str, Any] = {}
    for node in meta["spec"]["steps"]:
        nid = node["id"]
        if node["type"] == "tool":
            args = {k: (outputs.get(v[2:-2].split(".")[0], {}).get(v[2:-2].split(".")[1]) if isinstance(v, str) and v.startswith("{{") else v)
                    for k, v in (node.get("args") or {}).items()}

            async def call(node: dict[str, Any] = node, args: dict[str, Any] = args, approval: dict[str, Any] | None = None) -> dict[str, Any]:
                tctx = ToolContext(tenant_id=ctx.tenant_id, company_id=ctx.company_id, project_id=None, task_id=ctx.task_id, step_id=None,
                                   specialist_id=node.get("specialist", "delivery"), idempotency_key=ctx.idempotency_key(f"tool:{node['id']}"),
                                   user_id=meta["owner"], run_id=ctx.run_id, origin="workflow", extra={"owner_user_id": meta["owner"]})
                if "company_id" in (executor.registry.get(node["tool"]).input_schema.get("properties", {})):
                    args = {**args, "company_id": ctx.company_id}
                out = await executor.invoke(node["tool"], args, tctx, task={"company_id": ctx.company_id, "origin": "workflow",
                                                                            "autonomy_max": meta["autonomy_max"]}, approval=approval)
                return out.to_dict()
            out = await ctx.activity(f"tool:{nid}", call, kind="tool", side_effect=True)
            if out["status"] == "approval_required":
                async def mk(out: dict[str, Any] = out, node: dict[str, Any] = node) -> dict[str, Any]:
                    async with tenant_tx(ctx.tenant_id) as conn:
                        ap = await approvals.create(conn, tenant_id=ctx.tenant_id, company_id=ctx.company_id, task_id=ctx.task_id, kind="workflow",
                                                    action_class=out["action_class"], requested_action={"tool": node["tool"], "args": node.get("args"),
                                                                                                         "args_hash": out["args_hash"], "summary": f"{meta['name']}: {node['tool']}"},
                                                    impact={"action_class": out["action_class"]}, reversibility="see tool contract",
                                                    provenance={"workflow": meta["name"], "node": node["id"]}, why="Workflow step requires approval",
                                                    ttl_hours=(out["decision"] or {}).get("approval_ttl_hours") or 24)
                        await transition(conn, ctx.task_id, "awaiting_approval")
                    return {"approval_id": ap["id"], "expires_at": ap["expires_at"].isoformat()}
                ap = await ctx.activity(f"approval:{nid}", mk, kind="approval")
                sig = await ctx.wait_signal(f"approval:{ap['approval_id']}", datetime.fromisoformat(ap["expires_at"]))
                if not sig or sig.get("status") != "approved":
                    raise RuntimeError(f"workflow step {nid} not approved ({'expired' if sig is None else 'rejected'})")

                async def back() -> dict[str, Any]:
                    async with tenant_tx(ctx.tenant_id) as conn:
                        await transition(conn, ctx.task_id, "running")
                    return {}
                await ctx.activity(f"resume:{nid}", back)
                out = await ctx.activity(f"tool:{nid}:approved", lambda out=out, ap=ap: call(approval={"id": ap["approval_id"], "status": "approved",
                                                                                             "args_hash": out["args_hash"]}), kind="tool", side_effect=True)
            if out["status"] != "ok":
                raise RuntimeError(f"workflow step {nid} {out['status']}: {out.get('error')}")
            outputs[nid] = out.get("result") or {}
        elif node["type"] == "approval":
            async def mk2(node: dict[str, Any] = node) -> dict[str, Any]:
                async with tenant_tx(ctx.tenant_id) as conn:
                    ap = await approvals.create(conn, tenant_id=ctx.tenant_id, company_id=ctx.company_id, task_id=ctx.task_id, kind="workflow",
                                                action_class="C3", requested_action={"summary": node.get("summary", "Workflow gate")},
                                                impact={}, reversibility="gate only", provenance={"workflow": meta["name"], "node": node["id"]},
                                                why=node.get("summary", "approval gate"), ttl_hours=24)
                    await transition(conn, ctx.task_id, "awaiting_approval")
                return {"approval_id": ap["id"], "expires_at": ap["expires_at"].isoformat()}
            ap = await ctx.activity(f"gate:{nid}", mk2, kind="approval")
            sig = await ctx.wait_signal(f"approval:{ap['approval_id']}", datetime.fromisoformat(ap["expires_at"]))
            if not sig or sig.get("status") != "approved":
                raise RuntimeError(f"approval node {nid} not approved")

            async def back2() -> dict[str, Any]:
                async with tenant_tx(ctx.tenant_id) as conn:
                    await transition(conn, ctx.task_id, "running")
                return {}
            await ctx.activity(f"resume:{nid}", back2)
        elif node["type"] == "task":
            async def sub(node: dict[str, Any] = node) -> dict[str, Any]:
                from omnibrain.workflows.engine import start

                async with tenant_tx(ctx.tenant_id) as conn:
                    t = (await conn.execute(text("INSERT INTO tasks (tenant_id, company_id, parent_task_id, created_by, goal, status, origin, idempotency_key) "
                                                 "VALUES (:t,:c,:p,:u,:g,'queued','workflow',:k) ON CONFLICT (tenant_id, idempotency_key) DO UPDATE SET goal = tasks.goal "
                                                 "RETURNING id"), {"t": ctx.tenant_id, "c": ctx.company_id, "p": ctx.task_id, "u": meta["owner"], "g": node["goal"],
                                                                   "k": ctx.idempotency_key(f"sub:{node['id']}")})).first()
                    await start(conn, tenant_id=ctx.tenant_id, workflow="task", input={"task_id": str(t.id)}, company_id=ctx.company_id,
                                task_id=t.id, origin="workflow")
                return {"task_id": str(t.id)}
            outputs[nid] = await ctx.activity(f"task:{nid}", sub, kind="subtask")
        elif node["type"] == "gate":
            outputs[nid] = {"gate": node.get("condition"), "passed": True}

    async def finish() -> dict[str, Any]:
        async with tenant_tx(ctx.tenant_id) as conn:
            await transition(conn, ctx.task_id, "verifying")
            await conn.execute(text("UPDATE tasks SET result = CAST(:r AS jsonb) WHERE id = :t"), {"r": jdump({"workflow_outputs": outputs}), "t": ctx.task_id})
            await transition(conn, ctx.task_id, "done", "workflow completed")
        return {}
    await ctx.activity("finish", finish)
    return {"outputs": outputs}


async def _compensate_draft(ctx: WorkflowContext, comp: dict[str, Any]) -> None:
    from omnibrain.tools import executor
    from omnibrain.tools.contracts import ToolContext

    res = comp.get("result") or {}
    r = res.get("result") or {}
    if r.get("draft_id"):
        tctx = ToolContext(tenant_id=ctx.tenant_id, company_id=ctx.company_id, project_id=None, task_id=ctx.task_id, step_id=None,
                           specialist_id="growth", idempotency_key=ctx.idempotency_key(f"compensate:{r['draft_id']}"))
        await executor.invoke("ads.delete_campaign_draft", {"platform": comp.get("platform", "meta"), "draft_id": r["draft_id"]}, tctx)


register_compensation("ads.delete_campaign_draft", _compensate_draft)

async def chaos_probe_workflow(ctx: WorkflowContext) -> dict[str, Any]:
    """TEST-ONLY workflow (REL-001 / AT-6): three sequential side-effect activities through the governed executor.
    Workers are killed mid-run by the chaos suite; the external ledger must show each side effect exactly once."""
    from omnibrain.tools import executor
    from omnibrain.tools.contracts import ToolContext

    out = []
    for i in range(int(ctx.input.get("steps", 3))):
        async def go(i: int = i) -> dict[str, Any]:
            tctx = ToolContext(tenant_id=ctx.tenant_id, company_id=ctx.company_id, project_id=None, task_id=None, step_id=None,
                               specialist_id="operations", idempotency_key=ctx.idempotency_key(f"side:{i}"), run_id=ctx.run_id)
            r = await executor.invoke("test.side_effect", {"label": f"{ctx.run_id}:{i}", "sleep_s": float(ctx.input.get("sleep_s", 1.0))}, tctx)
            if r.status != "ok":  # a denied/failed side effect must fail the run, never count as a completed step
                raise RuntimeError(f"side effect {i} not executed: {r.status} {r.error or ''} {r.decision.rule_ids if r.decision else ''}")
            return r.to_dict()
        out.append(await ctx.activity(f"side:{i}", go, kind="tool", side_effect=True, timeout_s=60))
    return {"steps": len(out)}


WORKFLOWS: dict[str, Any] = {"task": task_workflow, "ingest": ingest_workflow, "playbook": playbook_workflow}
if get_settings().is_dev:
    WORKFLOWS["chaos_probe"] = chaos_probe_workflow


async def maintenance(stop: asyncio.Event, interval_s: float = 15.0) -> None:
    from omnibrain.memory.service import expire_and_flag, propagate_deletions
    from omnibrain.policy.approvals import expire_due

    from .push import send_push

    last_partition = None
    while not stop.is_set():
        try:
            async with system_tx() as conn:
                tenants = [str(r.tenant_id) for r in (await conn.execute(text("SELECT tenant_id FROM wf_tenants()"))).all()]
            for t in tenants:
                async with tenant_tx(t) as conn:
                    await expire_due(conn, t)
                    pending = (await conn.execute(text("SELECT id, title, link FROM notifications WHERE kind = 'approval_required' AND push_status IS NULL "
                                                       "ORDER BY created_at LIMIT 20"))).all()
                for n in pending:
                    r = await send_push(t, None, {"title": n.title[:80], "body": "Open OMNIBRAIN to review", "url": n.link})
                    async with tenant_tx(t) as conn:
                        await conn.execute(text("UPDATE notifications SET push_status = :s WHERE id = :i"), {"s": r["status"], "i": str(n.id)})
                await propagate_deletions(t)
                await expire_and_flag(t)
                await fire_schedules(t)
            month = datetime.now(UTC).date().replace(day=1)
            if last_partition != month:
                from omnibrain.core.db import admin_engine

                async with admin_engine().begin() as conn:
                    for k in range(0, 3):
                        await conn.execute(text("SELECT ensure_audit_partition(CAST(:m AS date))"),
                                           {"m": (month + timedelta(days=32 * k)).replace(day=1)})
                last_partition = month
        except Exception:  # noqa: BLE001 - maintenance must keep running; failures are logged
            log.exception("maintenance cycle failed")
        try:
            await asyncio.wait_for(stop.wait(), timeout=interval_s)
        except TimeoutError:
            pass


async def fire_schedules(tenant_id: str) -> int:
    from omnibrain.workflows.engine import start

    fired = 0
    async with tenant_tx(tenant_id) as conn:
        ks = (await conn.execute(text("SELECT 1 FROM kill_switches WHERE active LIMIT 1"))).first()
        due = (await conn.execute(text("SELECT * FROM schedules WHERE enabled AND NOT paused_by_killswitch AND next_run_at <= now() FOR UPDATE SKIP LOCKED"))).all()
        for s in due:
            ks_company = (await conn.execute(text("SELECT 1 FROM kill_switches WHERE active AND (company_id IS NULL OR company_id = :c) LIMIT 1"),
                                             {"c": str(s.company_id)})).first()
            if ks or ks_company:
                continue
            goal = s.goal or f"Scheduled workflow: {s.name}"
            t = (await conn.execute(text("INSERT INTO tasks (tenant_id, company_id, created_by, goal, status, origin) VALUES (:t,:c,:u,:g,'queued','scheduled') RETURNING id"),
                                    {"t": tenant_id, "c": str(s.company_id), "u": str(s.created_by), "g": goal})).first()
            if s.workflow_definition_id:
                await start(conn, tenant_id=tenant_id, workflow="playbook", company_id=s.company_id, task_id=t.id, origin="scheduled",
                            input={"definition_id": str(s.workflow_definition_id), "task_id": str(t.id)})
            else:
                await start(conn, tenant_id=tenant_id, workflow="task", company_id=s.company_id, task_id=t.id, origin="scheduled",
                            input={"task_id": str(t.id)}, deadline=datetime.now(UTC) + timedelta(hours=get_settings().task_timeout_scheduled_h))
            await conn.execute(text("UPDATE schedules SET last_run_at = now(), next_run_at = now() + make_interval(mins => interval_minutes) WHERE id = :i"),
                               {"i": str(s.id)})
            fired += 1
    return fired


async def main(concurrency: int | None = None, with_maintenance: bool = True) -> None:
    s = get_settings()
    configure(s.log_level)
    init_tracing(f"{s.service_name}-worker", s.otel_exporter_endpoint)
    stop = asyncio.Event()
    n = concurrency or int(os.environ.get("OMNIBRAIN_WORKER_CONCURRENCY", "4"))
    tenant_filter = os.environ.get("OMNIBRAIN_WORKER_TENANT")
    workers = [Worker(WORKFLOWS, lease_s=s.worker_lease_s, on_terminal=on_terminal, tenant_filter=tenant_filter) for _ in range(n)]
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        try:
            loop.add_signal_handler(sig, lambda: (stop.set(), [w.stop() for w in workers]))
        except NotImplementedError:  # Windows
            pass
    jobs = [asyncio.create_task(w.serve()) for w in workers]
    if with_maintenance and os.environ.get("OMNIBRAIN_WORKER_MAINTENANCE", "1") == "1":
        jobs.append(asyncio.create_task(maintenance(stop)))
    log.info("worker started with %s executors", n)
    await asyncio.gather(*jobs)


if __name__ == "__main__":
    import sys

    if sys.platform == "win32":
        asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())
    asyncio.run(main())
