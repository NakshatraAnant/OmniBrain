"""Independent critic (critic.v2). It never sees the drafting conversation: only the task contract, the deliverable,
its sources and computations (16.6). Live mode routes to a different model family from the drafter where configured.
Mock mode runs the deterministic part of the critic checklist: recomputation of every sandbox calculation (results must
match exactly) and source-grade checks. The mock critic is labelled as such and is not counted as an independent model."""

from __future__ import annotations

from typing import Any

from omnibrain.tools import calculators
from omnibrain.tools.sandbox_client import run_code

CRITIC_SCHEMA = {
    "type": "object", "additionalProperties": False, "required": ["pass", "issues"],
    "properties": {"pass": {"type": "boolean"}, "issues": {"type": "array", "items": {
        "type": "object", "additionalProperties": False, "required": ["severity", "location", "issue", "fix"],
        "properties": {"severity": {"enum": ["critical", "major", "minor"]}, "location": {"type": "string"},
                       "issue": {"type": "string"}, "fix": {"type": "string"}}}}},
}


async def deterministic_review(deliverable: dict[str, Any]) -> dict[str, Any]:
    issues: list[dict[str, Any]] = []
    for c in deliverable.get("computations", []):
        if c.get("calculator") in calculators.CALCULATORS:
            code = calculators.build(c["calculator"], c.get("params", {}))
            r = await run_code(code, timeout_s=30)
            if not r["ok"] or r["result"] != c.get("result"):
                issues.append({"severity": "critical", "location": c["label"], "issue": "recomputation does not reproduce the reported result",
                               "fix": "re-run the calculation and update the deliverable"})
    srcs = deliverable.get("sources", [])
    cited = [s for s in srcs if f"[{s['label']}]" in deliverable.get("answer_markdown", "")]
    if cited and all(s["credibility"] in ("D", "E") for s in cited):
        issues.append({"severity": "major", "location": "sources", "issue": "all cited sources are grade D/E",
                       "fix": "find A/B sources or label the claim as low confidence"})
    if any(s.get("freshness") == "stale" for s in cited):
        issues.append({"severity": "minor", "location": "sources", "issue": "a cited source is past its freshness TTL",
                       "fix": "refresh the source or show its 'as of' date"})
    return {"pass": not any(i["severity"] in ("critical", "major") for i in issues), "issues": issues,
            "mode": "deterministic (mock critic: recomputation + source checks; not an independent model)",
            "recomputed": len(deliverable.get("computations", []))}
