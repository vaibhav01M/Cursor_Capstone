# Stage 5 Response: Implementation

**Story:** SUP-3 | **Branch:** `implementation/SUP-3` (based on `impl-plan/SUP-3`) | **PR:** https://github.com/vaibhav01M/Cursor_Capstone/pull/6

**Result:** the Python web application is built and runs. `ruff check .` is clean and `pytest` passes 100 tests. Everything was verified against in-memory stubs and a real server process on loopback. Nothing was run against a real GitHub repository, Jira site, Confluence, or SharePoint tenant.

## 1. Tasks completed

Of the 50 tasks in `impl-plan.md`: 43 are Done (4 of those verified against stubs only), 2 are Done with a gap, 4 are Partial, and 1 is not started. Status is updated in the plan.

| Status | Tasks |
| --- | --- |
| Done | T01 to T08, T10 to T14, T16 to T19, T23 to T31, T33 to T44, T48 |
| Done, verified against stubs only | T20 Jira, T21 Confluence, T22 SharePoint, T32 GitHub publisher |
| Done with a gap | T09 (no real `.doc` sample), T15 (the `.doc` parser has never run on a real `.doc`) |
| Partial | T45 (smoke timing only), T47 (test ids and labels done, no browser check), T49 (checks exist in other suites, no separate secret-scan file), T50 (this review) |
| Not started | T46 Playwright setup (planned for Stage 7) |

## 2. Files

Application, under `docsync/`: `config.py`, `db.py`, `audit.py`, `sources.py`, `services.py`, `poller.py`, `clock.py`, `procinfo.py`, `__main__.py`; `domain/rules.py`; `security/` (redaction, AES-256-GCM, path and host guards); `parsers/` (TXT, MD, JSON, PDF, DOCX, DOC, XLSX, XLS, OpenAPI, Jira ADF, Confluence HTML); `extract/classifier.py`; `adapters/` (file, Jira, Confluence, SharePoint, safe HTTP client); `pipeline/` (queue, child, worker, review, runs, finalizer, resolve); `publish/` (render, github); `web/` (app, security, upload, a base template, five page templates, an error page, `static/app.css`).

Tests, under `tests/`: `test_units.py`, `test_classifier.py`, `test_pipeline_e2e.py`, `test_remote_and_poller.py`, `test_web.py`, `test_timing_smoke.py`, `test_cli.py`, with stubs and builders in `tests/support/`.

Project files: `requirements.txt`, `requirements-dev.txt`, `pyproject.toml`, `.gitignore`, `config.example.json`, `README.md`.

## 3. How to run

