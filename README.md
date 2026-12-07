# Documentation Sync

A local web application that extracts requirements from many sources (uploaded files, Jira,
Confluence, SharePoint), removes duplicates, holds conflicting statements for a person to
decide, and publishes six Markdown files to a GitHub branch. It is built for one operator on
one machine and has no login. It binds to `127.0.0.1` only.

Story: SUP-3. Design documents: `requirements.md`, `architecture.md`, `design-review.md`, `impl-plan.md`.

## Setup (Windows PowerShell)

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
```

## Configure

1. Copy `config.example.json` to `data\config.json` and fill in the GitHub section. Jira,
   Confluence, and SharePoint sections are optional; a section that is present must be complete.
2. Use a token that can only push to a throwaway documentation branch. Do not reuse any token
   that has appeared in this repository's history.
3. Encrypt the secrets (recommended):

```powershell
.\.venv\Scripts\python.exe -m docsync keygen --out C:\secure\docsync.key
.\.venv\Scripts\python.exe -m docsync encrypt-config --key C:\secure\docsync.key --in data\config.json --out data\config.enc.json
$env:DOCSYNC_KEY_FILE = "C:\secure\docsync.key"
```

Keep the key file outside the repository. Delete the plain file after encrypting.

## Run

```powershell
$env:DOCSYNC_CONFIG = "data\config.json"      # or pass --config
.\.venv\Scripts\python.exe -m docsync serve --port 8000
```

Open http://127.0.0.1:8000. Add a source on the Sources page, then choose Sync now on the
Dashboard. Output appears in `docs/synced/` on the configured branch:
`business-requirements.md`, `functional-requirements.md`, `non-functional-requirements.md`,
`high-level-design-inputs.md`, `user-story-summary.md`, `traceability-matrix.md`.

The server refuses to bind to anything except a loopback address.

## Tests

```powershell
.\.venv\Scripts\python.exe -m ruff check .
.\.venv\Scripts\python.exe -m pytest              # unit, integration, web, security
```

All tests run against in-memory stubs for GitHub, Jira, Confluence, and SharePoint
(`tests/support/`). No network and no real credentials are used.

| Layer | Files |
| --- | --- |
| Unit (rules, redaction, crypto, guards, config, leases, child process) | `tests/test_units.py`, `tests/test_cli.py` |
| Classifier accuracy (90% pass mark on labeled cases) | `tests/test_classifier.py` |
| Pipeline integration | `tests/test_pipeline_e2e.py` |
| Remote adapters and poller | `tests/test_remote_and_poller.py` |
| Web, request protections, uploads | `tests/test_web.py` |
| Timing smoke (not the NFR-1 sign-off) | `tests/test_timing_smoke.py` |

Browser tests (Playwright) are written in Stage 7 and are not part of this suite yet.

## Test mode

`SYNC_TEST_MODE=1` allows `http` to loopback addresses, exposes `POST /__test__/poll`, and
lets a file named `slowparse*` exercise the 30-second parse limit. Never use it with real data.
The Settings page shows a banner while it is on.

## Stable test ids for browser scripts

Navigation: `nav-dashboard`, `nav-sources`, `nav-settings`, `nav-audit`, `skip-link`, `notice`.

Dashboard: `sync-now`, `source-count`, `poll-info`, `latest-run`, `latest-run-state`,
`latest-run-note`, `latest-run-commit`, `latest-run-failure`, `stat-accepted`, `stat-failed`,
`stat-duplicates`, `stat-uncategorized`, `stat-redactions`, `dashboard-source-row`, `run-row`.

Sources: `upload-form`, `upload-input`, `upload-submit`, `remote-form`, `remote-type`,
`remote-location`, `remote-submit`, `sources-table`, `source-row`, `source-id`, `source-name`,
`source-status`, `source-failure`, `replace-input`, `replace-submit`.

Run page: `run-state`, `run-note`, `run-commit`, `run-failure`, `run-duplicates`,
`run-redactions`, `job-row`, `job-failure`, `conflict-card`, `conflict-reco`, `conflict-text-a`,
`conflict-text-b`, `conflict-form`, `act-keep-first`, `act-keep-second`, `act-keep-both`,
`act-keep`, `act-merge`, `merged-text`, `resolve-submit`, `uncategorized-row`, `flag-submit`.

Settings and audit: `settings-form`, `poll-interval`, `settings-save`, `token-state`,
`audit-table`, `audit-row`.

## Layout

```
docsync/
  adapters/    file, Jira, Confluence, SharePoint, safe HTTP client
  parsers/     TXT, MD, JSON, PDF, DOCX, DOC, XLSX, XLS, OpenAPI, Jira ADF, Confluence HTML
  extract/     rule-based classifier
  pipeline/    queue and leases, child-process parsing, worker, finalizer, review checks, runs
  publish/     Markdown renderer, GitHub publisher (Git Data API, no force push)
  security/    redaction, AES-256-GCM, path and host guards
  web/         FastAPI app, templates, request guards, streamed upload
```

## Known limits

- Legacy `.doc` extraction is best effort and is labeled that way.
- Classification is rule-based. The 90% figure applies to the labeled cases in `tests/test_classifier.py`.
- Conflict detection looks only at numbers that carry a unit, in statements of the same category.
- Remote adapters are verified against stubs only until a real tenant is available.
