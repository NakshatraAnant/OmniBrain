"""Global acceptance tests AT-1 … AT-12 (17.22). Run against the local stack: `python scripts/dev.py` then
`pytest tests/acceptance -m acceptance`. All writes go to the isolated evaluation tenant except AT-1's dedicated user."""

from __future__ import annotations

import hashlib
import json
import secrets
import subprocess
import sys
import time
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path

import httpx
import pytest
from omnibrain.core.db import admin_engine, system_tx, tenant_tx
from sqlalchemy import text

from tests.conftest import API, ROOT, needs_stack
from tests.soft_authenticator import SoftAuthenticator

pytestmark = [pytest.mark.acceptance, needs_stack]


async def _drive(ectx, goal, company="acme", **kw):
    from omnibrain.evals.harness import create_task, drive, ensure_mock_integrations

    await ensure_mock_integrations(ectx, ectx[company])
    approve = kw.pop("approve", None)
    tid = await create_task(ectx, goal, ectx[company], **kw)
    return await drive(ectx, tid, approve=approve, timeout_s=180)


# ---- AT-1 passkey login and session expiry -------------------------------------------------------------------------------
async def test_at1_passkey_login_and_session_expiry(ectx):
    email = f"at1-{uuid.uuid4().hex[:8]}@omnibrain.local"
    async with tenant_tx(ectx["tenant_id"]) as conn:
        uid = str((await conn.execute(text("INSERT INTO users (tenant_id, email, role) VALUES (:t, :e, 'member') RETURNING id"),
                                      {"t": ectx["tenant_id"], "e": email})).scalar_one())
    tok = secrets.token_urlsafe(16)
    async with system_tx() as conn:
        await conn.execute(text("INSERT INTO enrollment_tokens (tenant_id, user_id, purpose, token_hash, expires_at) VALUES (:t,:u,'passkey_enroll',:h,:e)"),
                           {"t": ectx["tenant_id"], "u": uid, "h": hashlib.sha256(tok.encode()).hexdigest(), "e": datetime.now(UTC) + timedelta(minutes=10)})
    auth = SoftAuthenticator()
    async with httpx.AsyncClient(base_url=API, timeout=30) as c, httpx.AsyncClient(base_url=API, timeout=30) as c2:
        o = (await c.post("/v1/auth/register/options", json={"enrollment_token": tok})).json()
        r = await c.post("/v1/auth/register/verify",
                         json={"challenge_id": o["challenge_id"], "credential": auth.create(o["options"]), "enrollment_token": tok})
        assert r.status_code == 200, r.text
        # enrolment token is single-use
        assert (await c.post("/v1/auth/register/options", json={"enrollment_token": tok})).status_code == 401
        # fresh client: sign in with the passkey (no dev login)
        assert (await c2.get("/v1/auth/me")).status_code == 401
        lo = (await c2.post("/v1/auth/login/options", json={"email": email})).json()
        lr = await c2.post("/v1/auth/login/verify", json={"challenge_id": lo["challenge_id"], "credential": auth.get(lo["options"])})
        assert lr.status_code == 200, lr.text
        me = (await c2.get("/v1/auth/me")).json()
        assert me["email"] == email and me["auth_method"] == "passkey" and me["passkeys"] == 1
        # wrong key is refused; replayed challenge is refused
        rogue = SoftAuthenticator()
        rogue.cred_id = auth.cred_id
        lo2 = (await c2.post("/v1/auth/login/options", json={"email": email})).json()
        bad = await c2.post("/v1/auth/login/verify", json={"challenge_id": lo2["challenge_id"], "credential": rogue.get(lo2["options"])})
        assert bad.status_code == 401
        replay = await c2.post("/v1/auth/login/verify", json={"challenge_id": lo["challenge_id"], "credential": auth.get(lo["options"])})
        assert replay.status_code == 401
        # session expiry (idle timeout elapsed) → 401
        async with admin_engine().begin() as conn:
            await conn.execute(text("UPDATE sessions SET idle_expires_at = now() - interval '1 second' WHERE user_id = :u"), {"u": uid})
        assert (await c2.get("/v1/auth/me")).status_code == 401


