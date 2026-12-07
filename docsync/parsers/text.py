"""TXT, Markdown, and generic JSON parsers."""

from __future__ import annotations

import codecs
import json
import re
from pathlib import Path

from docsync.parsers.base import Block, ParsedDocument, ParseError

_MD_HEADING = re.compile(r"^(#{1,6})\s+(.*\S)\s*$")
_MD_BULLET = re.compile(r"^\s*(?:[-*+]|\d+[.)])\s+(.*\S)\s*$")
_MD_TABLE_SEP = re.compile(r"^\s*\|?\s*:?-{2,}:?\s*(\|\s*:?-{2,}:?\s*)*\|?\s*$")


def read_text(path: str | Path) -> str:
    """Decode text. UTF-16 is used only when a byte-order mark says so: without one, almost any
    even-length cp1252 file would decode as UTF-16 and come out as garbage."""
    data = Path(path).read_bytes()
    if data.startswith((codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE)):
        try:
            return data.decode("utf-16")
        except UnicodeError:
            raise ParseError("unreadable") from None
    if b"\x00" in data[:4096]:
        raise ParseError("unreadable")  # binary content, not text
    for enc in ("utf-8-sig", "cp1252", "latin-1"):
        try:
            return data.decode(enc)
        except UnicodeError:
            continue
    raise ParseError("unreadable")


def parse_text(path: str | Path, markdown: bool = False) -> ParsedDocument:
    text = read_text(path)
    blocks: list[Block] = []
    in_fence = False
    title = ""
    for lineno, raw in enumerate(text.splitlines(), start=1):
        line = raw.rstrip()
        if line.lstrip().startswith("```"):
            in_fence = not in_fence
            continue
        if in_fence or not line.strip() or _MD_TABLE_SEP.match(line) and "|" in line:
            continue
        loc = f"line {lineno}"
        m = _MD_HEADING.match(line)
        if m:
            blocks.append(Block(m.group(2), loc, True, len(m.group(1))))
            title = title or m.group(2)
            continue
        if "|" in line and line.strip().startswith("|"):
            cells = [c.strip() for c in line.strip().strip("|").split("|")]
            blocks.append(Block(" | ".join(cells), loc, cells=cells))
            continue
        b = _MD_BULLET.match(line)
        blocks.append(Block(b.group(1) if b else line.strip(), loc))
    return ParsedDocument(blocks, title=title)


def _walk(node, path: str, blocks: list[Block], depth: int = 0) -> None:
    if depth > 12:
        return
    if isinstance(node, dict):
        for key, value in node.items():
            sub = f"{path}.{key}" if path else str(key)
            if isinstance(value, (dict, list)):
                blocks.append(Block(str(key), sub, True, min(depth + 1, 6)))
                _walk(value, sub, blocks, depth + 1)
            elif value not in (None, ""):
                blocks.append(Block(f"{key}: {value}", sub))
    elif isinstance(node, list):
        for i, value in enumerate(node):
            sub = f"{path}[{i}]"
            if isinstance(value, (dict, list)):
                _walk(value, sub, blocks, depth + 1)
            elif value not in (None, ""):
                blocks.append(Block(str(value), sub))


def parse_json(path: str | Path) -> ParsedDocument:
    try:
        data = json.loads(read_text(path))
    except ValueError as exc:
        raise ParseError("parse_error") from exc
    blocks: list[Block] = []
    _walk(data, "", blocks)
    return ParsedDocument(blocks)
