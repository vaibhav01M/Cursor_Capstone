"""Secret redaction. Best effort: a secret in an unknown format can pass through."""

from __future__ import annotations

import re

REDACTED = "[REDACTED]"

_WHOLE = [
    re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----.*?-----END [A-Z ]*PRIVATE KEY-----", re.S),
    re.compile(r"\bgithub_pat_[A-Za-z0-9_]{20,}"),
    re.compile(r"\bgh[pousr]_[A-Za-z0-9]{20,}"),
    re.compile(r"\bATATT[A-Za-z0-9_\-=]{20,}"),
    re.compile(r"\bAKIA[0-9A-Z]{16}\b"),
    re.compile(r"\beyJ[A-Za-z0-9_\-]{8,}\.[A-Za-z0-9_\-]{8,}\.[A-Za-z0-9_\-]{8,}"),
    re.compile(
        r"(?i)\b(?:proxy-)?authorization\s*[:=]\s*(?:bearer|basic|token)\s+[A-Za-z0-9._~+/\-=]+"
    ),
    re.compile(r"(?i)\bbearer\s+[A-Za-z0-9._~+/\-=]{12,}"),
]

_PAIR = re.compile(
    r"(?i)\b(password|passwd|secret|api[_-]?key|access[_-]?token|token|client[_-]?secret)"
    r"(\s*[:=]\s*)(?!\[REDACTED\])([^\s,;\"'&]{6,})"
)
_QUERY = re.compile(r"(?i)([?&](?:sig|token|access_token|signature)=)[^&\s#]+")


def redact(text: str) -> tuple[str, int]:
    """Return the text with secrets replaced and the number of replacements."""
    if not text:
        return text, 0
    count = 0
    for pattern in _WHOLE:
        text, n = pattern.subn(REDACTED, text)
        count += n
    text, n = _PAIR.subn(lambda m: f"{m.group(1)}{m.group(2)}{REDACTED}", text)
    count += n
    text, n = _QUERY.subn(lambda m: f"{m.group(1)}{REDACTED}", text)
    count += n
    return text, count


def strip_query(url: str) -> str:
    """Drop the query string and fragment from a URL before it is shown or logged."""
    return re.split(r"[?#]", url, maxsplit=1)[0]
