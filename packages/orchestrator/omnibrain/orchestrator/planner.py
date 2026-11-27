"""Planning: a structured, checkpointed plan (planner-executor pattern, 13.1.1). Each step declares kind, owning
specialist, tool, arguments, dependencies and action class so the plan preview shows exactly what will need approval.

Live mode: the planning model returns a plan constrained to PLAN_SCHEMA; it is validated (tools must exist, be granted
to the specialist, args must match the tool contract) and falls back to the deterministic plan on any violation."""

from __future__ import annotations

from typing import Any

import jsonschema
from omnibrain.specialists import get as get_specialist
from omnibrain.tools import registry

from .interpret import Interpretation

PLAN_SCHEMA: dict[str, Any] = {
    "type": "object",
    "required": ["summary", "steps"],
    "additionalProperties": False,
    "properties": {
        "summary": {"type": "string"},
        "steps": {"type": "array", "minItems": 1, "maxItems": 20, "items": {
            "type": "object", "additionalProperties": False,
            "required": ["id", "kind", "specialist", "purpose", "depends_on"],
            "properties": {
                "id": {"type": "string"}, "kind": {"enum": ["retrieve", "memory", "tool", "compute", "draft", "verify"]},
                "specialist": {"type": "string"}, "tool": {"type": "string"}, "args": {"type": "object"},
                "purpose": {"type": "string"}, "depends_on": {"type": "array", "items": {"type": "string"}},
            }}},
    },
}


def heuristic_plan(goal: str, it: Interpretation) -> dict[str, Any]:
    steps: list[dict[str, Any]] = []
    owner = it.owner
    steps.append({"id": "s1", "kind": "memory", "specialist": "orchestrator", "tool": "memory.read",
                  "args": {"query": goal[:500], "k": 8}, "purpose": "Load scoped memory (user, company, project)", "depends_on": []})
    k = 10 if it.intent in ("research", "question") else 8
    steps.append({"id": "s2", "kind": "retrieve", "specialist": owner, "tool": "knowledge.search",
                  "args": {"query": goal[:500], "k": k}, "purpose": "Retrieve cited evidence from the knowledge library", "depends_on": []})
    n = 3
    for q in it.research_questions[1:4] if len(it.research_questions) >= 3 else []:
        steps.append({"id": f"s{n}", "kind": "retrieve", "specialist": "research", "tool": "knowledge.search",
                      "args": {"query": q[:500], "k": 5}, "purpose": f"Parallel research worker: {q[:80]}", "depends_on": []})
        n += 1
    if it.intent == "research" or "web" in goal.lower() or "latest" in goal.lower():
        steps.append({"id": f"s{n}", "kind": "tool", "specialist": "research", "tool": "web_research", "args": {"query": goal[:300]},
                      "purpose": "Find external sources (untrusted data)", "depends_on": []})
        n += 1
    for c in it.calcs:
        steps.append({"id": f"s{n}", "kind": "compute", "specialist": owner, "tool": "compute.calculator",
                      "args": {"calculator": c.calculator, "params": c.params}, "purpose": f"{c.label} computed in the sandbox",
                      "depends_on": []})
        n += 1
    draft_deps = [s["id"] for s in steps]
    for a in it.actions:
        steps.append({"id": f"s{n}", "kind": "tool", "specialist": a.specialist, "tool": a.tool, "args": a.args, "purpose": a.summary,
                      "depends_on": draft_deps[:2]})
        draft_deps.append(f"s{n}")
        n += 1
    steps.append({"id": f"s{n}", "kind": "draft", "specialist": owner, "purpose": "Synthesise the deliverable with citations, "
                  "computations, assumptions and confidence", "depends_on": draft_deps})
    steps.append({"id": f"s{n + 1}", "kind": "verify", "specialist": "critic", "purpose": "Deterministic verification + independent critic",
                  "depends_on": [f"s{n}"]})
    return {"summary": f"{it.intent.title()} task owned by {owner}" + (f" with {', '.join(it.contributors)}" if it.contributors else ""),
            "steps": steps, "planner": "deterministic"}


def annotate(plan: dict[str, Any]) -> dict[str, Any]:
    """Attach action class / reversibility from the tool registry (the plan preview's governance view)."""
    for s in plan["steps"]:
        t = registry.get(s.get("tool", "")) if s.get("tool") else None
        s["action_class"] = t.action_class if t else ("C0" if s["kind"] in ("retrieve", "memory", "verify", "draft") else "C0")
        s["reversibility"] = t.reversibility if t else "n/a"
        s["needs_approval_by_default"] = s["action_class"] >= "C3"
    return plan


def validate_plan(plan: dict[str, Any]) -> list[str]:
    errs: list[str] = []
    try:
        jsonschema.validate(plan, PLAN_SCHEMA | {"additionalProperties": True})
    except jsonschema.ValidationError as e:
        return [f"schema: {e.message}"]
    ids = {s["id"] for s in plan["steps"]}
    for s in plan["steps"]:
        for d in s["depends_on"]:
            if d not in ids:
                errs.append(f"{s['id']} depends on unknown step {d}")
        if s.get("tool"):
            t = registry.get(s["tool"])
            if t is None:
                errs.append(f"{s['id']}: unknown tool {s['tool']}")
                continue
            if s["specialist"] not in ("orchestrator", "critic"):
                try:
                    sp = get_specialist(s["specialist"])
                except KeyError:
                    errs.append(f"{s['id']}: unknown specialist {s['specialist']}")
                    continue
                if s["tool"] not in sp.tools and not t.test_only:
                    errs.append(f"{s['id']}: tool {s['tool']} not granted to {s['specialist']}")
            try:
                t.validate_input(s.get("args", {}))
            except Exception as e:  # noqa: BLE001 - collected as a plan validation error
                errs.append(f"{s['id']}: {e}")
    # cycle check
    seen: set[str] = set()
    order = toposort(plan["steps"])
    if len(order) != len(plan["steps"]):
        errs.append("plan has a dependency cycle")
    seen.update(order)
    return errs


def toposort(steps: list[dict[str, Any]]) -> list[str]:
    deps = {s["id"]: set(s.get("depends_on", [])) for s in steps}
    out: list[str] = []
    ready = [s["id"] for s in steps if not deps[s["id"]]]
    while ready:
        n = ready.pop(0)
        out.append(n)
        for s in steps:
            if n in deps[s["id"]]:
                deps[s["id"]].discard(n)
                if not deps[s["id"]] and s["id"] not in out and s["id"] not in ready:
                    ready.append(s["id"])
    return out


def waves(steps: list[dict[str, Any]]) -> list[list[dict[str, Any]]]:
    """Group steps into dependency waves; steps in a wave are independent and may run in parallel."""
    by_id = {s["id"]: s for s in steps}
    done: set[str] = set()
    remaining = [s["id"] for s in steps]
    out = []
    while remaining:
        wave = [i for i in remaining if set(by_id[i].get("depends_on", [])) <= done]
        if not wave:
            raise ValueError("cycle in plan")
        out.append([by_id[i] for i in wave])
        done |= set(wave)
        remaining = [i for i in remaining if i not in done]
    return out
