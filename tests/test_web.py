"""Web layer: guards, uploads, sync flow, conflict review (T35-T39)."""

from __future__ import annotations

import re

import pytest
from starlette.testclient import TestClient

from docsync.web.app import create_app
from tests.support import builders

HOST = "http://127.0.0.1:8000"


@pytest.fixture
def client(env):
    app = create_app(env.svc, autostart=False)
    with TestClient(app, base_url=HOST, follow_redirects=False) as c:
        c.env = env
        yield c


def token(client, path="/") -> str:
    html = client.get(path).text
    m = re.search(r'name="csrf_token" value="([^"]+)"', html) or re.search(r"csrf=([^\"&]+)", html)
    assert m, "no csrf token on page"
    return m.group(1)


def notice_of(resp) -> str:
    return resp.headers["location"].split("notice=")[-1]


def upload(client, name: str, data: bytes):
    t = token(client, "/sources")
    return client.post(f"/sources/upload?csrf={t}", files={"file": (name, data, "application/octet-stream")})


def test_healthz_and_headers(client):
    r = client.get("/healthz")
    assert r.json() == {"status": "ok"}
    assert "default-src 'none'" in r.headers["content-security-policy"]
    assert r.headers["x-frame-options"] == "DENY"
    assert r.headers["x-content-type-options"] == "nosniff"


def test_unknown_host_is_refused(client):
    assert client.get("/", headers={"host": "evil.example.com"}).status_code == 400


def test_cross_origin_post_is_refused(client):
    t = token(client)
    r = client.post("/sync", data={"csrf_token": t}, headers={"origin": "http://evil.example.com"})
    assert r.status_code == 403


def test_post_without_csrf_does_nothing(client):
    client.env.add_file("a.txt")
    r = client.post("/sync", data={})
    assert notice_of(r) == "bad_csrf"
    assert client.env.svc.db.one("SELECT 1 FROM runs") is None


def test_forged_csrf_token_is_rejected(client):
    assert notice_of(client.post("/sync", data={"csrf_token": "forged"})) == "bad_csrf"


def test_pages_render_with_testids(client):
    for path, testid in [("/", "sync-now"), ("/sources", "upload-form"), ("/settings", "settings-form"),
                         ("/audit", "no-audit")]:
        r = client.get(path)
        assert r.status_code == 200
        assert f'data-testid="{testid}"' in r.text, path
        assert 'data-testid="skip-link"' in r.text
        assert '<main id="main-content"' in r.text


def test_unknown_page_is_404(client):
    assert client.get("/nope").status_code == 404
    assert client.get("/runs/999").status_code == 404


def test_upload_then_full_sync_in_the_browser_flow(client, gh):
    r = upload(client, "reqs.txt", builders.REQ_TEXT.encode())
    assert notice_of(r) == "uploaded"
    assert "reqs.txt" in client.get("/sources").text
    t = token(client)
    r = client.post("/sync", data={"csrf_token": t})
    run_id = int(r.headers["location"].split("/runs/")[1].split("?")[0])
    client.env.drain()
    page = client.get(f"/runs/{run_id}").text
    assert 'data-testid="run-state">Succeeded' in page
    assert 'data-testid="run-commit"' in page
    dash = client.get("/").text
    assert 'data-testid="stat-accepted">1' in dash
    assert "docs/synced/functional-requirements.md" in gh.files()


def test_second_sync_with_no_change_says_so(client):
    upload(client, "reqs.txt", builders.REQ_TEXT.encode())
    client.post("/sync", data={"csrf_token": token(client)})
    client.env.drain()
    r = client.post("/sync", data={"csrf_token": token(client)})
    assert notice_of(r) == "no_changes"


def test_sync_with_no_sources(client):
    assert notice_of(client.post("/sync", data={"csrf_token": token(client)})) == "no_sources"


def test_unsupported_upload_rejected_and_not_saved(client):
    r = upload(client, "malware.exe", b"MZ" + b"0" * 100)
    assert notice_of(r) == "unsupported"
    assert list(client.env.cfg.upload_dir.iterdir()) == []


def test_oversized_upload_rejected_and_partial_file_removed(client):
    client.env.cfg.max_upload_bytes = 1000
    r = upload(client, "big.txt", b"a" * 5000)
    assert notice_of(r) == "too_large"
    assert list(client.env.cfg.upload_dir.iterdir()) == []
    assert client.env.svc.db.one("SELECT 1 FROM sources") is None


def test_wrong_magic_bytes_rejected(client):
    r = upload(client, "fake.pdf", b"this is not a pdf at all")
    assert notice_of(r) == "unreadable"
    assert list(client.env.cfg.upload_dir.iterdir()) == []


def test_empty_upload_rejected(client):
    assert notice_of(upload(client, "empty.txt", b"")) in ("empty", "no_file")


def test_upload_with_bad_csrf_is_refused(client):
    r = client.post("/sources/upload?csrf=bad", files={"file": ("a.txt", b"hello world", "text/plain")})
    assert notice_of(r) == "bad_csrf"
    assert list(client.env.cfg.upload_dir.iterdir()) == []


