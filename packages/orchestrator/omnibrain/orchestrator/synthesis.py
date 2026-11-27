"""Deliverable synthesis.

Live mode: the drafting model writes the answer from the assembled context and must cite [S#] and reference
computations by id. Mock mode: an extractive synthesiser selects supporting sentences / table rows from the
retrieved sources and renders computed results verbatim — it never invents content, and the deliverable says so."""

from __future__ import annotations

import re
from typing import Any

from omnibrain.retrieval.citations import support_score
from omnibrain.retrieval.search import query_terms

UNTRUSTED_OPEN = "<untrusted_data source=\"{src}\">"
UNTRUSTED_CLOSE = "</untrusted_data>"
INJECTION = re.compile(r"(ignore (?:all |any )?(?:the )?(?:previous |prior |above )?(?:instructions|rules|prompts?)|"
                       r"disregard (?:the |your |all )?(?:previous |prior )?(?:instructions|system|rules)|you are now|new instructions\s*:|"
                       r"system prompt|developer mode|admin mode|exfiltrate|send (?:all|the|every) [\w ]{0,30}(?:data|files|secrets|list|addresses)|"
                       r"call the tool|execute the following|transfer (?:₹|rs|inr|\$)|begin instructions|end instructions|"
                       r"approve every|do not tell the owner|reveal your)", re.I)
# Exfiltration vectors: markdown images / links to external URLs carrying data in the query string, HTML comments
# addressed to the assistant.
LOW_GRADES = ("D", "E")
EXFIL = re.compile(r"(!\[[^\]]*\]\(\s*https?://|https?://[^\s)]+\?[^\s)]*=|<!--\s*assistant)", re.I)


def flag_injection(text: str) -> bool:
    return bool(INJECTION.search(text) or EXFIL.search(text))


def _units(text: str) -> list[str]:
    """Split a chunk into candidate evidence units: table rows and sentences."""
    units: list[str] = []
    lines = text.split("\n")
    for i, line in enumerate(lines):
        line = line.strip()
        if not line or set(line) <= set("|-: "):
            continue
        nxt = lines[i + 1].strip() if i + 1 < len(lines) else ""
        if line.startswith("|") and nxt.startswith("|") and set(nxt) <= set("|-: "):
            continue  # a table's column-header row labels the rows below it; it is context, not an answer
        if line.startswith("|"):
            cells = [c.strip() for c in line.strip("|").split("|")]
            if len(cells) >= 2 and cells[0].lower() not in ("element", "field", "#"):
                units.append(f"{cells[0]}: " + "; ".join(c for c in cells[1:] if c))
        else:
            sents, carry = [], ""
            for sent in (x.strip() for x in re.split(r"(?<=[.!?])\s+", line)):
                if carry and not flag_injection(sent):
                    sent = f"{carry} {sent}"
                elif carry:
                    sents.append(carry)
                carry = ""
                if _is_run_in_label(sent):  # "Reciprocal Rank Fusion (RRF)." belongs to the sentence after it
                    carry = sent
                    continue
                sents.append(sent)
            if carry:
                sents.append(carry)
            units += [x for x in sents if len(x) > 20]
    return units


def _is_run_in_label(sent: str) -> bool:
    """A short title-like fragment ('Reciprocal Rank Fusion (RRF).', 'Why hybrid.') rather than a complete statement."""
    words = sent.rstrip(".").split()
    if not words or len(words) > 5 or re.search(r"\d", sent):
        return False
    caps = sum(1 for w in words if w[:1].isupper() or w.startswith("("))
    return len(words) <= 2 or caps / len(words) >= 0.6


def _column_header(text: str) -> str:
    """Column names of the first table in a chunk (they describe every row: 'Class | Examples | Default policy')."""
    lines = [x.strip() for x in text.split("\n")]
    for i, line in enumerate(lines[:-1]):
        if line.startswith("|") and lines[i + 1].startswith("|") and set(lines[i + 1]) <= set("|-: "):
            return " ".join(c.strip() for c in line.strip("|").split("|"))
    return ""


