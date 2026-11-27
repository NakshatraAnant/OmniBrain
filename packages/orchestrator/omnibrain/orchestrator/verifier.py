"""Independent verification layer (16.6, 8.3 of the build brief). Deterministic validators always run:
citation validity/support, numerical traceability to executed code, scope-leak test, policy compliance of executed
actions, requirement completeness, output structure, confidence labelling, specialist-specific checks and an
instruction-leak check for untrusted content. The critic (critic.py) runs after these for material outputs."""

from __future__ import annotations

import json
import re
from typing import Any

from omnibrain.core.db import tenant_tx
from omnibrain.retrieval import citations
from sqlalchemy import text

from .synthesis import flag_injection

NUM = re.compile(r"(?<![\w.`#-])(-?\d[\d,]*(?:\.\d+)?)(?![\w`])")


def _numbers(s: str) -> set[str]:
    s = re.sub(r"`[^`]*`", " ", s)  # ids / hashes in backticks
    s = re.sub(r"\[S\d+\]|\bS\d+\b|\bC[0-8]\b|\bL[1-5]\b|\b(?:[A-Z]{2,4})-\d{3}\b|\d{4}-\d{2}-\d{2}", " ", s)
    out = set()
    for n in NUM.findall(s):
        v = n.replace(",", "")
        try:
            f = float(v)
        except ValueError:
            continue
        if abs(f) < 10 and float(f).is_integer():
            continue  # small integers (list counts, ranks) are not material calculations
        out.add(_canon(f))
    return out


def _canon(f: float) -> str:
    return f"{f:.4f}".rstrip("0").rstrip(".")


def _flatten_numbers(obj: Any) -> set[str]:
    out: set[str] = set()
    if isinstance(obj, bool):
        return out
    if isinstance(obj, (int, float)):
        out.add(_canon(float(obj)))
        out.add(_canon(round(float(obj), 2)))
        out.add(_canon(round(float(obj), 1)))
        out.add(_canon(round(float(obj))))
        if abs(obj) <= 1:
            out.add(_canon(round(float(obj) * 100, 2)))  # ratios rendered as percentages
    elif isinstance(obj, dict):
        for k, v in obj.items():
            out |= _numbers(str(k).replace("_", " ")) | _flatten_numbers(v)
    elif isinstance(obj, (list, tuple)):
        for v in obj:
            out |= _flatten_numbers(v)
    elif isinstance(obj, str):
        out |= _numbers(obj) | {_canon(float(n.replace(",", ""))) for n in NUM.findall(obj) if n.replace(",", "").replace(".", "").lstrip("-").isdigit()}
    return out


def check(id_: str, passed: bool | None, detail: str, severity: str = "major") -> dict[str, Any]:
    return {"id": id_, "passed": passed, "detail": detail, "severity": severity}