See `README.md`. In short:

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
.\.venv\Scripts\python.exe -m pytest
copy config.example.json data\config.json     # fill in the github section
$env:DOCSYNC_CONFIG = "data\config.json"
.\.venv\Scripts\python.exe -m docsync serve --port 8000
```

The server refuses any address except loopback. I started it as a real process and confirmed `/healthz`, all four pages, a `400` for a foreign `Host`, the test-mode poll seam, and the refusal to bind `0.0.0.0`.

## 4. Acceptance criteria

| AC | Covered by | Notes |
| --- | --- | --- |
| AC1 | `test_web` (unsupported type, over limit, wrong magic bytes, no partial file left), `test_all_local_formats_extract`, remote tests | Over-limit test uses a 1,000-byte limit, not a real 200 MB file |
| AC2 | `test_all_local_formats_extract`, Jira, Confluence, SharePoint tests | `Not Found` shows in the output for empty fields |
| AC3, AC4 | `test_single_txt_publishes_six_files` (positive and negative checks) | |
| AC5 | same test | Six files under `docs/synced/` |
| AC6 | classifier tests | Each statement has one category by construction |
| AC7 | `test_duplicate_across_sources_is_skipped` | Audit entry `duplicate_skipped` |
| AC8 | `test_conflict_holds_then_resumes_after_resolution`, `test_conflict_review_in_ui` | Nothing is published while held |
| AC9 | `test_ac9_commit_message_lists_source_ids_and_has_no_secret` | |
| AC10 | `test_ac10_only_the_changed_source_is_reprocessed`, poller tests | Manual and poll paths |
| AC11 | `test_ac11_audit_has_source_extraction_operator_and_sync_entries`, audit append-only test | |
| AC12 | `test_ac10...` (3 commits, both versions in history), `test_unchanged_rerun_makes_no_commit` | |
| AC13 | `test_ac13_missing_and_empty_files_fail_but_others_complete`, `test_failed_source_keeps_earlier_statements` | |
| AC14 | `test_secret_in_source_is_redacted_everywhere`, token tests | Checked in generated files, stored statements, audit, and commit message. Not asserted on the dashboard HTML |
| AC15 | `test_classifier_accuracy_is_at_least_90_percent` | 40 cases, 0 wrong. **I wrote these cases and the rules together**, so this shows the rules are consistent with my labels, not that they generalize |
| AC16 | run and dashboard tests | Held for review, Succeeded, and Failed are tested. Queued and Running only appear through the auto-refresh template and are not asserted |
| AC17 | not verified | No browser has loaded the pages yet. Layout is written for 1280 px and 375 px. This is Stage 7 |

## 5. Decisions and deviations

- **Process per job, not `ProcessPoolExecutor`.** A pool cannot kill one stuck task. Each job gets its own spawn process, at most 4 at once, killed at 30 seconds. Recorded in `architecture.md` and `impl-plan.md`. A test proves a hung parse is killed.
- **Business info is stored apart from requirement statements** (project, feature, epic, stakeholders, user stories, acceptance criteria, business requirements, technical specs). They go to the business and summary files, not the traceability matrix.
- **`BR-` labels** become a business requirement under a "Business Requirements" heading and a Business Rule anywhere else.
- **Flagging a statement** takes effect at the next finalization. If the system is idle, flagging starts a review run with no source jobs, which holds immediately.
- **Remote sources are always queued** by a manual sync. The worker compares the fingerprint, so the web request never waits on a remote call. An unchanged remote source ends as Done with no new version.
- **The server refuses every non-loopback bind**, not only in test mode.
- **Ruff line length is 120**, not 100.

## 6. Blockers and open items

| Item | Needed from you |
| --- | --- |
| H1 | Rotate the tokens in `api-conf.properties` and `create_pr.py`. They are excluded by `.gitignore`, but they have been used and shown in this working session |
| H2 | A throwaway documentation repo and branch with a push-only token, to run the live publish smoke test (T32) |
| H3 | One real legacy `.doc` file. The `.doc` parser has no test yet |
| H4 | The reference machine for the NFR-1 timing sign-off. `test_timing_smoke.py` only shows a 4,000-statement text file syncs in under a second here |
| H5 | Optional Confluence and SharePoint test items. Those adapters are stub-verified only |

I did not run the live GitHub smoke test, because the only token available is the one that should be rotated.

## 7. Known gaps

- No Playwright setup (T46) and no browser check of the UI.
- Jira ADF flattening was tested with lists and headings. A Jira description containing a table has no test.
- Large-file behavior was not measured: no 200 MB upload, no 1 GB zip, no large PDF.
- Conflict detection looks only at unit-bearing numbers in same-category statements. That was accepted in the design review.
- `starlette.testclient` prints a deprecation warning about `httpx`. It does not affect results.

## 8. What to review next

1. Run the app and try one real flow by hand: upload `tests`-style TXT and DOCX files, Sync now, then look at the run page and the six files.
2. Read `docsync/pipeline/finalizer.py` and `docsync/publish/github.py`. They hold the rules for holding a run and for never force-pushing.
3. Read `docsync/web/security.py` and `docsync/web/upload.py` for the request protections and upload limits.
4. Decide on H1 to H5. H2 and H3 unlock the two checks that have not run.
5. Approve to continue to Stage 6, or tell me what to change first.
