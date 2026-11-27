"""Authentication (ADR-007). Passkeys (WebAuthn) are the primary factor; an OIDC provider abstraction supports a managed
IdP (Auth0/Cognito/Keycloak with passkeys) when configured. Dev login exists only when OMNIBRAIN_ENV is development/test
AND OMNIBRAIN_DEV_LOGIN=true, and the UI shows a banner whenever it is enabled."""

from __future__ import annotations

import json
import secrets
from datetime import UTC, datetime, timedelta
from typing import Any

from fastapi import APIRouter, Depends, Request, Response
from omnibrain.core import audit
from omnibrain.core.config import get_settings
from omnibrain.core.db import system_tx, tenant_tx
from omnibrain.core.errors import ExternalDependencyMissing, Forbidden, Unauthenticated, ValidationFailed
from pydantic import BaseModel
from sqlalchemy import text
from webauthn import (
    generate_authentication_options,
    generate_registration_options,
    options_to_json,
    verify_authentication_response,
    verify_registration_response,
)
from webauthn.helpers import base64url_to_bytes, bytes_to_base64url
from webauthn.helpers.structs import (
    AuthenticatorSelectionCriteria,
    PublicKeyCredentialDescriptor,
    ResidentKeyRequirement,
    UserVerificationRequirement,
)

from ..security import CSRF_COOKIE, SESSION_COOKIE, Principal, create_session, current, rate_limit, token_hash

router = APIRouter(prefix="/v1/auth", tags=["auth"])


def _set_cookies(resp: Response, tok: str, csrf: str) -> None:
    s = get_settings()
    resp.set_cookie(SESSION_COOKIE, tok, httponly=True, secure=s.cookie_secure, samesite="lax", max_age=s.session_absolute_hours * 3600, path="/")
    resp.set_cookie(CSRF_COOKIE, csrf, httponly=False, secure=s.cookie_secure, samesite="lax", max_age=s.session_absolute_hours * 3600, path="/")


@router.get("/config")
async def config() -> dict[str, Any]:
    s = get_settings()
    return {"provider": s.auth_provider, "rp_id": s.rp_id, "oidc_configured": bool(s.oidc_issuer and s.oidc_client_id),
            "dev_login_enabled": s.dev_login_enabled, "env": s.env, "session_idle_minutes": s.session_idle_minutes,
            "session_absolute_hours": s.session_absolute_hours}


class RegisterOptions(BaseModel):
    enrollment_token: str | None = None


async def _enrollment_user(tok: str | None, request: Request) -> dict[str, Any]:
    if tok:
        async with system_tx() as conn:
            row = (await conn.execute(text(
                "SELECT e.id, e.user_id, e.tenant_id FROM enrollment_tokens e WHERE e.token_hash = :h AND e.purpose = 'passkey_enroll' "
                "AND e.used_at IS NULL AND e.expires_at > now()"), {"h": token_hash(tok)})).first()
            if row is None:
                raise Unauthenticated("enrollment link invalid or expired")
            u = (await conn.execute(text("SELECT * FROM auth_user_by_id(:u)"), {"u": str(row.user_id)})).first()
        return {"id": str(u.id), "tenant_id": str(u.tenant_id), "email": u.email, "display_name": u.display_name, "token_id": str(row.id)}
    p = await current(request)  # adding another passkey while signed in
    return {"id": p.user_id, "tenant_id": p.tenant_id, "email": p.email, "display_name": p.email, "token_id": None}


