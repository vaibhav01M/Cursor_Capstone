"""Integration: file source -> worker -> finalizer -> publish, against the GitHub stub (T43)."""

from __future__ import annotations

from docsync.pipeline import resolve
from tests.support import builders


def test_single_txt_publishes_six_files(env, gh):
    src = env.add_file("reqs.txt")
    run_id, status = env.sync()
    assert status == "started"
    run = env.run(run_id)
    assert run["state"] == "Succeeded", run
    files = gh.files()
    synced = {p for p in files if p.startswith("docs/synced/")}
    assert synced == {
        "docs/synced/business-requirements.md",
        "docs/synced/functional-requirements.md",
        "docs/synced/non-functional-requirements.md",
        "docs/synced/high-level-design-inputs.md",
        "docs/synced/user-story-summary.md",
        "docs/synced/traceability-matrix.md",
    }
    fr = files["docs/synced/functional-requirements.md"]
    assert "export reports as PDF" in fr
    assert src["source_id"] in files["docs/synced/traceability-matrix.md"]
    nfr = files["docs/synced/non-functional-requirements.md"]
    assert "within 2 seconds" in nfr
    assert "within 2 seconds" not in fr and "export reports as PDF" not in nfr  # AC3, AC4
    br = files["docs/synced/business-requirements.md"]
    assert "Project name: Acme Portal" in br
    assert "reduce onboarding time" in br
    assert "As a manager" in files["docs/synced/user-story-summary.md"]
    assert gh.force_values == [False]


def test_unchanged_rerun_makes_no_commit(env, gh):
    env.add_file("reqs.txt")
    env.sync()
    commits = gh.commit_count()
    run_id, status = env.sync()
    assert run_id is None and status == "no_changes"
    assert gh.commit_count() == commits


def test_rewrite_same_content_makes_no_commit(env, gh):
    env.add_file("reqs.txt")
    env.sync()
    commits = gh.commit_count()
    env.rewrite("reqs.txt", builders.REQ_TEXT + "\n")  # different bytes, same statements
    run_id, _ = env.sync()
    assert env.run(run_id)["state"] == "Succeeded"
    assert env.run(run_id)["note"] == "No changes to publish"
    assert gh.commit_count() == commits


def test_duplicate_across_sources_is_skipped(env, gh):
    env.add_file("a.txt")
    env.add_file("b.txt", text=builders.OTHER_TEXT.replace("5 seconds", "2 seconds"))
    run_id, _ = env.sync()
    assert env.run(run_id)["state"] == "Succeeded"
    fr = gh.files()["docs/synced/functional-requirements.md"]
    assert fr.count("export reports as PDF") == 1
    assert "duplicate_skipped" in env.audit_kinds()


def test_conflict_holds_then_resumes_after_resolution(env, gh):
    a = env.add_file("a.txt")
    b = env.add_file("b.txt", text=builders.OTHER_TEXT)
    run_id, _ = env.sync()
    run = env.run(run_id)
    assert run["state"] == "Held for review"
    assert gh.commit_count() == 1  # nothing published while held
    conflicts = env.svc.db.all("SELECT * FROM conflicts WHERE run_id=? AND state='open'", (run_id,))
    assert len(conflicts) == 1
    c = dict(conflicts[0])
    assert {c["source_a"], c["source_b"]} == {a["source_id"], b["source_id"]}
    assert "2 seconds" in c["text_a"] + c["text_b"] and "5 seconds" in c["text_a"] + c["text_b"]

    rid, last = resolve.resolve_conflict(env.svc.db, env.svc.audit, env.svc.clock, c["id"], "keep_first", None)
    assert rid == run_id and last
    assert env.svc.finalizer.resume(run_id)
    assert env.run(run_id)["state"] == "Succeeded"
    nfr = gh.files()["docs/synced/non-functional-requirements.md"]
    assert ("within 2 seconds" in nfr) != ("within 5 seconds" in nfr)

    # The resolution is remembered: a later change elsewhere does not ask again.
    env.add_file("c.txt", text="## Functional Requirements\nFR-100: The system shall support dark mode.\n")
    run2, _ = env.sync()
    assert env.run(run2)["state"] == "Succeeded"


