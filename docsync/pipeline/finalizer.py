"""Run finalizer (T30, T33): merge, drop duplicates, check conflicts, then publish.

It runs exactly once per run, after every job is Done or Failed (claimed through a lease so two
processes cannot finalize one run). When the operator resolves the last conflict it runs again
from the stored statements, without parsing anything.
"""

from __future__ import annotations

import json
from collections.abc import Callable

from docsync.adapters.base import message_for
from docsync.audit import Audit
from docsync.clock import Clock
from docsync.config import Config
from docsync.db import Database
from docsync.domain import rules
from docsync.pipeline import queue, review
from docsync.pipeline.runs import PUBLISH_PENDING
from docsync.procinfo import OWNER
from docsync.publish.github import GitHubPublisher, PublishError
from docsync.publish.render import render_all


class Finalizer:
    def __init__(
        self,
        db: Database,
        audit: Audit,
        clock: Clock,
        cfg: Config,
        publisher: GitHubPublisher | None = None,
        publisher_factory: Callable[[], GitHubPublisher] | None = None,
        on_run_end: Callable[[], None] | None = None,
    ):
        self.db, self.audit, self.clock, self.cfg = db, audit, clock, cfg
        self._publisher = publisher
        self._publisher_factory = publisher_factory
        self.on_run_end = on_run_end

    @property
    def publisher(self) -> GitHubPublisher:
        if self._publisher is None:
            self._publisher = self._publisher_factory()
        return self._publisher

    # -- entry points ------------------------------------------------------------------
    def try_finalize(self, run_id: int) -> bool:
        """Finalize when every job of the run has finished."""
        if not queue.run_jobs_terminal(self.db, run_id):
            return False
        return self._with_lease(run_id)

    def resume(self, run_id: int) -> bool:
        """Continue a held run after the last conflict is resolved."""
        run = self.db.one("SELECT state FROM runs WHERE id=?", (run_id,))
        if not run or run["state"] != "Held for review":
            return False
        if self.db.one("SELECT 1 FROM conflicts WHERE run_id=? AND state='open'", (run_id,)):
            return False
        return self._with_lease(run_id)

    def run_now(self, run_id: int) -> bool:
        """Finalize a run that has no source jobs, or re-check a held run after a new flag."""
        return self._with_lease(run_id)

    def _with_lease(self, run_id: int) -> bool:
        if not queue.claim_finalizer(
            self.db, run_id, OWNER, self.cfg.lease_seconds * 5, self.clock.time()
        ):
            return False
        try:
            self._finalize(run_id)
        except Exception as exc:
            # Any unexpected error must end the run. Otherwise it stays Running and every later
            # sync is refused as busy. Only the exception type is logged, never its text.
            self.audit.log("internal_error", str(run_id), type(exc).__name__)
            self._fail_run(run_id, "internal_error")
        finally:
            queue.release_finalizer(self.db, run_id, OWNER)
        run = self.db.one("SELECT state FROM runs WHERE id=?", (run_id,))
        if run and run["state"] in ("Succeeded", "Failed") and self.on_run_end:
            self.on_run_end()
        return True

    # -- the work ----------------------------------------------------------------------
    def _load(self) -> tuple[list[dict], list[dict], list[dict]]:
        sources = [dict(r) for r in self.db.all("SELECT * FROM sources WHERE current_version>0 ORDER BY seq")]
        stmts: list[dict] = []
        info: list[dict] = []
        for s in sources:
            for r in self.db.all(
                "SELECT * FROM statements WHERE source_id=? AND version=?",
                (s["source_id"], s["current_version"]),
            ):
                d = dict(r)
                d["source_seq"] = s["seq"]
                d["recency"] = s["recency"] or ""
                stmts.append(d)
            info += [
                dict(r)
                for r in self.db.all(
                    "SELECT * FROM info_items WHERE source_id=? AND version=?",
                    (s["source_id"], s["current_version"]),
                )
            ]
        return sources, stmts, info

    def _set_run(self, run_id: int, **fields) -> None:
        cols = ", ".join(f"{k}=?" for k in fields)
        self.db.execute(f"UPDATE runs SET {cols} WHERE id=?", (*fields.values(), run_id))

    def _fail_run(self, run_id: int, code: str) -> None:
        self._set_run(run_id, state="Failed", failure_reason=code, finished_at=self.clock.iso())
        self.audit.log("sync_failed", str(run_id), f"{code}: {message_for(code)}")

    def _finalize(self, run_id: int) -> None:
        run = dict(self.db.one("SELECT * FROM runs WHERE id=?", (run_id,)))
        resuming = run["state"] == "Held for review"
        jobs = [dict(j) for j in self.db.all("SELECT * FROM jobs WHERE run_id=?", (run_id,))]
        failed_jobs = [j for j in jobs if j["state"] == queue.FAILED]
        done_jobs = [j for j in jobs if j["state"] == queue.DONE]

        if jobs and len(failed_jobs) == len(jobs):
            self._fail_run(run_id, "all_sources_failed")
            return

        sources, stmts, info = self._load()
        kept, skipped = review.dedupe(stmts)
        if not resuming:
            self.audit.log_batch(
                [
                    ("duplicate_skipped", s["source_id"], f"{s['req_id']} duplicates {k['req_id']} ({k['source_id']})")
                    for s, k in skipped
                ]
            )

        kept, open_conflicts = self._apply_conflicts(run_id, kept)
        if open_conflicts:
            self._record_conflicts(run_id, open_conflicts)
            self._set_run(run_id, state="Held for review")
            self.audit.log("sync_held", str(run_id), f"{len(open_conflicts)} conflict(s) need review")
            return

        kept, _ = review.dedupe(kept)
        files, redactions = render_all(kept, info, sources)
        changed_ids = [j["source_id"] for j in done_jobs if j["changed"]]
        contributing = changed_ids or [s["source_id"] for s in sources]
        message = self._commit_message(run_id, contributing)
        stats = {
            "accepted": len(done_jobs),
            "failed": len(failed_jobs),
            "changed": len(changed_ids),
            "duplicates": len(skipped),
            "uncategorized": sum(1 for s in kept if s["category"] == rules.UNCATEGORIZED),
        }
        try:
            result = self.publisher.publish(files, message)
        except PublishError as exc:
            self._set_run(run_id, stats=json.dumps(stats), redactions=run["redactions"] + redactions)
            self._fail_run(run_id, exc.code)
            return
        self.db.set_setting(PUBLISH_PENDING, "0")
        self._set_run(
            run_id,
            state="Succeeded",
            commit_sha=result.commit_sha,
            note=result.note,
            stats=json.dumps(stats),
            redactions=run["redactions"] + redactions,
            finished_at=self.clock.iso(),
        )
        self.audit.log(
            "sync_succeeded", str(run_id), f"{result.note}; commit {result.commit_sha or 'Not Found'}"
        )

    @staticmethod
    def _commit_message(run_id: int, source_ids: list[str]) -> str:
        subject = "Sync requirements from sources: " + ", ".join(source_ids)
        if len(subject) > 72:
            subject = f"Sync requirements from {len(source_ids)} source(s)"
        return f"{subject}\n\nRun: {run_id}\nSources: {', '.join(source_ids)}\n"

    # -- conflicts ---------------------------------------------------------------------
    def _apply_conflicts(self, run_id: int, kept: list[dict]) -> tuple[list[dict], list[review.Candidate]]:
        resolutions = {
            r["pair_key"]: dict(r) for r in self.db.all("SELECT * FROM resolutions")
        }
        flagged = {r["req_id"] for r in self.db.all("SELECT req_id FROM flagged")}
        open_c: list[review.Candidate] = []
        for cand in review.detect_conflicts(kept):
            res = resolutions.get(cand.pair_key)
            if res:
                kept = review.apply_pair_resolution(kept, cand.a, cand.b, res["action"], res["merged_text"])
            else:
                open_c.append(cand)
        for s in [x for x in kept if x["req_id"] in flagged]:
            key = rules.single_key(s["text"])
            res = resolutions.get(key)
            if res:
                kept = review.apply_flag_resolution(kept, s, res["action"], res["merged_text"])
            else:
                open_c.append(
                    review.Candidate(
                        key, "flag", s, None,
                        "Flagged by the operator for review. Keep the statement or replace its text.",
                    )
                )
        return kept, open_c

    def _record_conflicts(self, run_id: int, cands: list[review.Candidate]) -> None:
        now = self.clock.iso()
        with self.db.tx() as conn:
            for c in cands:
                conn.execute(
                    "INSERT OR IGNORE INTO conflicts(run_id,pair_key,kind,req_a,req_b,text_a,text_b,"
                    "source_a,source_b,recommendation,created_at) VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                    (
                        run_id, c.pair_key, c.kind, c.a["req_id"], c.b["req_id"] if c.b else None,
                        c.a["text"], c.b["text"] if c.b else None, c.a["source_id"],
                        c.b["source_id"] if c.b else None, c.recommendation, now,
                    ),
                )
