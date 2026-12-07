"""Deterministic rule-based classifier (T23).

Headings and labels such as ``FR-``, ``NFR-``, ``Acceptance Criteria``, and ``Business Rules``
map to categories. Source labels are removed from the statement text and kept as the location
hint. Nothing is invented: a statement is only text that appears in the source.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from docsync.domain import rules
from docsync.parsers.base import Block, ParsedDocument

MAX_TEXT = 2000

_SECTIONS: list[tuple[re.Pattern, str, str]] = [
    (
        re.compile(
            r"^(non[- ]?functional requirements?|nfrs?|quality attributes?|performance requirements?"
            r"|scalability requirements?|security requirements?|availability requirements?"
            r"|reliability requirements?|disaster recovery requirements?"
            r"|accessibility requirements?|compliance requirements?)$"
        ),
        "cat",
        rules.NON_FUNCTIONAL,
    ),
    (
        re.compile(
            r"^(functional requirements?|frs?|features?|business flows?|user actions?"
            r"|system actions?|input fields?|output fields?|validation rules?)$"
        ),
        "cat",
        rules.FUNCTIONAL,
    ),
    (re.compile(r"^business rules?$"), "cat", rules.BUSINESS_RULE),
    (re.compile(r"^assumptions?$"), "cat", rules.ASSUMPTION),
    (re.compile(r"^constraints?$"), "cat", rules.CONSTRAINT),
    (re.compile(r"^dependenc(?:y|ies)$"), "cat", rules.DEPENDENCY),
    (re.compile(r"^risks?$"), "cat", rules.RISK),
    (re.compile(r"^(acceptance criteria|acs?)$"), "info", "acceptance_criterion"),
    (re.compile(r"^user stor(?:y|ies)$"), "info", "user_story"),
    (re.compile(r"^stakeholders?$"), "info", "stakeholder"),
    (re.compile(r"^business requirements?$"), "info", "business_requirement"),
    (re.compile(r"^(out of scope|non[- ]?goals?)$"), "skip", ""),
]

_LABEL = r"(?:N?FR|BR|AC|REQ|R)[-_ ]?\d+[a-z]?"
_LABEL_PREFIX = re.compile(rf"^\s*({_LABEL})\s*[|:.)\u2013\u2014-]\s*(?=\S)", re.IGNORECASE)
_LABEL_CELL = re.compile(rf"^{_LABEL}$", re.IGNORECASE)
_HEADER_CELL = {"id", "rule id", "req id", "requirement id", "#", "no", "no.", "ref"}
_USER_STORY = re.compile(r"^\s*as an?\b.+?\bi (?:want|need|would like)\b", re.IGNORECASE | re.S)
_FIELD = re.compile(
    r"^\s*(project(?: name)?|feature(?: name)?|epic|stakeholders?)\s*[:\-]\s*(\S.*)$", re.IGNORECASE
)
_MODAL = re.compile(r"\b(shall|must|should|will)\b", re.IGNORECASE)

_FIELD_KIND = {
    "project": "project_name",
    "project name": "project_name",
    "feature": "feature_name",
    "feature name": "feature_name",
    "epic": "epic",
    "stakeholder": "stakeholder",
    "stakeholders": "stakeholder",
}

_NFR_SUBTYPES = [
    ("Disaster Recovery", r"disaster|backup|restore"),
    ("Accessibility", r"wcag|accessib|screen reader|keyboard"),
    ("Compliance", r"complian|retention|retain|gdpr|privacy|audit|regulat"),
    ("Security", r"encrypt|tls|aes|rbac|access control|secret|credential|authenticat|authoriz"),
    ("Availability", r"availab|uptime"),
    ("Scalability", r"concurren|scal|horizontal|files up to|up to \d+"),
    ("Reliability", r"reliab|success rate|accuracy|recover|retry|failure"),
    ("Performance", r"second|latency|response time|throughput|within \d"),
]
_FR_SUBTYPES = [
    ("Validation", r"validat|must be valid|format"),
    ("Output", r"display|show|generate|output|report|download|send|publish|push|commit"),
    ("Input", r"input|enter|provide|upload|accept|retrieve|connect"),
    ("Flow", r"\bthen\b|after|workflow|\bflow\b|step"),
]


@dataclass
class ClassifyResult:
    statements: list[dict] = field(default_factory=list)
    info: list[dict] = field(default_factory=list)


def _clean(text: str) -> str:
    return " ".join(text.split())[:MAX_TEXT]


def _section_key(text: str) -> str:
    t = re.sub(r"^[\s\d.)#*_\-]+", "", text.strip())
    t = re.sub(r"[\s:*_]+$", "", t)
    return t.casefold()


def match_section(text: str) -> tuple[str, str] | None:
    if len(text) > 60:
        return None
    key = _section_key(text)
    for pattern, kind, value in _SECTIONS:
        if pattern.match(key):
            return kind, value
    return None


def _subtype(category: str, text: str) -> str:
    table = {rules.NON_FUNCTIONAL: _NFR_SUBTYPES, rules.FUNCTIONAL: _FR_SUBTYPES}.get(category)
    if not table:
        return ""
    low = text.casefold()
    for name, pattern in table:
        if re.search(pattern, low):
            return name
    return "General" if category == rules.NON_FUNCTIONAL else "Behavior"


def _label_category(label: str) -> str | None:
    up = label.upper()
    if up.startswith("NFR"):
        return rules.NON_FUNCTIONAL
    if up.startswith("FR"):
        return rules.FUNCTIONAL
    if up.startswith("BR"):
        return rules.BUSINESS_RULE
    return None


def _split_label(block: Block) -> tuple[str, str]:
    """Return (label, statement text). The label is not part of the statement."""
    if block.cells and len(block.cells) >= 2 and _LABEL_CELL.match(block.cells[0].strip()):
        rest = " ".join(c for c in block.cells[1:] if c)
        return block.cells[0].strip(), rest
    if block.cells and block.cells[0].strip().casefold() in _HEADER_CELL:
        return "", ""
    m = _LABEL_PREFIX.match(block.text)
    if m:
        return m.group(1).strip(), block.text[m.end() :]
    return "", block.text


def classify(doc: ParsedDocument) -> ClassifyResult:
    result = ClassifyResult()
    section: tuple[str, str] | None = None
    section_level = 0

    def add_info(kind: str, text: str, location: str) -> None:
        text = _clean(text)
        if text:
            result.info.append({"kind": kind, "text": text, "location": location})

    def add_statement(category: str, text: str, location: str) -> None:
        text = _clean(text)
        if len(text) >= 4:
            result.statements.append(
                {
                    "category": category,
                    "subtype": _subtype(category, text),
                    "text": text,
                    "location": location,
                }
            )

    for block in doc.blocks:
        text = block.text.strip()
        if not text:
            continue

        found = match_section(text) if (block.is_heading or len(text) <= 60) else None
        if found and not block.cells:
            section, section_level = found, block.level if block.is_heading else 1
            continue
        if block.is_heading:
            heading_field = _FIELD.match(text)
            if heading_field:
                add_info(_FIELD_KIND[heading_field.group(1).casefold()], heading_field.group(2), block.location)
            if section is not None and block.level <= section_level:
                section = None
            continue

        if block.spec:
            add_info("technical_spec", text, block.location)
            continue

        field_match = _FIELD.match(text)
        if field_match and not block.cells:
            add_info(_FIELD_KIND[field_match.group(1).casefold()], field_match.group(2), block.location)
            continue

        label, body = _split_label(block)
        body = body.strip()
        if not body or body.endswith(":") or len(body) < 4:
            continue

        if _USER_STORY.match(body):
            add_info("user_story", body, block.location)
            continue

        loc = " / ".join(p for p in (label, block.location) if p)
        if label.upper().startswith("AC"):
            add_info("acceptance_criterion", body, loc)
            continue

        if label.upper().startswith("BR") and section == ("info", "business_requirement"):
            add_info("business_requirement", body, loc)
            continue

        category = _label_category(label) if label else None
        if category is None and section is not None:
            kind, value = section
            if kind == "skip":
                continue
            if kind == "info":
                add_info(value, body, loc)
                continue
            category = value
        if category:
            add_statement(category, body, loc)
        elif len(body) > 20 and _MODAL.search(body):
            add_statement(rules.UNCATEGORIZED, body, loc)
    return result
