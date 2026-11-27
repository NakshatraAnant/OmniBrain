"""Bridge gateway: mutually-authenticated TLS WebSocket endpoint (WS /bridge/connect). Devices connect OUTBOUND; the
gateway authenticates the client certificate fingerprint against the devices table (revoked/pending → refused),
pushes signed task envelopes and records results. No inbound connection to the owner's machine is ever made."""

from __future__ import annotations

import asyncio
import json
import logging
import ssl
from typing import Any

import websockets
from omnibrain.core.db import jdump, system_tx, tenant_tx
from omnibrain_api.bridge_service import ensure_ca, fingerprint
from sqlalchemy import text

log = logging.getLogger("omnibrain.bridge.gateway")


def ssl_context() -> ssl.SSLContext:
    paths = ensure_ca()
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ctx.minimum_version = ssl.TLSVersion.TLSv1_2
    ctx.load_cert_chain(paths["srv_cert"], paths["srv_key"])
    ctx.load_verify_locations(paths["ca_cert"])
    ctx.verify_mode = ssl.CERT_REQUIRED  # mTLS: no client certificate, no connection
    return ctx


async def _device(ws: Any) -> Any:
    sslobj = ws.transport.get_extra_info("ssl_object")
    der = sslobj.getpeercert(binary_form=True) if sslobj else None
    if not der:
        return None
    async with system_tx() as conn:
        return (await conn.execute(text("SELECT * FROM bridge_device_by_fingerprint(:f)"), {"f": fingerprint(der)})).first()


async def handler(ws: Any) -> None:
    dev = await _device(ws)
    if dev is None or dev.status != "active":
        log.warning("refusing bridge connection: %s", "unknown certificate" if dev is None else dev.status)
        await ws.close(code=4403, reason="device not active")
        return
    tenant, device_id = str(dev.tenant_id), str(dev.id)
    async with tenant_tx(tenant) as conn:
        await conn.execute(text("UPDATE devices SET last_seen_at = now() WHERE id = :d"), {"d": device_id})
    await ws.send(json.dumps({"type": "hello", "device_id": device_id}))

    async def pump() -> None:
        while True:
            async with tenant_tx(tenant) as conn:
                st = (await conn.execute(text("SELECT status FROM devices WHERE id = :d"), {"d": device_id})).scalar_one()
                if st != "active":
                    await ws.close(code=4403, reason="device revoked")
                    return
                rows = (await conn.execute(text("UPDATE bridge_tasks SET status = 'sent' WHERE id IN (SELECT id FROM bridge_tasks WHERE device_id = :d "
                                                "AND status = 'queued' AND expires_at > now() ORDER BY created_at LIMIT 5 FOR UPDATE SKIP LOCKED) "
                                                "RETURNING id, signed_envelope, signature"), {"d": device_id})).all()
                await conn.execute(text("UPDATE devices SET last_seen_at = now() WHERE id = :d"), {"d": device_id})
            for r in rows:
                await ws.send(json.dumps({"type": "task", "envelope": json.loads(r.signed_envelope), "signature": r.signature}))
            await asyncio.sleep(0.5)

    pumper = asyncio.create_task(pump())
    try:
        async for msg in ws:
            data = json.loads(msg)
            if data.get("type") == "result":
                async with tenant_tx(tenant) as conn:
                    await conn.execute(text("UPDATE bridge_tasks SET status = :s, result = CAST(:r AS jsonb), completed_at = now() "
                                            "WHERE id = :i AND device_id = :d AND status = 'sent'"),
                                       {"s": "completed" if data.get("ok") else ("rejected" if data.get("rejected") else "failed"),
                                        "r": jdump(data.get("result") or {"error": data.get("error")}), "i": data["id"], "d": device_id})
    except websockets.ConnectionClosed:
        pass
    finally:
        pumper.cancel()


async def serve(host: str = "0.0.0.0", port: int = 8443) -> None:  # noqa: S104  # nosec B104 - gateway must accept device connections; mTLS required
    async with websockets.serve(handler, host, port, ssl=ssl_context(), max_size=2**22):
        log.info("bridge gateway listening on wss://%s:%s/bridge/connect (mTLS)", host, port)
        await asyncio.Future()


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    if __import__("sys").platform == "win32":  # psycopg async needs a selector loop on Windows
        asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())
    asyncio.run(serve(port=int(__import__("os").environ.get("BRIDGE_PORT", "8443"))))
