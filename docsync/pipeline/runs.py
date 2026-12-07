"""Run manager (T27): creates runs, refuses overlap, tracks pending changes, recovers after a crash."""

from __future__ import annotations

from docsync.adapters.base import PERMANENT_CODES, AdapterError, message_for
from docsync.adapters.registry import AdapterRegistry
from docsync.audit import Audit
from docsync.clock import Clock
from docsync.db import Database
from docsync.pipeline import queue
from docsync.procinfo import owner_alive

ACTIVE = ("Queued", "Running", "Held for review")
PUBLISH_PENDING = "publish_pending"  # settings key: "1" while stored statements are unpublished


class RunManager:
    def __init__(self, db: Database, audit: Audit, clock: Clock, adapters: AdapterRegistry):
        self.db, self.audit, self.clock, self.adapters = db, audit, clock, adapters

    # -- queries -----------------------------------------------------------------------
    def busy_run(self) -> dict | None:
        row = self.db.one(
            f"SELECT * FROM runs WHERE state IN ({','.join('?' * len(ACTIVE))}) ORDER BY id DESC LIMIT 1",
            ACTIVE,
        )
        return dict(row) if row else None

    def needs_processing(self, source: dict, current_fp: str | None) -> bool:
        if current_fp is None:
            return True
        if current_fp == source.get("fingerprint") and source.get("current_version", 0) > 0:
            return False
        if current_fp == source.get("last_fail_fp") and source.get("last_failure") in PERMANENT_CODES:
            return False
        return True

    def fingerprint_of(self, source: dict) -> str | None:
        try:
            return self.adapters.for_source(source["type"]).fingerprint(source)
        except AdapterError:
            return None

    # -- starting runs -----------------------------------------------------------------
    def _create_run(self, trigger: str, sources: list[dict]) -> int | None:
        """Create a run and its jobs. The overlap check and the insert share one transaction, so
        two callers at the same moment cannot both start a run. Returns None if one is active."""
        now = self.clock.iso()
        with self.db.tx() as conn:
            if conn.execute(
                f"SELECT 1 FROM runs WHERE state IN ({','.join('?' * len(ACTIVE))})", ACTIVE
            ).fetchone():
                return None
            run_id = conn.execute(
                "INSERT INTO runs(state,trigger,created_at) VALUES(?,?,?)",
                ("Queued" if sources else "Running", trigger, now),
            ).lastrowid
            for s in sources:
                queue.enqueue(conn, run_id, s["source_id"], now)
                conn.execute("UPDATE sources SET pending=0 WHERE source_id=?", (s["source_id"],))
        self.audit.log(
            "sync_started", str(run_id), f"{trigger} run with {len(sources)} source(s)"
        )
        return run_id

    def has_jobs(self, run_id: int) -> bool:
        return self.db.one("SELECT 1 FROM jobs WHERE run_id=?", (run_id,)) is not None

    def publish_pending(self) -> bool:
        """True when stored statements have not been published yet (a push failed or was cut short)."""
        return self.db.get_setting(PUBLISH_PENDING) == "1"

    def start_manual(self) -> tuple[int | None, str]:
        """Manual sync. Local files are checked cheaply here. Remote sources are queued and
        their fingerprint is checked by the worker, so this request never waits on a remote call."""
        busy = self.busy_run()
        if busy:
            return None, f"busy:{busy['state']}"
        rows = [dict(r) for r in self.db.all("SELECT * FROM sources ORDER BY seq")]
        if not rows:
            return None, "no_sources"
        to_queue = []
        for s in rows:
            if s["type"] == "file":
                fp = self.fingerprint_of(s)  # None when the file is missing: queue it so it shows
                if self.needs_processing(s, fp):
                    to_queue.append(s)
            else:
                to_queue.append(s)
        if not to_queue:
            if self.publish_pending():
                # Nothing changed, but an earlier push did not complete: publish what is stored.
                run_id = self.start_review_run("republish")
                return (run_id, "started") if run_id else (None, "busy:Running")
            return None, "no_changes"
        run_id = self._create_run("manual", to_queue)
        if run_id is None:
            busy = self.busy_run()
            return None, f"busy:{busy['state'] if busy else 'Running'}"
        return run_id, "started"

    def start_from_poll(self, changed: list[dict]) -> int | None:
        if not changed:
            return None
        return self._create_run("poll", changed)

    def start_review_run(self, trigger: str = "review") -> int | None:
        """A run with no source jobs. ``review``: the operator flagged a statement while idle.
        ``republish``: an earlier push failed. The finalizer re-checks the stored statements."""
        return self._create_run(trigger, [])

    def mark_pending(self, sources: list[dict]) -> None:
        for s in sources:
            self.db.execute("UPDATE sources SET pending=1 WHERE source_id=?", (s["source_id"],))

    def start_pending(self) -> int | None:
        """A change found while a run was busy becomes a new run once the current one ends."""
        if self.busy_run():
            return None
        rows = [dict(r) for r in self.db.all("SELECT * FROM sources WHERE pending=1 ORDER BY seq")]
        if not rows:
            return None
        return self._create_run("poll", rows)

    # -- recovery ----------------------------------------------------------------------
    def recover(self) -> list[int]:
        """Fail runs whose jobs and finalizer hold no live lease. Mark their sources pending."""
        now = self.clock.time()
        failed: list[int] = []
        for run in [dict(r) for r in self.db.all("SELECT * FROM runs WHERE state='Running'")]:
            jobs = [dict(j) for j in self.db.all("SELECT * FROM jobs WHERE run_id=?", (run["id"],))]
            live = any(
                j["state"] == queue.CLAIMED
                and owner_alive(j["lease_owner"])
                and (j["lease_expires"] or 0) > now
                for j in jobs
            ) or bool(
                run["finalizer_owner"]
                and owner_alive(run["finalizer_owner"])
                and (run["finalizer_expires"] or 0) > now
            )
            if live:
                continue
            with self.db.tx() as conn:
                for j in jobs:
                    if j["state"] not in queue.TERMINAL:
                        conn.execute(
                            "UPDATE jobs SET state='Failed', failure_code='process_restart', "
                            "finished_at=?, lease_owner=NULL, lease_expires=NULL WHERE id=?",
                            (self.clock.iso(), j["id"]),
                        )
                        conn.execute(
                            "UPDATE sources SET pending=1 WHERE source_id=?", (j["source_id"],)
                        )
                conn.execute(
                    "UPDATE runs SET state='Failed', failure_reason='process_restart', finished_at=?, "
                    "finalizer_owner=NULL, finalizer_expires=NULL WHERE id=?",
                    (self.clock.iso(), run["id"]),
                )
            # New versions may have been stored without being published.
            self.db.set_setting(PUBLISH_PENDING, "1")
            self.audit.log("sync_failed", str(run["id"]), message_for("process_restart"))
            failed.append(run["id"])
        return failed