def test_merge_resolution_uses_operator_text(env, gh):
    env.add_file("a.txt")
    env.add_file("b.txt", text=builders.OTHER_TEXT)
    run_id, _ = env.sync()
    c = dict(env.svc.db.one("SELECT * FROM conflicts WHERE run_id=?", (run_id,)))
    resolve.resolve_conflict(
        env.svc.db, env.svc.audit, env.svc.clock, c["id"], "merge",
        "The system shall respond to search requests within 3 seconds.",
    )
    env.svc.finalizer.resume(run_id)
    nfr = gh.files()["docs/synced/non-functional-requirements.md"]
    assert "within 3 seconds" in nfr
    assert "within 5 seconds" not in nfr and "within 2 seconds" not in nfr


def test_failed_source_keeps_earlier_statements(env, gh):
    env.add_file("a.txt")
    bad = env.add_file("broken.pdf", data=b"%PDF-1.4 not really a pdf")
    run_id, _ = env.sync()
    run = env.run(run_id)
    assert run["state"] == "Succeeded"
    assert env.source(bad["source_id"])["last_status"] == "Failed"
    assert "source_failed" in env.audit_kinds()
    assert "export reports as PDF" in gh.files()["docs/synced/functional-requirements.md"]


def test_all_sources_failed_fails_the_run(env, gh):
    env.add_file("broken.pdf", data=b"%PDF-1.4 not really a pdf")
    run_id, _ = env.sync()
    run = env.run(run_id)
    assert run["state"] == "Failed" and run["failure_reason"] == "all_sources_failed"
    assert gh.commit_count() == 1


def test_secret_in_source_is_redacted_everywhere(env, gh):
    env.add_file("s.txt", text=builders.SECRET_TEXT)
    run_id, _ = env.sync()
    assert env.run(run_id)["redactions"] >= 1
    blob = "\n".join(gh.files().values())
    assert "abcd1234secretvalue9999" not in blob
    stored = "\n".join(r["text"] for r in env.svc.db.all("SELECT text FROM statements"))
    assert "abcd1234secretvalue9999" not in stored
    audit = "\n".join(r["detail"] for r in env.svc.db.all("SELECT detail FROM audit"))
    assert "abcd1234secretvalue9999" not in audit


def test_all_local_formats_extract(env, gh):
    env.add_file("a.docx", builders.build_docx)
    env.add_file("b.xlsx", builders.build_xlsx)
    env.add_file("c.xls", builders.build_xls)
    env.add_file("d.pdf", builders.build_pdf)
    env.add_file("e.json", builders.build_json)
    env.add_file("f.openapi.json", builders.build_openapi)
    env.add_file("g.md", text=builders.OTHER_TEXT.replace("5 seconds", "2 seconds"))
    run_id, _ = env.sync()
    assert env.run(run_id)["state"] == "Succeeded", env.run(run_id)
    failed = env.svc.db.all("SELECT source_id, failure_code FROM jobs WHERE state='Failed'")
    assert not failed, [dict(f) for f in failed]
    blob = "\n".join(gh.files().values())
    for needle in ("single sign-on", "print receipts", "archive closed reports", "log every login"):
        assert needle in blob, needle


def test_rate_non_fast_forward_retries_and_never_forces(env, gh):
    env.add_file("a.txt")
    gh.mode = "race_once"
    run_id, _ = env.sync()
    assert env.run(run_id)["state"] == "Succeeded"
    assert "OTHER.md" in gh.files()  # the other writer's commit was kept
    assert set(gh.force_values) == {False}


def test_protected_branch_ends_as_push_rejected(env, gh):
    env.add_file("a.txt")
    gh.mode = "protected"
    run_id, _ = env.sync()
    run = env.run(run_id)
    assert run["state"] == "Failed" and run["failure_reason"] == "push_rejected"


def test_bad_token_ends_as_github_auth(env, gh):
    env.add_file("a.txt")
    gh.mode = "unauthorized"
    run_id, _ = env.sync()
    assert env.run(run_id)["failure_reason"] == "github_auth"


def test_empty_repository_is_bootstrapped(env):
    from tests.support.github_stub import FakeGitHub

    empty = FakeGitHub(empty=True)
    env.svc.adapters.client._client = empty.client()
    env.add_file("a.txt")
    run_id, _ = env.sync()
    assert env.run(run_id)["state"] == "Succeeded"
    assert len(empty.files()) == 6