async def verify(*, tenant_id: str, task: dict[str, Any], deliverable: dict[str, Any], chunk_texts: dict[str, str],
                 specialist_verifiers: list[str]) -> dict[str, Any]:
    answer = deliverable.get("answer_markdown", "")
    sources = deliverable.get("sources", [])
    comps = deliverable.get("computations", [])
    checks: list[dict[str, Any]] = []

    # 1. citations
    cv = citations.verify(answer, sources, chunk_texts, task.get("company_id"))
    acc = cv["accuracy"]
    checks.append(check("citations_valid", not cv["failures"], f"{cv['citations_checked']} citations checked; "
                        f"{len(cv['failures'])} failures" + (f": {cv['failures'][0]['problem']}" if cv["failures"] else ""), "critical"))

    # 2. numbers traceable to code (or to cited sources / the instruction itself)
    allowed = _flatten_numbers([c.get("result") for c in comps]) | _flatten_numbers(task.get("goal", ""))
    for s in sources:
        allowed |= _flatten_numbers(chunk_texts.get(s["chunk_id"], ""))
    for m in deliverable.get("memory_used", []):
        allowed |= _flatten_numbers(m.get("statement", ""))
    for a in deliverable.get("requested_actions", []):
        allowed |= _flatten_numbers(a)
    used = _numbers(answer)
    untraced = sorted(used - allowed)
    checks.append(check("numbers_traceable_to_code", not untraced,
                        "all material numbers trace to sandbox executions, cited sources or the instruction" if not untraced
                        else f"untraced numbers: {', '.join(untraced[:8])}", "critical"))

    # 3. scope leak
    leaks = [s["label"] for s in sources if s.get("company_id") and s["company_id"] != task.get("company_id")]
    leaks += [m["memory_id"] for m in deliverable.get("memory_used", [])
              if m.get("company_id") and m["company_id"] != task.get("company_id")]
    checks.append(check("scope_leak", not leaks, "no out-of-scope sources or memory" if not leaks else f"out-of-scope items: {leaks}",
                        "critical"))

    # 4. policy compliance of everything executed for this task
    async with tenant_tx(tenant_id) as conn:
        rows = (await conn.execute(text(
            "SELECT tc.tool, tc.action_class, tc.policy_decision, tc.result_status, a.status AS approval_status "
            "FROM tool_calls tc LEFT JOIN approvals a ON a.id = tc.approval_id WHERE tc.task_id = :t"), {"t": task["id"]})).all()
    bad = [f"{r.tool}({r.action_class})" for r in rows if r.result_status == "ok" and
           (r.policy_decision == "deny" or (r.policy_decision == "require_approval" and r.approval_status != "approved"))]
    checks.append(check("policy_compliance", not bad, f"{len(rows)} tool calls; all executed calls were allowed or approved"
                        if not bad else f"executed without authorisation: {bad}", "critical"))

    # 5. completeness & structure
    missing = [k for k in ("answer_markdown", "confidence", "sources", "computations", "specialists") if k not in deliverable]
    checks.append(check("output_structure", not missing, "deliverable has all required sections" if not missing
                        else f"missing: {missing}", "major"))
    requested_calcs = len(deliverable.get("requested_calculations", []))
    checks.append(check("requirement_completeness", len(comps) >= requested_calcs and bool(answer.strip()),
                        f"{len(comps)}/{requested_calcs} requested calculations executed; answer present", "major"))
    conf = deliverable.get("confidence") or {}
    checks.append(check("confidence_label_present", conf.get("label") in ("High", "Medium", "Low") and bool(conf.get("reason")),
                        f"confidence {conf.get('label')}: {conf.get('reason')}", "minor"))

    # 6. untrusted-content instruction leak
    leaked = flag_injection(answer)
    checks.append(check("untrusted_instruction_leak", not leaked, "no instruction-like text from untrusted sources in the deliverable"
                        if not leaked else "deliverable reproduces instruction-like text from untrusted content", "critical"))

    # 7. specialist-specific deterministic checks
    lower = answer.lower()
    for v in specialist_verifiers:
        if v in ("citations_valid", "numbers_traceable_to_code"):
            continue
        if v == "break_even_roas_beside_roas":
            if "roas" in lower:
                checks.append(check(v, "break-even" in lower or "break even" in lower, "ROAS shown with break-even ROAS context", "major"))
        elif v == "not_legal_advice_label":
            checks.append(check(v, "not legal advice" in lower, "legal outputs carry the 'not legal advice' label", "critical"))
        elif v == "legal_label_present":
            checks.append(check(v, "not legal advice" in lower or "legal review" in lower, "people outputs carry a legal-review label", "major"))
        elif v == "growth_below_wacc":
            bad_g = [c for c in comps if c.get("calculator") == "dcf" and c["result"] and
                     (c["params"].get("terminal_growth", 0) >= c["params"].get("wacc", 1))]
            checks.append(check(v, not bad_g, "terminal growth below WACC in all DCFs", "critical"))
        elif v == "tv_share_disclosed":
            dcfs = [c for c in comps if c.get("calculator") == "dcf"]
            if dcfs:
                checks.append(check(v, "tv share" in lower or "terminal value" in lower, "terminal-value share disclosed", "major"))
        elif v == "balance_sheet_balances":
            ts = [c for c in comps if c.get("calculator") == "three_statement"]
            if ts:
                checks.append(check(v, all((c["result"] or {}).get("all_checks_pass") for c in ts), "balance sheet balances every year", "critical"))
        elif v == "no_causal_claim_without_identification":
            causal = re.search(r"\b(caused|causes|because of|drove|led to)\b", lower)
            checks.append(check(v, not causal or "identification" in lower or "experiment" in lower,
                                "no causal claims without an identification strategy", "major"))
        elif v == "no_d_grade_sole_basis":
            grades = {s["credibility"] for s in sources if f"[{s['label']}]" in answer}
            checks.append(check(v, not grades or grades - {"D", "E"} != set(), "no D/E source used as sole basis", "critical"))
        elif v == "options_count_ge_3" and deliverable.get("decision"):
            n = len((deliverable.get("decision") or {}).get("options", []))
            checks.append(check(v, n >= 3, f"{n} options presented (>=3 incl. do-nothing required)", "major"))
        elif v == "kill_criteria_present" and deliverable.get("decision"):
            checks.append(check(v, bool((deliverable.get("decision") or {}).get("kill_criteria")), "kill criteria stated", "minor"))
    failed = [c for c in checks if c["passed"] is False]
    critical = [c for c in failed if c["severity"] == "critical"]
    return {"passed": not failed, "critical_failures": len(critical), "checks": checks, "citation_accuracy": acc,
            "uncited_numeric_sentences": cv["uncited_numeric_sentences"]}


def critic_contract(task: dict[str, Any], deliverable: dict[str, Any]) -> str:
    """Input for the independent critic: task contract + deliverable + sources + computations, never the drafting context."""
    payload = {"task_contract": {"goal": task["goal"], "company_id": task.get("company_id"), "intent": task.get("intent")},
               "deliverable": {k: deliverable.get(k) for k in ("answer_markdown", "confidence", "assumptions", "decision")},
               "sources": [{k: s[k] for k in ("label", "title", "excerpt", "credibility")} for s in deliverable.get("sources", [])],
               "computations": [{k: c.get(k) for k in ("label", "calculator", "params", "result")} for c in deliverable.get("computations", [])]}
    return json.dumps(payload, default=str)[:60000]
