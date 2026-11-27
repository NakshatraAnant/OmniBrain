"""User & Permission Management (17.7.19): v1 owner experience + v2 foundation (invite, roles, per-company grants,
approval limits, suspend/revoke). Enforced server-side by Principal grants and RLS company scope."""

from __future__ import annotations

import secrets
from datetime import UTC, datetime, timedelta
from typing import Any

from fastapi import APIRouter, Depends
from omnibrain.core import audit
from omnibrain.core.db import jdump
from omnibrain.core.errors import Conflict, Forbidden, NotFound, ValidationFailed
from pydantic import BaseModel, Field
from sqlalchemy import text

from ..common import one, ptx, rows
from ..security import Principal, current, require_roles, token_hash

router = APIRouter(prefix="/v1/users", tags=["users"])
ROLES = ("owner", "admin", "member", "viewer", "auditor", "approver")


@router.get("")
async def list_users(p: Principal = Depends(current)) -> dict[str, Any]:
    async with ptx(p) as conn:
        users = await rows(conn, "SELECT u.id, u.email, u.display_name, u.role, u.status, u.approval_limit_inr, u.created_at, u.last_login_at, "
                                 "(SELECT json_agg(json_build_object('company_id', g.company_id, 'role', g.role, 'approval_limit_inr', g.approval_limit_inr)) "
                                 " FROM user_company_grants g WHERE g.user_id = u.id) AS grants FROM users u ORDER BY u.created_at")
        invites = await rows(conn, "SELECT id, email, role, company_grants, status, expires_at, created_at FROM invitations ORDER BY created_at DESC")
        companies = await rows(conn, "SELECT id, name FROM companies ORDER BY name")
    return {"users": users, "invitations": invites, "companies": companies, "roles": ROLES,
            "mode": "single-owner v1 (multi-user roles are a v2 foundation: grants are enforced, invitations need passkey enrolment)"}


class InviteIn(BaseModel):
    email: str = Field(pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
    role: str
    company_grants: list[dict[str, Any]] = Field(default_factory=list)


@router.post("/invite", status_code=201)
async def invite(body: InviteIn, p: Principal = Depends(require_roles("owner", "admin"))) -> dict[str, Any]:
    if body.role not in ROLES or body.role == "owner":
        raise ValidationFailed("invalid role (owner cannot be invited)")
    tok = secrets.token_urlsafe(24)
    async with ptx(p) as conn:
        if await one(conn, "SELECT id FROM users WHERE email = :e", {"e": body.email}):
            raise Conflict("user already exists")
        inv = await one(conn, "INSERT INTO invitations (tenant_id, email, role, company_grants, invited_by, token_hash, expires_at) "
                              "VALUES (:t,:e,:r,CAST(:g AS jsonb),:u,:h,:x) RETURNING id, email, role, status, expires_at",
                        {"t": p.tenant_id, "e": body.email, "r": body.role, "g": jdump(body.company_grants), "u": p.user_id, "h": token_hash(tok),
                         "x": datetime.now(UTC) + timedelta(days=7)})
        await audit.append(conn, p.tenant_id, f"user:{p.user_id}", "user.invited", f"invitation:{inv['id']}", {"role": body.role})
    return inv | {"delivery": "No outbound email in v1 — share the link manually.", "accept_path": f"/setup?invite={tok}"}


class UserPatch(BaseModel):
    role: str | None = None
    status: str | None = None
    approval_limit_inr: float | None = None


@router.patch("/{uid}")
async def patch_user(uid: str, body: UserPatch, p: Principal = Depends(require_roles("owner", "admin"))) -> dict[str, Any]:
    if uid == p.user_id and (body.role or body.status):
        raise Forbidden("you cannot change your own role or status")
    if body.role and body.role not in ROLES:
        raise ValidationFailed("invalid role")
    async with ptx(p) as conn:
        u = await one(conn, "UPDATE users SET role = coalesce(:r, role), status = coalesce(:s, status), approval_limit_inr = coalesce(:l, approval_limit_inr) "
                            "WHERE id = :u AND role <> 'owner' RETURNING id, email, role, status, approval_limit_inr",
                      {"r": body.role, "s": body.status, "l": body.approval_limit_inr, "u": uid})
        if not u:
            raise NotFound("user not found (the owner account cannot be modified here)")
        if body.status == "suspended":
            await conn.execute(text("UPDATE sessions SET revoked_at = now() WHERE user_id = :u AND revoked_at IS NULL"), {"u": uid})
        await audit.append(conn, p.tenant_id, f"user:{p.user_id}", "user.updated", f"user:{uid}", body.model_dump(exclude_none=True))
    return u


class GrantIn(BaseModel):
    company_id: str
    role: str
    approval_limit_inr: float | None = None


@router.put("/{uid}/grants")
async def put_grant(uid: str, body: GrantIn, p: Principal = Depends(require_roles("owner", "admin"))) -> dict[str, Any]:
    if body.role not in ("admin", "member", "viewer", "auditor", "approver"):
        raise ValidationFailed("invalid grant role")
    async with ptx(p) as conn:
        await conn.execute(text("INSERT INTO user_company_grants (tenant_id, user_id, company_id, role, approval_limit_inr) VALUES (:t,:u,:c,:r,:l) "
                                "ON CONFLICT (user_id, company_id) DO UPDATE SET role = :r, approval_limit_inr = :l"),
                           {"t": p.tenant_id, "u": uid, "c": body.company_id, "r": body.role, "l": body.approval_limit_inr})
        await audit.append(conn, p.tenant_id, f"user:{p.user_id}", "grant.set", f"user:{uid}", body.model_dump())
    return {"user_id": uid, **body.model_dump()}


@router.delete("/{uid}/grants/{cid}")
async def revoke_grant(uid: str, cid: str, p: Principal = Depends(require_roles("owner", "admin"))) -> dict[str, Any]:
    async with ptx(p) as conn:
        await conn.execute(text("DELETE FROM user_company_grants WHERE user_id = :u AND company_id = :c"), {"u": uid, "c": cid})
        await audit.append(conn, p.tenant_id, f"user:{p.user_id}", "grant.revoked", f"user:{uid}", {"company_id": cid})
    return {"revoked": True}


@router.post("/invitations/{iid}/revoke")
async def revoke_invite(iid: str, p: Principal = Depends(require_roles("owner", "admin"))) -> dict[str, Any]:
    async with ptx(p) as conn:
        await conn.execute(text("UPDATE invitations SET status = 'revoked' WHERE id = :i"), {"i": iid})
    return {"revoked": True}
