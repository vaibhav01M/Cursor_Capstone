"""Wires the components together."""

from __future__ import annotations

import threading
from dataclasses import dataclass

from docsync.adapters.registry import AdapterRegistry
from docsync.audit import Audit
from docsync.clock import Clock
from docsync.config import Config
from docsync.db import Database
from docsync.pipeline.finalizer import Finalizer
from docsync.pipeline.runs import RunManager
from docsync.pipeline.worker import Worker
from docsync.poller import Poller
from docsync.publish.github import GitHubPublisher


@dataclass
class Services:
    cfg: Config
    db: Database
    audit: Audit
    clock: Clock
    adapters: AdapterRegistry
    runs: RunManager
    finalizer: Finalizer
    worker: Worker
    poller: Poller

    def run_in_background(self, fn, *args) -> None:
        threading.Thread(target=fn, args=args, daemon=True).start()

    def start(self) -> None:
        self.runs.recover()
        self.runs.start_pending()
        self.worker.start()
        self.poller.start()

    def stop(self) -> None:
        self.poller.stop()
        self.worker.stop()
        self.adapters.close()


def build_services(cfg: Config, clock: Clock | None = None, publisher: GitHubPublisher | None = None) -> Services:
    clock = clock or Clock()
    db = Database(cfg.db_path)
    audit = Audit(db, clock)
    adapters = AdapterRegistry(cfg)
    runs = RunManager(db, audit, clock, adapters)
    finalizer = Finalizer(
        db, audit, clock, cfg,
        publisher=publisher,
        publisher_factory=lambda: GitHubPublisher(cfg.github, adapters.client, clock),
        on_run_end=runs.start_pending,
    )
    worker = Worker(db, audit, clock, cfg, adapters, on_job_finished=finalizer.try_finalize)
    poller = Poller(db, audit, clock, cfg, adapters, runs, finalizer)
    return Services(cfg, db, audit, clock, adapters, runs, finalizer, worker, poller)
