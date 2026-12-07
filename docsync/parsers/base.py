"""Parser interface (T12): documents become blocks of text with location hints."""

from __future__ import annotations

from dataclasses import dataclass, field


class ParseError(Exception):
    """Raised with a failure code from the adapter code list (``unreadable`` or ``parse_error``)."""

    def __init__(self, code: str = "parse_error"):
        super().__init__(code)
        self.code = code


@dataclass
class Block:
    text: str
    location: str = ""
    is_heading: bool = False
    level: int = 1
    cells: list[str] = field(default_factory=list)  # set for table rows
    spec: bool = False  # technical specification (OpenAPI)


@dataclass
class ParsedDocument:
    blocks: list[Block]
    title: str = ""
    best_effort: bool = False
