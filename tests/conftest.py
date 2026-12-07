from __future__ import annotations

import shutil
from pathlib import Path

import pytest

from docsync.config import Config
from docsync.services import Services, build_services
from docsync.sources import register_file
from tests.support import builders
from tests.support.github_stub import FakeGitHub
from tests.support.remote_stub import RemoteStub, Router

TOKEN = "test-token-NOT-REAL"


class FakeClock:
    """Real time for stamps, but sleeping does nothing, so retry tests stay fast."""

    def __init__(self):
        import time

        self._time = time

    def time(self) -> float:
        return self._time.time()

    def iso(self) -> str:
        from datetime import datetime, timezone

        return datetime.fromtimestamp(self.time(), timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    def sleep(self, seconds: float) -> None:
        return None


class Env:
    def __init__(self, tmp: Path, gh: FakeGitHub, remote: RemoteStub | None = None, **cfg_extra):
        self.tmp = tmp
        self.gh = gh
        self.remote = remote
        self.cfg = Config(
            upload_dir=tmp / "uploads",
            db_path=tmp / "data" / "docsync.db",
            parse_timeout_seconds=30,
            max_parallel_parses=1,
            github={"owner": "acme", "repo": "docs", "branch": "main", "token": TOKEN},
            **cfg_extra,
        )
        self.cfg.upload_dir.mkdir(parents=True, exist_ok=True)
        self.svc: Services = build_services(self.cfg, clock=FakeClock())
        self.svc.adapters.client._client = Router(gh, remote).client() if remote else gh.client()

    # -- helpers -----------------------------------------------------------------------
    def add_file(self, name: str, build=None, text: str | None = None, data: bytes | None = None) -> dict:
        target = self.cfg.upload_dir / name
        if data is not None:
            target.write_bytes(data)
        elif build is not None:
            build(target)
        else:
            builders.build_txt(target, text if text is not None else builders.REQ_TEXT)
        return register_file(self.svc.db, self.svc.audit, self.svc.clock, name, name)

    def add_remote(self, source_type: str, location: str) -> dict:
        from docsync.sources import add_source

        return add_source(self.svc.db, self.svc.audit, self.svc.clock, source_type, location, f"{source_type} {location}")

    def rewrite(self, name: str, text: str) -> None:
        (self.cfg.upload_dir / name).write_text(text, encoding="utf-8")

    def drain(self) -> None:
        while self.svc.worker.process_next():
            pass

    def sync(self) -> tuple[int | None, str]:
        run_id, status = self.svc.runs.start_manual()
        if run_id and not self.svc.runs.has_jobs(run_id):
            self.svc.finalizer.run_now(run_id)
        self.drain()
        return run_id, status

    def run(self, run_id: int) -> dict:
        return dict(self.svc.db.one("SELECT * FROM runs WHERE id=?", (run_id,)))

    def source(self, source_id: str) -> dict:
        return dict(self.svc.db.one("SELECT * FROM sources WHERE source_id=?", (source_id,)))

    def audit_kinds(self) -> list[str]:
        return [r["kind"] for r in self.svc.db.all("SELECT kind FROM audit ORDER BY id")]


@pytest.fixture
def gh() -> FakeGitHub:
    return FakeGitHub()


@pytest.fixture
def remote_env(tmp_path, gh):
    e = Env(
        tmp_path, gh, RemoteStub(),
        jira={"base_url": "https://jira.example.test", "email": "me@example.test", "api_token": "jira-token-NOT-REAL"},
        confluence={"base_url": "https://wiki.example.test", "email": "me@example.test",
                    "api_token": "conf-token-NOT-REAL"},
        sharepoint={"tenant_id": "tenant1", "client_id": "client1", "client_secret": "sp-secret-NOT-REAL",
                    "allowed_hosts": ["contoso.sharepoint.com"]},
    )
    yield e
    e.svc.adapters.close()


@pytest.fixture
def env(tmp_path, gh) -> Env:
    e = Env(tmp_path, gh)
    yield e
    e.svc.adapters.close()
    shutil.rmtree(tmp_path, ignore_errors=True)