@router.post("/register/options", dependencies=[Depends(rate_limit("auth", 20, 60))])
async def register_options(body: RegisterOptions, request: Request) -> Any:
    s = get_settings()
    u = await _enrollment_user(body.enrollment_token, request)
    async with system_tx() as conn:
        existing = [bytes(r.credential_id) for r in (await conn.execute(text(
            "SELECT credential_id FROM passkey_credentials WHERE user_id = :u"), {"u": u["id"]})).all()]
    opts = generate_registration_options(
        rp_id=s.rp_id, rp_name=s.rp_name, user_id=u["id"].encode(), user_name=u["email"], user_display_name=u["display_name"] or u["email"],
        authenticator_selection=AuthenticatorSelectionCriteria(resident_key=ResidentKeyRequirement.PREFERRED,
                                                               user_verification=UserVerificationRequirement.PREFERRED),
        exclude_credentials=[PublicKeyCredentialDescriptor(id=c) for c in existing])
    async with system_tx() as conn:
        ch = (await conn.execute(text(
            "INSERT INTO auth_challenges (user_id, purpose, challenge, expires_at) VALUES (:u, 'register', :c, :e) RETURNING id"),
            {"u": u["id"], "c": opts.challenge, "e": datetime.now(UTC) + timedelta(minutes=5)})).first()
    return {"challenge_id": str(ch.id), "options": json.loads(options_to_json(opts))}


class RegisterVerify(BaseModel):
    challenge_id: str
    credential: dict[str, Any]
    enrollment_token: str | None = None
    name: str | None = None


@router.post("/register/verify", dependencies=[Depends(rate_limit("auth", 20, 60))])
async def register_verify(body: RegisterVerify, request: Request, response: Response) -> dict[str, Any]:
    s = get_settings()
    u = await _enrollment_user(body.enrollment_token, request)
    async with system_tx() as conn:
        ch = (await conn.execute(text(
            "UPDATE auth_challenges SET consumed_at = now() WHERE id = :i AND user_id = :u AND purpose = 'register' AND consumed_at IS NULL "
            "AND expires_at > now() RETURNING challenge"), {"i": body.challenge_id, "u": u["id"]})).first()
    if ch is None:
        raise ValidationFailed("challenge invalid or expired")
    try:
        v = verify_registration_response(credential=body.credential, expected_challenge=bytes(ch.challenge),
                                         expected_origin=s.web_origin, expected_rp_id=s.rp_id)
    except Exception as e:  # noqa: BLE001 - webauthn raises various verification errors
        raise ValidationFailed(f"passkey registration failed: {e}") from e
    async with system_tx() as conn:
        await conn.execute(text(
            "INSERT INTO passkey_credentials (tenant_id, user_id, credential_id, public_key, sign_count, transports, name) "
            "VALUES (:t, :u, :cid, :pk, :sc, :tr, :n)"),
            {"t": u["tenant_id"], "u": u["id"], "cid": v.credential_id, "pk": v.credential_public_key, "sc": v.sign_count,
             "tr": body.credential.get("response", {}).get("transports", []) or [], "n": body.name or "Passkey"})
        if u["token_id"]:
            await conn.execute(text("UPDATE enrollment_tokens SET used_at = now() WHERE id = :i"), {"i": u["token_id"]})
    async with tenant_tx(u["tenant_id"]) as conn:
        await audit.append(conn, u["tenant_id"], f"user:{u['id']}", "auth.passkey_registered", f"user:{u['id']}",
                           {"credential_id": bytes_to_base64url(v.credential_id)[:16]})
    tok, csrf = await create_session(u, "passkey", request.headers.get("user-agent"), strong=True)
    _set_cookies(response, tok, csrf)
    return {"status": "registered", "csrf_token": csrf}


class LoginOptions(BaseModel):
    email: str | None = None
    purpose: str = "authenticate"


