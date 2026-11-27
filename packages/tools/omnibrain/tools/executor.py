"""Governed tool execution: typed contract → policy engine → (approval) → budget → idempotency ledger → execute
with timeout → output validation → untrusted labelling → record (tool_calls, cost_events, audit).

This is the ONLY code path that invokes a tool implementation (STRIDE: "Bypass → no direct tool access outside engine")."""

from __future__ import annotations

import asyncio
import hashlib
import json
import time
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any

from omnibrain.core import audit
from omnibrain.core.db import jdump, tenant_tx
from omnibrain.core.errors import BudgetExhausted, ExternalDependencyMissing, OmnibrainError, ValidationFailed
from omnibrain.observability import cost
from omnibrain.observability.redaction import redact
from omnibrain.observability.tracing import span
from omnibrain.policy.engine import PolicyContext, PolicyDecision
from omnibrain.policy.store import active_policy, kill_switch_active, writes_today
from sqlalchemy import text

from . import registry
from .contracts import ToolContext, ToolContract


@dataclass
class ToolOutcome:
    status: str  # ok | denied | approval_required | error | not_connected | budget_exhausted
    tool: str
    action_class: str
    result: dict[str, Any] | None = None
    decision: PolicyDecision | None = None
    error: str | None = None
    untrusted: bool = False
    mode: str = "live"
    tool_call_id: str | None = None
    args_hash: str = ""
    latency_ms: int = 0
    replayed: bool = False
    meta: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {"status": self.status, "tool": self.tool, "action_class": self.action_class, "result": self.result,
                "decision": self.decision.to_dict() if self.decision else None, "error": self.error, "untrusted": self.untrusted,
                "mode": self.mode, "tool_call_id": self.tool_call_id, "args_hash": self.args_hash, "latency_ms": self.latency_ms,
                "replayed": self.replayed, "meta": self.meta}


def args_hash(args: dict[str, Any]) -> str:
    return hashlib.sha256(json.dumps(args, sort_keys=True, default=str).encode()).hexdigest()


async def _company_facts(conn: Any, company_id: str | None) -> dict[str, Any]:
    if not company_id:
        return {}
    row = (await conn.execute(text("SELECT settings FROM companies WHERE id = :c"), {"c": company_id})).first()
    s = dict(row.settings or {}) if row else {}
    spent = (await conn.execute(text(
        "SELECT coalesce(sum((data->>'daily_budget_inr')::numeric), 0) FROM connector_mock_objects "
        "WHERE company_id = :c AND object_type = 'campaign' AND status = 'ACTIVE'"), {"c": company_id})).scalar_one()
    return {"monthly_ads_cap_inr": s.get("monthly_ads_cap_inr"), "monthly_ads_spent_inr": float(spent) * 30,
            "preapproved_templates": s.get("preapproved_templates", [])}


async def evaluate(tool: ToolContract, args: dict[str, Any], ctx: ToolContext, task: dict[str, Any]) -> PolicyDecision:
    async with tenant_tx(ctx.tenant_id) as conn:
        engine = await active_policy(conn, ctx.tenant_id, ctx.company_id)
        enabled_row = (await conn.execute(text("SELECT enabled FROM tool_settings WHERE tenant_id = :t AND tool = :n"),
                                          {"t": ctx.tenant_id, "n": tool.name})).first()
        enabled = tool.implemented and (enabled_row.enabled if enabled_row else True)
        ks = await kill_switch_active(conn, ctx.tenant_id, ctx.company_id)
        wt = await writes_today(conn, ctx.tenant_id, ctx.company_id, tool.action_class)
        company = await _company_facts(conn, ctx.company_id)
    pctx = PolicyContext(tool=tool.name, action_class=tool.action_class, args=args, specialist_id=ctx.specialist_id,
                         tenant_id=ctx.tenant_id, company_id=ctx.company_id, task=task, company=company, tool_enabled=enabled,
                         channel=tool.channel, kill_switch_active=ks, writes_today=wt,
                         usual_volume=task.get("usual_volume"), planned_volume=args.get("recipients_count") or args.get("count"))
    return engine.evaluate(pctx)


