"""The web application (T35-T39). Single local operator, bound to loopback."""

from __future__ import annotations

import json
import re
import uuid
from pathlib import Path
from urllib.parse import parse_qs

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, PlainTextResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from docsync.adapters.base import MESSAGES, message_for
from docsync.config import MAX_POLL_SECONDS, MIN_POLL_SECONDS
from docsync.domain import rules
from docsync.pipeline import resolve
from docsync.security.redact import strip_query
from docsync.services import Services
from docsync.sources import add_source, get_source, register_file, replace_file
from docsync.web.security import MAX_FORM_BYTES, Csrf, GuardMiddleware
from docsync.web.upload import read_upload

BASE = Path(__file__).parent

# Fixed text shown after an action. User input is never reflected into a page.
NOTICES = {
    "uploaded": ("ok", "File added. Choose Sync now to process it."),
    "replaced": ("ok", "File replaced. Choose Sync now to process it."),
    "remote_added": ("ok", "Source added. Choose Sync now to process it."),
    "sync_started": ("ok", "Sync started."),
    "busy": ("err", "A sync is already running or waiting for review."),
    "no_sources": ("err", "Add a source before syncing."),
    "no_changes": ("ok", "No changes. Every source is up to date."),
    "resolved": ("ok", "Decision saved."),
    "flagged": ("ok", "Statement flagged. The next sync will hold on it for review."),
    "settings_saved": ("ok", "Settings saved."),
    "bad_csrf": ("err", "The page expired. Please try again."),
    "bad_interval": ("err", f"Polling interval must be between {MIN_POLL_SECONDS} and {MAX_POLL_SECONDS} seconds."),
    "bad_location": ("err", "That source address is not valid."),
    "bad_type": ("err", "That source type is not configured."),
    "bad_action": ("err", "That choice is not valid for this item."),
    "merged_text_required": ("err", "Enter the replacement text."),
    "already_resolved": ("err", "That item was already resolved."),
    "not_found": ("err", "That item was not found."),
    "no_file": ("err", "Choose a file to upload."),
}
for _code, _text in MESSAGES.items():
    NOTICES.setdefault(_code, ("err", _text))

REMOTE_TYPES = ("jira", "confluence", "sharepoint")
_LOCATION_OK = {
    "jira": re.compile(r"^(?:[A-Za-z][A-Za-z0-9_]+-\d+|https://\S{4,1900})$"),
    "confluence": re.compile(r"^(?:\d{1,20}|https://\S{4,1900})$"),
    "sharepoint": re.compile(r"^https://\S{4,1900}$"),
}


