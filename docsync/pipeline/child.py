"""Parse and classify in a child process that the parent can kill at the time limit (C5, D5).

A thread cannot be stopped when the limit expires and would hold the interpreter lock while a
large file parses. A child process can be terminated and shares no lock with the web server.
``ProcessPoolExecutor`` cannot terminate one stuck task, so each job gets its own process.
"""

from __future__ import annotations

import multiprocessing as mp
import os
import time

from docsync.parsers.base import ParseError


def _child_main(conn, kind: str, path: str, name: str) -> None:
    try:
        if os.environ.get("SYNC_TEST_MODE") == "1" and name.startswith("slowparse"):
            time.sleep(120)  # test seam: lets tests exercise the time limit
        from docsync.extract.classifier import classify
        from docsync.parsers import parse

        doc = parse(kind, path, name)
        result = classify(doc)
        conn.send(
            {
                "ok": True,
                "statements": result.statements,
                "info": result.info,
                "best_effort": doc.best_effort,
            }
        )
    except ParseError as exc:
        conn.send({"ok": False, "code": exc.code})
    except MemoryError:
        conn.send({"ok": False, "code": "too_large"})
    except Exception:
        conn.send({"ok": False, "code": "parse_error"})
    finally:
        conn.close()


def parse_in_child(kind: str, path: str, name: str, timeout: float) -> dict:
    """Return the child's result dict, or ``{"ok": False, "code": "timeout"}``."""
    ctx = mp.get_context("spawn")
    parent, child = ctx.Pipe(duplex=False)
    proc = ctx.Process(target=_child_main, args=(child, kind, path, name), daemon=True)
    proc.start()
    child.close()
    try:
        if parent.poll(timeout):
            try:
                return parent.recv()
            except (EOFError, OSError):
                return {"ok": False, "code": "parse_error"}
        return {"ok": False, "code": "timeout"}
    finally:
        if proc.is_alive():
            proc.terminate()
            proc.join(5)
            if proc.is_alive():
                proc.kill()
                proc.join(5)
        parent.close()
