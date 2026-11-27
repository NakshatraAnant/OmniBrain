"""Typed policy engine (ADR-005, 14.8.1). Every tool call is evaluated here before execution — there is no other
path from the orchestrator to a connector. Decisions: allow | require_approval | deny, with rule ids and reasons.

Evaluation order (most restrictive wins except where a rule explicitly relaxes a class default within limits):
 1 tool enabled · 2 feature-flag class ceiling · 3 kill switch · 4 specialist permission matrix
 5 class default · 6 matched rules (allow_if/else may relax; always/then only tighten) · 7 task autonomy ceiling
 8 required fields · 9 daily write limits · 10 anomaly guard for scheduled tasks
"""

from __future__ import annotations

import ast
import operator
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

import yaml
from omnibrain.core.config import REPO_ROOT, get_settings

from .action_classes import permission, rank

_ORDER = {"allow": 0, "require_approval": 1, "deny": 2}


def stricter(a: str, b: str) -> str:
    return a if _ORDER[a] >= _ORDER[b] else b


@dataclass
class PolicyContext:
    tool: str
    action_class: str
    args: dict[str, Any]
    specialist_id: str
    tenant_id: str
    company_id: str | None
    task: dict[str, Any] = field(default_factory=dict)  # company_id, autonomy_max, origin, influenced_by_untrusted_content
    company: dict[str, Any] = field(default_factory=dict)  # monthly_ads_spent_inr, monthly_ads_cap_inr, preapproved_templates
    tool_enabled: bool = True
    channel: str | None = None
    kill_switch_active: bool = False
    writes_today: int = 0
    usual_volume: float | None = None
    planned_volume: float | None = None


@dataclass
class PolicyDecision:
    decision: str
    rule_ids: list[str]
    reasons: list[str]
    action_class: str
    approval_ttl_hours: int | None = None
    policy_version: int | None = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


# ---- safe condition evaluator -------------------------------------------------------------------------------
_BIN = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul, ast.Div: operator.truediv}
_CMP = {ast.Lt: operator.lt, ast.LtE: operator.le, ast.Gt: operator.gt, ast.GtE: operator.ge, ast.Eq: operator.eq,
        ast.NotEq: operator.ne, ast.In: lambda a, b: a in (b or []), ast.NotIn: lambda a, b: a not in (b or [])}


class _Missing:
    def __repr__(self) -> str:
        return "<missing>"


MISSING = _Missing()


def _eval(node: ast.AST, env: dict[str, Any]) -> Any:
    if isinstance(node, ast.Expression):
        return _eval(node.body, env)
    if isinstance(node, ast.Constant):
        return node.value
    if isinstance(node, ast.Name):
        return env.get(node.id, MISSING)
    if isinstance(node, ast.Attribute):
        base = _eval(node.value, env)
        return base.get(node.attr, MISSING) if isinstance(base, dict) else MISSING
    if isinstance(node, ast.BoolOp):
        vals = [_eval(v, env) for v in node.values]
        vals = [False if v is MISSING else v for v in vals]
        return all(vals) if isinstance(node.op, ast.And) else any(vals)
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.Not):
        v = _eval(node.operand, env)
        return not (False if v is MISSING else v)
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.USub):
        return -_eval(node.operand, env)
    if isinstance(node, ast.BinOp) and type(node.op) in _BIN:
        a, b = _eval(node.left, env), _eval(node.right, env)
        if a is MISSING or b is MISSING:
            return MISSING
        return _BIN[type(node.op)](a, b)
    if isinstance(node, ast.Compare):
        left = _eval(node.left, env)
        for op, comp in zip(node.ops, node.comparators, strict=True):
            right = _eval(comp, env)
            if left is MISSING or right is MISSING:
                return False  # unknown inputs never satisfy an allow condition (fail closed)
            if not _CMP[type(op)](left, right):
                return False
            left = right
        return True
    raise ValueError(f"unsupported expression element: {type(node).__name__}")


def condition(expr: str, env: dict[str, Any]) -> bool:
    v = _eval(ast.parse(expr, mode="eval"), env)
    return bool(v) and v is not MISSING


def _get(path: str, env: dict[str, Any]) -> Any:
    cur: Any = env
    for part in path.split("."):
        if not isinstance(cur, dict) or part not in cur:
            return MISSING
        cur = cur[part]
    return cur


