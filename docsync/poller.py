"""Poller (T34): holds a poller lease, checks fingerprints, records pending changes."""

from __future__ import annotations

import threading

from docsync.adapters.base import AdapterError
from docsync.adapters.registry import AdapterRegistry
from docsync.audit import Audit
from docsync.clock import Clock
from docsync.config import MAX_POLL_SECONDS, MIN_POLL_SECONDS, Config
from docsync.db import Database
from docsync.pipeline.runs import RunManager
from docsync.procinfo import OWNER, owner_alive


class Poller:
    def __init__(
        self, db: Database, audit: Audit, clock: Clock, cfg: Config,
        adapters: AdapterRegistry, runs: RunManager, finalizer=None,
    ):
        self.db, self.audit, self.clock, self.cfg = db, audit, clock, cfg
        self.adapters, self.runs, self.finalizer = adapters, runs, finalizer
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def interval(self) -> int:
        raw = self.db.get_setting("poll_interval_seconds")
        value = int(raw) if raw else self.cfg.poll_interval_seconds
        return max(MIN_POLL_SECONDS, min(MAX_POLL_SECONDS, value))

    # -- lease: only one process polls ---------------------------------------------------
    def _acquire(self) -> bool:
        now = self.clock.time()
        with self.db.tx() as conn:
            row = conn.execute("SELECT value FROM settings WHERE key='poller_lease'").fetchone()
            if row:
                owner, _, expires = row["value"].rpartition("|")
                if owner != OWNER and float(expires) > now and owner_alive(owner):
                    return False
            conn.execute(
                "INSERT INTO settings(key,value) VALUES('poller_lease',?) "
                "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                (f"{OWNER}|{now + max(self.interval() * 2, 120)}",),
            )
            return True

    # -- one attempt ---------------------------------------------------------------------
    def tick(self) -> str:
        """Run one poll attempt. Every attempt writes a status entry."""
        if not self._acquire():
            return "not_leader"
        sources = [dict(r) for r in self.db.all("SELECT * FROM sources ORDER BY seq")]
        changed: list[dict] = []
        errors = 0
        for s in sources:
            try:
                fp = self.adapters.for_source(s["type"]).fingerprint(s)
            except AdapterError as exc:
                errors += 1
                self.audit.log("poll_source_error", s["source_id"], exc.code)
                continue
            if self.runs.needs_processing(s, fp):
                changed.append(s)
        if not changed:
            result = "poll_failed" if sources and errors == len(sources) else "poll_unchanged"
            if result == "poll_unchanged" and self._republish():
                result = "poll_republish"
        elif self.runs.busy_run():
            self.runs.mark_pending(changed)
            result = "poll_busy"
        else:
            self.runs.start_from_poll(changed)
            result = "poll_run"
        self.audit.log(result, None, f"{len(changed)} changed of {len(sources)} source(s), {errors} error(s)")
        self.db.set_setting("last_poll_at", self.clock.iso())
        self.db.set_setting("last_poll_result", result)
        return result

    def _republish(self) -> bool:
        """Retry a push that failed earlier, once the system is idle."""
        if not (self.finalizer and self.runs.publish_pending()) or self.runs.busy_run():
            return False
        run_id = self.runs.start_review_run("republish")
        if run_id is None:
            return False
        self.finalizer.run_now(run_id)
        return True

    # -- thread ----------------------------------------------------------------------------
    def start(self) -> None:
        self._thread = threading.Thread(target=self._loop, name="docsync-poller", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=5)

    def _loop(self) -> None:
        waited = 0.0
        while not self._stop.wait(1.0):
            waited += 1.0
            if waited >= self.interval():
                waited = 0.0
                try:
                    self.tick()
                except Exception:
                    self.audit.log("poll_failed", None, "poll attempt failed")
