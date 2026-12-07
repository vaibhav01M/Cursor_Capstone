"""Legacy binary .doc parser (olefile). Best effort: tables and text boxes can be incomplete."""

from __future__ import annotations

import re
import struct
from pathlib import Path

from docsync.parsers.base import Block, ParsedDocument, ParseError


def _extract_word_text(data: bytes, table_stream: bytes | None) -> str:
    """Read the main text through the piece table (FIB + CLX). Falls back to a raw scan."""
    try:
        flags = struct.unpack_from("<H", data, 0x0A)[0]
        is_complex = bool(flags & 0x0004)  # fComplex: text may be in a piece table
        ccp_text = struct.unpack_from("<i", data, 0x4C)[0]
        fc_clx = struct.unpack_from("<i", data, 0x01A2)[0]
        lcb_clx = struct.unpack_from("<I", data, 0x01A6)[0]
        if table_stream and lcb_clx and ccp_text > 0:
            clx = table_stream[fc_clx : fc_clx + lcb_clx]
            i = 0
            while i < len(clx) and clx[i] == 1:  # skip Prc entries
                i += 3 + struct.unpack_from("<H", clx, i + 1)[0]
            if i < len(clx) and clx[i] == 2:
                size = struct.unpack_from("<I", clx, i + 1)[0]
                plc = clx[i + 5 : i + 5 + size]
                pieces = (size - 4) // 12
                cps = struct.unpack_from(f"<{pieces + 1}I", plc, 0)
                out = []
                for p in range(pieces):
                    pcd = plc[(pieces + 1) * 4 + p * 8 : (pieces + 1) * 4 + p * 8 + 8]
                    fc = struct.unpack_from("<I", pcd, 2)[0]
                    count = cps[p + 1] - cps[p]
                    if fc & 0x40000000:  # compressed (cp1252)
                        start = (fc & ~0x40000000) // 2
                        out.append(data[start : start + count].decode("cp1252", "replace"))
                    else:
                        start = fc
                        out.append(data[start : start + count * 2].decode("utf-16-le", "replace"))
                return "".join(out)[:ccp_text]
        del is_complex
    except (struct.error, IndexError):
        pass
    raw = re.findall(rb"[\x20-\x7e\r\n\t]{6,}", data)
    return b"\n".join(raw).decode("latin-1")


def parse_doc(path: str | Path) -> ParsedDocument:
    try:
        import olefile
    except ImportError as exc:  # pragma: no cover
        raise ParseError("unsupported") from exc
    try:
        ole = olefile.OleFileIO(str(path))
    except Exception as exc:
        raise ParseError("unreadable") from exc
    try:
        if not ole.exists("WordDocument"):
            raise ParseError("parse_error")
        data = ole.openstream("WordDocument").read()
        table = None
        for name in ("1Table", "0Table"):
            if ole.exists(name):
                table = ole.openstream(name).read()
                break
        text = _extract_word_text(data, table)
    finally:
        ole.close()
    blocks: list[Block] = []
    for n, line in enumerate(re.split(r"[\r\n\x07\x0b\x0c]+", text), start=1):
        line = re.sub(r"[\x00-\x08\x0e-\x1f]", "", line).strip()
        if len(line) >= 2:
            blocks.append(Block(line, f"paragraph {n}"))
    return ParsedDocument(blocks, best_effort=True)
