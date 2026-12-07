"""PDF parser (pypdf). Page number is the location."""

from __future__ import annotations

from pathlib import Path

from docsync.parsers.base import Block, ParsedDocument, ParseError


def parse_pdf(path: str | Path) -> ParsedDocument:
    try:
        from pypdf import PdfReader
        from pypdf.errors import PyPdfError
    except ImportError as exc:  # pragma: no cover
        raise ParseError("unsupported") from exc
    try:
        reader = PdfReader(str(path))
        if reader.is_encrypted:
            raise ParseError("unreadable")
        blocks: list[Block] = []
        for number, page in enumerate(reader.pages, start=1):
            text = page.extract_text() or ""
            for line in text.splitlines():
                if line.strip():
                    blocks.append(Block(line.strip(), f"page {number}"))
    except ParseError:
        raise
    except (PyPdfError, ValueError, KeyError, OSError, RecursionError) as exc:
        raise ParseError("parse_error") from exc
    return ParsedDocument(blocks)
