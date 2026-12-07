"""Unit tests for rules, redaction, crypto, guards, config, queue, and the child process."""

from __future__ import annotations

import json
import os
import time
from pathlib import Path

import pytest

from docsync.config import ConfigError, load_config
from docsync.domain import rules
from docsync.pipeline import queue
from docsync.pipeline.child import parse_in_child
from docsync.procinfo import OWNER, owner_alive, pid_alive
from docsync.security import crypto
from docsync.security.guards import GuardError, HostPolicy, resolve_under
from docsync.security.redact import redact, strip_query


# -- rules ----------------------------------------------------------------------------------
def test_requirement_id_is_stable_and_case_space_insensitive():
    a = rules.requirement_id("SRC-1", "Functional", "The system shall do X.")
    b = rules.requirement_id("SRC-1", "Functional", "  the SYSTEM shall   do x. ")
    assert a == b and a.startswith("REQ-") and len(a) == 14
    assert a != rules.requirement_id("SRC-2", "Functional", "The system shall do X.")
    assert a != rules.requirement_id("SRC-1", "Non-Functional", "The system shall do X.")


def test_numeric_conflict_rules():
    f = rules.FUNCTIONAL
    assert rules.numeric_conflict(f, "Respond within 2 seconds.", f, "Respond within 5 seconds.")
    assert rules.numeric_conflict(f, "Respond within 2 seconds.", f, "Respond within 2 seconds.") is None
    assert rules.numeric_conflict(f, "Complete Phase 1 first.", f, "Complete Phase 2 first.") is None
    assert rules.numeric_conflict(f, "Respond within 2 seconds.", rules.NON_FUNCTIONAL, "Respond within 5 seconds.") is None
    u = rules.UNCATEGORIZED
    assert rules.numeric_conflict(u, "Within 2 seconds.", u, "Within 5 seconds.") is None
    assert rules.numeric_conflict(f, "Keep 90 days of logs.", f, "Keep 30 days of logs.")


def test_pair_key_is_order_independent():
    assert rules.pair_key("a b", "c d") == rules.pair_key("c d", "a b")


# -- redaction ------------------------------------------------------------------------------
@pytest.mark.parametrize(
    "secret",
    [
        "github_pat_11ABCDEFG0abcdefghijklmnopqrstuvwxyz0123456789",
        "ghp_abcdefghijklmnopqrstuvwxyz0123456789",
        "AKIAIOSFODNN7EXAMPLE",
        "Authorization: Bearer abc.def.ghi-1234567890",
        "password=hunter2hunter2",
        "https://x.example/file?sig=AbCdEf123456&other=1",
        "-----BEGIN PRIVATE KEY-----\nMIIEvQIBADANBg\n-----END PRIVATE KEY-----",
        "eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxMjM0NTY3ODkwIn0.dozjgNryP4J3jVmNHl0w5N_XgL0n3I9PlFUP0THsR8U",
    ],
)
def test_redaction_removes_secrets(secret):
    out, n = redact(f"before {secret} after")
    assert n >= 1
    assert "hunter2hunter2" not in out and "AKIAIOSFODNN7EXAMPLE" not in out
    assert "MIIEvQIBADANBg" not in out and "AbCdEf123456" not in out
    assert "abcdefghijklmnopqrstuvwxyz0123456789" not in out
    assert "before" in out and "after" in out


def test_redaction_leaves_ordinary_text_alone():
    text = "The system shall encrypt data at rest and in transit."
    assert redact(text) == (text, 0)


def test_strip_query():
    assert strip_query("https://a.example/p?sig=1&x=2#frag") == "https://a.example/p"


