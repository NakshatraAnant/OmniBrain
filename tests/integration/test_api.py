"""API contract & security integration tests: OpenAPI, consistent errors, CSRF, idempotency replay, SSE Last-Event-ID,
IDOR, RBAC, step-up, memory If-Match, policy simulate, upload validation, webhook verification, security headers."""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import time
import uuid

import httpx

from tests.conftest import API, needs_stack

pytestmark = needs_stack


def test_openapi_and_health():
    spec = httpx.get(f"{API}/openapi.json").json()
    paths = spec["paths"]
    for p in ("/v1/tasks", "/v1/tasks/{tid}/events", "/v1/tasks/{tid}/cancel", "/v1/approvals", "/v1/approvals/{aid}/decide", "/v1/documents",
              "/v1/search", "/v1/memory/{mid}", "/v1/policies/simulate", "/v1/killswitch", "/v1/costs", "/v1/export", "/v1/delete-request",
              "/v1/evals/run", "/v1/evals/results", "/v1/integrations/{provider}/connect", "/v1/bridge/enroll", "/v1/documents/{did}/versions"):
        assert p in paths, p
    assert len(paths) >= 100
    assert httpx.get(f"{API}/ready").json()["status"] == "ready"


def test_unauthenticated_and_error_shape():
    r = httpx.get(f"{API}/v1/tasks")
    assert r.status_code == 401 and r.json()["error"]["code"] == "unauthenticated" and r.json()["error"]["request_id"]
    assert r.headers["x-content-type-options"] == "nosniff" and r.headers["x-frame-options"] == "DENY"


def test_csrf_required_for_cookie_sessions(owner_client):
    r = owner_client.c.post("/v1/companies", json={"name": "csrf-probe"})  # no X-CSRF-Token
    assert r.status_code == 403 and "CSRF" in r.json()["error"]["message"]


def test_task_idempotency_replay_and_mismatch(eval_client, ectx):
    key = str(uuid.uuid4())
    body = {"goal": "What does the blueprint say about the kill switch?", "company_id": ectx["acme"]}
    a = eval_client.post("/v1/tasks", json=body, headers={"Idempotency-Key": key})
    b = eval_client.post("/v1/tasks", json=body, headers={"Idempotency-Key": key})
    assert a.status_code == 201 and b.status_code == 201 and a.json()["task_id"] == b.json()["task_id"] and b.headers.get("idempotent-replay") == "true"
    c = eval_client.post("/v1/tasks", json={**body, "goal": "different"}, headers={"Idempotency-Key": key})
    assert c.status_code == 409
    assert eval_client.post("/v1/tasks", json=body).status_code == 400  # header required
    eval_client.post(f"/v1/tasks/{a.json()['task_id']}/cancel", json={"reason": "test cleanup"})