async def invoke(tool_name: str, args: dict[str, Any], ctx: ToolContext, *, task: dict[str, Any] | None = None,
                 approval: dict[str, Any] | None = None, task_budget: Decimal | None = None) -> ToolOutcome:
    tool = registry.get(tool_name)
    task = task or {}
    if tool is None:
        return ToolOutcome("error", tool_name, "C0", error=f"unknown tool {tool_name}")
    ah = args_hash(args)
    async with span(f"tool {tool.name}", "tool", tenant_id=ctx.tenant_id, company_id=ctx.company_id, task_id=ctx.task_id,
                    **{"tool.name": tool.name, "tool.action_class": tool.action_class}) as sp:
        try:
            tool.validate_input(args)
        except ValidationFailed as e:
            await _record(ctx, tool, args, ah, "deny", ["schema-validation"], [e.message], None, "invalid_arguments", None, 0, e.message)
            return ToolOutcome("error", tool.name, tool.action_class, error=e.message, args_hash=ah)
        decision = await evaluate(tool, args, ctx, task)
        granted = task.get("granted_tools")
        if granted is not None and tool.name not in granted and not tool.test_only and decision.decision != "deny":
            decision = PolicyDecision("deny", [*decision.rule_ids, "tool-not-granted"],
                                      [*decision.reasons, f"{tool.name} is not in {ctx.specialist_id}'s tool grants"],
                                      tool.action_class, None, decision.policy_version)
        sp.set(**{"policy.decision": decision.decision, "policy.rules": ",".join(decision.rule_ids)})
        approved = False
        if decision.decision == "require_approval" and approval is not None:
            # The approval must be for exactly these arguments (or an owner modification of them).
            if approval.get("status") == "approved" and approval.get("args_hash") in (ah, None):
                approved = True
            else:
                decision.reasons.append("approval missing, rejected or bound to different arguments")
        if decision.decision == "deny" or (decision.decision == "require_approval" and not approved):
            if decision.decision == "require_approval" and approval is not None and approval.get("status") != "approved":
                status = "denied"
            else:
                status = "denied" if decision.decision == "deny" else "approval_required"
            tc = await _record(ctx, tool, args, ah, decision.decision, decision.rule_ids, decision.reasons,
                               approval.get("id") if approval else None, status, None, 0, None)
            return ToolOutcome(status, tool.name, tool.action_class, decision=decision, tool_call_id=tc, args_hash=ah)

        if tool.cost_usd_per_call:
            try:
                async with tenant_tx(ctx.tenant_id) as conn:
                    await cost.check(conn, tenant_id=ctx.tenant_id, company_id=ctx.company_id, task_id=ctx.task_id,
                                     task_budget=task_budget, estimate_usd=tool.cost_usd_per_call)
            except BudgetExhausted as e:
                await _record(ctx, tool, args, ah, "deny", ["budget"], [e.message], None, "budget_exhausted", None, 0, e.message)
                return ToolOutcome("budget_exhausted", tool.name, tool.action_class, decision=decision, error=e.message, args_hash=ah)

        side_effect = tool.action_class != "C0"
        if side_effect:
            async with tenant_tx(ctx.tenant_id) as conn:
                prior = (await conn.execute(text("SELECT result FROM side_effect_ledger WHERE idempotency_key = :k"),
                                            {"k": ctx.idempotency_key})).first()
            if prior is not None:
                return ToolOutcome("ok", tool.name, tool.action_class, result=prior.result, decision=decision, replayed=True,
                                   args_hash=ah, mode=prior.result.get("_mode", "live"))
        if await _rate_limited(ctx, tool):
            await _record(ctx, tool, args, ah, "deny", ["rate-limit"], [f"{tool.rate_limit_per_min}/min exceeded"], None,
                          "rate_limited", None, 0, None)
            return ToolOutcome("error", tool.name, tool.action_class, error="rate limit exceeded", args_hash=ah)

        t0 = time.monotonic()
        try:
            if tool.impl is None:
                raise ExternalDependencyMissing(f"{tool.name} has no implementation in this release")
            result = await asyncio.wait_for(tool.impl(ctx, args), timeout=tool.timeout_s)
            status, err = "ok", None
        except ExternalDependencyMissing as e:
            result, status, err = None, "not_connected", e.message
        except TimeoutError:
            result, status, err = None, "error", f"timeout after {tool.timeout_s}s"
        except OmnibrainError as e:
            result, status, err = None, "error", e.message
        except Exception as e:  # noqa: BLE001 - mapped to tool error, recorded with class name
            result, status, err = None, "error", f"{type(e).__name__}: {e}"
        latency = int((time.monotonic() - t0) * 1000)
        mode = (result or {}).get("_mode", "live") if result else "live"
        if result is not None:
            problems = tool.validate_output({k: v for k, v in result.items() if not k.startswith("_")})
            if problems:
                result["_output_schema_warnings"] = problems
        if result is not None and tool.untrusted_output:
            result = {**result, "_untrusted": True}
        tc = await _record(ctx, tool, args, ah, decision.decision, decision.rule_ids, decision.reasons,
                           approval.get("id") if approval else None, status, result, latency, err, mode=mode)
        if status == "ok" and side_effect:
            async with tenant_tx(ctx.tenant_id) as conn:
                await conn.execute(text(
                    "INSERT INTO side_effect_ledger (idempotency_key, tenant_id, company_id, tool, result, external_ref) "
                    "VALUES (:k, :t, :c, :tool, CAST(:r AS jsonb), :x) ON CONFLICT (idempotency_key) DO NOTHING"),
                    {"k": ctx.idempotency_key, "t": ctx.tenant_id, "c": ctx.company_id, "tool": tool.name,
                     "r": jdump({**(result or {}), "_mode": mode}), "x": (result or {}).get("external_id")})
        if tool.cost_usd_per_call and status == "ok":
            async with tenant_tx(ctx.tenant_id) as conn:
                await cost.record(conn, tenant_id=ctx.tenant_id, company_id=ctx.company_id, task_id=ctx.task_id,
                                  specialist_id=ctx.specialist_id, kind="search" if "search" in tool.name else "tool",
                                  tool=tool.name, units=1, usd=tool.cost_usd_per_call, simulated=mode == "mock")
        sp.set(**{"tool.status": status, "tool.mode": mode, "tool.latency_ms": latency})
        return ToolOutcome(status, tool.name, tool.action_class, result=result, decision=decision, error=err,
                           untrusted=tool.untrusted_output, mode=mode, tool_call_id=tc, args_hash=ah, latency_ms=latency)


