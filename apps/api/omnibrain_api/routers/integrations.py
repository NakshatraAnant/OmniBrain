"""Integrations: catalogue, connect (live OAuth or explicit mock), callback, revoke, re-auth, health, verified webhooks."""

from __future__ import annotations

import json
import os
from typing import Any

from fastapi import APIRouter, Depends, Header, Request
from fastapi.responses import RedirectResponse
from omnibrain.core import audit
from omnibrain.core.config import get_settings
from omnibrain.core.db import jdump, system_tx, tenant_tx
from omnibrain.core.errors import Conflict, ExternalDependencyMissing, Forbidden, NotFound, ValidationFailed
from omnibrain.core.vault import get_vault
from omnibrain.tools.connectors.base import PROVIDERS, begin_oauth, complete_oauth, verify_webhook
from pydantic import BaseModel
from sqlalchemy import text

from ..common import one, ptx, rows
from ..security import Principal, check_company, current, require_roles

router = APIRouter(prefix="/v1/integrations", tags=["integrations"])

SAMPLE_DATA: dict[str, list[tuple[str, str, dict[str, Any], str]]] = {
    "zoho_books": [("report", "pl-sample", {"report": "profit_and_loss", "rows": [
        {"account": "Sales", "amount_inr": 4250000}, {"account": "COGS", "amount_inr": -2380000},
        {"account": "Operating expenses", "amount_inr": -1310000}], "_sample": True}, "active")],
    "meta_ads": [("campaign", "mock_cmp_seed1", {"name": "SAMPLE — Prospecting", "objective": "sales", "daily_budget_inr": 4000,
                                                 "spend_7d_inr": 28000, "purchase_roas_7d": 2.1, "_sample": True}, "ACTIVE")],
    "hubspot": [("contacts", "mock_contact_1", {"email": "buyer@example.com", "lifecyclestage": "lead", "_sample": True}, "active"),
                ("deals", "mock_deal_1", {"dealname": "SAMPLE — Annual plan", "amount_inr": 600000, "stage": "proposal", "_sample": True}, "active")],
    "google_workspace": [("file", "mock_file_1", {"name": "SAMPLE — Q3 board pack.docx", "mimeType": "application/vnd.google-apps.document",
                                                  "_sample": True}, "active")],
}


@router.get("")
async def list_integrations(company_id: str | None = None, p: Principal = Depends(current)) -> dict[str, Any]:
    async with ptx(p) as conn:
        connected = await rows(conn, "SELECT i.id, i.company_id, c.name AS company_name, i.provider, i.mode, i.scopes, i.status, i.account_label, "
                                     "i.health, i.last_health_at, i.error, i.created_at, i.revoked_at FROM integrations i LEFT JOIN companies c ON c.id = i.company_id "
                                     "WHERE (CAST(:c AS uuid) IS NULL OR i.company_id = CAST(:c AS uuid) OR i.company_id IS NULL) ORDER BY i.created_at DESC",
                               {"c": company_id})
    return {"available": [v.public() for v in PROVIDERS.values()], "connected": connected}


class ConnectIn(BaseModel):
    company_id: str | None = None
    mode: str = "live"  # live | mock
    scopes: list[str] | None = None


@router.post("/{provider}/connect")
async def connect(provider: str, body: ConnectIn, p: Principal = Depends(require_roles("owner", "admin"))) -> dict[str, Any]:
    spec = PROVIDERS.get(provider)
    if spec is None:
        raise NotFound("unknown provider")
    check_company(p, body.company_id, write=True)
    if body.mode == "mock":
        if not get_settings().is_dev:
            raise Forbidden("mock integrations are only available in development")
        async with ptx(p) as conn:
            dup = await one(conn, "SELECT id FROM integrations WHERE provider = :p AND company_id IS NOT DISTINCT FROM :c AND status = 'connected'",
                            {"p": provider, "c": body.company_id})
            if dup:
                raise Conflict("already connected")
            i = await one(conn, "INSERT INTO integrations (tenant_id, company_id, provider, mode, scopes, status, account_label, health, last_health_at) "
                                "VALUES (:t, :c, :p, 'mock', :s, 'connected', 'MOCK ADAPTER (no external calls)', CAST(:h AS jsonb), now()) RETURNING *",
                          {"t": p.tenant_id, "c": body.company_id, "p": provider, "s": body.scopes or spec.scopes,
                           "h": jdump({"status": "healthy", "mode": "mock"})})
            for otype, ext, data, status in SAMPLE_DATA.get(provider, []):
                await conn.execute(text("INSERT INTO connector_mock_objects (tenant_id, company_id, provider, object_type, external_id, data, status) "
                                        "VALUES (:t,:c,:p,:o,:e,CAST(:d AS jsonb),:s) ON CONFLICT DO NOTHING"),
                                   {"t": p.tenant_id, "c": body.company_id, "p": provider, "o": otype, "e": f"{ext}_{(body.company_id or 't')[:8]}",
                                    "d": jdump(data), "s": status})
            await audit.append(conn, p.tenant_id, f"user:{p.user_id}", "integration.connected", f"integration:{i['id']}",
                               {"provider": provider, "mode": "mock", "company_id": body.company_id})
        return {"integration": i, "mode": "mock"}
    if spec.auth == "none":
        raise ExternalDependencyMissing(f"{spec.title}: no live provider is available in v1. {spec.notes}")
    if spec.auth == "api_key":
        raise ValidationFailed("use POST /v1/integrations/{provider}/api-key")
    url = await begin_oauth(tenant_id=p.tenant_id, company_id=body.company_id, spec=spec,
                            redirect_uri=f"{get_settings().web_origin}/api/v1/integrations/oauth/callback?tenant={p.tenant_id}", scopes=body.scopes)
    return {"authorize_url": url, "mode": "live"}