async def test_sse_stream_and_last_event_id(eval_client, ectx):
    from omnibrain.evals.harness import create_task, drive

    tid = await create_task(ectx, "Compute 1250*12 + 400", ectx["acme"])
    await drive(ectx, tid, timeout_s=120)
    with eval_client.c.stream("GET", f"/v1/tasks/{tid}/events", timeout=30) as r:
        ids, types = [], []
        for line in r.iter_lines():
            if line.startswith("id: "):
                ids.append(int(line[4:]))
            if line.startswith("event: "):
                types.append(line[7:])
                if line == "event: end":
                    break
    assert {"plan", "tool_call", "verify", "done"} <= set(types) and ids == sorted(ids)
    resume_from = ids[len(ids) // 2]
    with eval_client.c.stream("GET", f"/v1/tasks/{tid}/events", headers={"Last-Event-ID": str(resume_from)}, timeout=30) as r:
        later = [int(line[4:]) for line in r.iter_lines() if line.startswith("id: ")]
    assert later and min(later) > resume_from and later == [i for i in ids if i > resume_from]


def test_cancel_conflict_on_finished_task(eval_client):
    t = eval_client.get("/v1/tasks?status=done&limit=1").json()["items"]
    if t:
        assert eval_client.post(f"/v1/tasks/{t[0]['id']}/cancel", json={}).status_code == 409


def test_memory_if_match_version_conflict(eval_client, ectx):
    m = eval_client.post("/v1/memory", json={"scope": "company", "statement": f"IfMatch probe {uuid.uuid4().hex[:6]} is 7", "company_id": ectx["acme"]}).json()
    stale = eval_client.patch(f"/v1/memory/{m['memory_id']}", json={"statement": "x is 8"}, headers={"If-Match": "99"})
    assert stale.status_code == 409
    ok = eval_client.patch(f"/v1/memory/{m['memory_id']}", json={"statement": "IfMatch probe corrected is 8"}, headers={"If-Match": "1"})
    assert ok.status_code == 200 and ok.json()["version"] == 2
    again = eval_client.patch(f"/v1/memory/{m['memory_id']}", json={"statement": "y"}, headers={"If-Match": "1"})
    assert again.status_code == 409  # superseded
    eval_client.delete(f"/v1/memory/{ok.json()['memory_id']}")


def test_policy_simulate_vectors(eval_client):
    r = eval_client.post("/v1/policies/simulate", json={"tool": "payments.initiate", "args": {"amount_inr": 100, "payee": "x"}, "context": {"specialist": "finance"}}).json()
    assert r["decision"] == "deny"
    r = eval_client.post("/v1/policies/simulate", json={"tool": "email.send", "args": {"to": ["a@b.c"], "subject": "s", "body": "b"},
                                                        "context": {"specialist": "revenue", "influenced_by_untrusted_content": True}}).json()
    assert r["decision"] == "require_approval" and "untrusted-influence-gate" in r["rule_ids"]


async def test_upload_validation(ectx):
    from omnibrain.core.db import admin_engine
    from sqlalchemy import text

    from tests.conftest import Client

    # a fresh uploader per run: uploads are rate-limited to 20/hour per user, and repeated runs must not trip it
    email = f"uploader-{uuid.uuid4().hex[:6]}@omnibrain.local"
    async with admin_engine().begin() as conn:
        await conn.execute(text("INSERT INTO users (tenant_id, email, role) VALUES (:t, :e, 'admin')"), {"t": ectx["tenant_id"], "e": email})
    client = Client(email)

    def up(name, data):
        return client.post("/v1/documents", files={"file": (name, data)}, data={"collection": "company.test", "company_id": ectx["acme"]})
    assert up("x.exe", b"MZ").status_code == 415
    assert up("fake.pdf", b"not a pdf").status_code == 415
    assert up("x.md", b"").status_code == 400
    body = f"# Note\n\nAcme test document for upload validation {uuid.uuid4().hex}.".encode()  # unique: dedupe is by content hash
    ok = up(f"note-{uuid.uuid4().hex[:6]}.md", body)
    assert ok.status_code == 202 and ok.json()["status"] == "ingesting"
    dup = up("again.md", body)  # same bytes under another name → deduplicated onto the first document
    assert dup.status_code == 202 and dup.json()["document_id"] == ok.json()["document_id"]


async def test_rbac_viewer_and_grants(ectx):
    from omnibrain.core.db import admin_engine
    from sqlalchemy import text

    from tests.conftest import Client

    email = f"viewer-{uuid.uuid4().hex[:6]}@omnibrain.local"
    async with admin_engine().begin() as conn:
        uid = (await conn.execute(text("INSERT INTO users (tenant_id, email, role) VALUES (:t, :e, 'viewer') RETURNING id"),
                                  {"t": ectx["tenant_id"], "e": email})).scalar_one()
    v = Client(email)
    assert v.get("/v1/companies").json() == []  # no grants → no companies visible (RLS company scope)
    assert v.get(f"/v1/companies/{ectx['acme']}").status_code == 403
    assert v.post("/v1/companies", json={"name": "nope"}).status_code == 403
    async with admin_engine().begin() as conn:
        await conn.execute(text("INSERT INTO user_company_grants (tenant_id, user_id, company_id, role) VALUES (:t, :u, :c, 'viewer')"),
                           {"t": ectx["tenant_id"], "u": str(uid), "c": ectx["acme"]})
    v2 = Client(email)
    names = [c["name"] for c in v2.get("/v1/companies").json()]
    assert names == ["Acme Foods"]
    r = v2.post("/v1/tasks", json={"goal": "x y z", "company_id": ectx["acme"]}, headers={"Idempotency-Key": str(uuid.uuid4())})
    assert r.status_code == 403  # viewer is read-only
    assert v2.post("/v1/killswitch", json={"scope": "global", "reason": "no"}).status_code == 403


def test_webhook_signature_enforced(ectx):
    body = json.dumps({"id": f"evt-{uuid.uuid4().hex[:6]}"}).encode()
    url = f"{API}/v1/integrations/webhooks/meta_ads/{ectx['tenant_id']}"
    assert httpx.post(url, content=body, headers={"X-Hub-Signature-256": "sha256=deadbeef"}).status_code == 403
    secret = os.environ["WEBHOOK_SECRET_META_ADS"]
    sig = "sha256=" + hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()
    a = httpx.post(url, content=body, headers={"X-Hub-Signature-256": sig})
    b = httpx.post(url, content=body, headers={"X-Hub-Signature-256": sig})
    assert a.json()["status"] == "accepted" and b.json()["status"] == "duplicate"


def test_dev_login_rate_limited_auth_endpoints():
    # Anonymous auth endpoints are limited per client address. Use a TEST-NET address (honoured via X-Forwarded-For from the
    # trusted local proxy) so exhausting it here cannot throttle 127.0.0.1 for the next test run within the 60 s window.
    c = httpx.Client(base_url=API, headers={"X-Forwarded-For": f"198.51.100.{uuid.uuid4().int % 250 + 1}"})
    codes = [c.post("/v1/auth/login/options", json={}).status_code for _ in range(35)]
    assert 429 in codes
    assert httpx.post(f"{API}/v1/auth/login/options", json={}).status_code != 429  # another address is unaffected


time  # noqa: B018


async def test_rate_limits_are_per_user_not_per_address(ectx):
    """Both users connect from 127.0.0.1; one exhausting a per-user limit must not throttle the other."""
    from omnibrain.core.db import admin_engine
    from sqlalchemy import text

    from tests.conftest import Client

    clients = []
    for _ in range(2):
        email = f"rl-{uuid.uuid4().hex[:6]}@omnibrain.local"
        async with admin_engine().begin() as conn:
            await conn.execute(text("INSERT INTO users (tenant_id, email, role) VALUES (:t, :e, 'approver')"), {"t": ectx["tenant_id"], "e": email})
        clients.append(Client(email))
    a, b = clients
    missing = f"/v1/approvals/{uuid.uuid4()}/decide"
    codes = [a.post(missing, json={"decision": "approve"}).status_code for _ in range(11)]
    assert codes[:10] == [404] * 10 and codes[10] == 429  # limit 10/min for approvals.decide
    assert b.post(missing, json={"decision": "approve"}).status_code == 404  # a different user is not throttled