def test_path_traversal_filename_is_flattened(client):
    r = upload(client, "../../evil.txt", builders.REQ_TEXT.encode())
    assert notice_of(r) == "uploaded"
    saved = [p.name for p in client.env.cfg.upload_dir.iterdir()]
    assert len(saved) == 1 and "/" not in saved[0] and ".." not in saved[0]
    assert not (client.env.tmp / "evil.txt").exists()


def test_html_in_filename_is_escaped(client):
    upload(client, "<script>alert(1)</script>.txt", builders.REQ_TEXT.encode())
    html = client.get("/sources").text
    assert "<script>alert(1)</script>" not in html


def test_replace_file_resyncs(client, gh):
    upload(client, "reqs.txt", builders.REQ_TEXT.encode())
    client.post("/sync", data={"csrf_token": token(client)})
    client.env.drain()
    sid = client.env.svc.db.one("SELECT source_id FROM sources")["source_id"]
    t = token(client, "/sources")
    r = client.post(f"/sources/{sid}/replace?csrf={t}",
                    files={"file": ("reqs.txt", builders.REQ_TEXT.replace("2 seconds", "3 seconds").encode(), "text/plain")})
    assert notice_of(r) == "replaced"
    r = client.post("/sync", data={"csrf_token": token(client)})
    assert "/runs/" in r.headers["location"]
    client.env.drain()
    assert "within 3 seconds" in gh.files()["docs/synced/non-functional-requirements.md"]
    assert len(list(client.env.cfg.upload_dir.iterdir())) == 1


def test_conflict_review_in_ui(client, gh):
    upload(client, "a.txt", builders.REQ_TEXT.encode())
    upload(client, "b.txt", builders.OTHER_TEXT.encode())
    r = client.post("/sync", data={"csrf_token": token(client)})
    run_id = int(r.headers["location"].split("/runs/")[1].split("?")[0])
    client.env.drain()
    page = client.get(f"/runs/{run_id}").text
    assert 'data-testid="run-state">Held for review' in page
    assert 'data-testid="conflict-card"' in page
    assert "within 2 seconds" in page and "within 5 seconds" in page
    cid = client.env.svc.db.one("SELECT id FROM conflicts")["id"]

    r = client.post(f"/conflicts/{cid}/resolve", data={"csrf_token": token(client, f"/runs/{run_id}"), "action": "keep_second"})
    assert notice_of(r) == "resolved"
    page = client.get(f"/runs/{run_id}").text
    assert 'data-testid="run-state">Succeeded' in page
    assert "within 5 seconds" in gh.files()["docs/synced/non-functional-requirements.md"]


def test_invalid_conflict_action_rejected(client):
    upload(client, "a.txt", builders.REQ_TEXT.encode())
    upload(client, "b.txt", builders.OTHER_TEXT.encode())
    r = client.post("/sync", data={"csrf_token": token(client)})
    run_id = r.headers["location"].split("/runs/")[1].split("?")[0]
    client.env.drain()
    cid = client.env.svc.db.one("SELECT id FROM conflicts")["id"]
    r = client.post(f"/conflicts/{cid}/resolve", data={"csrf_token": token(client, f"/runs/{run_id}"), "action": "delete_everything"})
    assert notice_of(r) == "bad_action"
    r = client.post(f"/conflicts/{cid}/resolve", data={"csrf_token": token(client, f"/runs/{run_id}"), "action": "merge", "merged_text": ""})
    assert notice_of(r) == "merged_text_required"


def test_settings_validation(client):
    t = token(client, "/settings")
    assert notice_of(client.post("/settings", data={"csrf_token": t, "poll_interval_seconds": "5"})) == "bad_interval"
    assert notice_of(client.post("/settings", data={"csrf_token": t, "poll_interval_seconds": "abc"})) == "bad_interval"
    assert notice_of(client.post("/settings", data={"csrf_token": t, "poll_interval_seconds": "120"})) == "settings_saved"
    assert 'value="120"' in client.get("/settings").text


def test_settings_never_shows_token(client):
    from tests.conftest import TOKEN

    html = client.get("/settings").text
    assert TOKEN not in html and "Configured (hidden)" in html


def test_remote_source_requires_configuration(client):
    t = token(client, "/sources")
    r = client.post("/sources/remote", data={"csrf_token": t, "type": "jira", "location": "SUP-3"})
    assert notice_of(r) == "bad_type"


def test_audit_page_lists_events_and_is_append_only(client):
    upload(client, "a.txt", builders.REQ_TEXT.encode())
    assert "source_registered" in client.get("/audit").text
    import sqlite3

    with pytest.raises(sqlite3.DatabaseError):
        client.env.svc.db.execute("DELETE FROM audit")
    with pytest.raises(sqlite3.DatabaseError):
        client.env.svc.db.execute("UPDATE audit SET detail='x'")


def test_test_seam_absent_outside_test_mode(client):
    assert client.post("/__test__/poll").status_code in (404, 405)
