"""Sessions, principals, CSRF, RBAC, company grants, rate limiting, idempotency (17.8, 17.15)."""

from __future__ import annotations

import hashlib
import secrets
import time
from collections import defaultdict, deque
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any

from fastapi import Depends, Request
from omnibrain.core.config import get_settings
from omnibrain.core.db import jdump, system_tx, tenant_tx
from omnibrain.core.errors import Conflict, Forbidden, RateLimited, StepUpRequired, Unauthenticated, ValidationFailed
from sqlalchemy import text

SESSION_COOKIE = "ob_session"
CSRF_COOKIE = "ob_csrf"
UNSAFE = {"POST", "PUT", "PATCH", "DELETE"}


def token_hash(tok: str) -> str:
    return hashlib.sha256(tok.encode()).hexdigest()


@dataclass
class Principal:
    user_id: str
    tenant_id: str
    email: str
    role: str
    session_id: str
    auth_method: str
    strong_auth_at: datetime | None
    approval_limit_inr: float | None = None
    company_grants: dict[str, str] = field(default_factory=dict)

    @property
    def all_companies(self) -> bool:
        return self.role in ("owner", "admin", "auditor")

    def company_scope(self) -> Any:
        return "*" if self.all_companies else list(self.company_grants)

    def can_read_company(self, company_id: str | None) -> bool:
        return company_id is None or self.all_companies or company_id in self.company_grants

    def can_write_company(self, company_id: str | None) -> bool:
        if self.role in ("owner", "admin"):
            return True
        return company_id is not None and self.company_grants.get(company_id) in ("admin", "member")

    def step_up_ok(self) -> bool:
        if self.strong_auth_at is None:
            return False
        return datetime.now(UTC) - self.strong_auth_at <= timedelta(minutes=get_settings().step_up_window_minutes)

    def as_user(self) -> dict[str, Any]:
        return {"id": self.user_id, "role": self.role, "approval_limit_inr": self.approval_limit_inr}


async def create_session(user: dict[str, Any], method: str, user_agent: str | None, strong: bool) -> tuple[str, str]:
    s = get_settings()
    tok = secrets.token_urlsafe(32)
    csrf = secrets.token_urlsafe(24)
    now = datetime.now(UTC)
    async with system_tx() as conn:
        await conn.execute(text(
            "INSERT INTO sessions (tenant_id, user_id, token_hash, csrf_token, auth_method, expires_at, idle_expires_at, strong_auth_at, user_agent) "
            "VALUES (:t, :u, :h, :c, :m, :e, :i, :s, :ua)"),
            {"t": str(user["tenant_id"]), "u": str(user["id"]), "h": token_hash(tok), "c": csrf, "m": method,
             "e": now + timedelta(hours=s.session_absolute_hours), "i": now + timedelta(minutes=s.session_idle_minutes),
             "s": now if strong else None, "ua": (user_agent or "")[:300]})
        await conn.execute(text("SELECT auth_touch_login(:u)"), {"u": str(user["id"])})
    return tok, csrf


async def principal_from_request(request: Request) -> Principal:
    tok = request.cookies.get(SESSION_COOKIE)
    auth = request.headers.get("authorization", "")
    if not tok and auth.lower().startswith("bearer "):
        tok = auth[7:].strip()
    if not tok:
        raise Unauthenticated("sign in required")
    s = get_settings()
    now = datetime.now(UTC)
    async with system_tx() as conn:
        row = (await conn.execute(text(
            "SELECT s.id, s.tenant_id, s.user_id, s.csrf_token, s.auth_method, s.expires_at, s.idle_expires_at, s.strong_auth_at, s.revoked_at "
            "FROM sessions s WHERE s.token_hash = :h"), {"h": token_hash(tok)})).first()
        if row is None or row.revoked_at is not None:
            raise Unauthenticated("session invalid")
        if row.expires_at <= now or row.idle_expires_at <= now:
            raise Unauthenticated("session expired")
        await conn.execute(text("UPDATE sessions SET idle_expires_at = :i WHERE id = :id"),
                           {"i": now + timedelta(minutes=s.session_idle_minutes), "id": str(row.id)})
        u = (await conn.execute(text("SELECT * FROM auth_user_by_id(:u)"), {"u": str(row.user_id)})).first()
    if u is None or u.status != "active":
        raise Unauthenticated("user inactive")
    if request.method in UNSAFE and request.cookies.get(SESSION_COOKIE):
        hdr = request.headers.get("x-csrf-token")
        if not hdr or not secrets.compare_digest(hdr, row.csrf_token):
            raise Forbidden("CSRF token missing or invalid")
    async with tenant_tx(row.tenant_id) as conn:
        grants = {str(g.company_id): g.role for g in (await conn.execute(text(
            "SELECT company_id, role FROM user_company_grants WHERE user_id = :u"), {"u": str(row.user_id)})).all()}
        lim = (await conn.execute(text("SELECT approval_limit_inr FROM users WHERE id = :u"), {"u": str(row.user_id)})).scalar_one_or_none()
    p = Principal(str(row.user_id), str(row.tenant_id), u.email, u.role, str(row.id), row.auth_method, row.strong_auth_at,
                  float(lim) if lim is not None else None, grants)
    request.state.principal = p
    return p


