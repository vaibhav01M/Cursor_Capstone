"""Domain rules (T06): normalization, stable IDs, number masking, pair keys."""

from __future__ import annotations

import hashlib
import re

FUNCTIONAL = "Functional"
NON_FUNCTIONAL = "Non-Functional"
BUSINESS_RULE = "Business Rule"
ASSUMPTION = "Assumption"
CONSTRAINT = "Constraint"
DEPENDENCY = "Dependency"
RISK = "Risk"
UNCATEGORIZED = "Uncategorized"

CATEGORIES = (FUNCTIONAL, NON_FUNCTIONAL, BUSINESS_RULE, ASSUMPTION, CONSTRAINT, DEPENDENCY, RISK)
ALL_CATEGORIES = CATEGORIES + (UNCATEGORIZED,)

NOT_FOUND = "Not Found"

_UNITS = (
    "%|ms|milliseconds?|seconds?|secs?|s|minutes?|mins?|hours?|days?|weeks?|months?|years?"
    "|bytes?|kb|mb|gb|tb|px|fps|users?|documents?|files?|requests?|sources?|attempts?"
    "|characters?|chars?|pages?"
)
_NUMBER_UNIT = re.compile(
    rf"(?<![\w.])(\d+(?:[.,]\d+)*)\s?({_UNITS})(?![A-Za-z0-9])", re.IGNORECASE
)


def normalize_text(text: str) -> str:
    """Trim, collapse whitespace, and case-fold."""
    return " ".join(text.split()).casefold()


def text_hash(text: str) -> str:
    return hashlib.sha256(normalize_text(text).encode("utf-8")).hexdigest()


def make_source_id(date_yyyymmdd: str, seq: int) -> str:
    return f"SRC-{date_yyyymmdd}-{seq:04d}"


def requirement_id(source_id: str, category: str, text: str) -> str:
    digest = hashlib.sha256(
        f"{source_id}|{category}|{normalize_text(text)}".encode()
    ).hexdigest()
    return "REQ-" + digest[:10]


def mask_numbers(text: str) -> tuple[str, tuple[str, ...]]:
    """Replace numbers that carry a unit with ``#``. Return the masked text and the values.

    Unitless numbers are left alone so ``Phase 1`` and ``Phase 2`` are never a conflict.
    """
    values: list[str] = []

    def repl(m: re.Match) -> str:
        values.append(f"{m.group(1)} {m.group(2).lower()}")
        return "#"

    masked = _NUMBER_UNIT.sub(repl, text)
    return normalize_text(masked), tuple(values)


def pair_key(text_a: str, text_b: str) -> str:
    a, b = sorted((text_hash(text_a), text_hash(text_b)))
    return hashlib.sha256(f"{a}|{b}".encode()).hexdigest()[:24]


def single_key(text: str) -> str:
    return hashlib.sha256(f"single|{text_hash(text)}".encode()).hexdigest()[:24]


def numeric_conflict(cat_a: str, text_a: str, cat_b: str, text_b: str) -> tuple[str, str] | None:
    """Return the two differing value lists if the statements conflict, else None."""
    if cat_a != cat_b or cat_a == UNCATEGORIZED:
        return None
    masked_a, vals_a = mask_numbers(text_a)
    masked_b, vals_b = mask_numbers(text_b)
    if not vals_a or masked_a != masked_b or vals_a == vals_b:
        return None
    return ", ".join(vals_a), ", ".join(vals_b)