def test_token_never_in_audit_or_run_data(env, gh):
    from tests.conftest import TOKEN

    env.add_file("a.txt")
    gh.mode = "down"
    env.sync()
    dump = "\n".join(str(dict(r)) for r in env.svc.db.all("SELECT * FROM audit"))
    dump += "\n".join(str(dict(r)) for r in env.svc.db.all("SELECT * FROM runs"))
    assert TOKEN not in dump


def test_flagged_statement_holds_next_review_run(env, gh):
    env.add_file("a.txt")
    env.sync()
    req = env.svc.db.one("SELECT req_id FROM statements WHERE category='Functional' LIMIT 1")
    resolve.flag_statement(env.svc.db, env.svc.audit, env.svc.clock, req["req_id"])
    run_id = env.svc.runs.start_review_run()
    assert run_id and env.svc.finalizer.run_now(run_id)
    assert env.run(run_id)["state"] == "Held for review"
    c = dict(env.svc.db.one("SELECT * FROM conflicts WHERE run_id=?", (run_id,)))
    assert c["kind"] == "flag"
    resolve.resolve_conflict(env.svc.db, env.svc.audit, env.svc.clock, c["id"], "keep", None)
    assert env.svc.finalizer.resume(run_id)
    assert env.run(run_id)["state"] == "Succeeded"


def test_overlapping_sync_is_refused(env):
    env.add_file("a.txt")
    first, _ = env.svc.runs.start_manual()
    second, status = env.svc.runs.start_manual()
    assert first and second is None and status.startswith("busy:")


def test_ac10_only_the_changed_source_is_reprocessed(env, gh):
    a = env.add_file("a.txt")
    b = env.add_file("b.txt", text="## Functional Requirements\nFR-5: The system shall support dark mode.\n")
    env.sync()
    env.rewrite("b.txt", "## Functional Requirements\nFR-5: The system shall support dark mode and themes.\n")
    run_id, _ = env.sync()
    jobs = [dict(j) for j in env.svc.db.all("SELECT * FROM jobs WHERE run_id=?", (run_id,))]
    assert [j["source_id"] for j in jobs] == [b["source_id"]]
    assert env.source(a["source_id"])["current_version"] == 1
    assert env.source(b["source_id"])["current_version"] == 2
    assert "dark mode and themes" in gh.files()["docs/synced/functional-requirements.md"]
    assert gh.commit_count() == 3  # initial, first sync, change; both versions stay in history


def test_ac13_missing_and_empty_files_fail_but_others_complete(env, gh):
    env.add_file("good.txt")
    gone = env.add_file("gone.txt", text="## Functional Requirements\nFR-1: The system shall vanish.\n")
    (env.cfg.upload_dir / "gone.txt").unlink()
    empty = env.add_file("empty.txt", data=b"")
    run_id, _ = env.sync()
    assert env.run(run_id)["state"] == "Succeeded"
    assert env.source(gone["source_id"])["last_failure"] == "missing"
    assert env.source(empty["source_id"])["last_failure"] == "empty"
    assert "export reports as PDF" in gh.files()["docs/synced/functional-requirements.md"]


def test_ac9_commit_message_lists_source_ids_and_has_no_secret(env, gh):
    a = env.add_file("a.txt")
    s = env.add_file("s.txt", text=builders.SECRET_TEXT)
    env.sync()
    msg = gh.last_message()
    assert a["source_id"] in msg and s["source_id"] in msg
    assert "abcd1234secretvalue9999" not in msg
    assert len(msg.split("\n")[0]) <= 72


def test_ac11_audit_has_source_extraction_operator_and_sync_entries(env, gh):
    env.add_file("a.txt")
    env.add_file("b.txt", text=builders.OTHER_TEXT)
    run_id, _ = env.sync()
    c = dict(env.svc.db.one("SELECT * FROM conflicts WHERE run_id=?", (run_id,)))
    resolve.resolve_conflict(env.svc.db, env.svc.audit, env.svc.clock, c["id"], "keep_first", None)
    env.svc.finalizer.resume(run_id)
    kinds = set(env.audit_kinds())
    assert {"source_registered", "source_extracted", "requirement_extracted", "conflict_resolved",
            "sync_started", "sync_held", "sync_succeeded"} <= kinds
