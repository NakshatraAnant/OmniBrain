"""Bridge pen-test checklist (Phase 6): enrolment needs a one-time token AND owner approval; mTLS required (no client
cert → refused); only allow-listed folders/commands; no shell; signed envelopes only (tampered → rejected); revoked
devices are disconnected and refused."""

from __future__ import annotations

import asyncio
import json
import os
import socket
import ssl
import subprocess
import sys
import time
import uuid
from pathlib import Path

import httpx
import pytest

from tests.conftest import API, ROOT, needs_stack

pytestmark = [pytest.mark.security, needs_stack]


def _gateway_up() -> bool:
    try:
        with socket.create_connection(("127.0.0.1", 8443), timeout=2):
            return True
    except OSError:
        return False


@pytest.fixture(scope="module")
def device(tmp_path_factory, owner_client):
    if not _gateway_up():
        pytest.skip("bridge gateway not running")
    home = tmp_path_factory.mktemp("bridge-home")
    allowed = tmp_path_factory.mktemp("allowed")
    (allowed / "notes.txt").write_text("bridge test file")
    secret_dir = tmp_path_factory.mktemp("secret")
    (secret_dir / "secret.txt").write_text("must not be readable")
    tok = owner_client.post("/v1/bridge/enroll-token").json()["token"]
    env = {**os.environ, "OMNIBRAIN_BRIDGE_HOME": str(home), "PYTHONIOENCODING": "utf-8"}
    enroll = subprocess.Popen([sys.executable, "-m", "omnibrain_bridge.daemon", "enroll", "--api", API, "--token", tok, "--name", "pytest-device",
                               "--folder", str(allowed), "--command", "python", "--no-local-prompt"], env=env, cwd=ROOT,
                              stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    # Enrolment generates keys and a CSR and calls the API; under a loaded full-suite run it can exceed 30 s, so allow 90 s.
    for _ in range(180):
        cfg = home / "config.json"
        if cfg.exists() or enroll.poll() is not None:
            break
        time.sleep(0.5)
    if not (home / "config.json").exists():
        enroll.kill()
        out = enroll.communicate(timeout=10)[0]
        pytest.fail(f"bridge enrolment wrote no config (exit {enroll.returncode}):\n{out[-2000:]}")
    did = json.loads((home / "config.json").read_text())["device_id"]
    # token is single-use
    assert httpx.post(f"{API}/v1/bridge/enroll", json={"token": tok, "name": "x", "csr_pem": "x", "capabilities": {}}).status_code == 403
    assert owner_client.post(f"/v1/bridge/devices/{did}/approve").status_code == 200
    enroll.wait(timeout=60)
    run = subprocess.Popen([sys.executable, "-m", "omnibrain_bridge.daemon", "run", "--auto-approve"], env=env, cwd=ROOT,
                           stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    time.sleep(3)
    yield {"id": did, "home": home, "allowed": allowed, "secret": secret_dir, "proc": run}
    run.kill()


async def _dispatch(ectx_owner, device_id, kind, args, timeout_s=20):
    from omnibrain_api.bridge_service import dispatch

    return await dispatch(tenant_id=ectx_owner, device_id=device_id, kind=kind, args=args, task_id=None,
                          idempotency_key=f"pytest:{uuid.uuid4()}", timeout_s=timeout_s)


async def test_bridge_checklist(device, owner_client):
    from omnibrain.core.errors import Forbidden

    tenant = owner_client.get("/v1/auth/me").json()["tenant_id"]
    # 1. allowed folder works
    r = await _dispatch(tenant, device["id"], "list_dir", {"path": str(device["allowed"])})
    assert any(e["name"] == "notes.txt" for e in r["entries"])
    r = await _dispatch(tenant, device["id"], "read_file", {"path": str(device["allowed"] / "notes.txt")})
    assert r["content"] == "bridge test file"
    # 2. outside folders / traversal refused server-side
    for p in (str(device["secret"] / "secret.txt"), str(device["allowed"] / ".." / device["secret"].name / "secret.txt")):
        with pytest.raises(Forbidden):
            await _dispatch(tenant, device["id"], "read_file", {"path": p})
    # 3. command allow-list and no shell metacharacters
    with pytest.raises(Forbidden):
        await _dispatch(tenant, device["id"], "run_command", {"command": "cmd", "args": ["/c", "dir"]})
    with pytest.raises(Forbidden):
        await _dispatch(tenant, device["id"], "run_command", {"command": "python", "args": ["-c", "print(1); import os"]})
    ok = await _dispatch(tenant, device["id"], "run_command", {"command": "python", "args": ["-c", "print(41+1)"], "cwd": str(device["allowed"])})
    assert ok["exit_code"] == 0 and "42" in ok["stdout"]
    # 4. daemon rejects an envelope whose signature does not match (tampered after signing)
    from omnibrain.core.db import tenant_tx
    from omnibrain_api.bridge_service import canonical, sign_envelope
    from sqlalchemy import text

    env = {"id": str(uuid.uuid4()), "device_id": device["id"], "kind": "read_file", "args": {"path": str(device["allowed"] / "notes.txt")},
           "exp": int(time.time()) + 60, "nonce": "x"}
    sig = sign_envelope(env)
    env["args"]["path"] = str(device["secret"] / "secret.txt")  # tamper
    async with tenant_tx(tenant) as conn:
        await conn.execute(text("INSERT INTO bridge_tasks (id, tenant_id, device_id, kind, args, signed_envelope, signature, expires_at) "
                                "VALUES (:i,:t,:d,'read_file',CAST(:a AS jsonb),:e,:s, now() + interval '1 minute')"),
                           {"i": env["id"], "t": tenant, "d": device["id"], "a": json.dumps(env["args"]), "e": canonical(env).decode(), "s": sig})
    status = None
    for _ in range(40):
        async with tenant_tx(tenant) as conn:
            status = (await conn.execute(text("SELECT status FROM bridge_tasks WHERE id = :i"), {"i": env["id"]})).scalar_one()
        if status not in ("queued", "sent"):
            break
        await asyncio.sleep(0.5)
    assert status == "rejected"
    log = (device["home"] / "actions.log").read_text()
    assert "invalid signature" in log
    # 5. mTLS: a TLS client without a certificate cannot connect
    ctx = ssl.create_default_context(cafile=str(device["home"] / "ca.pem"))
    with pytest.raises((ssl.SSLError, ConnectionResetError, OSError)):
        with socket.create_connection(("127.0.0.1", 8443), timeout=5) as s, ctx.wrap_socket(s, server_hostname="localhost") as tls:
            tls.sendall(b"GET /bridge/connect HTTP/1.1\r\nHost: localhost\r\n\r\n")
            if not tls.recv(1):
                raise ConnectionResetError("closed")
    # 6. revocation: daemon disconnected, dispatch refused, reconnect refused
    assert owner_client.post(f"/v1/bridge/devices/{device['id']}/revoke").status_code == 200
    with pytest.raises(Forbidden):
        await _dispatch(tenant, device["id"], "list_dir", {"path": str(device["allowed"])})
    await asyncio.to_thread(device["proc"].wait, 20)
    assert device["proc"].returncode != 0 or "revoked" in (device["proc"].stdout.read() or "")
    again = await asyncio.to_thread(
        subprocess.run, [sys.executable, "-m", "omnibrain_bridge.daemon", "run", "--auto-approve"], cwd=ROOT, capture_output=True, text=True,
        timeout=30, env={**os.environ, "OMNIBRAIN_BRIDGE_HOME": str(device["home"])})
    assert again.returncode != 0


Path  # noqa: B018
