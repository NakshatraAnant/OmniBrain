"""Render docs/engineering/IMPLEMENTATION_TRACEABILITY.md from the machine-readable registry
docs/engineering/traceability.yaml, and validate it (allowed status labels, files exist, evidence present for
VERIFIED WORKING). Exit code 1 on any validation error.

    python scripts/gen_traceability.py
"""

from __future__ import annotations

import sys
from collections import Counter
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "docs" / "engineering" / "traceability.yaml"
OUT = ROOT / "docs" / "engineering" / "IMPLEMENTATION_TRACEABILITY.md"
LABELS = ["VERIFIED WORKING", "IMPLEMENTED BUT UNVERIFIED", "PARTIALLY IMPLEMENTED", "BLOCKED BY EXTERNAL DEPENDENCY",
          "NOT IMPLEMENTED", "FAILED"]


def cell(v: object) -> str:
    if isinstance(v, list):
        v = "<br>".join(f"`{x}`" if "/" in str(x) else str(x) for x in v) or "—"
    return str(v or "—").replace("|", "\\|").replace("\n", " ")


def main() -> int:
    doc = yaml.safe_load(SRC.read_text(encoding="utf-8"))
    errors: list[str] = []
    reqs, screens = doc["requirements"], doc["screens"]
    seen: set[str] = set()
    for r in reqs:
        if r["id"] in seen:
            errors.append(f"{r['id']}: duplicate id")
        seen.add(r["id"])
        if r["status"] not in LABELS:
            errors.append(f"{r['id']}: status {r['status']!r} not an allowed label")
        if r["status"] == "VERIFIED WORKING" and not r.get("evidence"):
            errors.append(f"{r['id']}: VERIFIED WORKING without evidence")
        for f in r.get("files") or []:
            if not (ROOT / f).exists():
                errors.append(f"{r['id']}: file not found {f}")
    for s in screens:
        if s["status"] not in LABELS:
            errors.append(f"screen {s['name']}: bad status")
    counts = Counter(r["status"] for r in reqs)
    lines = [
        "# Implementation traceability matrix",
        "",
        f"Generated from [`traceability.yaml`](traceability.yaml) (registry version {doc['version']}) by `scripts/gen_traceability.py` — edit the YAML, not this file.",
        f"Blueprint: `{doc['blueprint']}`. Each row maps a blueprint requirement to its implementation module, files, test or evaluation evidence,",
        "verification status and any outstanding dependency. Evidence is in `reports/` (pytest_final, evals_final, e2e_playwright, web_unit,",
        "load_test, restore_drill, security_scans, clean_restart). Only the six status labels from the build brief are used.",
        "",
        "## Summary",
        "",
        "| Status | Requirements |",
        "|---|---|",
        *[f"| {label} | {counts.get(label, 0)} |" for label in LABELS],
        f"| **Total** | **{len(reqs)}** |",
        "",
        "## Requirements",
        "",
        "| ID | Blueprint § | Requirement | Module | Files | Test / evaluation | Status | Outstanding dependency |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for r in reqs:
        lines.append("| " + " | ".join(cell(x) for x in (r["id"], r["section"], r["requirement"], r["module"], r.get("files"),
                                                         r.get("evidence"), f"**{r['status']}**", r.get("dependency"))) + " |")
    lines += ["", "## Screens (17.7, Tables 333–351)", "", "| Table | Screen | Route | Status | Evidence |", "|---|---|---|---|---|"]
    for s in screens:
        lines.append(f"| {s['table']} | {s['name']} | `{s['route']}` | **{s['status']}** | {cell(s['evidence'])} |")
    OUT.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"wrote {OUT.relative_to(ROOT)}: {len(reqs)} requirements, {len(screens)} screens; " + ", ".join(f"{k}={v}" for k, v in counts.items()))
    for e in errors:
        print("ERROR", e)
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
