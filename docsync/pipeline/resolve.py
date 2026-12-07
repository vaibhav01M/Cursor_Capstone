"""Operator actions on conflicts and flagged statements. Resolutions are remembered by pair key."""

from __future__ import annotations

from docsync.audit import Audit
from docsync.clock import Clock
from docsync.db import Database
from docsync.security.redact import redact

PAIR_ACTIONS = ("keep_first", "keep_second", "keep_both", "merge")
FLAG_ACTIONS = ("keep", "merge")
MAX_MERGED = 2000


class ResolveError(Exception):
    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


def resolve_conflict(
    db: Database, audit: Audit, clock: Clock, conflict_id: int, action: str, merged_text: str | None
) -> tuple[int, bool]:
    """Store the operator's choice. Returns (run_id, no_open_conflicts_left_in_run)."""
    row = db.one("SELECT * FROM conflicts WHERE id=?", (conflict_id,))
    if not row:
        raise ResolveError("conflict_not_found")
    if row["state"] != "open":
        raise ResolveError("already_resolved")
    allowed = PAIR_ACTIONS if row["kind"] == "numeric" else FLAG_ACTIONS
    if action not in allowed:
        raise ResolveError("invalid_action")
    merged = None
    if action == "merge":
        merged = " ".join((merged_text or "").split())
        if len(merged) < 4:
            raise ResolveError("merged_text_required")
        merged = redact(merged[:MAX_MERGED])[0]
    now = clock.iso()
    with db.tx() as conn:
        conn.execute(
            "INSERT INTO resolutions(pair_key,action,merged_text,created_at) VALUES(?,?,?,?) "
            "ON CONFLICT(pair_key) DO UPDATE SET action=excluded.action, "
            "merged_text=excluded.merged_text, created_at=excluded.created_at",
            (row["pair_key"], action, merged, now),
        )
        conn.execute(
            "UPDATE conflicts SET state='resolved', resolution=?, resolved_at=? WHERE id=?",
            (action, now, conflict_id),
        )
        left = conn.execute(
            "SELECT COUNT(*) AS n FROM conflicts WHERE run_id=? AND state='open'", (row["run_id"],)
        ).fetchone()["n"]
    audit.log(
        "conflict_resolved", str(row["run_id"]),
        f"{row['req_a']}{' / ' + row['req_b'] if row['req_b'] else ''}: {action}",
    )
    return row["run_id"], left == 0


def flag_statement(db: Database, audit: Audit, clock: Clock, req_id: str) -> None:
    """Mark an Uncategorized statement for review. It holds the next finalization."""
    row = db.one("SELECT 1 FROM statements WHERE req_id=?", (req_id,))
    if not row:
        raise ResolveError("statement_not_found")
    db.execute(
        "INSERT OR IGNORE INTO flagged(req_id,created_at) VALUES(?,?)", (req_id, clock.iso())
    )
    audit.log("statement_flagged", req_id, "operator flagged a statement for review")
