"""Jira issue parser and the ``jira-adf`` flattener (T19).

The Jira adapter stores a normalized JSON document; this module turns it into blocks.
Atlassian Document Format (ADF) paragraphs, headings, lists, and tables are flattened to text.
"""

from __future__ import annotations

import json
from pathlib import Path

from docsync.parsers.base import Block, ParsedDocument, ParseError


def _inline(node) -> str:
    if isinstance(node, list):
        return "".join(_inline(n) for n in node)
    if not isinstance(node, dict):
        return ""
    t = node.get("type")
    if t == "text":
        return node.get("text", "")
    if t == "hardBreak":
        return " "
    if t in ("mention", "emoji", "inlineCard", "status"):
        attrs = node.get("attrs") or {}
        return str(attrs.get("text") or attrs.get("shortName") or attrs.get("url") or "")
    return _inline(node.get("content") or [])


def adf_blocks(adf, prefix: str = "description") -> list[Block]:
    """Flatten an ADF document into blocks. Tables become rows with cells."""
    blocks: list[Block] = []

    def walk(node, depth: int = 0) -> None:
        if isinstance(node, list):
            for n in node:
                walk(n, depth)
            return
        if not isinstance(node, dict):
            return
        t = node.get("type")
        loc = f"{prefix} #{len(blocks) + 1}"
        if t == "heading":
            level = int((node.get("attrs") or {}).get("level", 1))
            text = _inline(node.get("content")).strip()
            if text:
                blocks.append(Block(text, loc, True, level))
        elif t == "paragraph":
            text = _inline(node.get("content")).strip()
            if text:
                blocks.append(Block(text, loc))
        elif t == "listItem":
            for child in node.get("content") or []:
                if isinstance(child, dict) and child.get("type") in ("bulletList", "orderedList"):
                    walk(child, depth + 1)
                else:
                    text = _inline(child.get("content") if isinstance(child, dict) else child).strip()
                    if text:
                        blocks.append(Block(text, loc))
        elif t == "table":
            row_no = 0
            for row in node.get("content") or []:
                if not isinstance(row, dict) or row.get("type") != "tableRow":
                    continue
                row_no += 1
                cells = [_inline(c.get("content")).strip() for c in row.get("content") or []]
                if any(cells):
                    blocks.append(Block(" | ".join(cells), f"{prefix} table row {row_no}", cells=cells))
        elif t in ("codeBlock", "blockquote", "panel", "expand", "doc", "bulletList", "orderedList"):
            walk(node.get("content") or [], depth)
        else:
            walk(node.get("content") or [], depth)

    walk(adf)
    return blocks


def parse_jira(path: str | Path) -> ParsedDocument:
    try:
        issue = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise ParseError("parse_error") from exc
    if not isinstance(issue, dict) or not issue.get("key"):
        raise ParseError("parse_error")
    blocks: list[Block] = []
    key = issue["key"]
    project = issue.get("project") or {}
    if project.get("name") or project.get("key"):
        blocks.append(Block(f"Project: {project.get('name') or project.get('key')}", f"{key} project"))
    if issue.get("summary"):
        blocks.append(Block(f"Feature: {issue['summary']}", f"{key} summary"))
    if issue.get("issuetype") == "Epic":
        blocks.append(Block(f"Epic: {issue.get('summary', '')}", f"{key} epic"))
    elif issue.get("parent_summary"):
        blocks.append(Block(f"Epic: {issue['parent_summary']}", f"{key} parent"))
    people = [p for p in (issue.get("reporter"), issue.get("assignee")) if p]
    if people:
        blocks.append(Block("Stakeholders: " + ", ".join(dict.fromkeys(people)), f"{key} people"))
    description = issue.get("description")
    if isinstance(description, str):
        for n, line in enumerate(description.splitlines(), start=1):
            if line.strip():
                blocks.append(Block(line.strip(), f"{key} description line {n}"))
    elif description:
        blocks.extend(adf_blocks(description, prefix=f"{key} description"))
    return ParsedDocument(blocks, title=str(issue.get("summary") or key))