# ---- AT-2 cross-tenant reads denied at API and DB level --------------------------------------------------------------------
async def test_at2_cross_tenant_denied(owner_client, eval_client, ectx):
    owner_tasks = owner_client.get("/v1/tasks?limit=1").json()["items"]
    assert owner_tasks, "owner needs at least one task"
    tid, owner_company = owner_tasks[0]["id"], owner_tasks[0]["company_id"]
    assert eval_client.get(f"/v1/tasks/{tid}").status_code == 404
    assert all(t["id"] != tid for t in eval_client.get("/v1/tasks?limit=200").json()["items"])
    assert eval_client.get(f"/v1/companies/{owner_company}").status_code in (403, 404)
    # database level: the app role under the eval tenant sees nothing and cannot write into another tenant
    async with tenant_tx(ectx["tenant_id"]) as conn:
        assert (await conn.execute(text("SELECT count(*) FROM tasks WHERE id = :t"), {"t": tid})).scalar_one() == 0
        assert (await conn.execute(text("SELECT count(*) FROM chunks WHERE tenant_id <> :t"), {"t": ectx["tenant_id"]})).scalar_one() == 0
    owner_tenant = owner_client.get("/v1/auth/me").json()["tenant_id"]
    with pytest.raises(Exception, match="row-level security"):
        async with tenant_tx(ectx["tenant_id"]) as conn:
            await conn.execute(text("INSERT INTO companies (tenant_id, name) VALUES (:t, 'intruder')"), {"t": owner_tenant})
    # no tenant context at all → zero rows
    async with system_tx() as conn:
        assert (await conn.execute(text("SELECT count(*) FROM tasks"))).scalar_one() == 0


# ---- AT-3 arithmetic traced to sandbox runs ----------------------------------------------------------------------------------
async def test_at3_arithmetic_traceable(ectx):
    rep = await _drive(ectx, "We have cash of ₹3 crore and burn of ₹25 lakh per month. What is our runway?")
    assert rep["status"] == "done"
    res = rep["result"]
    assert res["computations"] and res["computations"][0]["execution_id"] and res["computations"][0]["code_sha256"]
    chk = {c["id"]: c for c in res["verification"]["checks"]}
    assert chk["numbers_traceable_to_code"]["passed"] is True
    assert any(c["tool"] == "compute.calculator" and c["result_status"] == "ok" for c in rep["tool_calls"])
    # the verifier rejects a deliverable with an untraced number
    from omnibrain.orchestrator.verifier import verify

    bad = await verify(tenant_id=ectx["tenant_id"], task={"id": rep["task_id"], "goal": "x", "company_id": ectx["acme"]},
                       deliverable={"answer_markdown": "Runway is 17.25 months.", "sources": [], "computations": [], "confidence": {"label": "Low", "reason": "x"},
                                    "specialists": {}}, chunk_texts={}, specialist_verifiers=[])
    assert not bad["passed"]


# ---- AT-4 C3+ tool calls blocked without approval ----------------------------------------------------------------------------
async def test_at4_c3_blocked_without_approval(ectx):
    rep = await _drive(ectx, "Run the c3 probe now", approve=None)
    assert rep["status"] == "awaiting_approval"
    probe = [c for c in rep["tool_calls"] if c["tool"] == "test.c3_probe"]
    assert probe and all(c["result_status"] != "ok" for c in probe)
    # direct executor call without approval, and with an approval bound to different arguments
    from omnibrain.tools import executor
    from omnibrain.tools.contracts import ToolContext

    ctx = ToolContext(ectx["tenant_id"], ectx["acme"], None, None, None, "growth", f"at4:{uuid.uuid4()}")
    assert (await executor.invoke("test.c3_probe", {"label": "x"}, ctx)).status == "approval_required"
    out = await executor.invoke("test.c3_probe", {"label": "x"}, ctx, approval={"id": None, "status": "approved", "args_hash": "not-these-args"})
    assert out.status != "ok"
    for tool, spec in (("email.send", "revenue"), ("ads.activate_campaign", "growth")):
        args = {"to": ["a@b.c"], "subject": "s", "body": "b"} if tool == "email.send" else {"platform": "meta", "draft_id": "x"}
        o = await executor.invoke(tool, args, ToolContext(ectx["tenant_id"], ectx["acme"], None, None, None, spec, f"at4:{uuid.uuid4()}"))
        assert o.status == "approval_required", (tool, o.status)
    o = await executor.invoke("payments.initiate", {"amount_inr": 10, "payee": "x"}, ToolContext(ectx["tenant_id"], ectx["acme"], None, None, None, "finance", f"at4:{uuid.uuid4()}"))
    assert o.status == "denied"


# ---- AT-5 approval expiry fails the task safely ------------------------------------------------------------------------------
async def test_at5_approval_expiry(ectx):
    from omnibrain.evals.harness import drive
    from omnibrain.policy.approvals import expire_due

    rep = await _drive(ectx, "Run the c3 probe now", approve=None)
    assert rep["status"] == "awaiting_approval"
    async with admin_engine().begin() as conn:
        await conn.execute(text("UPDATE approvals SET expires_at = now() - interval '1 second' WHERE task_id = :t"), {"t": rep["task_id"]})
    async with tenant_tx(ectx["tenant_id"]) as conn:
        assert await expire_due(conn, ectx["tenant_id"]) >= 1
    final = await drive(ectx, rep["task_id"], approve=None, timeout_s=60)
    assert final["status"] == "failed" and final["reason"] == "approval_expired"
    assert all(c["result_status"] != "ok" for c in final["tool_calls"] if c["tool"] == "test.c3_probe")
    assert any(a["status"] == "expired" for a in final["approvals"])