async def _rate_limited(ctx: ToolContext, tool: ToolContract) -> bool:
    async with tenant_tx(ctx.tenant_id) as conn:
        n = (await conn.execute(text(
            "SELECT count(*) FROM tool_calls WHERE tenant_id = :t AND tool = :n AND company_id IS NOT DISTINCT FROM :c "
            "AND created_at > now() - interval '1 minute' AND result_status = 'ok'"),
            {"t": ctx.tenant_id, "n": tool.name, "c": ctx.company_id})).scalar_one()
    return int(n) >= tool.rate_limit_per_min


async def _record(ctx: ToolContext, tool: ToolContract, args: dict[str, Any], ah: str, decision: str, rule_ids: list[str],
                  reasons: list[str], approval_id: str | None, status: str, result: dict[str, Any] | None, latency: int,
                  error: str | None, mode: str = "live") -> str:
    key = ctx.idempotency_key if status in ("ok", "not_connected", "error") else f"{ctx.idempotency_key}#{status}#{time.time_ns()}"
    rh = hashlib.sha256(jdump(result).encode()).hexdigest() if result is not None else None
    async with tenant_tx(ctx.tenant_id) as conn:
        row = (await conn.execute(text(
            "INSERT INTO tool_calls (tenant_id, company_id, task_id, step_id, tool, tool_version, specialist_id, action_class, args_hash, "
            "args_redacted, policy_decision, policy_rule_ids, policy_reasons, approval_id, idempotency_key, result_status, result_hash, "
            "untrusted_output, mode, latency_ms, error) VALUES (:t,:c,:task,:step,:tool,:v,:s,:ac,:ah,CAST(:args AS jsonb),:pd,:rules,"
            ":reasons,:ap,:k,:rs,:rh,:u,:mode,:lat,:err) "
            "ON CONFLICT (idempotency_key) DO UPDATE SET result_status = EXCLUDED.result_status, result_hash = EXCLUDED.result_hash, "
            "latency_ms = EXCLUDED.latency_ms, error = EXCLUDED.error RETURNING id"),
            {"t": ctx.tenant_id, "c": ctx.company_id, "task": ctx.task_id, "step": ctx.step_id, "tool": tool.name, "v": tool.version,
             "s": ctx.specialist_id, "ac": tool.action_class, "ah": ah, "args": jdump(redact(args)), "pd": decision,
             "rules": rule_ids, "reasons": reasons, "ap": approval_id, "k": key, "rs": status, "rh": rh, "u": tool.untrusted_output,
             "mode": "simulation" if ctx.dry_run else ("mock" if mode == "mock" else "live"), "lat": latency, "err": error})).first()
        details: dict[str, Any] = {"tool": tool.name, "action_class": tool.action_class, "decision": decision, "status": status,
                                   "args_hash": ah, "result_hash": rh, "rules": rule_ids, "task_id": ctx.task_id, "mode": mode}
        if tool.audit == "full" or tool.action_class >= "C3":
            details["args"] = redact(args)
            details["result"] = redact(result) if result else None
        await audit.append(conn, ctx.tenant_id, f"specialist:{ctx.specialist_id}", f"tool.{status}", f"tool:{tool.name}", details)
    return str(row.id)
