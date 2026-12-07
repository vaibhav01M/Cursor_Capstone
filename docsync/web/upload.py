"""Streamed multipart upload (T37). The request body is never held in memory or spooled by the
framework: file bytes go straight to an UploadSink, which enforces the size limit on the bytes
actually received (a lying Content-Length does not help an attacker)."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from python_multipart.multipart import MultipartParser, parse_options_header

from docsync.adapters.base import AdapterError
from docsync.adapters.files import UploadSink

MAX_FIELD_BYTES = 64 * 1024


@dataclass
class UploadResult:
    fields: dict[str, str] = field(default_factory=dict)
    path: Path | None = None
    filename: str = ""
    error: str | None = None


class _State:
    def __init__(self, dest_dir: Path, stem: str, max_bytes: int, max_uncompressed: int):
        self.dest_dir, self.stem = dest_dir, stem
        self.max_bytes, self.max_uncompressed = max_bytes, max_uncompressed
        self.result = UploadResult()
        self.headers: dict[str, str] = {}
        self._hname = b""
        self._hvalue = b""
        self.name = ""
        self.filename: str | None = None
        self.sink: UploadSink | None = None
        self.skip = False
        self.buf = bytearray()

    # parser callbacks ------------------------------------------------------------------
    def on_part_begin(self):
        self.headers, self._hname, self._hvalue = {}, b"", b""
        self.name, self.filename, self.sink, self.skip = "", None, None, False
        self.buf = bytearray()

    def on_header_field(self, data, start, end):
        self._hname += data[start:end]

    def on_header_value(self, data, start, end):
        self._hvalue += data[start:end]

    def on_header_end(self):
        self.headers[self._hname.decode("latin-1").lower()] = self._hvalue.decode("utf-8", "replace")
        self._hname, self._hvalue = b"", b""

    def on_headers_finished(self):
        _, params = parse_options_header(self.headers.get("content-disposition", ""))
        self.name = (params.get(b"name") or b"").decode("utf-8", "replace")
        raw = params.get(b"filename")
        self.filename = raw.decode("utf-8", "replace") if raw is not None else None
        if self.filename is not None:
            if self.name != "file" or self.result.error or self.result.path:
                self.skip = True
                return
            try:
                self.sink = UploadSink(
                    self.filename or "upload", self.dest_dir, self.stem, self.max_bytes, self.max_uncompressed
                )
            except AdapterError as exc:
                self.result.error = exc.code
                self.skip = True

    def on_part_data(self, data, start, end):
        if self.skip or self.result.error:
            return
        chunk = data[start:end]
        if self.sink is not None:
            try:
                self.sink.write(chunk)
            except AdapterError as exc:
                self.result.error = exc.code
                self.sink = None
        elif self.filename is None:
            self.buf += chunk
            if len(self.buf) > MAX_FIELD_BYTES:
                self.result.error = "too_large"

    def on_part_end(self):
        if self.sink is not None and not self.result.error:
            try:
                self.result.path, _ = self.sink.finish()
                self.result.filename = self.filename or ""
            except AdapterError as exc:
                self.result.error = exc.code
            self.sink = None
        elif self.filename is None and self.name and not self.result.error:
            self.result.fields[self.name] = bytes(self.buf).decode("utf-8", "replace")


async def read_upload(
    request, dest_dir: Path, stem: str, max_bytes: int, max_uncompressed: int
) -> UploadResult:
    ctype = request.headers.get("content-type", "")
    main, params = parse_options_header(ctype)
    boundary = params.get(b"boundary")
    if main != b"multipart/form-data" or not boundary:
        return UploadResult(error="no_file")
    state = _State(Path(dest_dir), stem, max_bytes, max_uncompressed)
    parser = MultipartParser(
        boundary,
        {
            "on_part_begin": state.on_part_begin,
            "on_header_field": state.on_header_field,
            "on_header_value": state.on_header_value,
            "on_header_end": state.on_header_end,
            "on_headers_finished": state.on_headers_finished,
            "on_part_data": state.on_part_data,
            "on_part_end": state.on_part_end,
        },
    )
    try:
        async for chunk in request.stream():
            parser.write(chunk)
            if state.result.error:
                break
        parser.finalize()
    except Exception:
        if state.sink is not None:
            state.sink.abort()
        state.result.error = state.result.error or "unreadable"
    if state.sink is not None:  # body ended in the middle of the file part
        state.sink.abort()
        state.result.error = state.result.error or "unreadable"
    if state.result.error and state.result.path:
        state.result.path.unlink(missing_ok=True)
        state.result.path = None
    if not state.result.error and state.result.path is None:
        state.result.error = "no_file"
    return state.result