# -- crypto ----------------------------------------------------------------------------------
def test_crypto_round_trip_and_tamper(tmp_path):
    kf = tmp_path / "k.key"
    crypto.generate_key_file(kf)
    key = crypto.load_key(kf)
    token = crypto.encrypt(key, "super-secret")
    assert token.startswith("enc:") and "super-secret" not in token
    assert crypto.decrypt(key, token) == "super-secret"
    assert crypto.encrypt(key, "super-secret") != token  # fresh nonce each time
    with pytest.raises(crypto.CryptoError):
        crypto.decrypt(key, token[:-4] + "AAAA")
    other = tmp_path / "o.key"
    crypto.generate_key_file(other)
    with pytest.raises(crypto.CryptoError):
        crypto.decrypt(crypto.load_key(other), token)


# -- guards -----------------------------------------------------------------------------------
def test_resolve_under_blocks_escape(tmp_path):
    base = tmp_path / "up"
    base.mkdir()
    assert resolve_under(base, "a.txt") == (base / "a.txt").resolve()
    for bad in ("../x.txt", "..\\x.txt", str(tmp_path / "x.txt"), "sub/../../x.txt"):
        with pytest.raises(GuardError):
            resolve_under(base, bad)


@pytest.mark.parametrize(
    "url,code",
    [
        ("http://api.github.com/x", "url_not_https"),
        ("https://evil.example.net/x", "host_not_allowed"),
        ("https://api.github.com.evil.net/x", "host_not_allowed"),
        ("https://user:pw@api.github.com/x", "url_invalid"),
        ("https://127.0.0.1/x", "host_not_allowed"),
        ("https://169.254.169.254/latest/meta-data", "host_not_allowed"),
        ("ftp://api.github.com/x", "url_invalid"),
    ],
)
def test_host_policy_rejects(url, code):
    with pytest.raises(GuardError) as exc:
        HostPolicy({"api.github.com"}).check(url)
    assert exc.value.code == code


def test_host_policy_allows_exact_host_and_loopback_http_only_in_test_mode():
    HostPolicy({"api.github.com"}).check("https://api.github.com/repos")
    with pytest.raises(GuardError):
        HostPolicy({"127.0.0.1"}).check("http://127.0.0.1:9000/x")
    HostPolicy({"127.0.0.1"}, test_mode=True).check("http://127.0.0.1:9000/x")
    with pytest.raises(GuardError):
        HostPolicy({"api.github.com"}, test_mode=True).check("http://api.github.com/x")


# -- config ------------------------------------------------------------------------------------
def write_cfg(tmp_path, data) -> Path:
    p = tmp_path / "config.json"
    p.write_text(json.dumps(data), encoding="utf-8")
    return p


GH = {"owner": "o", "repo": "r", "branch": "main", "token": "t0ken"}


def test_config_loads_and_decrypts(tmp_path):
    kf = tmp_path / "k.key"
    crypto.generate_key_file(kf)
    enc = crypto.encrypt(crypto.load_key(kf), "real-token")
    p = write_cfg(tmp_path, {"github": {**GH, "token": enc}})
    cfg = load_config(p, env={"DOCSYNC_KEY_FILE": str(kf)})
    assert cfg.github["token"] == "real-token"
    assert "real-token" not in json.dumps(cfg.public_view())


def test_config_errors_name_keys_not_values(tmp_path):
    bad = {"github": {"owner": "o", "repo": "r", "branch": "main"}}
    with pytest.raises(ConfigError) as exc:
        load_config(write_cfg(tmp_path, bad), env={})
    assert "github.token" in str(exc.value)
    with pytest.raises(ConfigError, match="poll_interval_seconds"):
        load_config(write_cfg(tmp_path, {"github": GH, "poll_interval_seconds": 5}), env={})
    with pytest.raises(ConfigError):
        load_config(write_cfg(tmp_path, {"github": {**GH, "token": "enc:AAAA"}}), env={})
    with pytest.raises(ConfigError, match="jira.api_token"):
        load_config(write_cfg(tmp_path, {"github": GH, "jira": {"base_url": "https://j", "email": "e"}}), env={})


