"""Jira, Confluence, SharePoint adapters and the poller, against stub servers (T20-T22, T34, T44)."""

from __future__ import annotations

from tests.support.remote_stub import EVIL_HOST, adf

SP_LINK = "https://contoso.sharepoint.com/:t:/s/site/EabcDEF"


def audit_text(env) -> str:
    return "\n".join(f"{r['kind']} {r['ref']} {r['detail']}" for r in env.svc.db.all("SELECT * FROM audit"))


def test_jira_issue_is_extracted_and_published(remote_env):
    e = remote_env
    e.add_remote("jira", "SUP-3")
    run_id, _ = e.sync()
    assert e.run(run_id)["state"] == "Succeeded", e.run(run_id)
    assert "export reports as PDF" in e.gh.files()["docs/synced/functional-requirements.md"]
    auth = [r.headers["authorization"] for r in e.remote.requests if r.url.host == "jira.example.test"]
    assert auth and all(a.startswith("Basic ") for a in auth)


def test_jira_unchanged_makes_no_commit_and_change_resyncs(remote_env):
    e = remote_env
    e.add_remote("jira", "SUP-3")
    e.sync()
    commits = e.gh.commit_count()
    run_id, _ = e.sync()  # remote sources are always queued; the worker sees the same fingerprint
    assert e.run(run_id)["state"] == "Succeeded"
    assert e.gh.commit_count() == commits
    e.remote.jira_updated = "2026-02-02T00:00:00.000+0000"
    e.remote.jira_items = ["The system shall export reports as CSV."]
    run_id, _ = e.sync()
    assert e.run(run_id)["state"] == "Succeeded"
    assert "export reports as CSV" in e.gh.files()["docs/synced/functional-requirements.md"]
    assert "as PDF" not in e.gh.files()["docs/synced/functional-requirements.md"]


def test_jira_error_messages_are_fixed_text_and_hide_server_detail(remote_env):
    e = remote_env
    e.add_remote("jira", "SUP-3")
    e.remote.jira_status = 403
    run_id, _ = e.sync()
    assert e.run(run_id)["failure_reason"] == "all_sources_failed"
    job = e.svc.db.one("SELECT failure_code FROM jobs")
    assert job["failure_code"] == "forbidden"
    text = audit_text(e)
    assert "SECRET-DETAIL-FROM-SERVER" not in text
    assert "jira-token-NOT-REAL" not in text


def test_jira_redirect_is_not_followed(remote_env):
    e = remote_env
    e.add_remote("jira", "SUP-3")
    e.remote.jira_redirect_to_evil = True
    e.sync()
    assert not [r for r in e.remote.requests if r.url.host == EVIL_HOST]
    assert e.svc.db.one("SELECT failure_code FROM jobs")["failure_code"] in ("parse_error", "unreachable")


def test_confluence_page_is_extracted(remote_env):
    e = remote_env
    e.add_remote("confluence", "https://wiki.example.test/wiki/spaces/X/pages/123/Spec")
    run_id, _ = e.sync()
    assert e.run(run_id)["state"] == "Succeeded", e.run(run_id)
    assert "single sign-on" in e.gh.files()["docs/synced/functional-requirements.md"]


def test_confluence_version_change_resyncs(remote_env):
    e = remote_env
    e.add_remote("confluence", "https://wiki.example.test/wiki/spaces/X/pages/123/Spec")
    e.sync()
    e.remote.conf_version = 2
    e.remote.conf_html = "<h2>Functional Requirements</h2><ul><li>The system shall support SAML login.</li></ul>"
    run_id, _ = e.sync()
    assert "SAML login" in e.gh.files()["docs/synced/functional-requirements.md"]
    assert e.run(run_id)["state"] == "Succeeded"


def test_sharepoint_download_hop_carries_no_authorization_and_no_sig_in_logs(remote_env):
    e = remote_env
    e.add_remote("sharepoint", SP_LINK)
    run_id, _ = e.sync()
    assert e.run(run_id)["state"] == "Succeeded", (e.run(run_id), audit_text(e))
    assert "print receipts" in e.gh.files()["docs/synced/functional-requirements.md"]
    hop = [r for r in e.remote.requests if r.url.host == "contoso.sharepoint.com"]
    assert hop and all("authorization" not in r.headers for r in hop)
    assert "SECRETSIG123" not in audit_text(e)
    assert "graph-token-NOT-REAL" not in audit_text(e)


def test_unconfigured_remote_type_fails_cleanly(env):
    env.add_remote("jira", "SUP-3")
    run_id, _ = env.sync()
    assert env.run(run_id)["state"] == "Failed"
    assert env.svc.db.one("SELECT failure_code FROM jobs")["failure_code"] == "not_configured"


# -- poller ---------------------------------------------------------------------------------
def test_poll_detects_change_and_starts_a_run(remote_env):
    e = remote_env
    e.add_remote("jira", "SUP-3")
    e.sync()
    assert e.svc.poller.tick() == "poll_unchanged"
    e.remote.jira_updated = "2027-01-01T00:00:00.000+0000"
    assert e.svc.poller.tick() == "poll_run"
    e.drain()
    latest = e.svc.db.one("SELECT * FROM runs ORDER BY id DESC LIMIT 1")
    assert latest["trigger"] == "poll" and latest["state"] == "Succeeded"
    kinds = e.audit_kinds()
    assert "poll_unchanged" in kinds and "poll_run" in kinds


def test_poll_while_busy_marks_pending_then_runs_after(remote_env):
    e = remote_env
    e.add_remote("jira", "SUP-3")
    e.sync()
    e.remote.jira_updated = "2027-01-01T00:00:00.000+0000"
    busy_run, _ = e.svc.runs.start_manual()  # leaves a Queued run: system is busy
    assert e.svc.poller.tick() == "poll_busy"
    assert e.svc.db.one("SELECT pending FROM sources")["pending"] == 1
    e.drain()
    follow_up = e.svc.db.one("SELECT * FROM runs WHERE id>? ORDER BY id LIMIT 1", (busy_run,))
    assert follow_up is not None and follow_up["trigger"] == "poll"


def test_poll_source_error_is_recorded_not_raised(remote_env):
    e = remote_env
    e.add_remote("jira", "SUP-3")
    e.remote.jira_status = 500
    assert e.svc.poller.tick() == "poll_failed"
    assert "poll_source_error" in e.audit_kinds()


def test_poll_interval_is_clamped(env):
    env.svc.db.set_setting("poll_interval_seconds", "5")
    assert env.svc.poller.interval() == 60
    env.svc.db.set_setting("poll_interval_seconds", "999999")
    assert env.svc.poller.interval() == 86400


def test_adf_helper_shape():
    assert adf(("A", ["x"]))["type"] == "doc"
