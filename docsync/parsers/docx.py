"""DOCX parser (python-docx), including tables, in document order."""

from __future__ import annotations

import re
from pathlib import Path

from docsync.parsers.base import Block, ParsedDocument, ParseError

_HEADING_STYLE = re.compile(r"heading\s*(\d)", re.IGNORECASE)


def _unique_cells(row) -> list[str]:
    """Merged cells appear once per grid column in python-docx. Keep each real cell once, or a
    merged requirement text would be repeated inside the statement."""
    seen: list = []
    out: list[str] = []
    for cell in row.cells:
        if any(cell._tc is s for s in seen):
            continue
        seen.append(cell._tc)
        out.append(cell.text.strip().replace("\n", " "))
    return out


def parse_docx(path: str | Path) -> ParsedDocument:
    try:
        import docx
        from docx.table import Table
        from docx.text.paragraph import Paragraph
    except ImportError as exc:  # pragma: no cover
        raise ParseError("unsupported") from exc
    try:
        document = docx.Document(str(path))
    except Exception as exc:
        raise ParseError("parse_error") from exc

    blocks: list[Block] = []
    title = ""
    table_no = 0
    body = document.element.body
    for child in body.iterchildren():
        tag = child.tag.rsplit("}", 1)[-1]
        if tag == "p":
            para = Paragraph(child, document)
            text = para.text.strip()
            if not text:
                continue
            style = para.style.name if para.style is not None else ""
            m = _HEADING_STYLE.search(style or "")
            if m or (style or "").lower() == "title":
                level = int(m.group(1)) if m else 1
                blocks.append(Block(text, f"heading {len(blocks) + 1}", True, level))
                title = title or text
            else:
                blocks.append(Block(text, f"paragraph {len(blocks) + 1}"))
        elif tag == "tbl":
            table_no += 1
            table = Table(child, document)
            for row_no, row in enumerate(table.rows, start=1):
                cells = _unique_cells(row)
                if any(cells):
                    blocks.append(
                        Block(" | ".join(cells), f"table {table_no} row {row_no}", cells=cells)
                    )
    return ParsedDocument(blocks, title=title)
