"""Configuration loader and startup validation (T02, T05).

The config file is JSON. Any string value that starts with ``enc:`` is decrypted with the
AES-256-GCM key named by ``DOCSYNC_KEY_FILE``. Validation errors name the missing key and
never its value.
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import urlparse

from docsync.security import crypto

MAX_UPLOAD_BYTES = 200 * 1024 * 1024
MAX_UNCOMPRESSED_BYTES = 1024 * 1024 * 1024
MIN_POLL_SECONDS = 60
MAX_POLL_SECONDS = 24 * 60 * 60
DEFAULT_POLL_SECONDS = 15 * 60

GITHUB_REQUIRED = ("owner", "repo", "branch", "token")


class ConfigError(Exception):
    """Raised with a message that names a key, never a value."""


@dataclass
class Config:
    upload_dir: Path
    db_path: Path
    poll_interval_seconds: int = DEFAULT_POLL_SECONDS
    max_upload_bytes: int = MAX_UPLOAD_BYTES
    max_uncompressed_bytes: int = MAX_UNCOMPRESSED_BYTES
    parse_timeout_seconds: float = 30.0
    max_parallel_parses: int = 4
    lease_seconds: int = 60
    test_mode: bool = False
    jira: dict = field(default_factory=dict)
    confluence: dict = field(default_factory=dict)
    sharepoint: dict = field(default_factory=dict)
    github: dict = field(default_factory=dict)

    def section(self, name: str, required: tuple[str, ...]) -> dict:
        data = getattr(self, name, {}) or {}
        for key in required:
            if not data.get(key):
                raise ConfigError(f"Missing configuration key: {name}.{key}")
        return data

    def allowed_hosts(self) -> set[str]:
        hosts: set[str] = set()
        for name in ("jira", "confluence"):
            base = (getattr(self, name) or {}).get("base_url")
            if base:
                hosts.add((urlparse(base).hostname or "").lower())
        gh = (self.github or {}).get("base_url") or "https://api.github.com"
        hosts.add((urlparse(gh).hostname or "").lower())
        sp = self.sharepoint or {}
        if sp:
            hosts.add("graph.microsoft.com")
            hosts.add("login.microsoftonline.com")
            hosts.update(h.lower() for h in sp.get("allowed_hosts", []))
            for key in ("graph_base_url", "login_base_url"):
                if sp.get(key):
                    hosts.add((urlparse(sp[key]).hostname or "").lower())
        hosts.discard("")
        return hosts

    def public_view(self) -> dict:
        """Safe summary for logs. Never includes credentials."""
        return {
            "upload_dir": str(self.upload_dir),
            "db_path": str(self.db_path),
            "poll_interval_seconds": self.poll_interval_seconds,
            "test_mode": self.test_mode,
            "sections": [n for n in ("jira", "confluence", "sharepoint", "github") if getattr(self, n)],
        }


def _decrypt_tree(value, key: bytes | None):
    if isinstance(value, dict):
        return {k: _decrypt_tree(v, key) for k, v in value.items()}
    if isinstance(value, list):
        return [_decrypt_tree(v, key) for v in value]
    if isinstance(value, str) and value.startswith(crypto.PREFIX):
        if key is None:
            raise ConfigError("Encrypted values found but DOCSYNC_KEY_FILE is not set")
        try:
            return crypto.decrypt(key, value)
        except crypto.CryptoError as exc:
            raise ConfigError("An encrypted configuration value could not be decrypted") from exc
    return value


def load_config(path: str | os.PathLike | None = None, env: dict | None = None) -> Config:
    env = os.environ if env is None else env
    path = Path(path or env.get("DOCSYNC_CONFIG", "data/config.json"))
    if not path.is_file():
        raise ConfigError(f"Configuration file not found: {path.name}")
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise ConfigError("Configuration file is not valid JSON") from exc
    if not isinstance(raw, dict):
        raise ConfigError("Configuration file must hold a JSON object")

    key = None
    key_file = env.get("DOCSYNC_KEY_FILE")
    if key_file:
        try:
            key = crypto.load_key(Path(key_file))
        except crypto.CryptoError as exc:
            raise ConfigError(f"Key file problem: {exc}") from exc
    raw = _decrypt_tree(raw, key)

    base = path.parent
    test_mode = env.get("SYNC_TEST_MODE") == "1"
    cfg = Config(
        upload_dir=Path(raw.get("upload_dir") or base / "uploads"),
        db_path=Path(raw.get("db_path") or base / "docsync.db"),
        poll_interval_seconds=int(raw.get("poll_interval_seconds", DEFAULT_POLL_SECONDS)),
        max_upload_bytes=int(raw.get("max_upload_bytes", MAX_UPLOAD_BYTES)),
        max_uncompressed_bytes=int(raw.get("max_uncompressed_bytes", MAX_UNCOMPRESSED_BYTES)),
        parse_timeout_seconds=float(raw.get("parse_timeout_seconds", 30.0)),
        max_parallel_parses=int(raw.get("max_parallel_parses", 4)),
        lease_seconds=int(raw.get("lease_seconds", 60)),
        test_mode=test_mode,
        jira=raw.get("jira") or {},
        confluence=raw.get("confluence") or {},
        sharepoint=raw.get("sharepoint") or {},
        github=raw.get("github") or {},
    )
    validate(cfg)
    return cfg


def validate(cfg: Config) -> None:
    if not MIN_POLL_SECONDS <= cfg.poll_interval_seconds <= MAX_POLL_SECONDS:
        raise ConfigError("poll_interval_seconds must be between 60 and 86400")
    if cfg.max_parallel_parses < 1:
        raise ConfigError("max_parallel_parses must be at least 1")
    cfg.section("github", GITHUB_REQUIRED)
    for name, keys in (
        ("jira", ("base_url", "email", "api_token")),
        ("confluence", ("base_url", "email", "api_token")),
        ("sharepoint", ("tenant_id", "client_id", "client_secret", "allowed_hosts")),
    ):
        if getattr(cfg, name):
            cfg.section(name, keys)
