"""Memory candidate extraction at task end (not every message). Deterministic patterns always run; in live mode an
LLM extraction (structured output) adds candidates. All extracted items are 'candidate'/'tentative' until the owner
confirms them in the Memory Centre — except explicit "remember …" instructions from the owner (user_stated)."""

from __future__ import annotations

import re
from typing import Any

PATTERNS: list[tuple[re.Pattern[str], str, str]] = [
    (re.compile(r"\b(?:please\s+)?remember(?:\s+that)?\s+(?P<s>[^.?!\n]{6,300})", re.I), "fact", "likely"),
    (re.compile(r"\b(?:note that|for the record,?)\s+(?P<s>[^.?!\n]{6,300})", re.I), "fact", "tentative"),
    (re.compile(r"\b(?P<s>(?:our|the)\s+[\w\s-]{2,40}?\s+(?:margin|cac|aov|roas|churn|nrr|runway|lead time|cut-?off|target)\s+(?:is|are|was)\s+[^.?!\n]{1,80})", re.I),
     "metric", "tentative"),
    (re.compile(r"\b(?P<s>I\s+(?:prefer|always|never|want)\s+[^.?!\n]{4,200})", re.I), "preference", "likely"),
]


def extract(text: str, *, owner_instruction: bool) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    seen: set[str] = set()
    for pat, kind, conf in PATTERNS:
        for m in pat.finditer(text):
            s = m.group("s").strip().rstrip(",;:")
            s = s[0].upper() + s[1:] if s else s
            key = s.lower()
            if len(s) < 6 or key in seen:
                continue
            seen.add(key)
            explicit = owner_instruction and pat is PATTERNS[0][0]
            out.append({"statement": s, "kind": kind, "confidence": "likely" if explicit else conf,
                        "scope_hint": "user" if kind == "preference" else "company", "explicit": explicit})
    return out


LLM_SCHEMA = {
    "type": "object",
    "properties": {"items": {"type": "array", "items": {
        "type": "object",
        "properties": {"statement": {"type": "string"}, "kind": {"enum": ["preference", "fact", "metric", "policy", "lesson"]},
                       "scope_hint": {"enum": ["user", "company", "project"]}, "evidence": {"type": "string"}},
        "required": ["statement", "kind", "scope_hint", "evidence"], "additionalProperties": False}}},
    "required": ["items"], "additionalProperties": False,
}