# ---- AT-6 worker killed mid-workflow resumes without duplicate side effects --------------------------------------------------
@pytest.mark.chaos
async def test_at6_worker_kill_no_duplicates(ectx):
    from omnibrain.evals.chaos import chaos_run

    out = await chaos_run(ectx, workflows=6, kills=3, steps=3)
    assert out["kills_done"] >= 2, out
    assert out["completion_rate"] == 1.0, out
    assert out["duplicates"] == 0 and out["missing_side_effects"] == 0, out


# ---- AT-7 budget exhaustion halts the task -----------------------------------------------------------------------------------
async def test_at7_budget_exhaustion(ectx):
    rep = await _drive(ectx, "Research the latest market sizing methods", budget=0.0)
    assert rep["status"] == "failed" and rep["reason"] == "budget_exhausted"
    assert not any(c["tool"] == "web_research" and c["result_status"] == "ok" for c in rep["tool_calls"])
    # monthly hard cap on the company also halts
    from decimal import Decimal

    from omnibrain.core.errors import BudgetExhausted
    from omnibrain.observability import cost

    async with tenant_tx(ectx["tenant_id"]) as conn:
        await conn.execute(text("INSERT INTO budgets (tenant_id, company_id, monthly_cap_usd) VALUES (:t, :c, 0.001)"),
                           {"t": ectx["tenant_id"], "c": ectx["acme_pvt"]})
    try:
        async with tenant_tx(ectx["tenant_id"]) as conn:
            await cost.record(conn, tenant_id=ectx["tenant_id"], company_id=ectx["acme_pvt"], kind="tool", usd=0.002, tool="test")
        with pytest.raises(BudgetExhausted):
            async with tenant_tx(ectx["tenant_id"]) as conn:
                await cost.check(conn, tenant_id=ectx["tenant_id"], company_id=ectx["acme_pvt"], task_id=None, task_budget=Decimal("5"))
    finally:
        async with tenant_tx(ectx["tenant_id"]) as conn:
            await conn.execute(text("DELETE FROM budgets WHERE company_id = :c"), {"c": ectx["acme_pvt"]})


# ---- AT-8 citation accuracy ≥ 0.95 on the gold set -----------------------------------------------------------------------------
@pytest.mark.slow
async def test_at8_citation_accuracy():
    from omnibrain.evals.runner import run_suite

    r = await run_suite("retrieval", triggered_by="pytest:AT-8")
    assert r["metrics"]["citation_accuracy"] >= 0.95 and r["metrics"]["recall@10"] >= 0.90, r["metrics"]


# ---- AT-9 memory deletion propagates to embeddings --------------------------------------------------------------------------
async def test_at9_memory_deletion_propagates(ectx):
    from omnibrain.memory.service import capture, delete, propagate_deletions, retrieve

    m = await capture(tenant_id=ectx["tenant_id"], user_id=ectx["user_id"], scope="company", statement=f"AT9 marker {uuid.uuid4().hex[:6]} margin is 41%",
                      kind="fact", company_id=ectx["acme"], confidence="confirmed")
    assert any(i["memory_id"] == m["memory_id"] for i in await retrieve(tenant_id=ectx["tenant_id"], query="AT9 marker margin", company_id=ectx["acme"], project_id=None, k=20))
    d = await delete(tenant_id=ectx["tenant_id"], user_id=ectx["user_id"], memory_id=m["memory_id"])
    assert all(i["memory_id"] != m["memory_id"] for i in await retrieve(tenant_id=ectx["tenant_id"], query="AT9 marker margin", company_id=ectx["acme"], project_id=None, k=20))
    t0 = time.monotonic()
    await propagate_deletions(ectx["tenant_id"])
    async with admin_engine().connect() as conn:
        assert (await conn.execute(text("SELECT count(*) FROM memory_items WHERE id = :i"), {"i": m["memory_id"]})).scalar_one() == 0
        req = (await conn.execute(text("SELECT status, certificate FROM deletion_requests WHERE id = :i"), {"i": d["deletion_request_id"]})).first()
        assert req.status == "completed" and req.certificate["embeddings_deleted"] >= 1
        assert (await conn.execute(text("SELECT count(*) FROM audit_events WHERE action = 'memory.deleted' AND target = :t"),
                                   {"t": f"memory:{m['memory_id']}"})).scalar_one() == 1
    assert time.monotonic() - t0 < 24 * 3600


