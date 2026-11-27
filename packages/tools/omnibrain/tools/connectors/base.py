"""Connector framework: provider specs, OAuth2 (authorization code + PKCE), credential resolution from the vault
(per-run, never exposed to the model), retry with exponential backoff + jitter, error mapping, webhook signature
verification with timestamp tolerance + replay protection, health checks and revocation."""

from __future__ import annotations

import asyncio
import base64
import hashlib
import hmac
import random
import secrets
import time
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any
from urllib.parse import urlencode

import httpx
from omnibrain.core.db import tenant_tx
from omnibrain.core.errors import ExternalDependencyMissing, TransientError, ValidationFailed
from omnibrain.core.vault import get_vault
from sqlalchemy import text


@dataclass
class ProviderSpec:
    provider: str
    title: str
    category: str
    auth: str  # oauth2 | api_key | none
    scopes: list[str] = field(default_factory=list)
    authorize_url: str | None = None
    token_url: str | None = None
    revoke_url: str | None = None
    api_base: str | None = None
    rate_limit_per_min: int = 60
    env_client_id: str | None = None
    env_client_secret: str | None = None
    docs: str | None = None
    webhook_header: str | None = None
    notes: str = ""

    def public(self) -> dict[str, Any]:
        import os

        live_ready = self.auth == "none" or (self.auth == "api_key") or bool(
            self.env_client_id and os.environ.get(self.env_client_id) and os.environ.get(self.env_client_secret or ""))
        return {"provider": self.provider, "title": self.title, "category": self.category, "auth": self.auth, "scopes": self.scopes,
                "rate_limit_per_min": self.rate_limit_per_min, "docs": self.docs, "notes": self.notes,
                "live_configured": live_ready, "requires": [x for x in (self.env_client_id, self.env_client_secret) if x]}


PROVIDERS: dict[str, ProviderSpec] = {}


def provider(spec: ProviderSpec) -> ProviderSpec:
    PROVIDERS[spec.provider] = spec
    return spec


class ConnectorError(Exception):
    def __init__(self, message: str, retryable: bool, status: int | None = None) -> None:
        super().__init__(message)
        self.retryable, self.status = retryable, status


def map_status(status: int) -> bool:
    """True if retryable (408/409/425/429/5xx)."""
    return status in (408, 409, 425, 429) or status >= 500


async def request_with_retry(method: str, url: str, *, max_attempts: int = 5, base_delay: float = 0.5, **kw: Any) -> httpx.Response:
    last: Exception | None = None
    async with httpx.AsyncClient(timeout=kw.pop("timeout", 30)) as c:
        for attempt in range(max_attempts):
            try:
                r = await c.request(method, url, **kw)
            except httpx.TransportError as e:
                last = ConnectorError(f"transport error: {type(e).__name__}", retryable=True)
            else:
                if r.status_code < 400:
                    return r
                last = ConnectorError(f"HTTP {r.status_code}: {r.text[:200]}", retryable=map_status(r.status_code), status=r.status_code)
                if not last.retryable:
                    raise last
                ra = r.headers.get("retry-after")
                if ra and ra.isdigit():
                    await asyncio.sleep(min(60, int(ra)))
                    continue
            await asyncio.sleep(min(60.0, base_delay * 2 ** attempt) + random.random() * base_delay)
    raise TransientError(str(last))


# ---- OAuth2 --------------------------------------------------------------------------------------------------
def _pkce() -> tuple[str, str]:
    verifier = secrets.token_urlsafe(64)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    return verifier, challenge


