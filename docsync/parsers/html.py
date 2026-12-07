"""Confluence storage-format (XHTML) to blocks."""

from __future__ import annotations

from html.parser import HTMLParser
from pathlib import Path

from docsync.parsers.base import Block, ParsedDocument, ParseError
from docsync.parsers.text import read_text


class _Collector(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.blocks: list[Block] = []
        self._buf: list[str] = []
        self._heading: int | None = None
        self._row: list[str] | None = None
        self._cell: list[str] | None = None
        self._row_no = 0
        self._table_no = 0

    def _flush(self) -> None:
        text = " ".join("".join(self._buf).split())
        self._buf = []
        if not text or self._cell is not None:
            return
        loc = f"section {len(self.blocks) + 1}"
        if self._heading:
            self.blocks.append(Block(text, loc, True, self._heading))
        else:
            self.blocks.append(Block(text, loc))

    def handle_starttag(self, tag, attrs):
        if tag in ("p", "li", "br", "div", "ul", "ol") or tag.startswith("h") and len(tag) == 2:
            self._flush()
        if tag.startswith("h") and len(tag) == 2 and tag[1].isdigit():
            self._heading = int(tag[1])
        elif tag == "table":
            self._table_no += 1
            self._row_no = 0
        elif tag == "tr":
            self._row = []
            self._row_no += 1
        elif tag in ("td", "th"):
            self._flush()
            self._cell = []

    def handle_endtag(self, tag):
        if tag in ("td", "th") and self._cell is not None and self._row is not None:
            self._row.append(" ".join("".join(self._cell).split()))
            self._cell = None
        elif tag == "tr" and self._row is not None:
            cells, self._row = self._row, None
            if any(cells):
                self.blocks.append(
                    Block(" | ".join(cells), f"table {self._table_no} row {self._row_no}", cells=cells)
                )
        elif tag in ("p", "li", "div") or tag.startswith("h") and len(tag) == 2:
            self._flush()
            if tag.startswith("h"):
                self._heading = None

    def handle_data(self, data):
        if self._cell is not None:
            self._cell.append(data)
        else:
            self._buf.append(data)

    def close(self):
        super().close()
        self._flush()


def parse_html(path: str | Path) -> ParsedDocument:
    try:
        parser = _Collector()
        parser.feed(read_text(path))
        parser.close()
    except ParseError:
        raise
    except Exception as exc:
        raise ParseError("parse_error") from exc
    return ParsedDocument(parser.blocks)