@router.post("/login/options", dependencies=[Depends(rate_limit("auth", 30, 60))])
async def login_options(body: LoginOptions) -> Any:
    s = get_settings()
    allow: list[PublicKeyCredentialDescriptor] = []
    uid = None
    if body.email:
        async with system_tx() as conn:
            u = (await conn.execute(text("SELECT * FROM auth_user_by_email(:e)"), {"e": body.email})).first()
            if u is not None:
                uid = str(u.id)
                allow = [PublicKeyCredentialDescriptor(id=bytes(r.credential_id)) for r in (await conn.execute(text(
                    "SELECT credential_id FROM passkey_credentials WHERE user_id = :u"), {"u": uid})).all()]
    opts = generate_authentication_options(rp_id=s.rp_id, allow_credentials=allow, user_verification=UserVerificationRequirement.PREFERRED)
    async with system_tx() as conn:
        ch = (await conn.execute(text(
            "INSERT INTO auth_challenges (user_id, purpose, challenge, expires_at) VALUES (:u, 'authenticate', :c, :e) RETURNING id"),
            {"u": uid, "c": opts.challenge, "e": datetime.now(UTC) + timedelta(minutes=5)})).first()
    return {"challenge_id": str(ch.id), "options": json.loads(options_to_json(opts))}


class LoginVerify(BaseModel):
    challenge_id: str
    credential: dict[str, Any]


async def _verify_assertion(body: LoginVerify, purpose: str) -> dict[str, Any]:
    s = get_settings()
    async with system_tx() as conn:
        ch = (await conn.execute(text(
            "UPDATE auth_challenges SET consumed_at = now() WHERE id = :i AND purpose = :p AND consumed_at IS NULL AND expires_at > now() "
            "RETURNING challenge, user_id"), {"i": body.challenge_id, "p": purpose})).first()
        if ch is None:
            raise Unauthenticated("challenge invalid or expired")
        raw_id = base64url_to_bytes(body.credential.get("rawId") or body.credential.get("id", ""))
        cred = (await conn.execute(text("SELECT * FROM passkey_credentials WHERE credential_id = :c"), {"c": raw_id})).first()
    if cred is None or (ch.user_id is not None and str(ch.user_id) != str(cred.user_id)):
        raise Unauthenticated("unknown passkey")
    try:
        v = verify_authentication_response(credential=body.credential, expected_challenge=bytes(ch.challenge), expected_rp_id=s.rp_id,
                                           expected_origin=s.web_origin, credential_public_key=bytes(cred.public_key),
                                           credential_current_sign_count=cred.sign_count, require_user_verification=False)
    except Exception as e:  # noqa: BLE001
        raise Unauthenticated(f"passkey verification failed: {e}") from e
    async with system_tx() as conn:
        await conn.execute(text("UPDATE passkey_credentials SET sign_count = :s, last_used_at = now() WHERE id = :i"),
                           {"s": v.new_sign_count, "i": str(cred.id)})
        u = (await conn.execute(text("SELECT * FROM auth_user_by_id(:u)"), {"u": str(cred.user_id)})).first()
    if u.status != "active":
        raise Forbidden("user suspended")
    return {"id": str(u.id), "tenant_id": str(u.tenant_id), "email": u.email}


@router.post("/login/verify", dependencies=[Depends(rate_limit("auth", 30, 60))])
async def login_verify(body: LoginVerify, request: Request, response: Response) -> dict[str, Any]:
    u = await _verify_assertion(body, "authenticate")
    tok, csrf = await create_session(u, "passkey", request.headers.get("user-agent"), strong=True)
    _set_cookies(response, tok, csrf)
    async with tenant_tx(u["tenant_id"]) as conn:
        await audit.append(conn, u["tenant_id"], f"user:{u['id']}", "auth.login", f"user:{u['id']}", {"method": "passkey"})
    return {"status": "ok", "csrf_token": csrf}


@router.post("/step-up/options")
async def step_up_options(p: Principal = Depends(current)) -> Any:
    s = get_settings()
    async with system_tx() as conn:
        creds = [PublicKeyCredentialDescriptor(id=bytes(r.credential_id)) for r in (await conn.execute(text(
            "SELECT credential_id FROM passkey_credentials WHERE user_id = :u"), {"u": p.user_id})).all()]
    if not creds:
        raise ValidationFailed("no passkey registered — register a passkey to perform step-up actions")
    opts = generate_authentication_options(rp_id=s.rp_id, allow_credentials=creds, user_verification=UserVerificationRequirement.REQUIRED)
    async with system_tx() as conn:
        ch = (await conn.execute(text(
            "INSERT INTO auth_challenges (user_id, purpose, challenge, expires_at) VALUES (:u, 'step_up', :c, :e) RETURNING id"),
            {"u": p.user_id, "c": opts.challenge, "e": datetime.now(UTC) + timedelta(minutes=5)})).first()
    return {"challenge_id": str(ch.id), "options": json.loads(options_to_json(opts))}


