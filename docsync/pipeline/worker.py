"""Worker (T26): claim a job, fetch, parse in a child process, store a new statement version."""

from __future__ import annotations

import os
import threading
import time
from collections.abc import Callable

from docsync.adapters.base import PERMANENT_CODES, AdapterError, message_for
from docsync.adapters.registry import AdapterRegistry
from docsync.audit import Audit
from docsync.clock import Clock
from docsync.config import Config
from docsync.db import Database
from docsync.domain import rules
from docsync.pipeline import queue
from docsync.pipeline.child import parse_in_child
from docsync.pipeline.runs import PUBLISH_PENDING
from docsync.procinfo import OWNER
from docsync.security.redact import redact


class LeaseLost(Exception):
    """This worker's lease expired and another worker took the job."""


class Worker:
    def __init__(
        self,
        db: Database,
        audit: Audit,
        clock: Clock,
        cfg: Config,
        adapters: AdapterRegistry,
        on_job_finished: Callable[[int], None] | None = None,
    ):
        self.db, self.audit, self.clock, self.cfg, self.adapters = db, audit, clock, cfg, adapters
        self.on_job_finished = on_job_finished
        self._stop = threading.Event()
        self._threads: list[threading.Thread] = []

    # -- service loop ------------------------------------------------------------------
    def start(self) -> None:
        for n in range(self.cfg.max_parallel_parses):
            t = threading.Thread(target=self._loop, name=f"docsync-worker-{n}", daemon=True)
            t.start()
            self._threads.append(t)

    def stop(self) -> None:
        self._stop.set()
        for t in self._threads:
            t.join(timeout=5)

    def _loop(self) -> None:
        while not self._stop.is_set():
            try:
                worked = self.process_next()
            except Exception:  # keep the loop alive; a safe reason is already audited
                worked = False
            if not worked:
                time.sleep(0.2)

    # -- one job -----------------------------------------------------------------------
    def process_next(self) -> bool:
        job = queue.claim_job(self.db, OWNER, self.cfg.lease_seconds, self.clock.time())
        if not job:
            return False
        try:
            self._process(job)
        finally:
            if self.on_job_finished:
                self.on_job_finished(job["run_id"])
        return True

    def _fail(self, job: dict, source: dict, code: str, fp: str | None = None) -> None:
        queue.complete(self.db, job["id"], queue.FAILED, self.clock.iso(), failure_code=code)
        self.db.execute(
            "UPDATE sources SET last_status='Failed', last_failure=?, last_fail_fp=?, last_checked=? "
            "WHERE source_id=?",
            (code, fp if code in PERMANENT_CODES else None, self.clock.iso(), source["source_id"]),
        )
        self.audit.log("source_failed", source["source_id"], f"{code}: {message_for(code)}")

    def _process(self, job: dict) -> None:
        source = dict(self.db.one("SELECT * FROM sources WHERE source_id=?", (job["source_id"],)))
        fetched = None
        try:
            adapter = self.adapters.for_source(source["type"])
            if source["type"] != "file":
                fp = adapter.fingerprint(source)
                if fp == source["fingerprint"] and source["current_version"] > 0:
                    queue.complete(self.db, job["id"], queue.DONE, self.clock.iso(), changed=False)
                    self.db.execute(
                        "UPDATE sources SET last_status='OK', last_failure=NULL, last_checked=? "
                        "WHERE source_id=?",
                        (self.clock.iso(), source["source_id"]),
                    )
                    return
            fetched = adapter.fetch(source)
            queue.renew(self.db, job["id"], OWNER, self.cfg.lease_seconds, self.clock.time())
            result = parse_in_child(
                fetched.kind, fetched.path, fetched.name, self.cfg.parse_timeout_seconds
            )
            if not result.get("ok"):
                self._fail(job, source, result.get("code", "parse_error"), fetched.fingerprint)
                return
            self._store(job, source, fetched, result)
        except LeaseLost:
            return
        except AdapterError as exc:
            self._fail(job, source, exc.code, fetched.fingerprint if fetched else None)
        except Exception:
            self._fail(job, source, "parse_error", fetched.fingerprint if fetched else None)
        finally:
            if fetched and fetched.temporary:
                try:
                    os.unlink(fetched.path)
                except OSError:
                    pass

    def _store(self, job: dict, source: dict, fetched, result: dict) -> None:
        version = source["current_version"] + 1
        now = self.clock.iso()
        redactions = 0
        stmts, info = [], []
        for s in result["statements"]:
            text, n = redact(s["text"])
            redactions += n
            stmts.append((s, text))
        for i in result["info"]:
            text, n = redact(i["text"])
            redactions += n
            info.append((i, text))
        with self.db.tx() as conn:
            claimed = conn.execute(
                "UPDATE jobs SET state='Done', changed=1, finished_at=?, lease_owner=NULL, "
                "lease_expires=NULL WHERE id=? AND state='Claimed'",
                (now, job["id"]),
            )
            if claimed.rowcount != 1:
                raise LeaseLost  # another worker took this job; store nothing
            conn.execute(
                "INSERT INTO settings(key,value) VALUES(?, '1') "
                "ON CONFLICT(key) DO UPDATE SET value='1'",
                (PUBLISH_PENDING,),
            )
            conn.executemany(
                "INSERT INTO statements(req_id,source_id,version,category,subtype,text,location,created_at) "
                "VALUES(?,?,?,?,?,?,?,?)",
                [
                    (
                        rules.requirement_id(source["source_id"], s["category"], text),
                        source["source_id"], version, s["category"], s.get("subtype", ""), text,
                        redact(s["location"])[0], now,
                    )
                    for s, text in stmts
                ],
            )
            conn.executemany(
                "INSERT INTO info_items(source_id,version,kind,text,location) VALUES(?,?,?,?,?)",
                [(source["source_id"], version, i["kind"], text, redact(i["location"])[0]) for i, text in info],
            )
            conn.execute(
                "UPDATE sources SET current_version=?, fingerprint=?, fp_stat=?, recency=?, "
                "best_effort=?, last_status='OK', last_failure=NULL, last_fail_fp=NULL, last_checked=? "
                "WHERE source_id=?",
                (
                    version, fetched.fingerprint, fetched.fp_stat, fetched.recency,
                    1 if result.get("best_effort") else 0, now, source["source_id"],
                ),
            )
            conn.execute(
                "UPDATE runs SET redactions=redactions+? WHERE id=?", (redactions, job["run_id"])
            )
            self.audit.log_many(
                conn,
                [("source_extracted", source["source_id"], f"version {version}, fp {fetched.fingerprint[:16]}")]
                + [
                    (
                        "requirement_extracted",
                        source["source_id"],
                        f"{rules.requirement_id(source['source_id'], s['category'], text)} {s['category']}",
                    )
                    for s, text in stmts
                ],
            )
