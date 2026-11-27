"""Decision records (14.4.5, C.7) and the prediction ledger with calibration (CAL-001: 80% intervals should contain
70–90% of outcomes; Brier score for probabilistic predictions). All arithmetic here is plain deterministic code
over stored values (no model involvement)."""

from __future__ import annotations

from datetime import date
from typing import Any

from omnibrain.core import audit
from omnibrain.core.db import jdump, tenant_tx
from omnibrain.core.errors import NotFound, ValidationFailed
from sqlalchemy import text

STATUSES = ("proposed", "approved", "executed", "reviewed", "reversed")


async def create(*, tenant_id: str, user_id: str | None, company_id: str | None, project_id: str | None, title: str,
                 context: str | None = None, alternatives: list[Any] | None = None, assumptions: list[Any] | None = None,
                 evidence_refs: list[Any] | None = None, expected_outcomes: list[dict[str, Any]] | None = None,
                 confidence: str | None = None, confidence_reason: str | None = None, uncertainty_type: str | None = None,
                 evidence_grade: str | None = None, reversibility: str | None = None, what_would_change: str | None = None,
                 review_dates: list[date] | None = None, task_id: str | None = None, status: str = "proposed") -> dict[str, Any]:
    if status not in STATUSES:
        raise ValidationFailed("invalid status")
    async with tenant_tx(tenant_id) as conn:
        row = (await conn.execute(text(
            "INSERT INTO decisions (tenant_id, company_id, project_id, title, decided_by, context, alternatives, assumptions, evidence_refs, "
            "expected_outcomes, confidence, confidence_reason, uncertainty_type, evidence_grade, reversibility, what_would_change, status, "
            "review_dates, created_by_task, decided_at) VALUES (:t,:c,:p,:title,:u,:ctx,CAST(:alt AS jsonb),CAST(:as AS jsonb),"
            "CAST(:ev AS jsonb),CAST(:eo AS jsonb),:conf,:cr,:ut,:eg,:rev,:wwc,:st,:rd,:task, CASE WHEN :st = 'approved' THEN now() END) RETURNING id"),
            {"t": tenant_id, "c": company_id, "p": project_id, "title": title, "u": user_id, "ctx": context,
             "alt": jdump(alternatives or []), "as": jdump(assumptions or []), "ev": jdump(evidence_refs or []),
             "eo": jdump(expected_outcomes or []), "conf": confidence, "cr": confidence_reason, "ut": uncertainty_type,
             "eg": evidence_grade, "rev": reversibility, "wwc": what_would_change, "st": status, "rd": review_dates or [],
             "task": task_id})).first()
        did = str(row.id)
        for eo in expected_outcomes or []:
            if all(k in eo for k in ("metric", "value", "low", "high", "horizon_date")):
                await conn.execute(text(
                    "INSERT INTO predictions (tenant_id, company_id, decision_id, metric, value, low, high, interval_level, probability, horizon_date) "
                    "VALUES (:t,:c,:d,:m,:v,:lo,:hi,:il,:pr,:hd)"),
                    {"t": tenant_id, "c": company_id, "d": did, "m": eo["metric"], "v": eo["value"], "lo": eo["low"], "hi": eo["high"],
                     "il": eo.get("interval_level", 0.8), "pr": eo.get("probability"), "hd": eo["horizon_date"]})
        await audit.append(conn, tenant_id, f"user:{user_id}" if user_id else "system:orchestrator", "decision.recorded",
                           f"decision:{did}", {"status": status, "company_id": company_id, "task_id": task_id})
    return {"decision_id": did}


async def set_status(*, tenant_id: str, user_id: str, decision_id: str, status: str, lessons: str | None = None,
                     actual_outcomes: list[Any] | None = None) -> None:
    if status not in STATUSES:
        raise ValidationFailed("invalid status")
    async with tenant_tx(tenant_id) as conn:
        n = (await conn.execute(text(
            "UPDATE decisions SET status = :s, lessons = coalesce(:l, lessons), actual_outcomes = coalesce(CAST(:a AS jsonb), actual_outcomes), "
            "decided_at = CASE WHEN :s = 'approved' AND decided_at IS NULL THEN now() ELSE decided_at END, updated_at = now() WHERE id = :i"),
            {"s": status, "l": lessons, "a": jdump(actual_outcomes) if actual_outcomes is not None else None, "i": decision_id})).rowcount
        if not n:
            raise NotFound("decision not found")
        await audit.append(conn, tenant_id, f"user:{user_id}", f"decision.{status}", f"decision:{decision_id}", {})


async def resolve_prediction(*, tenant_id: str, user_id: str, prediction_id: str, actual: float) -> dict[str, Any]:
    async with tenant_tx(tenant_id) as conn:
        p = (await conn.execute(text("SELECT * FROM predictions WHERE id = :i"), {"i": prediction_id})).first()
        if p is None:
            raise NotFound("prediction not found")
        err = float(actual) - float(p.value)
        inside = float(p.low) <= float(actual) <= float(p.high)
        await conn.execute(text("UPDATE predictions SET actual = :a, error = :e, in_interval = :ii, status = 'resolved', resolved_at = now() "
                                "WHERE id = :i"), {"a": actual, "e": err, "ii": inside, "i": prediction_id})
        await audit.append(conn, tenant_id, f"user:{user_id}", "prediction.resolved", f"prediction:{prediction_id}",
                           {"actual": actual, "error": err, "in_interval": inside})
    return {"prediction_id": prediction_id, "error": err, "in_interval": inside}


def calibration(rows: list[dict[str, Any]]) -> dict[str, Any]:
    """Interval coverage by nominal level and Brier score for probabilistic predictions (CAL-001)."""
    resolved = [r for r in rows if r.get("actual") is not None]
    by_level: dict[str, dict[str, Any]] = {}
    for r in resolved:
        lvl = f"{float(r['interval_level']):.2f}"
        b = by_level.setdefault(lvl, {"n": 0, "inside": 0})
        b["n"] += 1
        b["inside"] += 1 if r.get("in_interval") else 0
    for b in by_level.values():
        b["coverage"] = round(b["inside"] / b["n"], 4) if b["n"] else None
    probs = [r for r in resolved if r.get("probability") is not None]
    brier = (sum((float(r["probability"]) - (1.0 if r.get("in_interval") else 0.0)) ** 2 for r in probs) / len(probs)) if probs else None
    c80 = by_level.get("0.80", {}).get("coverage")
    return {"resolved": len(resolved), "open": len(rows) - len(resolved), "coverage_by_level": by_level,
            "brier": round(brier, 4) if brier is not None else None,
            "cal001_pass": (0.70 <= c80 <= 0.90) if c80 is not None and by_level["0.80"]["n"] >= 10 else None,
            "note": "CAL-001 requires >= 10 resolved 80% intervals before a verdict"}