def create_app(svc: Services, autostart: bool = False) -> FastAPI:
    from contextlib import asynccontextmanager

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        if autostart:
            svc.start()
        yield
        if autostart:
            svc.stop()

    app = FastAPI(title="Documentation Sync", lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
    app.state.svc = svc
    app.state.inline = not autostart  # tests: run follow-up work synchronously

    secret = svc.db.get_setting("web_secret")
    if not secret:
        secret = Csrf.new_secret()
        svc.db.set_setting("web_secret", secret)
    csrf = Csrf(secret)
    templates = Jinja2Templates(directory=str(BASE / "templates"))
    templates.env.filters["fixed_message"] = message_for

    app.add_middleware(GuardMiddleware, upload_paths={"/sources/upload"})
    app.mount("/static", StaticFiles(directory=str(BASE / "static")), name="static")

    # -- helpers -----------------------------------------------------------------------
    def page(request: Request, name: str, status_code: int = 200, **ctx):
        code = request.query_params.get("notice", "")
        notice = NOTICES.get(code)
        ctx.update(
            csrf_token=csrf.issue(),
            notice=({"kind": notice[0], "text": notice[1]} if notice else None),
            nav=request.url.path,
        )
        return templates.TemplateResponse(request, name, ctx, status_code=status_code)

    def back(path: str, code: str, status_code: int = 303):
        return RedirectResponse(f"{path}?notice={code}", status_code=status_code)

    async def form_of(request: Request) -> dict | None:
        """Parse a small urlencoded form and verify the CSRF token. None if invalid."""
        ctype = request.headers.get("content-type", "")
        if not ctype.startswith("application/x-www-form-urlencoded"):
            return None
        body = bytearray()
        async for chunk in request.stream():  # capped here because chunked bodies have no length
            body += chunk
            if len(body) > MAX_FORM_BYTES:
                return None
        try:
            fields = parse_qs(body.decode("utf-8", "replace"), keep_blank_values=True, max_num_fields=100)
        except ValueError:
            return None
        data = {k: v[-1] for k, v in fields.items()}
        return data if csrf.valid(str(data.get("csrf_token", ""))) else None

    def background(fn, *args):
        if app.state.inline:
            fn(*args)
        else:
            svc.run_in_background(fn, *args)

    def run_view(row) -> dict:
        r = dict(row)
        r["stats_obj"] = json.loads(r["stats"]) if r["stats"] else {}
        r["failure_text"] = message_for(r["failure_reason"])
        return r

    def source_view(s: dict) -> dict:
        s = dict(s)
        s["status_text"] = message_for(s["last_failure"]) if s["last_status"] == "Failed" else ""
        s["shown_location"] = strip_query(s["location"])
        return s

    # -- basic -------------------------------------------------------------------------
    @app.get("/healthz")
    def healthz():
        return {"status": "ok"}

    @app.get("/")
    def dashboard(request: Request):
        runs = [run_view(r) for r in svc.db.all("SELECT * FROM runs ORDER BY id DESC LIMIT 10")]
        latest = runs[0] if runs else None
        sources = [source_view(s) for s in svc.db.all("SELECT * FROM sources ORDER BY seq")]
        busy = svc.runs.busy_run()
        refresh = bool(busy and busy["state"] in ("Queued", "Running"))
        return page(
            request, "dashboard.html",
            latest=latest, runs=runs, sources=sources, busy=busy, refresh=refresh,
            last_poll=svc.db.get_setting("last_poll_at"), last_poll_result=svc.db.get_setting("last_poll_result"),
            poll_interval=svc.poller.interval(),
        )

    @app.post("/sync")
    async def sync(request: Request):
        if await form_of(request) is None:
            return back("/", "bad_csrf", 303)
        run_id, status = svc.runs.start_manual()
        if run_id:
            if not svc.runs.has_jobs(run_id):  # a republish run has nothing to parse
                background(svc.finalizer.run_now, run_id)
            return back(f"/runs/{run_id}", "sync_started")
        if status.startswith("busy"):
            return back("/", "busy")
        return back("/", status)

    # -- sources -----------------------------------------------------------------------
    def remote_options() -> list[str]:
        return [t for t in REMOTE_TYPES if getattr(svc.cfg, t)]

    @app.get("/sources")
    def sources_page(request: Request):
        rows = [source_view(s) for s in svc.db.all("SELECT * FROM sources ORDER BY seq")]
        return page(request, "sources.html", sources=rows, remote_types=remote_options(),
                    max_mb=svc.cfg.max_upload_bytes // (1024 * 1024))

    @app.post("/sources/upload")
    async def upload(request: Request):
        if not csrf.valid(request.query_params.get("csrf")):
            return back("/sources", "bad_csrf")
        result = await read_upload(
            request, svc.cfg.upload_dir, uuid.uuid4().hex[:10],
            svc.cfg.max_upload_bytes, svc.cfg.max_uncompressed_bytes,
        )
        if result.error:
            svc.audit.log("upload_rejected", None, result.error)
            return back("/sources", result.error)
        register_file(svc.db, svc.audit, svc.clock, result.path.name, Path(result.filename).name[:120])
        return back("/sources", "uploaded")

    @app.post("/sources/{source_id}/replace")
    async def replace(request: Request, source_id: str):
        if not csrf.valid(request.query_params.get("csrf")):
            return back("/sources", "bad_csrf")
        src = get_source(svc.db, source_id)
        if not src or src["type"] != "file":
            return back("/sources", "not_found")
        result = await read_upload(
            request, svc.cfg.upload_dir, uuid.uuid4().hex[:10],
            svc.cfg.max_upload_bytes, svc.cfg.max_uncompressed_bytes,
        )
        if result.error:
            svc.audit.log("upload_rejected", source_id, result.error)
            return back("/sources", result.error)
        replace_file(svc.db, svc.audit, source_id, result.path.name, svc.cfg.upload_dir)
        svc.db.execute("UPDATE sources SET display_name=? WHERE source_id=?",
                       (Path(result.filename).name[:120], source_id))
        return back("/sources", "replaced")

    @app.post("/sources/remote")
    async def add_remote(request: Request):
        data = await form_of(request)
        if data is None:
            return back("/sources", "bad_csrf")
        stype = str(data.get("type", ""))
        location = str(data.get("location", "")).strip()
        if stype not in remote_options():
            return back("/sources", "bad_type")
        if not _LOCATION_OK[stype].match(location):
            return back("/sources", "bad_location")
        add_source(svc.db, svc.audit, svc.clock, stype, location, f"{stype}: {strip_query(location)[:80]}")
        return back("/sources", "remote_added")

    # -- runs and review -----------------------------------------------------------------
    @app.get("/runs/{run_id}")
    def run_page(request: Request, run_id: int):
        row = svc.db.one("SELECT * FROM runs WHERE id=?", (run_id,))
        if not row:
            return page(request, "notfound.html", status_code=404)
        run = run_view(row)
        jobs = []
        for j in svc.db.all(
            "SELECT j.*, s.display_name FROM jobs j JOIN sources s ON s.source_id=j.source_id "
            "WHERE j.run_id=? ORDER BY j.id", (run_id,)
        ):
            d = dict(j)
            d["failure_text"] = message_for(d["failure_code"])
            jobs.append(d)
        conflicts = [dict(c) for c in svc.db.all("SELECT * FROM conflicts WHERE run_id=? ORDER BY id", (run_id,))]
        uncategorized = [
            dict(r) for r in svc.db.all(
                "SELECT DISTINCT st.req_id, st.text, st.source_id, st.location FROM statements st "
                "JOIN sources s ON s.source_id=st.source_id AND s.current_version=st.version "
                "WHERE st.category=? ORDER BY st.source_id, st.location", (rules.UNCATEGORIZED,)
            )
        ]
        flagged = {r["req_id"] for r in svc.db.all("SELECT req_id FROM flagged")}
        refresh = run["state"] in ("Queued", "Running")
        return page(request, "run.html", run=run, jobs=jobs, conflicts=conflicts,
                    uncategorized=uncategorized, flagged=flagged, refresh=refresh)

    @app.post("/conflicts/{conflict_id}/resolve")
    async def resolve_route(request: Request, conflict_id: int):
        data = await form_of(request)
        row = svc.db.one("SELECT run_id FROM conflicts WHERE id=?", (conflict_id,))
        run_path = f"/runs/{row['run_id']}" if row else "/"
        if data is None:
            return back(run_path, "bad_csrf")
        try:
            run_id, done = resolve.resolve_conflict(
                svc.db, svc.audit, svc.clock, conflict_id,
                str(data.get("action", "")), str(data.get("merged_text", "")) or None,
            )
        except resolve.ResolveError as exc:
            code = {"invalid_action": "bad_action", "conflict_not_found": "not_found"}.get(exc.code, exc.code)
            return back(run_path, code)
        if done:
            background(svc.finalizer.resume, run_id)
        return back(f"/runs/{run_id}", "resolved")

    @app.post("/statements/{req_id}/flag")
    async def flag_route(request: Request, req_id: str):
        data = await form_of(request)
        if data is None:
            return back("/", "bad_csrf")
        try:
            resolve.flag_statement(svc.db, svc.audit, svc.clock, req_id)
        except resolve.ResolveError:
            return back("/", "not_found")
        busy = svc.runs.busy_run()
        if busy and busy["state"] == "Held for review":
            background(svc.finalizer.run_now, busy["id"])
            return back(f"/runs/{busy['id']}", "flagged")
        if not busy:
            run_id = svc.runs.start_review_run()
            if run_id:
                background(svc.finalizer.run_now, run_id)
                return back(f"/runs/{run_id}", "flagged")
        return back("/", "flagged")

    # -- settings and audit ----------------------------------------------------------------
    @app.get("/settings")
    def settings_page(request: Request):
        gh = svc.cfg.github
        return page(
            request, "settings.html",
            interval=svc.poller.interval(), min_s=MIN_POLL_SECONDS, max_s=MAX_POLL_SECONDS,
            github={"owner": gh.get("owner"), "repo": gh.get("repo"), "branch": gh.get("branch"),
                    "token_set": bool(gh.get("token"))},
            remotes={t: bool(getattr(svc.cfg, t)) for t in REMOTE_TYPES},
            test_mode=svc.cfg.test_mode,
        )

    @app.post("/settings")
    async def settings_save(request: Request):
        data = await form_of(request)
        if data is None:
            return back("/settings", "bad_csrf")
        try:
            value = int(str(data.get("poll_interval_seconds", "")).strip())
        except ValueError:
            return back("/settings", "bad_interval")
        if not MIN_POLL_SECONDS <= value <= MAX_POLL_SECONDS:
            return back("/settings", "bad_interval")
        svc.db.set_setting("poll_interval_seconds", str(value))
        svc.audit.log("settings_changed", None, f"poll interval set to {value} seconds")
        return back("/settings", "settings_saved")

    @app.get("/audit")
    def audit_page(request: Request):
        return page(request, "audit.html", entries=[dict(r) for r in svc.audit.recent(200)])

    # -- test seams (only in test mode) ----------------------------------------------------
    if svc.cfg.test_mode:
        @app.post("/__test__/poll")
        def test_poll():
            return JSONResponse({"result": svc.poller.tick()})

    @app.exception_handler(404)
    async def not_found(request: Request, exc):
        if request.url.path.startswith("/static"):
            return PlainTextResponse("Not found", status_code=404)
        return page(request, "notfound.html", status_code=404)

    return app