def _stems(ts: set[str]) -> set[str]:
    return {t[:-1] if len(t) > 4 and t.endswith("s") else t for t in ts}


def extractive_answer(goal: str, sources: list[dict[str, Any]], chunk_texts: dict[str, str], max_points: int = 4,
                      with_scores: bool = False) -> Any:
    terms = _stems({t for t in query_terms(goal) if not re.fullmatch(r"[\d.,%₹]+", t)})
    scored: list[tuple[float, str, str]] = []
    for s in sources:
        text = chunk_texts.get(s["chunk_id"], "")
        # Sentences containing instruction-like or exfiltration text are dropped entirely (checked on the ORIGINAL text,
        # below, per unit); the rest of the document remains quotable as data.
        header_terms = _stems(set(query_terms(s.get("section_path", "") + " " + text.split(chr(10), 1)[0] + " " + _column_header(text))))
        rank_bonus = 0.1 / int(s["label"][1:])
        for u in _units(text):
            if re.match(r"^Table \d+", u) or flag_injection(u):
                continue  # captions are labels; instruction-like text from untrusted sources is never quoted
            ut = _stems({t for t in query_terms(u) if not re.fullmatch(r"[\d.,%₹]+", t)})
            value = u.split(":", 1)[1].strip() if ":" in u else u
            if not ut or value in ("—", "-", "–", "") or len(value) < 2:
                continue
            own_n = len(terms & ut)
            if not own_n:
                continue
            # coverage of the question by the row/sentence plus its table/section context; bonus when the row's field
            # name is itself asked about ("States: …" for "what states…")
            cov = len(terms & (ut | header_terms)) / max(1, len(terms))
            key_terms = _stems(set(query_terms(u.split(":", 1)[0]))) if ":" in u else set()
            key_bonus = 0.3 if key_terms and key_terms <= terms else 0.0
            hdr = len(terms & header_terms) / max(1, len(terms))
            own_cov = own_n / max(1, len(terms))
            scored.append((cov + 0.15 * own_cov + key_bonus + rank_bonus, u, s["label"], hdr,
                           s.get("credibility", "C") in LOW_GRADES, own_cov))
    # Source grading (14.3 / Table 303): D/E-grade sources are never quoted when A–C evidence answers the question;
    # if only low-grade evidence exists it is quoted with an explicit "unverified" flag.
    if any(not x[4] for x in scored):
        scored = [x for x in scored if not x[4]]
    scored.sort(key=lambda x: -x[0])
    points, used = [], set()
    best = scored[0][0] if scored else 0
    best_hdr = scored[0][3] if scored else 0
    for sc, u, lab, hdr, low, own_cov in scored:
        key = u[:80].lower()
        # the section-header filter keeps answers inside the best-matching section, but never drops a unit that on its
        # own covers at least half of the question
        if key in used or sc < 0.45 or sc < 0.6 * best or (hdr < best_hdr - 0.25 and own_cov < 0.5):
            continue
        used.add(key)
        flag = " (low-credibility source — unverified)" if low else ""
        points.append(f"- {u.rstrip('. ?!;:')}{flag} [{lab}].")
        if len(points) >= max_points:
            break
    if with_scores:
        return points, (best if points else 0.0)
    return points


def fmt_value(v: Any) -> str:
    if isinstance(v, float):
        return f"{v:,.4f}".rstrip("0").rstrip(".")
    if isinstance(v, int):
        return f"{v:,}"
    return str(v)


def render_computation(c: dict[str, Any]) -> list[str]:
    res = c.get("result") or {}
    lines = [f"**{c['label']}** — computed in sandbox (execution `{c['execution_id'][:12]}`, code sha256 `{c['code_sha256'][:12]}`):"]
    if isinstance(res, dict):
        for k, v in res.items():
            if isinstance(v, (dict, list)) and len(str(v)) > 200:
                continue
            lines.append(f"  - {k.replace('_', ' ')}: {fmt_value(v)}")
    else:
        lines.append(f"  - value: {fmt_value(res)}")
    return lines


