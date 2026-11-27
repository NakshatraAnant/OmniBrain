"""File validation and parsing into structured blocks (headings, paragraphs, tables) with provenance (page/section).

Supported: DOCX (heading styles + tables), PDF (text per page), HTML, Markdown/TXT, CSV/XLSX (tables), JSON.
Validation: size cap (413), extension + magic-byte allow-list (415), zip-bomb guard for OOXML.
"""

from __future__ import annotations

import csv
import io
import json
import re
import zipfile
from dataclasses import dataclass, field

from omnibrain.core.errors import PayloadTooLarge, UnsupportedMedia, ValidationFailed

MAX_BYTES = 25 * 1024 * 1024
MAX_UNZIPPED = 200 * 1024 * 1024

EXT_MIME = {
    ".pdf": "application/pdf", ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    ".xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", ".csv": "text/csv", ".txt": "text/plain",
    ".md": "text/markdown", ".html": "text/html", ".htm": "text/html", ".json": "application/json",
}


@dataclass
class Block:
    kind: str  # heading | para | table
    text: str
    level: int = 0
    page: int | None = None
    meta: dict = field(default_factory=dict)


@dataclass
class ParsedDoc:
    title: str
    blocks: list[Block]
    parser: str
    mime: str
    stats: dict = field(default_factory=dict)


def validate(filename: str, data: bytes) -> str:
    if len(data) > MAX_BYTES:
        raise PayloadTooLarge(f"file exceeds {MAX_BYTES // (1024 * 1024)} MB")
    if not data:
        raise ValidationFailed("empty file")
    ext = ("." + filename.rsplit(".", 1)[-1].lower()) if "." in filename else ""
    if ext not in EXT_MIME:
        raise UnsupportedMedia(f"unsupported file type {ext or '(none)'}")
    if ext == ".pdf" and not data.startswith(b"%PDF"):
        raise UnsupportedMedia("file content is not a PDF")
    if ext in (".docx", ".xlsx"):
        if not data.startswith(b"PK"):
            raise UnsupportedMedia("file content is not an OOXML package")
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            if sum(i.file_size for i in z.infolist()) > MAX_UNZIPPED:
                raise PayloadTooLarge("archive expands beyond safe limit")
    if ext in (".txt", ".md", ".csv", ".html", ".htm", ".json"):
        try:
            data.decode("utf-8")
        except UnicodeDecodeError as e:
            raise UnsupportedMedia("text file is not valid UTF-8") from e
    return EXT_MIME[ext]


def _table_md(rows: list[list[str]]) -> str:
    rows = [[re.sub(r"\s+", " ", c or "").strip().replace("|", "/") for c in r] for r in rows if any((c or "").strip() for c in r)]
    if not rows:
        return ""
    w = max(len(r) for r in rows)
    rows = [r + [""] * (w - len(r)) for r in rows]
    out = ["| " + " | ".join(rows[0]) + " |", "|" + "---|" * w]
    out += ["| " + " | ".join(r) + " |" for r in rows[1:]]
    return "\n".join(out)


def parse_docx(data: bytes, filename: str) -> ParsedDoc:
    import docx
    from docx.table import Table
    from docx.text.paragraph import Paragraph

    d = docx.Document(io.BytesIO(data))
    blocks: list[Block] = []
    body = d.element.body
    for child in body.iterchildren():
        tag = child.tag.rsplit("}", 1)[-1]
        if tag == "p":
            p = Paragraph(child, d)
            txt = p.text.strip()
            if not txt:
                continue
            style = (p.style.name if p.style is not None else "") or ""
            m = re.match(r"Heading (\d)", style)
            if m:
                blocks.append(Block("heading", txt, level=int(m.group(1))))
            elif style == "Title":
                blocks.append(Block("heading", txt, level=1))
            else:
                blocks.append(Block("para", txt))
        elif tag == "tbl":
            t = Table(child, d)
            rows = []
            for r in t.rows:
                cells = []
                prev = None
                for c in r.cells:  # merged cells repeat the same object; keep once
                    if c._tc is prev:
                        continue
                    prev = c._tc
                    cells.append(c.text)
                rows.append(cells)
            md = _table_md(rows)
            if md:
                blocks.append(Block("table", md, meta={"rows": len(rows)}))
    title = d.core_properties.title or filename.rsplit(".", 1)[0]
    return ParsedDoc(title, blocks, "python-docx", EXT_MIME[".docx"], {"blocks": len(blocks)})


