"""Adapter interface (T10): bytes plus a fingerprint, or a failure code with a fixed message."""

from __future__ import annotations

from dataclasses import dataclass, field

# Fixed message per failure code. Exception text, response bodies, and URLs with query strings
# are never shown or logged.
MESSAGES = {
    "missing": "The file could not be found.",
    "empty": "The source is empty.",
    "unreadable": "The source could not be read.",
    "not_found": "The item was not found at the source.",
    "forbidden": "Access to the source was refused. Check the configured credentials.",
    "too_large": "The file is larger than the allowed limit.",
    "unsupported": "This file type is not supported.",
    "timeout": "Processing took longer than the allowed time.",
    "parse_error": "The content could not be parsed.",
    "unreachable": "The remote system could not be reached.",
    "not_configured": "This source type is not configured.",
    "url_invalid": "The address is not valid.",
    "url_not_https": "Only https addresses are allowed.",
    "host_not_allowed": "The address points to a host that is not allowed.",
    "path_outside_upload_dir": "The file path is outside the upload directory.",
    "process_restart": "The process restarted before the run finished.",
    "push_rejected": "GitHub rejected the push. The branch may be protected.",
    "github_auth": "GitHub refused the configured token.",
    "github_unreachable": "GitHub could not be reached.",
    "branch_not_found": "The configured branch was not found.",
    "all_sources_failed": "Every source in this run failed.",
    "internal_error": "The run stopped because of an internal error. Try again; if it repeats, see the audit log.",
}

# A failure on the same fingerprint will not succeed later, so the poller does not retry it.
PERMANENT_CODES = {"parse_error", "unsupported", "too_large", "empty"}


def message_for(code: str | None) -> str:
    if not code:
        return ""
    return MESSAGES.get(code, "The operation failed.")


class AdapterError(Exception):
    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


@dataclass
class FetchResult:
    path: str  # file on disk holding the document bytes
    kind: str  # parser kind: txt, md, json, openapi, pdf, docx, doc, xlsx, xls, jira, confluence
    fingerprint: str
    name: str = ""
    recency: str = ""
    fp_stat: str = ""
    temporary: bool = False  # True if the worker should delete ``path`` afterwards
    meta: dict = field(default_factory=dict)


class Adapter:
    source_type = ""

    def fingerprint(self, source: dict) -> str:
        """Cheap change check. May contact the remote system."""
        raise NotImplementedError

    def fetch(self, source: dict) -> FetchResult:
        raise NotImplementedError
