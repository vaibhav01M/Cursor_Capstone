"""Local file adapter and upload handling (T11)."""

from __future__ import annotations

import hashlib
import re
import zipfile
from collections.abc import Iterator
from pathlib import Path

from docsync.adapters.base import Adapter, AdapterError, FetchResult
from docsync.parsers import kind_for_name
from docsync.security.guards import GuardError, resolve_under

_ZIP_KINDS = {"docx", "xlsx"}
_MAGIC = {
    "pdf": (b"%PDF",),
    "docx": (b"PK\x03\x04",),
    "xlsx": (b"PK\x03\x04",),
    "doc": (b"\xd0\xcf\x11\xe0",),
    "xls": (b"\xd0\xcf\x11\xe0",),
}


def safe_name(name: str) -> str:
    base = Path(name.replace("\\", "/")).name
    base = re.sub(r"[^A-Za-z0-9._-]", "_", base).strip("._") or "file"
    return base[:120]


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def stat_signature(path: Path) -> str:
    st = path.stat()
    return f"{st.st_size}:{st.st_mtime_ns}"


def check_file_kind(path: Path, kind: str, max_uncompressed: int) -> None:
    """Reject files whose content does not match their type, or that expand too far."""
    try:
        with open(path, "rb") as fh:
            head = fh.read(8)
    except OSError:
        raise AdapterError("unreadable") from None
    magic = _MAGIC.get(kind)
    if magic and not any(head.startswith(m) for m in magic):
        raise AdapterError("unreadable")
    if kind in _ZIP_KINDS:
        try:
            with zipfile.ZipFile(path) as zf:
                total = sum(i.file_size for i in zf.infolist())
        except zipfile.BadZipFile:
            raise AdapterError("unreadable") from None
        if total > max_uncompressed:
            raise AdapterError("too_large")


class UploadSink:
    """Receives an upload piece by piece and enforces the size limit on the bytes received.

    A rejected upload deletes its partial file. ``finish`` returns the saved path and kind.
    """

    def __init__(self, filename: str, dest_dir: Path, stem: str, max_bytes: int, max_uncompressed: int):
        self.kind = kind_for_name(filename)
        if self.kind is None:
            raise AdapterError("unsupported")
        dest_dir = Path(dest_dir)
        dest_dir.mkdir(parents=True, exist_ok=True)
        self.target = dest_dir / f"{stem}-{safe_name(filename)}"
        self.max_bytes = max_bytes
        self.max_uncompressed = max_uncompressed
        self.total = 0
        self._out = open(self.target, "wb")  # noqa: SIM115 - closed in finish/abort

    def write(self, chunk: bytes) -> None:
        self.total += len(chunk)
        if self.total > self.max_bytes:
            self.abort()
            raise AdapterError("too_large")
        self._out.write(chunk)

    def abort(self) -> None:
        if not self._out.closed:
            self._out.close()
        self.target.unlink(missing_ok=True)

    def finish(self) -> tuple[Path, str]:
        self._out.close()
        try:
            if self.total == 0:
                raise AdapterError("empty")
            check_file_kind(self.target, self.kind, self.max_uncompressed)
        except BaseException:
            self.target.unlink(missing_ok=True)
            raise
        return self.target, self.kind


def save_upload(
    chunks: Iterator[bytes],
    filename: str,
    dest_dir: Path,
    stem: str,
    max_bytes: int,
    max_uncompressed: int,
) -> tuple[Path, str]:
    """Stream chunks to disk through an UploadSink."""
    sink = UploadSink(filename, dest_dir, stem, max_bytes, max_uncompressed)
    try:
        for chunk in chunks:
            sink.write(chunk)
    except BaseException:
        sink.abort()
        raise
    return sink.finish()


class FileAdapter(Adapter):
    source_type = "file"

    def __init__(self, upload_dir: Path, max_bytes: int, max_uncompressed: int):
        self.upload_dir = Path(upload_dir)
        self.max_bytes = max_bytes
        self.max_uncompressed = max_uncompressed

    def _path(self, source: dict) -> Path:
        try:
            return resolve_under(self.upload_dir, source["location"])
        except GuardError as exc:
            raise AdapterError(exc.code) from None

    def fingerprint(self, source: dict) -> str:
        path = self._path(source)
        if not path.is_file():
            raise AdapterError("missing")
        sig = stat_signature(path)
        if source.get("fp_stat") == sig and source.get("fingerprint"):
            return source["fingerprint"]  # size and mtime unchanged: skip hashing
        return sha256_file(path)

    def fetch(self, source: dict) -> FetchResult:
        path = self._path(source)
        if not path.is_file():
            raise AdapterError("missing")
        size = path.stat().st_size
        if size == 0:
            raise AdapterError("empty")
        if size > self.max_bytes:
            raise AdapterError("too_large")
        kind = kind_for_name(path.name)
        if kind is None:
            raise AdapterError("unsupported")
        check_file_kind(path, kind, self.max_uncompressed)
        if kind in ("json", "openapi"):
            kind = _json_kind(path, kind)
        return FetchResult(
            path=str(path),
            kind=kind,
            fingerprint=sha256_file(path),
            name=source.get("display_name") or path.name,
            fp_stat=stat_signature(path),
            recency=_mtime_iso(path),
        )


def _json_kind(path: Path, kind: str) -> str:
    """A .json file that declares ``openapi`` or ``swagger`` is an API specification."""
    if kind == "openapi":
        return "openapi"
    try:
        head = path.read_bytes()[:4096].decode("utf-8", "ignore")
    except OSError:
        return kind
    return "openapi" if re.search(r'"(openapi|swagger)"\s*:', head) else "json"


def _mtime_iso(path: Path) -> str:
    from datetime import datetime, timezone

    return datetime.fromtimestamp(path.stat().st_mtime, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