async def current(request: Request) -> Principal:
    cached = getattr(request.state, "principal", None)  # already resolved by an earlier dependency (e.g. rate_limit)
    return cached if cached is not None else await principal_from_request(request)


def require_roles(*roles: str):  # noqa: ANN201
    async def dep(p: Principal = Depends(current)) -> Principal:
        if p.role not in roles:
            raise Forbidden(f"requires role: {', '.join(roles)}")
        return p
    return dep


def require_step_up(p: Principal) -> None:
    if not p.step_up_ok():
        raise StepUpRequired("re-authenticate with your passkey to continue")


def check_company(p: Principal, company_id: str | None, write: bool = False) -> None:
    if write and p.role in ("viewer", "auditor"):
        raise Forbidden("read-only role")
    ok = p.can_write_company(company_id) if write else p.can_read_company(company_id)
    if not ok:
        raise Forbidden("no grant for this company")


# ---- rate limiting (per user + route key, sliding window; single-instance v1) ---------------------------------------
_buckets: dict[str, deque[float]] = defaultdict(deque)


def rate_limit(key: str, limit: int, window_s: int):  # noqa: ANN201
    async def dep(request: Request) -> None:
        # Route-level dependencies run before the endpoint's `current`, so resolve the caller here: authenticated requests
        # are limited per user; only anonymous ones (login, enrolment) fall back to the client address.
        p = getattr(request.state, "principal", None)
        if p is None and (request.cookies.get(SESSION_COOKIE) or request.headers.get("authorization", "").lower().startswith("bearer ")):
            try:
                p = await principal_from_request(request)
            except (Unauthenticated, Forbidden):  # identification only; the endpoint applies its own auth/CSRF rules
                p = None
        ident = f"user:{p.user_id}" if p else f"ip:{request.client.host if request.client else 'anon'}"
        k = f"{key}:{ident}"
        q = _buckets[k]
        now = time.monotonic()
        while q and q[0] < now - window_s:
            q.popleft()
        if len(q) >= limit:
            raise RateLimited(f"rate limit {limit}/{window_s}s exceeded for {key}")
        q.append(now)
    return dep


# ---- idempotency ------------------------------------------------------------------------------------------------------
async def idempotency_lookup(p: Principal, scope: str, key: str | None, body: Any) -> dict[str, Any] | None:
    if not key:
        raise ValidationFailed("Idempotency-Key header required")
    if len(key) > 200:
        raise ValidationFailed("Idempotency-Key too long")
    rh = hashlib.sha256(jdump(body).encode()).hexdigest()
    async with tenant_tx(p.tenant_id, p.company_scope()) as conn:
        row = (await conn.execute(text(
            "SELECT request_hash, response, status_code FROM idempotency_keys WHERE tenant_id = :t AND scope = :s AND key = :k AND expires_at > now()"),
            {"t": p.tenant_id, "s": scope, "k": key})).first()
    if row is None:
        return None
    if row.request_hash != rh:
        raise Conflict("Idempotency-Key reused with a different request body")
    return {"response": row.response, "status_code": row.status_code}


async def idempotency_store(conn: Any, p: Principal, scope: str, key: str, body: Any, response: Any, status: int) -> None:
    await conn.execute(text(
        "INSERT INTO idempotency_keys (tenant_id, scope, key, request_hash, response, status_code, expires_at) "
        "VALUES (:t, :s, :k, :h, CAST(:r AS jsonb), :c, now() + interval '24 hours') ON CONFLICT DO NOTHING"),
        {"t": p.tenant_id, "s": scope, "k": key, "h": hashlib.sha256(jdump(body).encode()).hexdigest(), "r": jdump(response), "c": status})
