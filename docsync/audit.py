"""Append-only audit writer (T08). Every detail passes through redaction first."""

from __future__ import annotations

from docsync.clock import Clock
from docsync.db import Database
from docsync.security.redact import redact

MAX_DETAIL = 600


class Audit:
    def __init__(self, db: Database, clock: Clock | None = None):
        self.db = db
        self.clock = clock or Clock()

    def log(self, kind: str, ref: str | None, detail: str) -> None:
        clean, _ = redact(detail)
        self.db.execute(
            "INSERT INTO audit(ts,kind,ref,detail) VALUES(?,?,?,?)",
            (self.clock.iso(), kind, ref, clean[:MAX_DETAIL]),
        )

    def log_many(self, conn, rows: list[tuple[str, str | None, str]]) -> None:
        """Insert several audit rows on an open transaction."""
        ts = self.clock.iso()
        conn.executemany(
            "INSERT INTO audit(ts,kind,ref,detail) VALUES(?,?,?,?)",
            [(ts, k, r, redact(d)[0][:MAX_DETAIL]) for k, r, d in rows],
        )

    def log_batch(self, rows: list[tuple[str, str | None, str]]) -> None:
        if not rows:
            return
        with self.db.tx() as conn:
            self.log_many(conn, rows)

    def recent(self, limit: int = 100):
        return self.db.all("SELECT * FROM audit ORDER BY id DESC LIMIT ?", (limit,))
