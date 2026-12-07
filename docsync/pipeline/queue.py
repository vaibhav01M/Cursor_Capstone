"""Document queue with leases (T25). Claims are conditional updates inside one transaction."""

from __future__ import annotations

from docsync.db import Database
from docsync.procinfo import owner_alive

QUEUED = "Queued"
CLAIMED = "Claimed"
DONE = "Done"
FAILED = "Failed"
TERMINAL = (DONE, FAILED)


def enqueue(conn, run_id: int, source_id: str, now_iso: str) -> int:
    return conn.execute(
        "INSERT INTO jobs(run_id,source_id,state,created_at) VALUES(?,?,?,?)",
        (run_id, source_id, QUEUED, now_iso),
    ).lastrowid


def claim_job(db: Database, owner: str, lease_seconds: int, now: float) -> dict | None:
    """Claim one job. An expired or dead-owner lease returns the job to the pool."""
    with db.tx() as conn:
        rows = conn.execute(
            "SELECT j.* FROM jobs j JOIN runs r ON r.id=j.run_id "
            "WHERE r.state IN ('Queued','Running') AND (j.state=? OR (j.state=? AND j.lease_expires<?)) "
            "ORDER BY j.id LIMIT 20",
            (QUEUED, CLAIMED, now),
        ).fetchall()
        if not rows:
            # Claimed with a live lease are skipped; claimed by a dead owner are recoverable.
            stale = conn.execute(
                "SELECT j.* FROM jobs j JOIN runs r ON r.id=j.run_id "
                "WHERE r.state IN ('Queued','Running') AND j.state=?",
                (CLAIMED,),
            ).fetchall()
            rows = [j for j in stale if not owner_alive(j["lease_owner"])][:1]
        if not rows:
            return None
        job = rows[0]
        conn.execute(
            "UPDATE jobs SET state=?, lease_owner=?, lease_expires=? WHERE id=?",
            (CLAIMED, owner, now + lease_seconds, job["id"]),
        )
        conn.execute("UPDATE runs SET state='Running' WHERE id=? AND state='Queued'", (job["run_id"],))
        return dict(conn.execute("SELECT * FROM jobs WHERE id=?", (job["id"],)).fetchone())


def renew(db: Database, job_id: int, owner: str, lease_seconds: int, now: float) -> bool:
    conn = db.connect()
    try:
        cur = conn.execute(
            "UPDATE jobs SET lease_expires=? WHERE id=? AND lease_owner=? AND state=?",
            (now + lease_seconds, job_id, owner, CLAIMED),
        )
        return cur.rowcount == 1
    finally:
        conn.close()


def complete(
    db: Database, job_id: int, state: str, now_iso: str, failure_code: str | None = None,
    changed: bool = False,
) -> None:
    """Finish a job. Only a job that is still Claimed can be finished, so a worker that lost its
    lease cannot overwrite the result of the worker that took over."""
    db.execute(
        "UPDATE jobs SET state=?, failure_code=?, changed=?, finished_at=?, lease_owner=NULL, "
        "lease_expires=NULL WHERE id=? AND state=?",
        (state, failure_code, 1 if changed else 0, now_iso, job_id, CLAIMED),
    )


def run_jobs_terminal(db: Database, run_id: int) -> bool:
    row = db.one(
        "SELECT COUNT(*) AS total, SUM(CASE WHEN state IN ('Done','Failed') THEN 1 ELSE 0 END) AS fin "
        "FROM jobs WHERE run_id=?",
        (run_id,),
    )
    return bool(row["total"]) and row["total"] == (row["fin"] or 0)


def claim_finalizer(db: Database, run_id: int, owner: str, lease_seconds: int, now: float) -> bool:
    """Exactly one process finalizes a run at a time."""
    with db.tx() as conn:
        run = conn.execute("SELECT * FROM runs WHERE id=?", (run_id,)).fetchone()
        if not run or run["state"] not in ("Queued", "Running", "Held for review"):
            return False
        held = run["finalizer_owner"] and (run["finalizer_expires"] or 0) > now
        if held and owner_alive(run["finalizer_owner"]):
            return False
        conn.execute(
            "UPDATE runs SET finalizer_owner=?, finalizer_expires=? WHERE id=?",
            (owner, now + lease_seconds, run_id),
        )
        return True


def release_finalizer(db: Database, run_id: int, owner: str) -> None:
    db.execute(
        "UPDATE runs SET finalizer_owner=NULL, finalizer_expires=NULL WHERE id=? AND finalizer_owner=?",
        (run_id, owner),
    )
