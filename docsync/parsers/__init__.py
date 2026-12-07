"""Parser registry. ``parse(kind, path, name)`` returns a ParsedDocument."""

from __future__ import annotations

from pathlib import Path

from docsync.parsers.base import ParsedDocument, ParseError

KINDS = (
    "txt", "md", "json", "openapi", "pdf", "docx", "doc", "xlsx", "xls", "jira", "confluence"
)

EXTENSION_KIND = {
    ".txt": "txt",
    ".md": "md",
    ".markdown": "md",
    ".json": "json",
    ".yaml": "openapi",
    ".yml": "openapi",
    ".pdf": "pdf",
    ".docx": "docx",
    ".doc": "doc",
    ".xlsx": "xlsx",
    ".xls": "xls",
}


def kind_for_name(name: str) -> str | None:
    return EXTENSION_KIND.get(Path(name).suffix.lower())


def parse(kind: str, path: str | Path, name: str = "") -> ParsedDocument:
    # Imported lazily so a child process only loads the parser it needs.
    if kind in ("txt", "md"):
        from docsync.parsers.text import parse_text

        return parse_text(path, markdown=(kind == "md"))
    if kind == "json":
        from docsync.parsers.text import parse_json

        return parse_json(path)
    if kind == "openapi":
        from docsync.parsers.openapi import parse_openapi

        return parse_openapi(path)
    if kind == "pdf":
        from docsync.parsers.pdf import parse_pdf

        return parse_pdf(path)
    if kind == "docx":
        from docsync.parsers.docx import parse_docx

        return parse_docx(path)
    if kind == "doc":
        from docsync.parsers.doc import parse_doc

        return parse_doc(path)
    if kind == "xlsx":
        from docsync.parsers.sheets import parse_xlsx

        return parse_xlsx(path)
    if kind == "xls":
        from docsync.parsers.sheets import parse_xls

        return parse_xls(path)
    if kind == "jira":
        from docsync.parsers.jira import parse_jira

        return parse_jira(path)
    if kind == "confluence":
        from docsync.parsers.html import parse_html

        return parse_html(path)
    raise ParseError("unsupported")


__all__ = ["KINDS", "ParsedDocument", "ParseError", "kind_for_name", "parse"]