def test_config_test_mode_from_env(tmp_path):
    p = write_cfg(tmp_path, {"github": GH})
    assert load_config(p, env={}).test_mode is False
    assert load_config(p, env={"SYNC_TEST_MODE": "1"}).test_mode is True


# -- process helpers -----------------------------------------------------------------------------
def test_pid_alive_for_self_and_dead_owner():
    assert pid_alive(os.getpid()) and owner_alive(OWNER)
    assert not owner_alive("99999999:1")


# -- queue and leases ------------------------------------------------------------------------------
def make_job(env):
    src = env.add_file("a.txt")
    run_id, _ = env.svc.runs.start_manual()
    return run_id, src


def test_dead_owner_lease_is_reclaimed_at_once_and_expired_lease_too(env):
    run_id, _ = make_job(env)
    db, now = env.svc.db, time.time()
    first = queue.claim_job(db, "99999999:1", 60, now)  # owner process does not exist
    assert first is not None
    again = queue.claim_job(db, OWNER, 60, now)  # recovered without waiting for expiry
    assert again is not None and again["id"] == first["id"] and again["run_id"] == run_id
    db.execute("UPDATE jobs SET lease_owner=?, lease_expires=? WHERE id=?", (OWNER, now - 1, first["id"]))
    assert queue.claim_job(db, OWNER, 60, now) is not None  # live owner but expired lease


def test_live_owner_lease_is_not_stolen(env):
    make_job(env)
    db, now = env.svc.db, time.time()
    job = queue.claim_job(db, OWNER, 60, now)
    assert job and queue.claim_job(db, OWNER, 60, now) is None


def test_finalizer_lease_is_exclusive(env):
    run_id, _ = make_job(env)
    db, now = env.svc.db, time.time()
    assert queue.claim_finalizer(db, run_id, OWNER, 60, now)
    assert not queue.claim_finalizer(db, run_id, OWNER, 60, now)
    queue.release_finalizer(db, run_id, OWNER)
    assert queue.claim_finalizer(db, run_id, OWNER, 60, now)


def test_recover_fails_orphaned_run_and_marks_sources_pending(env):
    run_id, src = make_job(env)
    db = env.svc.db
    job = queue.claim_job(db, "99999999:1", 60, time.time())  # a dead process holds the job
    assert job
    failed = env.svc.runs.recover()
    assert failed == [run_id]
    run = env.run(run_id)
    assert run["state"] == "Failed" and run["failure_reason"] == "process_restart"
    assert env.source(src["source_id"])["pending"] == 1
    follow = env.svc.runs.start_pending()
    assert follow is not None


# -- child process ------------------------------------------------------------------------------------
def test_child_parses_and_times_out(tmp_path, monkeypatch):
    f = tmp_path / "a.txt"
    f.write_text("## Functional Requirements\nFR-1: The system shall do a thing.\n", encoding="utf-8")
    res = parse_in_child("txt", str(f), "a.txt", 30)
    assert res["ok"] and res["statements"][0]["category"] == rules.FUNCTIONAL

    monkeypatch.setenv("SYNC_TEST_MODE", "1")
    slow = tmp_path / "slowparse.txt"
    slow.write_text("x" * 10, encoding="utf-8")
    start = time.time()
    res = parse_in_child("txt", str(slow), "slowparse.txt", 2)
    assert res == {"ok": False, "code": "timeout"}
    assert time.time() - start < 20  # the child was killed, not waited for


def test_worker_reports_timeout_as_failure(env, monkeypatch):
    monkeypatch.setenv("SYNC_TEST_MODE", "1")
    env.cfg.parse_timeout_seconds = 2
    src = env.add_file("slowparse.txt", text="## Functional Requirements\nFR-1: The system shall x.\n")
    run_id, _ = env.sync()
    assert env.source(src["source_id"])["last_failure"] == "timeout"
    assert env.run(run_id)["state"] == "Failed"
