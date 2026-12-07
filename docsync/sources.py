"""Source records: registration and lookup."""

from __future__ import annotations

import uuid

from docsync.audit import Audit
from docsync.clock import Clock
from docsync.db import Database
from docsync.domain.rules import make_source_id


def add_source(
    db: Database,
    audit: Audit,
    clock: Clock,
    source_type: str,
    location: str,
    display_name: str,
) -> dict:
    now = clock.iso()
    date = now[:10].replace("-", "")
    with db.tx() as conn:
        cur = conn.execute(
            "INSERT INTO sources(source_id,type,location,display_name,created_at) VALUES(?,?,?,?,?)",
            (f"TMP-{uuid.uuid4().hex}", source_type, location, display_name, now),
        )
        source_id = make_source_id(date, cur.lastrowid)
        conn.execute("UPDATE sources SET source_id=? WHERE seq=?", (source_id, cur.lastrowid))
    audit.log("source_registered", source_id, f"{source_type}: {display_name}")
    return get_source(db, source_id)


def register_file(
    db: Database, audit: Audit, clock: Clock, location: str, display_name: str
) -> dict:
    """Register an already-saved upload (location is the file name inside the upload folder)."""
    return add_source(db, audit, clock, "file", location, display_name)


def replace_file(db: Database, audit: Audit, source_id: str, new_location: str, upload_dir) -> None:
    """Point a file source at a newly uploaded file and delete the old one."""
    from docsync.security.guards import GuardError, resolve_under

    row = db.one("SELECT location FROM sources WHERE source_id=?", (source_id,))
    db.execute("UPDATE sources SET location=?, last_status='New' WHERE source_id=?", (new_location, source_id))
    audit.log("source_replaced", source_id, "file replaced by a new upload")
    if row and row["location"] != new_location:
        try:
            resolve_under(upload_dir, row["location"]).unlink(missing_ok=True)
        except (GuardError, OSError):
            pass


def get_source(db: Database, source_id: str) -> dict | None:
    row = db.one("SELECT * FROM sources WHERE source_id=?", (source_id,))
    return dict(row) if row else None


def list_sources(db: Database) -> list[dict]:
    return [dict(r) for r in db.all("SELECT * FROM sources ORDER BY seq")]