def parse_pdf(data: bytes, filename: str) -> ParsedDoc:
    from pypdf import PdfReader

    r = PdfReader(io.BytesIO(data))
    blocks: list[Block] = []
    for i, page in enumerate(r.pages, start=1):
        txt = page.extract_text() or ""
        for para in re.split(r"\n\s*\n", txt):
            para = re.sub(r"\s+", " ", para).strip()
            if para:
                blocks.append(Block("para", para, page=i))
    if not blocks:
        raise ValidationFailed("no extractable text in PDF (scanned PDFs need OCR, which is not enabled)")
    title = (r.metadata.title if r.metadata and r.metadata.title else None) or filename.rsplit(".", 1)[0]
    return ParsedDoc(title, blocks, "pypdf", EXT_MIME[".pdf"], {"pages": len(r.pages)})


def parse_markdown(text: str, filename: str, mime: str) -> ParsedDoc:
    blocks: list[Block] = []
    para: list[str] = []
    table: list[str] = []

    def flush() -> None:
        if para:
            blocks.append(Block("para", " ".join(para).strip()))
            para.clear()
        if table:
            blocks.append(Block("table", "\n".join(table)))
            table.clear()

    for line in text.splitlines():
        m = re.match(r"^(#{1,6})\s+(.*)", line)
        if m:
            flush()
            blocks.append(Block("heading", m.group(2).strip(), level=len(m.group(1))))
        elif line.strip().startswith("|"):
            if para:
                blocks.append(Block("para", " ".join(para).strip()))
                para.clear()
            table.append(line.strip())
        elif not line.strip():
            flush()
        else:
            if table:
                flush()
            para.append(line.strip())
    flush()
    title = next((b.text for b in blocks if b.kind == "heading"), filename.rsplit(".", 1)[0])
    return ParsedDoc(title, blocks, "markdown", mime, {"blocks": len(blocks)})


def parse_html(text: str, filename: str) -> ParsedDoc:
    from bs4 import BeautifulSoup

    soup = BeautifulSoup(text, "html.parser")
    for t in soup(["script", "style", "nav", "footer", "header", "noscript"]):
        t.decompose()
    blocks: list[Block] = []
    for el in soup.find_all(["h1", "h2", "h3", "h4", "p", "li", "table"]):
        if el.name == "table":
            rows = [[c.get_text(" ", strip=True) for c in tr.find_all(["td", "th"])] for tr in el.find_all("tr")]
            md = _table_md(rows)
            if md:
                blocks.append(Block("table", md))
        elif el.name.startswith("h"):
            blocks.append(Block("heading", el.get_text(" ", strip=True), level=int(el.name[1])))
        else:
            t = el.get_text(" ", strip=True)
            if t:
                blocks.append(Block("para", t))
    title = soup.title.get_text(strip=True) if soup.title else filename
    return ParsedDoc(title, blocks, "beautifulsoup", "text/html", {"blocks": len(blocks)})


def parse_csv(text: str, filename: str) -> ParsedDoc:
    rows = list(csv.reader(io.StringIO(text)))
    blocks = []
    for i in range(0, max(1, len(rows) - 1), 40):  # header repeated per 40-row table block (tables never split mid-row)
        chunk = [rows[0]] + rows[1 + i:41 + i]
        blocks.append(Block("table", _table_md(chunk), meta={"row_offset": i}))
    return ParsedDoc(filename, blocks, "csv", "text/csv", {"rows": len(rows)})


def parse_xlsx(data: bytes, filename: str) -> ParsedDoc:
    import openpyxl

    wb = openpyxl.load_workbook(io.BytesIO(data), read_only=True, data_only=True)
    blocks: list[Block] = []
    for ws in wb.worksheets:
        rows = [[("" if v is None else str(v)) for v in r] for r in ws.iter_rows(values_only=True)]
        if not rows:
            continue
        blocks.append(Block("heading", f"Sheet: {ws.title}", level=2))
        for i in range(0, max(1, len(rows) - 1), 40):
            blocks.append(Block("table", _table_md([rows[0]] + rows[1 + i:41 + i])))
    return ParsedDoc(filename, blocks, "openpyxl", EXT_MIME[".xlsx"], {"sheets": len(wb.worksheets)})


def parse(filename: str, data: bytes) -> ParsedDoc:
    mime = validate(filename, data)
    ext = "." + filename.rsplit(".", 1)[-1].lower()
    if ext == ".docx":
        return parse_docx(data, filename)
    if ext == ".pdf":
        return parse_pdf(data, filename)
    if ext == ".xlsx":
        return parse_xlsx(data, filename)
    text = data.decode("utf-8")
    if ext in (".html", ".htm"):
        return parse_html(text, filename)
    if ext == ".csv":
        return parse_csv(text, filename)
    if ext == ".json":
        return parse_markdown("```\n" + json.dumps(json.loads(text), indent=1)[:200000] + "\n```", filename, mime)
    return parse_markdown(text, filename, mime)
