"""OpenAPI / Swagger parser (JSON or YAML). Operations become technical specifications."""

from __future__ import annotations

import json
from pathlib import Path

from docsync.parsers.base import Block, ParsedDocument, ParseError
from docsync.parsers.text import read_text

_METHODS = ("get", "put", "post", "delete", "patch", "options", "head")


def parse_openapi(path: str | Path) -> ParsedDocument:
    raw = read_text(path)
    try:
        spec = json.loads(raw)
    except ValueError:
        try:
            import yaml

            spec = yaml.safe_load(raw)
        except Exception as exc:
            raise ParseError("parse_error") from exc
    if not isinstance(spec, dict) or not (spec.get("openapi") or spec.get("swagger")):
        raise ParseError("parse_error")

    info = spec.get("info") or {}
    blocks: list[Block] = []
    title = str(info.get("title") or "")
    if title:
        blocks.append(Block(f"Project: {title}", "info.title"))
    if info.get("version"):
        blocks.append(Block(f"API version {info['version']}", "info.version", spec=True))
    if info.get("description"):
        blocks.append(Block(str(info["description"]).strip(), "info.description"))
    for p_path, item in (spec.get("paths") or {}).items():
        if not isinstance(item, dict):
            continue
        for method in _METHODS:
            op = item.get(method)
            if not isinstance(op, dict):
                continue
            summary = op.get("summary") or op.get("description") or op.get("operationId") or ""
            text = f"{method.upper()} {p_path}"
            if summary:
                text += f" - {str(summary).strip()}"
            blocks.append(Block(text, f"{method.upper()} {p_path}", spec=True))
    schemas = ((spec.get("components") or {}).get("schemas")) or spec.get("definitions") or {}
    for name, schema in schemas.items():
        props = ", ".join(sorted((schema or {}).get("properties", {}))) if isinstance(schema, dict) else ""
        blocks.append(Block(f"Schema {name}" + (f": {props}" if props else ""), f"schema {name}", spec=True))
    return ParsedDocument(blocks, title=title)
