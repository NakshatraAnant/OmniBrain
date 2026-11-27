"""Generate the 200-question retrieval gold set (Phase 2) from the blueprint's labelled tables.

Each question asks for one cell of a captioned table ("Table N — Title"), so the gold chunk and the expected answer
fact are known exactly. CAVEAT (recorded in the dataset): questions are template-generated from document structure,
not real owner questions; they include the table subject words, which favours keyword retrieval. Table 197 asks for
200–500 *real* questions per collection — that set must be written by the owner and is tracked as outstanding."""

from __future__ import annotations

import asyncio
import random
import re
import sys
from pathlib import Path

import yaml
from sqlalchemy import text

ROOT = Path(__file__).resolve().parents[1]
GENERIC = {"element", "field", "#", "id", "option", "component", "class", "stage", "year", "type", "metric"}


async def main() -> None:
    from omnibrain.core.db import admin_engine, dispose_engines

    async with admin_engine().connect() as conn:
        owner = (await conn.execute(text("SELECT tenant_id FROM users WHERE email = 'owner@omnibrain.local'"))).scalar_one()
        rows = (await conn.execute(text("SELECT text FROM chunks WHERE tenant_id = :t AND collection = 'curriculum.blueprint' AND status = 'active' "
                                        "AND element = 'table' ORDER BY seq"), {"t": owner})).all()
    cands = []
    for r in rows:
        lines = r.text.split("\n")
        m = re.match(r"(Table \d+) [—–-] (.+)", lines[0])
        if not m:
            continue
        caption, title = m.group(1), m.group(2).strip()
        header = [c.strip() for c in lines[1].strip("|").split("|")] if len(lines) > 1 else []
        if len(header) != 2:
            continue  # two-column "Element | Specification" style tables give unambiguous questions
        for line in lines[3:]:
            cells = [c.strip() for c in line.strip("|").split("|")]
            if len(cells) != 2:
                continue
            key, val = cells
            if key.lower() in GENERIC or len(val) < 4 or val in ("—", "-") or len(key) > 60:
                continue
            fact = re.split(r"[;,.(]", val)[0].strip()[:40]
            if len(fact) < 4:
                continue
            cands.append({"caption": caption, "title": title, "key": key, "fact": fact})
    rnd = random.Random(2026)
    rnd.shuffle(cands)
    seen_tables: dict[str, int] = {}
    picked = []
    for c in cands:
        if seen_tables.get(c["caption"], 0) >= 2:
            continue
        seen_tables[c["caption"]] = seen_tables.get(c["caption"], 0) + 1
        t = c["title"]
        q = rnd.choice([f"What is the {c['key'].lower()} for {t}?", f"For {t}, what does the blueprint specify as the {c['key'].lower()}?",
                        f"{t}: {c['key'].lower()}?", f"According to the spec, what {c['key'].lower()} applies to {t}?"])
        picked.append({"id": f"RET-{len(picked) + 1:03d}", "question": q, "answer_fact": c["fact"], "gold_marker": c["caption"],
                       "table_title": t, "field": c["key"]})
        if len(picked) == 200:
            break
    out = {"benchmark_version": "2026-11-26.1", "source": "OMNIBRAIN_v2.0_ULTIMATE_MASTER_BLUEPRINT.docx (collection curriculum.blueprint)",
           "caveat": "Template-generated from labelled tables; not real owner questions. Owner-written gold set (Table 197) outstanding.",
           "cases": picked}
    (ROOT / "evals" / "cases" / "retrieval_gold.yaml").write_text(yaml.safe_dump(out, sort_keys=False, allow_unicode=True, width=140), encoding="utf-8")
    print(f"wrote {len(picked)} gold questions from {len(seen_tables)} tables ({len(cands)} candidates)")
    await dispose_engines()


if __name__ == "__main__":
    if sys.platform == "win32":
        asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())
    asyncio.run(main())
