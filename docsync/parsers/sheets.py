"""XLSX (openpyxl, read-only) and legacy XLS (xlrd) parsers. Sheet name and row are the location."""

from __future__ import annotations

from pathlib import Path

from docsync.parsers.base import Block, ParsedDocument, ParseError


def _row_block(cells: list[str], sheet: str, row_no: int) -> Block | None:
    cells = [c.strip() for c in cells]
    while cells and not cells[-1]:
        cells.pop()
    if not any(cells):
        return None
    return Block(" | ".join(cells), f"sheet {sheet} row {row_no}", cells=cells)


def parse_xlsx(path: str | Path) -> ParsedDocument:
    try:
        import openpyxl
    except ImportError as exc:  # pragma: no cover
        raise ParseError("unsupported") from exc
    try:
        wb = openpyxl.load_workbook(str(path), read_only=True, data_only=True)
    except Exception as exc:
        raise ParseError("parse_error") from exc
    blocks: list[Block] = []
    try:
        for ws in wb.worksheets:
            blocks.append(Block(ws.title, f"sheet {ws.title}", True, 1))
            for row_no, row in enumerate(ws.iter_rows(values_only=True), start=1):
                cells = ["" if v is None else str(v) for v in row]
                block = _row_block(cells, ws.title, row_no)
                if block:
                    blocks.append(block)
    finally:
        wb.close()
    return ParsedDocument(blocks)


def parse_xls(path: str | Path) -> ParsedDocument:
    try:
        import xlrd
    except ImportError as exc:  # pragma: no cover
        raise ParseError("unsupported") from exc
    try:
        book = xlrd.open_workbook(str(path), on_demand=True)
    except Exception as exc:
        raise ParseError("parse_error") from exc
    blocks: list[Block] = []
    try:
        for sheet in book.sheets():
            blocks.append(Block(sheet.name, f"sheet {sheet.name}", True, 1))
            for r in range(sheet.nrows):
                cells = [str(sheet.cell_value(r, c)).strip() for c in range(sheet.ncols)]
                block = _row_block(cells, sheet.name, r + 1)
                if block:
                    blocks.append(block)
    finally:
        book.release_resources()
    return ParsedDocument(blocks)
