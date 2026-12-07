"""AES-256-GCM encryption for credentials stored in the local configuration file."""

from __future__ import annotations

import base64
import os
from pathlib import Path

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

PREFIX = "enc:"
_AAD = b"docsync-config-v1"


class CryptoError(Exception):
    pass


def generate_key_file(path: Path) -> None:
    path = Path(path)
    if path.exists():
        raise CryptoError("Key file already exists; refusing to overwrite it")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(base64.urlsafe_b64encode(AESGCM.generate_key(bit_length=256)).decode())
    try:
        path.chmod(0o600)
    except OSError:
        pass


def load_key(path: Path) -> bytes:
    try:
        key = base64.urlsafe_b64decode(Path(path).read_text().strip())
    except (OSError, ValueError) as exc:
        raise CryptoError("Key file is missing or unreadable") from exc
    if len(key) != 32:
        raise CryptoError("Key file does not hold a 256-bit key")
    return key


def encrypt(key: bytes, plaintext: str) -> str:
    nonce = os.urandom(12)
    blob = AESGCM(key).encrypt(nonce, plaintext.encode("utf-8"), _AAD)
    return PREFIX + base64.urlsafe_b64encode(nonce + blob).decode()


def decrypt(key: bytes, token: str) -> str:
    if not token.startswith(PREFIX):
        raise CryptoError("Value is not encrypted")
    try:
        raw = base64.urlsafe_b64decode(token[len(PREFIX) :])
        return AESGCM(key).decrypt(raw[:12], raw[12:], _AAD).decode("utf-8")
    except (InvalidTag, ValueError) as exc:
        raise CryptoError("Wrong key or damaged value") from exc
