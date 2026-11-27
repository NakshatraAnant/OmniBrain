"""Structure-aware chunking (14.2.2): split on headings; target ~300–800 tokens with ~12% overlap;
never split tables (oversized tables split by rows with the header repeated); keep the section path and a
contextual header (document title + section path) for retrieval."""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, field

from .parsers import Block, ParsedDoc

TARGET_MIN, TARGET_MAX = 300, 800
OVERLAP = 0.12
COMPETENCY = re.compile(r"\bD\d{2}(?:\.[A-Z]{2,10}){0,2}\b")
TABLE_ID = re.compile(r"\bTable \d{1,3}\b")
BENCH_ID = re.compile(r"\b(?:STR|GRO|REV|FIN|OPS|ENG|PRD|ANA|PPL|NEG|RES|LEG|DEL|CRT|ORC|SEC|REL|MEM|CAL)-\d{3}\b")


def tokens(text: str) -> int:
    return max(1, int(len(re.findall(r"\S+", text)) * 1.3))


@dataclass
class Chunk:
    seq: int
    text: str
    section_path: str
    contextual_header: str
    tokens: int
    page: int | None
    element: str
    competency_ids: list[str] = field(default_factory=list)
    hash: str = ""
    summary: str = ""


def _split_table(md: str, max_tokens: int) -> list[str]:
    lines = md.split("\n")
    if tokens(md) <= max_tokens or len(lines) <= 3:
        return [md]
    head, rows = lines[:2], lines[2:]
    out, cur = [], []
    for r in rows:
        if cur and tokens("\n".join(head + cur + [r])) > max_tokens:
            out.append("\n".join(head + cur))
            cur = []
        cur.append(r)
    if cur:
        out.append("\n".join(head + cur))
    return out


def chunk(doc: ParsedDoc) -> list[Chunk]:
    path: list[str] = []
    sections: list[tuple[str, list[Block]]] = []
    current: list[Block] = []
    for b in doc.blocks:
        if b.kind == "heading":
            if current:
                sections.append((" > ".join(path), current))
                current = []
            lvl = max(1, b.level)
            path = path[: lvl - 1] + [b.text[:120]]
        else:
            current.append(b)
    if current:
        sections.append((" > ".join(path), current))

    chunks: list[Chunk] = []
    for sec_path, blocks in sections:
        header = f"{doc.title} > {sec_path}" if sec_path else doc.title
        buf: list[str] = []
        buf_tok = 0
        page = None
        element = "text"

        def emit(text: str, el: str, pg: int | None, sec_path: str = sec_path, header: str = header) -> None:
            seq = len(chunks)
            chunks.append(Chunk(seq, text, sec_path, header, tokens(text), pg, el,
                                sorted(set(COMPETENCY.findall(text + " " + sec_path))),
                                hashlib.sha256(text.encode()).hexdigest(), _summary(text)))

        for b in blocks:
            if b.kind == "table":
                caption = ""
                if buf and TABLE_ID.match(buf[-1]) and tokens(buf[-1]) < 40:
                    caption = buf.pop() + "\n"  # keep "Table N — title" with its table
                if buf:
                    emit("\n\n".join(buf), element, page)
                    buf, buf_tok = [], 0
                for part in _split_table(b.text, TARGET_MAX):
                    emit((caption + part).strip(), "table", b.page)
                continue
            t = tokens(b.text)
            if buf and buf_tok + t > TARGET_MAX:
                emit("\n\n".join(buf), element, page)
                tail = buf[-1] if tokens(buf[-1]) <= TARGET_MAX * OVERLAP * 2 else buf[-1][-int(len(buf[-1]) * OVERLAP):]
                buf, buf_tok = [tail], tokens(tail)
            if not buf:
                page = b.page
            buf.append(b.text)
            buf_tok += t
            if t > TARGET_MAX:  # very long paragraph → hard split by sentences
                emit("\n\n".join(buf), element, page)
                buf, buf_tok = [], 0
        if buf:
            # merge small trailing remainder into the previous chunk of the same section where possible
            if chunks and buf_tok < TARGET_MIN // 3 and chunks[-1].section_path == sec_path and chunks[-1].element != "table" \
                    and chunks[-1].tokens + buf_tok <= TARGET_MAX * 1.2:
                prev = chunks[-1]
                prev.text = prev.text + "\n\n" + "\n\n".join(buf)
                prev.tokens = tokens(prev.text)
                prev.hash = hashlib.sha256(prev.text.encode()).hexdigest()
            else:
                emit("\n\n".join(buf), element, page)
    return chunks


def _summary(text: str) -> str:
    first = re.split(r"(?<=[.!?])\s", text.strip(), maxsplit=1)[0]
    return first[:240]
