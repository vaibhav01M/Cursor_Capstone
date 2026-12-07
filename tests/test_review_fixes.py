"""Regression tests for the Stage 6 code review findings, plus coverage the review found missing."""

from __future__ import annotations

import re
import threading
import time

import pytest
from starlette.testclient import TestClient

from docsync.parsers import parse
from docsync.parsers.base import ParseError
from docsync.parsers.text import read_text
from docsync.pipeline import queue
from docsync.web.app import create_app
from tests.support import builders

SP_LINK = "https://contoso.sharepoint.com/:t:/s/site/EabcDEF"


class Boom:
    """A publisher that fails in a way the publisher itself does not anticipate."""

    def publish(self, files, message):
        raise ValueError("response was not JSON: SECRET-TEXT-IN-EXCEPTION")


# -- C1: an unexpected error must not leave the run stuck ---------------------------------------
def test_unexpected_finalize_error_fails_the_run_instead_of_wedging(env):
    env.svc.finalizer._publisher = Boom()
    env.add_file("a.txt")
    run_id, _ = env.sync()
    run = env.run(run_id)
    assert run["state"] == "Failed" and run["failure_reason"] == "internal_error"
    assert env.svc.runs.busy_run() is None
    detail = "\n".join(r["detail"] for r in env.svc.db.all("SELECT detail FROM audit"))
    assert "ValueError" in detail and "SECRET-TEXT-IN-EXCEPTION" not in detail


# -- C2: stored content that was never published must be retried ----------------------------------
def test_failed_push_is_retried_by_the_next_manual_sync(env, gh):
    env.add_file("a.txt")
    gh.mode = "down"
    first, _ = env.sync()
    assert env.run(first)["failure_reason"] == "github_unreachable"
    gh.mode = "ok"
    second, status = env.sync()
    assert status == "started" and env.run(second)["state"] == "Succeeded"
    assert env.run(second)["trigger"] == "republish"
    assert "export reports as PDF" in gh.files()["docs/synced/functional-requirements.md"]
    third, status = env.sync()
    assert third is None and status == "no_changes"  # nothing left to publish


def test_poll_republishes_after_a_failed_push(env, gh):
    env.add_file("a.txt")
    gh.mode = "protected"
    env.sync()
    gh.mode = "ok"
    assert env.svc.poller.tick() == "poll_republish"
    assert len(gh.files()) == 6
    assert env.svc.poller.tick() == "poll_unchanged"


def test_crash_recovery_marks_content_for_republish(env, gh):
    env.add_file("a.txt")
    run_id, _ = env.svc.runs.start_manual()
    # Crash after the job stored its version but before the finalizer finished:
    env.svc.finalizer.on_run_end = None
    env.svc.worker.on_job_finished = None
    env.drain()
    env.svc.db.execute("UPDATE runs SET state='Running', finalizer_owner='99999999:1' WHERE id=?", (run_id,))
    assert env.svc.runs.recover() == [run_id]
    assert env.svc.runs.publish_pending()
    again, status = env.sync()
    assert status == "started" and env.run(again)["state"] == "Succeeded"
    assert len(gh.files()) == 6


def test_ui_sync_after_failed_push_republishes(env, gh):
    app = create_app(env.svc, autostart=False)
    with TestClient(app, base_url="http://127.0.0.1:8000", follow_redirects=False) as c:
        env.add_file("a.txt")
        gh.mode = "down"
        env.sync()
        gh.mode = "ok"
        t = re.search(r'name="csrf_token" value="([^"]+)"', c.get("/").text).group(1)
        r = c.post("/sync", data={"csrf_token": t})
        assert "/runs/" in r.headers["location"]
        page = c.get(r.headers["location"].split("?")[0]).text
        assert 'data-testid="run-state">Succeeded' in page
        assert len(gh.files()) == 6