@router.post("/step-up/verify")
async def step_up_verify(body: LoginVerify, p: Principal = Depends(current)) -> dict[str, Any]:
    u = await _verify_assertion(body, "step_up")
    if u["id"] != p.user_id:
        raise Forbidden("step-up must use the signed-in user's passkey")
    async with system_tx() as conn:
        await conn.execute(text("UPDATE sessions SET strong_auth_at = now() WHERE id = :s"), {"s": p.session_id})
    return {"status": "ok", "valid_minutes": get_settings().step_up_window_minutes}


@router.post("/logout")
async def logout(response: Response, p: Principal = Depends(current)) -> dict[str, Any]:
    async with system_tx() as conn:
        await conn.execute(text("UPDATE sessions SET revoked_at = now() WHERE id = :s"), {"s": p.session_id})
    response.delete_cookie(SESSION_COOKIE, path="/")
    response.delete_cookie(CSRF_COOKIE, path="/")
    return {"status": "signed_out"}


@router.get("/me")
async def me(request: Request, p: Principal = Depends(current)) -> dict[str, Any]:
    async with system_tx() as conn:
        n = (await conn.execute(text("SELECT count(*) FROM passkey_credentials WHERE user_id = :u"), {"u": p.user_id})).scalar_one()
        s = (await conn.execute(text("SELECT csrf_token, expires_at, idle_expires_at FROM sessions WHERE id = :i"), {"i": p.session_id})).first()
    return {"user_id": p.user_id, "tenant_id": p.tenant_id, "email": p.email, "role": p.role, "auth_method": p.auth_method,
            "passkeys": int(n), "step_up_valid": p.step_up_ok(), "company_grants": p.company_grants, "csrf_token": s.csrf_token,
            "session_expires_at": s.expires_at.isoformat(), "idle_expires_at": s.idle_expires_at.isoformat()}


class DevLogin(BaseModel):
    email: str


@router.post("/dev-login")
async def dev_login(body: DevLogin, request: Request, response: Response) -> dict[str, Any]:
    s = get_settings()
    if not s.dev_login_enabled:
        raise Forbidden("dev login is disabled")
    async with system_tx() as conn:
        u = (await conn.execute(text("SELECT * FROM auth_user_by_email(:e)"), {"e": body.email})).first()
    if u is None:
        raise Unauthenticated("unknown user")
    user = {"id": str(u.id), "tenant_id": str(u.tenant_id), "email": u.email}
    tok, csrf = await create_session(user, "dev", request.headers.get("user-agent"), strong=False)
    _set_cookies(response, tok, csrf)
    async with tenant_tx(user["tenant_id"]) as conn:
        await audit.append(conn, user["tenant_id"], f"user:{user['id']}", "auth.login", f"user:{user['id']}", {"method": "dev"})
    return {"status": "ok", "csrf_token": csrf, "warning": "development login — not for production"}


@router.get("/oidc/start")
async def oidc_start() -> dict[str, Any]:
    s = get_settings()
    if not (s.oidc_issuer and s.oidc_client_id):
        raise ExternalDependencyMissing("OIDC provider not configured (OMNIBRAIN_OIDC_ISSUER / OMNIBRAIN_OIDC_CLIENT_ID)")
    state = secrets.token_urlsafe(24)
    return {"authorize_url": f"{s.oidc_issuer.rstrip('/')}/authorize?response_type=code&client_id={s.oidc_client_id}"
                             f"&redirect_uri={s.web_origin}/api/v1/auth/oidc/callback&scope=openid%20email&state={state}"}