async def begin_oauth(*, tenant_id: str, company_id: str | None, spec: ProviderSpec, redirect_uri: str,
                      scopes: list[str] | None = None) -> str:
    import os

    if spec.auth != "oauth2" or not spec.authorize_url:
        raise ValidationFailed(f"{spec.provider} does not use OAuth")
    client_id = os.environ.get(spec.env_client_id or "")
    if not client_id:
        raise ExternalDependencyMissing(f"{spec.env_client_id} is not configured — register an OAuth app for {spec.title}")
    verifier, challenge = _pkce()
    state = secrets.token_urlsafe(32)
    sc = scopes or spec.scopes
    async with tenant_tx(tenant_id) as conn:
        await conn.execute(text(
            "INSERT INTO oauth_states (state, tenant_id, company_id, provider, code_verifier, redirect_uri, scopes, expires_at) "
            "VALUES (:s, :t, :c, :p, :v, :r, :sc, :e)"),
            {"s": state, "t": tenant_id, "c": company_id, "p": spec.provider, "v": verifier, "r": redirect_uri, "sc": sc,
             "e": datetime.now(UTC) + timedelta(minutes=10)})
    q = {"response_type": "code", "client_id": client_id, "redirect_uri": redirect_uri, "scope": " ".join(sc), "state": state,
         "code_challenge": challenge, "code_challenge_method": "S256", "access_type": "offline", "prompt": "consent"}
    return f"{spec.authorize_url}?{urlencode(q)}"


async def complete_oauth(*, tenant_id: str, state: str, code: str) -> dict[str, Any]:
    import os

    async with tenant_tx(tenant_id) as conn:
        st = (await conn.execute(text("SELECT * FROM oauth_states WHERE state = :s AND used_at IS NULL AND expires_at > now() FOR UPDATE"),
                                 {"s": state})).first()
        if st is None:
            raise ValidationFailed("invalid or expired OAuth state")
        await conn.execute(text("UPDATE oauth_states SET used_at = now() WHERE state = :s"), {"s": state})
    spec = PROVIDERS[st.provider]
    r = await request_with_retry("POST", spec.token_url or "", data={
        "grant_type": "authorization_code", "code": code, "redirect_uri": st.redirect_uri, "code_verifier": st.code_verifier,
        "client_id": os.environ.get(spec.env_client_id or ""), "client_secret": os.environ.get(spec.env_client_secret or "")})
    tok = r.json()
    async with tenant_tx(tenant_id) as conn:
        ref = await get_vault().put(conn, tenant_id, {"access_token": tok.get("access_token"), "refresh_token": tok.get("refresh_token"),
                                                      "expires_at": time.time() + float(tok.get("expires_in", 3600))})
        await conn.execute(text(
            "INSERT INTO integrations (tenant_id, company_id, provider, mode, scopes, status, credential_ref) "
            "VALUES (:t, :c, :p, 'live', :sc, 'connected', :ref)"),
            {"t": tenant_id, "c": str(st.company_id) if st.company_id else None, "p": spec.provider, "sc": list(st.scopes), "ref": ref})
    return {"provider": spec.provider, "status": "connected"}


async def resolve(tenant_id: str, company_id: str | None, provider_name: str) -> dict[str, Any]:
    """Return the active integration for (company, provider) with a short-lived credential (live) or mock marker."""
    async with tenant_tx(tenant_id) as conn:
        row = (await conn.execute(text(
            "SELECT * FROM integrations WHERE provider = :p AND status = 'connected' AND (company_id IS NOT DISTINCT FROM :c OR company_id IS NULL) "
            "ORDER BY company_id NULLS LAST LIMIT 1"), {"p": provider_name, "c": company_id})).first()
        if row is None:
            raise ExternalDependencyMissing(f"{provider_name} is not connected for this company (Integrations → Connect)")
        if row.mode == "mock":
            return {"mode": "mock", "integration_id": str(row.id)}
        cred = await get_vault().get(conn, row.credential_ref)
    return {"mode": "live", "integration_id": str(row.id), "credential": cred}


# ---- Webhooks ------------------------------------------------------------------------------------------------
def verify_webhook(secret: str, body: bytes, signature_header: str, timestamp: str | None = None, tolerance_s: int = 300) -> bool:
    """HMAC-SHA256 verification. Accepts 'sha256=<hex>' (Meta X-Hub-Signature-256 style) or raw hex. If a timestamp is
    supplied it is bound into the MAC (t.body) and must be within tolerance (replay protection)."""
    if not signature_header or not secret:
        return False
    sig = signature_header.split("=", 1)[1] if signature_header.startswith("sha256=") else signature_header
    msg = body
    if timestamp is not None:
        try:
            if abs(time.time() - int(timestamp)) > tolerance_s:
                return False
        except ValueError:
            return False
        msg = timestamp.encode() + b"." + body
    expected = hmac.new(secret.encode(), msg, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, sig)