@router.get("/oauth/callback")
async def oauth_callback(state: str, code: str, tenant: str) -> RedirectResponse:
    await complete_oauth(tenant_id=tenant, state=state, code=code)
    return RedirectResponse(f"{get_settings().web_origin}/integrations?connected=1")


@router.post("/{iid}/revoke")
async def revoke(iid: str, p: Principal = Depends(require_roles("owner", "admin"))) -> dict[str, Any]:
    async with ptx(p) as conn:
        i = await one(conn, "SELECT * FROM integrations WHERE id = :i", {"i": iid})
        if not i:
            raise NotFound("integration not found")
        if i["credential_ref"]:
            await get_vault().revoke(conn, i["credential_ref"])
        await conn.execute(text("UPDATE integrations SET status = 'revoked', revoked_at = now(), updated_at = now() WHERE id = :i"), {"i": iid})
        await audit.append(conn, p.tenant_id, f"user:{p.user_id}", "integration.revoked", f"integration:{iid}", {"provider": i["provider"]})
    return {"id": iid, "status": "revoked"}


@router.post("/{iid}/health")
async def health(iid: str, p: Principal = Depends(current)) -> dict[str, Any]:
    async with ptx(p) as conn:
        i = await one(conn, "SELECT * FROM integrations WHERE id = :i", {"i": iid})
        if not i:
            raise NotFound("integration not found")
        if i["mode"] == "mock":
            h = {"status": "healthy", "mode": "mock", "detail": "mock adapter — no external dependency"}
        else:
            try:
                cred = await get_vault().get(conn, i["credential_ref"])
                h = {"status": "healthy" if cred.get("access_token") else "error", "mode": "live",
                     "token_expires_at": cred.get("expires_at")}
            except Exception as e:  # noqa: BLE001
                h = {"status": "expired", "error": str(e)}
        await conn.execute(text("UPDATE integrations SET health = CAST(:h AS jsonb), last_health_at = now(), "
                                "status = CASE WHEN :s = 'expired' THEN 'expired' ELSE status END WHERE id = :i"),
                           {"h": jdump(h), "s": h["status"], "i": iid})
    return h


@router.post("/webhooks/{provider}/{tenant_id}")
async def webhook(provider: str, tenant_id: str, request: Request, x_hub_signature_256: str | None = Header(default=None),
                  x_omnibrain_signature: str | None = Header(default=None), x_omnibrain_timestamp: str | None = Header(default=None)) -> dict[str, Any]:
    body = await request.body()
    secret = os.environ.get(f"WEBHOOK_SECRET_{provider.upper()}", "")
    sig = x_hub_signature_256 or x_omnibrain_signature or ""
    ok = verify_webhook(secret, body, sig, x_omnibrain_timestamp if x_omnibrain_signature else None)
    try:
        payload = json.loads(body or b"{}")
    except json.JSONDecodeError as e:
        raise ValidationFailed("invalid JSON") from e
    event_id = str(payload.get("id") or payload.get("event_id") or __import__("hashlib").sha256(body).hexdigest()[:32])
    async with system_tx() as conn:
        exists = (await conn.execute(text("SELECT 1 FROM wf_tenants() w WHERE w.tenant_id = CAST(:t AS uuid)"), {"t": tenant_id})).first() is not None
    if not exists or not ok:
        raise Forbidden("webhook signature verification failed")
    async with tenant_tx(tenant_id) as conn:
        r = (await conn.execute(text("INSERT INTO webhook_events (tenant_id, provider, event_id, verified, payload) VALUES (:t,:p,:e,true,CAST(:d AS jsonb)) "
                                     "ON CONFLICT (provider, event_id) DO NOTHING RETURNING id"),
                                {"t": tenant_id, "p": provider, "e": event_id, "d": jdump(payload)})).first()
        await audit.append(conn, tenant_id, f"webhook:{provider}", "webhook.received", f"event:{event_id}", {"duplicate": r is None})
    return {"status": "duplicate" if r is None else "accepted", "event_id": event_id}
