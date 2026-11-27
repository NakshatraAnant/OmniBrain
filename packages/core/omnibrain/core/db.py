"""Database access. Every tenant-scoped transaction sets `app.tenant_id` and `app.company_scope`
so PostgreSQL row-level security enforces isolation (defence in depth beneath API authz)."""

from __future__ import annotations

import json
import uuid
from collections.abc import AsyncIterator, Iterable
from contextlib import asynccontextmanager
from typing import Any

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine, create_async_engine

from .config import get_settings

_engine: AsyncEngine | None = None
_admin_engine: AsyncEngine | None = None


def _json_serializer(obj: Any) -> str:
    return json.dumps(obj, default=str)


def engine() -> AsyncEngine:
    global _engine
    if _engine is None:
        _engine = create_async_engine(
            get_settings().database_url, pool_size=10, max_overflow=20, pool_pre_ping=True,
            json_serializer=_json_serializer,
        )
    return _engine


def admin_engine() -> AsyncEngine:
    global _admin_engine
    if _admin_engine is None:
        _admin_engine = create_async_engine(get_settings().database_admin_url, pool_size=2, json_serializer=_json_serializer)
    return _admin_engine


async def dispose_engines() -> None:
    global _engine, _admin_engine
    for e in (_engine, _admin_engine):
        if e is not None:
            await e.dispose()
    _engine = _admin_engine = None


def scope_value(company_ids: Iterable[uuid.UUID | str] | str | None) -> str:
    """'*' = all companies in tenant (owner); otherwise a comma list. Empty string denies all company rows."""
    if company_ids == "*":
        return "*"
    if company_ids is None:
        return ""
    return ",".join(str(c) for c in company_ids)  # type: ignore[union-attr]


@asynccontextmanager
async def tenant_tx(
    tenant_id: uuid.UUID | str,
    company_scope: Iterable[uuid.UUID | str] | str = "*",
    user_id: uuid.UUID | str | None = None,
) -> AsyncIterator[AsyncConnection]:
    async with engine().begin() as conn:
        await conn.execute(
            text("SELECT set_config('app.tenant_id', :t, true), set_config('app.company_scope', :c, true), "
                 "set_config('app.user_id', :u, true)"),
            {"t": str(tenant_id), "c": scope_value(company_scope), "u": str(user_id or "")},
        )
        yield conn


@asynccontextmanager
async def system_tx() -> AsyncIterator[AsyncConnection]:
    """Connection with no tenant context: only global tables (sessions, auth challenges) and
    SECURITY DEFINER functions are reachable. RLS-protected tables return zero rows."""
    async with engine().begin() as conn:
        yield conn


async def fetch_all(conn: AsyncConnection, sql: str, params: dict[str, Any] | None = None) -> list[dict[str, Any]]:
    res = await conn.execute(text(sql), params or {})
    return [dict(r._mapping) for r in res]


async def fetch_one(conn: AsyncConnection, sql: str, params: dict[str, Any] | None = None) -> dict[str, Any] | None:
    res = await conn.execute(text(sql), params or {})
    row = res.first()
    return dict(row._mapping) if row else None


async def execute(conn: AsyncConnection, sql: str, params: dict[str, Any] | None = None) -> int:
    res = await conn.execute(text(sql), params or {})
    return res.rowcount or 0


def jdump(obj: Any) -> str:
    return json.dumps(obj, default=str, sort_keys=True)