# -- W: two syncs at the same moment start exactly one run ---------------------------------------------
def test_simultaneous_syncs_start_one_run(env):
    env.add_file("a.txt")
    results: list = []
    barrier = threading.Barrier(8)

    def go():
        barrier.wait()
        results.append(env.svc.runs.start_manual())

    threads = [threading.Thread(target=go) for _ in range(8)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert sum(1 for run_id, _ in results if run_id) == 1
    assert env.svc.db.one("SELECT COUNT(*) AS n FROM runs")["n"] == 1


# -- W: a worker that lost its lease cannot overwrite the new owner's result -------------------------------
def test_finished_job_cannot_be_overwritten_by_a_stale_worker(env):
    env.add_file("a.txt")
    env.svc.runs.start_manual()
    job = queue.claim_job(env.svc.db, "99999999:1", 60, time.time())
    env.svc.db.execute("UPDATE jobs SET state='Done', changed=1 WHERE id=?", (job["id"],))
    queue.complete(env.svc.db, job["id"], queue.FAILED, env.svc.clock.iso(), failure_code="timeout")
    row = env.svc.db.one("SELECT state, failure_code FROM jobs WHERE id=?", (job["id"],))
    assert row["state"] == "Done" and row["failure_code"] is None


# -- C3: text decoding ----------------------------------------------------------------------------------------------
def test_cp1252_text_is_not_decoded_as_utf16(tmp_path):
    p = tmp_path / "latin.txt"
    text = "Résumé: The system shall store naïve café data ok."
    p.write_bytes(text.encode("cp1252"))
    assert len(p.read_bytes()) % 2 == 0
    assert read_text(p) == text


def test_utf16_with_bom_and_utf8_bom_still_work(tmp_path):
    a, b = tmp_path / "a.txt", tmp_path / "b.txt"
    a.write_bytes("\ufeffFR-1: The system shall café.".encode("utf-16"))
    b.write_bytes("\ufeffFR-1: The system shall café.".encode("utf-8"))
    assert read_text(a).endswith("café.") and read_text(b).endswith("café.")


def test_binary_content_in_a_text_file_is_unreadable(tmp_path):
    p = tmp_path / "bin.txt"
    p.write_bytes(b"\x00\x01\x02\x03" * 100)
    with pytest.raises(ParseError):
        read_text(p)


# -- W: merged table cells ---------------------------------------------------------------------------------------------------
def test_docx_merged_cell_text_is_not_repeated(tmp_path):
    import docx

    d = docx.Document()
    t = d.add_table(rows=1, cols=3)
    t.rows[0].cells[0].text = "FR-5"
    merged = t.rows[0].cells[1].merge(t.rows[0].cells[2])
    merged.text = "The system shall print receipts."
    path = tmp_path / "m.docx"
    d.save(path)
    blocks = parse("docx", str(path)).blocks
    assert blocks[0].cells == ["FR-5", "The system shall print receipts."]


# -- W: request body and download limits ---------------------------------------------------------------------------------------
def test_chunked_form_body_is_capped(env):
    app = create_app(env.svc, autostart=False)
    with TestClient(app, base_url="http://127.0.0.1:8000", follow_redirects=False) as c:
        def body():
            for _ in range(40):
                yield b"a=" + b"x" * 50_000 + b"&"

        r = c.post("/sync", content=body(), headers={"content-type": "application/x-www-form-urlencoded"})
        assert r.status_code == 303 and "bad_csrf" in r.headers["location"]
        assert c.post("/sync", content=b"a=" + b"x" * 1_200_000,
                      headers={"content-type": "application/x-www-form-urlencoded"}).status_code == 413


def test_sharepoint_download_is_capped_by_bytes_received_not_by_reported_size(remote_env, monkeypatch):
    e = remote_env
    monkeypatch.setattr("docsync.adapters.remote.MAX_REMOTE_BYTES", 20)
    e.remote.sp_reported_size = 1  # the server lies about the size
    e.add_remote("sharepoint", SP_LINK)
    e.sync()
    assert e.svc.db.one("SELECT failure_code FROM jobs")["failure_code"] == "too_large"


def test_oversized_json_response_is_refused(remote_env, monkeypatch):
    e = remote_env
    monkeypatch.setattr("docsync.adapters.remote.MAX_JSON_BYTES", 50)
    e.add_remote("jira", "SUP-3")
    e.sync()
    assert e.svc.db.one("SELECT failure_code FROM jobs")["failure_code"] == "too_large"


# -- coverage the review found missing ---------------------------------------------------------------------------------------------
def test_missing_business_fields_render_not_found(env, gh):
    env.add_file("a.txt", text="## Functional Requirements\nFR-1: The system shall do one thing.\n")
    env.sync()
    br = gh.files()["docs/synced/business-requirements.md"]
    for field in ("Project name", "Feature name", "Epic", "Stakeholders"):
        assert f"- {field}: Not Found" in br
    assert "Not Found" in gh.files()["docs/synced/user-story-summary.md"]
    assert "Not Found" in gh.files()["docs/synced/non-functional-requirements.md"]


def test_zip_bomb_docx_is_rejected_by_uncompressed_limit(env, gh):
    env.cfg.max_uncompressed_bytes = 1000
    src = env.add_file("bomb.docx", lambda p: builders.build_zip_bomb_docx(p, 50_000))
    run_id, _ = env.sync()
    assert env.source(src["source_id"])["last_failure"] == "too_large"
    assert env.run(run_id)["state"] == "Failed"


def test_yaml_openapi_markdown_table_and_adf_table(env, gh, tmp_path):
    yaml_spec = "openapi: 3.0.0\ninfo:\n  title: Pets\n  version: '1'\npaths:\n  /pets:\n    get:\n      summary: List pets\n"
    md = "## Functional Requirements\n\n| ID | Requirement |\n|---|---|\n| FR-1 | The system shall list pets. |\n"
    env.add_file("api.yaml", data=yaml_spec.encode())
    env.add_file("req.md", data=md.encode())
    run_id, _ = env.sync()
    assert env.run(run_id)["state"] == "Succeeded"
    assert "GET /pets" in gh.files()["docs/synced/high-level-design-inputs.md"]
    assert "The system shall list pets." in gh.files()["docs/synced/functional-requirements.md"]

    from docsync.parsers.jira import adf_blocks

    table = {"type": "table", "content": [{"type": "tableRow", "content": [
        {"type": "tableCell", "content": [{"type": "paragraph", "content": [{"type": "text", "text": "FR-9"}]}]},
        {"type": "tableCell", "content": [{"type": "paragraph", "content": [{"type": "text", "text": "Shall x."}]}]},
    ]}]}
    blocks = adf_blocks({"type": "doc", "content": [table]})
    assert blocks[0].cells == ["FR-9", "Shall x."]


def test_unsupported_registered_file_fails_with_fixed_reason(env):
    src = env.add_file("notes.exe", data=b"MZ" + b"0" * 50)
    env.sync()
    assert env.source(src["source_id"])["last_failure"] == "unsupported"
