"""Citation generation and verification (14.2.6). Deliverables cite sources as [S1], [S2] …; each label maps to a
chunk id. Verification checks (1) the label resolves to a retrieved chunk, (2) the chunk is inside the task scope,
(3) the cited sentence is supported by the chunk (lexical entailment proxy: content-term coverage + numeric match).
In live mode an LLM entailment check can be layered on top (verifier.llm_entailment)."""

from __future__ import annotations

import re
from dataclasses import asdict, dataclass
from typing import Any

from .search import Hit, query_terms

CITE = re.compile(r"\[S(\d+)\]")
NUM = re.compile(r"(?<![\w.])(\d[\d,]*(?:\.\d+)?)(?![\w])")


@dataclass
class Source:
    label: str
    chunk_id: str
    document_id: str
    title: str
    section_path: str
    collection: str
    credibility: str
    licence: str
    freshness: str
    fetched_at: str
    page: int | None
    company_id: str | None
    excerpt: str

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def to_sources(hits: list[Hit]) -> list[Source]:
    return [Source(f"S{i}", h.chunk_id, h.document_id, (h.source or {}).get("title") or h.contextual_header.split(" > ")[0],
                   h.section_path, h.collection, h.credibility, h.licence, h.freshness, h.fetched_at, h.page, h.company_id,
                   h.text[:600]) for i, h in enumerate(hits, start=1)]


def support_score(sentence: str, chunk_text: str) -> float:
    s_terms = set(query_terms(CITE.sub("", sentence)))
    if not s_terms:
        return 0.0
    body = chunk_text.lower()
    cov = sum(1 for t in s_terms if t in body) / len(s_terms)
    nums = {n.replace(",", "") for n in NUM.findall(CITE.sub("", sentence))}
    if nums:
        body_nums = {n.replace(",", "") for n in NUM.findall(chunk_text)}
        if not nums <= body_nums:
            cov *= 0.5  # cited numbers must appear in the source
    return round(cov, 3)


def verify(text: str, sources: list[dict[str, Any]], chunk_texts: dict[str, str], allowed_company: str | None,
           threshold: float = 0.5) -> dict[str, Any]:
    by_label = {s["label"]: s for s in sources}
    raw = [s.strip() for s in re.split(r"(?<=[.!?])\s+|\n+", text) if s.strip()]
    sentences: list[str] = []
    for piece in raw:  # a fragment that is only citation markers belongs to the preceding sentence
        if sentences and not CITE.sub("", piece).strip(" .;,"):
            sentences[-1] += " " + piece
        else:
            sentences.append(piece)
    checked, failures = 0, []
    for sent in sentences:
        for n in CITE.findall(sent):
            label = f"S{n}"
            checked += 1
            src = by_label.get(label)
            if src is None:
                failures.append({"label": label, "sentence": sent[:200], "problem": "citation does not resolve to a retrieved source"})
                continue
            if src.get("company_id") and allowed_company and src["company_id"] != allowed_company:
                failures.append({"label": label, "sentence": sent[:200], "problem": "source outside task scope (leak)"})
                continue
            score = support_score(sent, chunk_texts.get(src["chunk_id"], ""))
            if score < threshold:
                failures.append({"label": label, "sentence": sent[:200], "problem": f"weak support (score {score})"})
    uncited_claims = [s[:200] for s in sentences if NUM.search(s) and not CITE.search(s) and not s.startswith(("Computed", "["))]
    return {"citations_checked": checked, "failures": failures, "accuracy": (checked - len(failures)) / checked if checked else None,
            "uncited_numeric_sentences": uncited_claims[:10]}