# ---- engine -------------------------------------------------------------------------------------------------
class PolicyEngine:
    def __init__(self, doc: dict[str, Any] | None = None, version: int | None = None) -> None:
        self.doc = doc or load_default_policy()
        self.version = version or self.doc.get("version", 1)

    def _matches(self, match: dict[str, Any], ctx: PolicyContext) -> bool:
        if "tool" in match and match["tool"] != ctx.tool:
            return False
        if "action_class" in match and match["action_class"] != ctx.action_class:
            return False
        if "min_class" in match and rank(ctx.action_class) < rank(match["min_class"]):
            return False
        return not ("channel" in match and match["channel"] != ctx.channel)

    def evaluate(self, ctx: PolicyContext) -> PolicyDecision:
        rules: list[str] = []
        reasons: list[str] = []
        defaults = self.doc.get("defaults", {})
        ac = ctx.action_class
        ttl = defaults.get("approval_ttl_hours", {}).get(ac)

        def done(decision: str) -> PolicyDecision:
            return PolicyDecision(decision, rules, reasons, ac, ttl if decision == "require_approval" else None, self.version)

        if not ctx.tool_enabled:
            rules.append("tool-disabled")
            reasons.append(f"tool {ctx.tool} is disabled in the Tool Registry")
            return done("deny")
        ceiling = get_settings().max_enabled_action_class
        if rank(ac) > rank(ceiling):
            rules.append("feature-flag-ceiling")
            reasons.append(f"{ac} tools are disabled by feature flag (max enabled {ceiling})")
            return done("deny")
        if ctx.kill_switch_active and (rank(ac) >= 1 or ctx.task.get("origin") == "scheduled"):
            rules.append("kill-switch")
            reasons.append("kill switch active: autonomous execution paused")
            return done("deny")

        perm = permission(ctx.specialist_id, ac)
        if perm == "N":
            rules.append("permission-matrix")
            reasons.append(f"{ctx.specialist_id} is forbidden from {ac} actions (Table 204)")
            return done("deny")
        if perm == "D":
            rules.append("permission-matrix")
            reasons.append(f"{ctx.specialist_id} may only draft {ac} actions; execution is not permitted")
            return done("deny")

        decision = defaults.get("class_defaults", {}).get(ac, "require_approval")
        rules.append(f"class-default-{ac}")
        reasons.append(f"{ac} default: {decision}")
        if perm == "A" and decision == "allow":
            decision = "require_approval"
            rules.append("permission-matrix")
            reasons.append(f"{ctx.specialist_id} requires approval for {ac} (Table 204)")

        env = {"args": ctx.args, "company": ctx.company, "task": ctx.task, "tool": ctx.tool}
        floor = "allow"  # tightening from always/when rules; relaxing (allow_if) rules can never undo it
        for rule in self.doc.get("rules", []):
            if not self._matches(rule.get("match", {}), ctx):
                continue
            rid = rule["id"]
            if "always" in rule:
                floor = stricter(floor, rule["always"])
                rules.append(rid)
                reasons.append(rule.get("note") or f"rule {rid}: always {rule['always']}")
            if "when" in rule and all(condition(c, env) for c in rule["when"]):
                floor = stricter(floor, rule["then"])
                rules.append(rid)
                reasons.append(rule.get("description") or f"rule {rid} triggered")
            if "allow_if" in rule:
                ok = all(condition(c, env) for c in rule["allow_if"])
                outcome = "allow" if ok else rule.get("else", "require_approval")
                decision = outcome  # a limits rule replaces the class default for the tools it governs
                rules.append(rid)
                reasons.append(f"rule {rid}: {'within limits' if ok else 'limits exceeded or inputs unknown'} → {outcome}")
            for f in rule.get("require_fields", []):
                if _get(f, env) in (MISSING, None, ""):
                    rules.append(rid)
                    reasons.append(f"rule {rid}: required field {f} missing")
                    return done("deny")

        decision = stricter(decision, floor)
        task_max = ctx.task.get("autonomy_max")
        if task_max and rank(ac) > rank(task_max) and decision == "allow":
            decision = "require_approval"
            rules.append("task-autonomy-max")
            reasons.append(f"{ac} exceeds this task's autonomy ceiling {task_max}")

        limit = defaults.get("daily_write_limits", {}).get(ac)
        if limit is not None and ctx.writes_today >= limit:
            rules.append("daily-write-limit")
            reasons.append(f"daily {ac} write limit {limit} reached")
            return done("deny")

        mult = defaults.get("anomaly_multiplier", 3)
        if (ctx.task.get("origin") == "scheduled" and ctx.usual_volume and ctx.planned_volume
                and ctx.planned_volume > mult * ctx.usual_volume and decision == "allow"):
            decision = "require_approval"
            rules.append("anomaly-guard")
            reasons.append(f"scheduled action volume {ctx.planned_volume} exceeds {mult}x usual ({ctx.usual_volume})")

        return done(decision)


def load_default_policy(path: Path | None = None) -> dict[str, Any]:
    return yaml.safe_load((path or REPO_ROOT / "config" / "policies" / "default.yaml").read_text(encoding="utf-8"))
