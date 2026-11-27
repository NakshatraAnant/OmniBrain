"""Evidence-backed specialist competency levels (16.2). A specialist is 'verified' only when every suite it owns has a
completed, passing run on its CURRENT config hash, with no blocked cases, reaching its minimum level. A YAML config
existing is never evidence. Status values: verified | re-verification required | failing | unverified."""

from __future__ import annotations

from typing import Any

from omnibrain.core.db import tenant_tx
from omnibrain.specialists import load_all
from sqlalchemy import text

LEVELS = ["L1", "L2", "L3", "L4", "L5"]


async def compute_levels(tenant_id: str) -> dict[str, dict[str, Any]]:
    from .suites import SUITES, _specialist_cases

    async with tenant_tx(tenant_id) as conn:
        rows = (await conn.execute(text(
            "SELECT DISTINCT ON (suite) suite, id, config_hash, suite_passed, passed, failed, blocked, total, model_route, model_mode, ended_at "
            "FROM eval_runs WHERE status = 'completed' AND specialist_id IS NOT NULL ORDER BY suite, started_at DESC"))).all()
        case_rows = (await conn.execute(text(
            "SELECT r.suite, e.case_id, e.status FROM eval_results e JOIN eval_runs r ON r.id = e.run_id WHERE r.id = ANY(CAST(:ids AS uuid[]))"),
            {"ids": [str(r.id) for r in rows]})).all()
    latest = {r.suite: r for r in rows}
    case_status = {(r.suite, r.case_id): r.status for r in case_rows}
    out: dict[str, dict[str, Any]] = {}
    for sid, sp in load_all().items():
        suites = [s for s in SUITES.values() if s.specialist == sid]
        if not suites:
            out[sid] = {"status": "unverified", "evidence_level": None, "reason": "no evaluation suite defined"}
            continue
        missing, stale, failing, blocked_suites = [], [], [], []
        passed_levels: set[str] = set()
        for s in suites:
            r = latest.get(s.id)
            if r is None:
                missing.append(s.id)
                continue
            if r.config_hash and r.config_hash != sp.config_hash:
                stale.append(s.id)
            if r.failed:
                failing.append(s.id)
            if r.blocked:
                blocked_suites.append(s.id)
            for c in _specialist_cases(s.id)() if s.kind == "specialist" else []:
                if case_status.get((s.id, c["id"])) == "passed":
                    passed_levels.add(c.get("level", "L1"))
            if s.kind == "critic" and r.passed:
                passed_levels.add("L2")
        evidence = max(passed_levels, key=LEVELS.index) if passed_levels else None
        need = sp.config["min_level_for_autonomous_output"]
        if failing:
            status, reason = "failing", f"failing suites on latest run: {', '.join(failing)}"
        elif stale:
            status, reason = "re-verification required", f"config changed since last evidence: {', '.join(stale)}"
        elif missing:
            status, reason = "unverified", f"suites never run: {', '.join(missing)}"
        elif blocked_suites or evidence is None or LEVELS.index(evidence) < LEVELS.index(need):
            status = "unverified"
            reason = (f"blocked cases (need live model / judge / answer keys) in {', '.join(blocked_suites)}" if blocked_suites
                      else f"evidence level {evidence or 'none'} below required {need}")
        else:
            status, reason = "verified", f"all suites passed on config {sp.config_hash}"
        out[sid] = {"status": status, "evidence_level": evidence, "required_level": need, "reason": reason,
                    "suites": {s.id: ({"passed": bool(latest[s.id].suite_passed), "run_id": str(latest[s.id].id), "blocked": latest[s.id].blocked,
                                       "failed": latest[s.id].failed, "model_route": latest[s.id].model_route,
                                       "at": latest[s.id].ended_at.isoformat() if latest[s.id].ended_at else None}
                                      if s.id in latest else None) for s in suites}}
    return out