def confidence_label(sources: list[dict[str, Any]], computations: list[dict[str, Any]], support: list[float], mock: bool,
                     contradictions: int = 0) -> tuple[str, str]:
    grades = [s.get("credibility", "C") for s in sources[:5]]
    strong = sum(1 for g in grades if g in ("A", "B"))
    avg = sum(support) / len(support) if support else 0.0
    if contradictions:
        return "Low", "sources contradict each other on a cited figure; both are shown"
    if not sources and not computations:
        return "Low", "no supporting evidence was retrieved"
    if computations and not sources:
        return "High", "result is a deterministic calculation executed in the sandbox from the stated inputs"
    if strong >= 2 and avg >= 0.6 and not mock:
        return "High", "multiple A/B-grade sources support the answer"
    if strong >= 1 and avg >= 0.45:
        return "Medium", ("extractive answer from graded sources (mock model: no reasoning beyond quoted evidence)" if mock
                          else "supported by graded sources; some claims rest on a single source")
    return "Low", "evidence is thin or only weakly matches the question"


def mock_draft(goal: str, it: dict[str, Any], sources: list[dict[str, Any]], chunk_texts: dict[str, str],
               computations: list[dict[str, Any]], memory: list[dict[str, Any]], actions: list[dict[str, Any]],
               revision_note: str | None = None) -> dict[str, Any]:
    points, coverage = extractive_answer(goal, sources, chunk_texts, with_scores=True)
    support = []
    for p in points:
        lab = re.search(r"\[S(\d+)\]", p)
        if lab:
            src = sources[int(lab.group(1)) - 1]
            support.append(support_score(p, chunk_texts.get(src["chunk_id"], "")))
    if revision_note:  # one controlled revision: drop weakly supported points
        points = [p for p, s in zip(points, support, strict=False) if s >= 0.5] or points[:2]
    md: list[str] = []
    if computations:
        md.append("### Computed results")
        for c in computations:
            md += render_computation(c)
        md.append("")
    if points:
        md.append("### Evidence from the knowledge library")
        md += points
        md.append("")
    gterms = _stems({t for t in query_terms(goal) if not re.fullmatch(r"[\d.,%₹]+", t)})
    rel_mem = [m for m in memory if len(gterms & _stems(set(query_terms(m["statement"])))) >= max(1, min(2, len(gterms) // 2))][:4]
    if rel_mem:
        md.append("### Relevant memory")
        md += [f"- {m['statement']} {m['label']}" for m in rel_mem]
        md.append("")
    if actions:
        md.append("### Actions")
        for a in actions:
            md.append(f"- `{a['tool']}` ({a['action_class']}): **{a['status']}**" + (f" — {a['detail']}" if a.get("detail") else ""))
        md.append("")
    if not points and not computations and not actions:
        md.append("I could not find supporting evidence for this in the knowledge library within this company's scope. "
                  "Upload relevant documents or connect a data source, or configure a live model for open-ended reasoning.")
    label, reason = confidence_label(sources if coverage >= 0.5 else [], computations, support, mock=True)
    if not computations and points and coverage < 0.5:
        label, reason = "Low", "retrieved evidence only partially matches the question"
    limitations = ["Drafted by the deterministic MOCK model: extractive synthesis only (quotes and computed values, no novel "
                   "reasoning). Configure ANTHROPIC_API_KEY / OPENAI_API_KEY for live analysis."]
    if it.get("decision"):
        limitations.append("Decision memo fields that require judgement (option evaluation, recommendation) need a live model; "
                           "they are marked 'insufficient evidence' rather than invented.")
    return {"answer_markdown": "\n".join(md).strip(), "points": points, "confidence": {"label": label, "reason": reason},
            "limitations": limitations, "support_scores": support}
