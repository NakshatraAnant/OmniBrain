"""Cost metering and hard budget enforcement (17.18 cost metering; 17.4.1 alerts at 50/80/100%).

Every model/tool call writes a cost_event. Before each billable activity the guard checks:
 - per-task budget (tasks.budget_usd)  → BudgetExhausted('task')
 - company monthly cap and tenant monthly cap (budgets table, hard_cap) → BudgetExhausted('company'/'tenant')
"""

from __future__ import annotations

import uuid
from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Any

from omnibrain.core.errors import BudgetExhausted
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection


def month_start(d: date | None = None) -> date:
    d = d or datetime.now(UTC).date()
    return d.replace(day=1)


async def record(conn: AsyncConnection, *, tenant_id: Any, kind: str, usd: float | Decimal, company_id: Any = None,
                 task_id: Any = None, specialist_id: str | None = None, model: str | None = None, tool: str | None = None,
                 units: float | None = None, simulated: bool = False) -> None:
    await conn.execute(text(
        "INSERT INTO cost_events (tenant_id, company_id, task_id, specialist_id, kind, model, tool, units, usd, simulated) "
        "VALUES (:t,:c,:task,:s,:k,:m,:tool,:u,:usd,:sim)"),
        {"t": str(tenant_id), "c": str(company_id) if company_id else None, "task": str(task_id) if task_id else None,
         "s": specialist_id, "k": kind, "m": model, "tool": tool, "u": units, "usd": Decimal(str(usd)), "sim": simulated})
    await _maybe_alert(conn, tenant_id, company_id)


async def task_spend(conn: AsyncConnection, task_id: Any) -> Decimal:
    r = await conn.execute(text("SELECT coalesce(sum(usd),0) FROM cost_events WHERE task_id = :t"), {"t": str(task_id)})
    return Decimal(r.scalar_one())


async def month_spend(conn: AsyncConnection, tenant_id: Any, company_id: Any | None) -> Decimal:
    if company_id is None:
        sql = "SELECT coalesce(sum(usd),0) FROM cost_events WHERE tenant_id = :t AND created_at >= :m"
        p: dict[str, Any] = {"t": str(tenant_id), "m": month_start()}
    else:
        sql = "SELECT coalesce(sum(usd),0) FROM cost_events WHERE tenant_id = :t AND company_id = :c AND created_at >= :m"
        p = {"t": str(tenant_id), "c": str(company_id), "m": month_start()}
    return Decimal((await conn.execute(text(sql), p)).scalar_one())


async def get_budget(conn: AsyncConnection, tenant_id: Any, company_id: Any | None) -> dict[str, Any] | None:
    r = await conn.execute(text(
        "SELECT monthly_cap_usd, hard_cap, alert_thresholds FROM budgets WHERE tenant_id = :t AND company_id IS NOT DISTINCT FROM :c"),
        {"t": str(tenant_id), "c": str(company_id) if company_id else None})
    row = r.first()
    return dict(row._mapping) if row else None


async def check(conn: AsyncConnection, *, tenant_id: Any, company_id: Any, task_id: Any | None, task_budget: Decimal | None,
                estimate_usd: float = 0.0) -> None:
    """Raise BudgetExhausted if the next activity (estimated cost) would exceed any hard cap."""
    est = Decimal(str(estimate_usd))
    if task_id is not None and task_budget is not None:
        spent = await task_spend(conn, task_id)
        if spent >= task_budget or (est > 0 and spent + est > task_budget):
            raise BudgetExhausted("task budget exhausted", {"scope": "task", "spent_usd": float(spent), "budget_usd": float(task_budget)})
    for scope_company in ((company_id,) if company_id else ()) + (None,):
        b = await get_budget(conn, tenant_id, scope_company)
        if b and b["hard_cap"]:
            spent = await month_spend(conn, tenant_id, scope_company)
            if spent + est >= Decimal(b["monthly_cap_usd"]):
                raise BudgetExhausted("monthly budget cap reached",
                                      {"scope": "company" if scope_company else "tenant", "spent_usd": float(spent),
                                       "cap_usd": float(b["monthly_cap_usd"])})


async def _maybe_alert(conn: AsyncConnection, tenant_id: Any, company_id: Any) -> None:
    for scope_company in ((company_id,) if company_id else ()) + (None,):
        b = await get_budget(conn, tenant_id, scope_company)
        if not b or not b["monthly_cap_usd"]:
            continue
        spent = await month_spend(conn, tenant_id, scope_company)
        pct = float(spent) / float(b["monthly_cap_usd"]) * 100
        for th in sorted(b["alert_thresholds"]):
            if pct >= th:
                res = await conn.execute(text(
                    "INSERT INTO budget_alerts (tenant_id, company_id, month, threshold) VALUES (:t,:c,:m,:th) "
                    "ON CONFLICT DO NOTHING RETURNING id"),
                    {"t": str(tenant_id), "c": str(scope_company) if scope_company else None, "m": month_start(), "th": th})
                if res.first():
                    await conn.execute(text(
                        "INSERT INTO notifications (tenant_id, company_id, kind, severity, title, body, link) "
                        "VALUES (:t,:c,'budget_alert',:sev,:title,:body,'/costs')"),
                        {"t": str(tenant_id), "c": str(scope_company) if scope_company else None,
                         "sev": "critical" if th >= 100 else "warning",
                         "title": f"Budget {th}% reached" + ("" if scope_company else " (all companies)"),
                         "body": f"Month-to-date spend ${float(spent):.2f} of ${float(b['monthly_cap_usd']):.2f}."})


def new_id() -> uuid.UUID:
    return uuid.uuid4()