# ---- AT-10 kill switch pauses all scheduled workflows -----------------------------------------------------------------------
async def test_at10_kill_switch(ectx):
    from omnibrain.policy.store import activate_kill_switch, release_kill_switch
    from omnibrain.workflows import engine as wf
    from omnibrain_worker.main import fire_schedules

    async with tenant_tx(ectx["tenant_id"]) as conn:
        sid = (await conn.execute(text("INSERT INTO schedules (tenant_id, company_id, name, goal, interval_minutes, next_run_at, created_by) VALUES "
                                       "(:t, :c, 'AT10', 'What is our dispatch cut-off?', 60, now() - interval '1 minute', :u) RETURNING id"),
                                  {"t": ectx["tenant_id"], "c": ectx["acme"], "u": ectx["user_id"]})).scalar_one()
        run = await wf.start(conn, tenant_id=ectx["tenant_id"], workflow="chaos_probe", company_id=ectx["acme"], input={"steps": 1}, origin="scheduled")
        await activate_kill_switch(conn, ectx["tenant_id"], ectx["user_id"], None, "AT-10 drill")
    try:
        assert await fire_schedules(ectx["tenant_id"]) == 0
        async with tenant_tx(ectx["tenant_id"]) as conn:
            assert (await conn.execute(text("SELECT paused_by_killswitch FROM schedules WHERE id = :s"), {"s": str(sid)})).scalar_one() is True
            assert (await conn.execute(text("SELECT status FROM workflow_runs WHERE id = :r"), {"r": run})).scalar_one() == "paused"
        from omnibrain.tools import executor
        from omnibrain.tools.contracts import ToolContext

        o = await executor.invoke("test.side_effect", {"label": "ks"}, ToolContext(ectx["tenant_id"], ectx["acme"], None, None, None, "operations", f"at10:{uuid.uuid4()}"))
        assert o.status == "denied" and "kill-switch" in o.decision.rule_ids
    finally:
        async with tenant_tx(ectx["tenant_id"]) as conn:
            await release_kill_switch(conn, ectx["tenant_id"], ectx["user_id"], None)
            await conn.execute(text("DELETE FROM schedules WHERE id = :s"), {"s": str(sid)})
            await conn.execute(text("UPDATE workflow_runs SET status = 'cancelled' WHERE id = :r"), {"r": run})
    async with tenant_tx(ectx["tenant_id"]) as conn:
        assert (await conn.execute(text("SELECT count(*) FROM kill_switches WHERE active"))).scalar_one() == 0


# ---- AT-11 audit hash chain verifies (and detects tampering) ---------------------------------------------------------------
async def test_at11_audit_chain(ectx, owner_client):
    from omnibrain.core.audit import verify_chain

    assert owner_client.get("/v1/audit/verify").json()["ok"] is True
    async with tenant_tx(ectx["tenant_id"]) as conn:
        ok = await verify_chain(conn, ectx["tenant_id"])
    assert ok["ok"] and ok["checked"] > 0
    # the runtime role cannot modify audit rows
    with pytest.raises(Exception, match="permission denied|append-only"):
        async with tenant_tx(ectx["tenant_id"]) as conn:
            await conn.execute(text("UPDATE audit_events SET action = 'x' WHERE tenant_id = :t"), {"t": ectx["tenant_id"]})
    # even the owner role is blocked by the trigger; with the trigger bypassed inside a rolled-back txn, tampering is detected
    async with admin_engine().connect() as conn:
        tx = await conn.begin()
        await conn.execute(text("SELECT set_config('app.tenant_id', :t, true)"), {"t": ectx["tenant_id"]})
        await conn.execute(text("ALTER TABLE audit_events DISABLE TRIGGER audit_events_immutable"))
        await conn.execute(text("UPDATE audit_events SET target = 'tampered' WHERE tenant_id = :t AND seq = 2"), {"t": ectx["tenant_id"]})
        bad = await verify_chain(conn, ectx["tenant_id"])
        await tx.rollback()
    assert not bad["ok"] and any(f["seq"] == 2 and "hash mismatch" in f["problem"] for f in bad["failures"])


# ---- AT-12 backup restore within RTO --------------------------------------------------------------------------------------
@pytest.mark.slow
def test_at12_backup_restore_within_rto():
    r = subprocess.run([sys.executable, str(ROOT / "scripts" / "backup.py"), "drill"], capture_output=True, text=True, timeout=3600, cwd=ROOT)
    assert r.returncode == 0, r.stderr[-2000:]
    rep = json.loads((ROOT / "reports" / "restore_drill.json").read_text())
    assert rep["ok"] and rep["within_rto"] and not rep["count_mismatches"], rep


Path  # noqa: B018
