"""Small helpers shared by routers: JSON-safe rows, scoped transactions for a principal."""

from __future__ import annotations

import uuid
from contextlib import asynccontextmanager
from datetime import date, datetime
from decimal import Decimal
from typing import Any

from omnibrain.core.db import tenant_tx
from sqlalchemy import text

from .security import Principal


def clean(v: Any) -> Any:
    if isinstance(v, (uuid.UUID,)):
        return str(v)
    if isinstance(v, (datetime, date)):
        return v.isoformat()
    if isinstance(v, Decimal):
        return float(v)
    if isinstance(v, (bytes, memoryview)):
        return None
    if isinstance(v, dict):
        return {k: clean(x) for k, x in v.items()}
    if isinstance(v, (list, tuple)):
        return [clean(x) for x in v]
    return v


def row(r: Any, drop: tuple[str, ...] = ("embedding", "tsv")) -> dict[str, Any]:
    return {k: clean(v) for k, v in dict(r._mapping).items() if k not in drop}


@asynccontextmanager
async def ptx(p: Principal):  # noqa: ANN201
    async with tenant_tx(p.tenant_id, p.company_scope(), p.user_id) as conn:
        yield conn


async def rows(conn: Any, sql: str, params: dict[str, Any] | None = None) -> list[dict[str, Any]]:
    return [row(r) for r in (await conn.execute(text(sql), params or {})).all()]


async def one(conn: Any, sql: str, params: dict[str, Any] | None = None) -> dict[str, Any] | None:
    r = (await conn.execute(text(sql), params or {})).first()
    return row(r) if r else None
