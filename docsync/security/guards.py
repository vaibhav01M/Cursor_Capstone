"""Path guard and outbound host guard (T04)."""

from __future__ import annotations

import ipaddress
from collections.abc import Iterable
from pathlib import Path
from urllib.parse import ParseResult, urlparse


class GuardError(Exception):
    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


def resolve_under(base: Path, candidate: str | Path) -> Path:
    """Resolve a path and require that it stays inside the base directory."""
    base_resolved = Path(base).resolve()
    cand = Path(candidate)
    target = (cand if cand.is_absolute() else base_resolved / cand).resolve()
    try:
        target.relative_to(base_resolved)
    except ValueError as exc:
        raise GuardError("path_outside_upload_dir") from exc
    return target


def is_loopback_host(host: str) -> bool:
    if host == "localhost":
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


class HostPolicy:
    """Only configured hosts, https only, exact host match, no private addresses.

    Loopback http is allowed only in test mode (SYNC_TEST_MODE=1).
    """

    def __init__(self, allowed_hosts: Iterable[str], test_mode: bool = False):
        self.allowed = {h.lower() for h in allowed_hosts if h}
        self.test_mode = test_mode

    def check(self, url: str) -> ParseResult:
        try:
            parsed = urlparse(url)
            host = (parsed.hostname or "").lower()
        except ValueError as exc:
            raise GuardError("url_invalid") from exc
        if not host or parsed.scheme not in ("http", "https"):
            raise GuardError("url_invalid")
        if parsed.username or parsed.password:
            raise GuardError("url_invalid")
        loopback = is_loopback_host(host)
        if parsed.scheme == "http" and not (self.test_mode and loopback):
            raise GuardError("url_not_https")
        if host not in self.allowed:
            raise GuardError("host_not_allowed")
        try:
            ip = ipaddress.ip_address(host)
        except ValueError:
            ip = None
        if ip is not None and (ip.is_private or ip.is_loopback or ip.is_link_local):
            if not (self.test_mode and ip.is_loopback):
                raise GuardError("host_not_allowed")
        if host == "localhost" and not self.test_mode:
            raise GuardError("host_not_allowed")
        return parsed
