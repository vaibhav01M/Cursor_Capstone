# Code Review

**Story:** SUP-3 | **Reviewed:** the Python web application on `implementation/SUP-3` against `requirements.md` and `architecture.md` | **Date:** 7 December 2026

**Reviewer note:** the three critical findings and the warnings marked fixed below were reproduced, then patched in this same change, with regression tests in `tests/test_review_fixes.py`. Please review those patches as part of this stage. Stage 7 is not started.

## Summary

The application matches the approved design: a loopback FastAPI app, a lease-based queue, a per-job parse child, one finalizer per run, and a fast-forward-only GitHub publisher. Extraction, duplicate skip, numeric conflict hold, six-file Markdown, redaction, and the request guards behave as specified on the stubbed paths.

The review found **3 critical** defects. Each one could drop a sync or publish the wrong text. All three are fixed in this change. Six further warnings are fixed here. Five warnings and four suggestions remain; none of them block Verify.

Evidence after the fixes: `ruff check .` is clean, `pytest` passes **118** tests (100 from Stage 5 plus 18 in `tests/test_review_fixes.py`), and `pip-audit -r requirements.txt` reports **no known vulnerabilities** in the pinned runtime dependencies. Nothing was run against a live GitHub repository, Jira site, Confluence, or SharePoint tenant.

Stage 7 will add the **Playwright MCP** end-to-end scripts. This review did not load the pages in a browser (AC17).

## Critical (must fix)

All three are fixed in this change.

### C1. An unexpected finalizer error left the run stuck in Running

`Finalizer._with_lease` called `_finalize` with no handler. A publisher bug (or any other unexpected exception) skipped the failure update and the lease release. The run stayed `Running`, and every later sync was refused as busy.

**Fix:** `docsync/pipeline/finalizer.py` (around lines 73–81) logs only the exception type, marks the run `Failed` with `internal_error`, and always releases the finalizer lease. `docsync/adapters/base.py` has a fixed operator message for `internal_error`. The audit line does not include the exception text, so a secret inside an error string is not stored. Covered by `test_unexpected_finalize_error_fails_the_run_instead_of_wedging`.

### C2. A failed push was never retried

A push failure stored the new statement version and then marked the run `Failed`. The next manual sync saw an unchanged fingerprint and returned `no_changes`, so the documents were never published. Crash recovery had the same hole: versions written before the crash were left unpublished.

**Fix:** a `publish_pending` setting (`docsync/pipeline/runs.py`). The worker sets it in the same transaction as the new version (`docsync/pipeline/worker.py`, around lines 143–147). A successful publish clears it (`finalizer.py`, around line 164). Crash recovery sets it (`runs.py`, around line 161). A manual sync or a poll with nothing else to do starts a job-less `republish` run, and the web `/sync` route finalizes that run. Covered by the failed-push, poll, crash-recovery, and UI tests in `tests/test_review_fixes.py`.

### C3. Even-length cp1252 text was decoded as UTF-16

`read_text` tried UTF-16 before the 8-bit encodings. Any even-length Windows-1252 file decoded without error and came out as the wrong characters, which would then be classified and published.

**Fix:** `docsync/parsers/text.py` (`read_text`) uses UTF-16 only when a BOM is present, rejects a NUL in the first 4 KB, then tries `utf-8-sig`, `cp1252`, and `latin-1`. Covered by `test_cp1252_text_is_not_decoded_as_utf16` and the BOM test.

## Warnings (should fix)

### Fixed in this change

1. **Two syncs at once could both start a run.** The overlap check and the insert were separate. `_create_run` in `docsync/pipeline/runs.py` (around lines 45–64) now does both in one transaction. Covered by `test_simultaneous_syncs_start_one_run`.
2. **A worker that lost its lease could overwrite the new owner's job.** `queue.complete` now updates only a job that is still `Claimed` (`docsync/pipeline/queue.py`). `_store` does the same and raises `LeaseLost` when the row was not updated, so the statements are not written (`worker.py`, around lines 136–142). Covered by `test_finished_job_cannot_be_overwritten_by_a_stale_worker`.
3. **Remote downloads trusted the reported size and buffered the whole body.** `SafeClient.request` (`docsync/adapters/http.py`) takes `max_bytes` and stops while streaming. Jira, Confluence, and SharePoint item calls pass `MAX_JSON_BYTES` (20 MB). The SharePoint file download is capped by bytes received, including when the server lies about the size. Covered by `test_sharepoint_download_is_capped_by_bytes_received_not_by_reported_size` and `test_oversized_json_response_is_refused`.
4. **A chunked urlencoded form had no body cap.** `form_of` in `docsync/web/app.py` (around lines 101–116) reads at most `MAX_FORM_BYTES` (1 MB) and parses with `max_num_fields=100`. A declared body over the cap is still rejected with 413 by the middleware. Covered by `test_chunked_form_body_is_capped`.
5. **A merged DOCX cell was repeated once per column it spanned.** `_unique_cells` in `docsync/parsers/docx.py` keeps one cell per underlying `_tc`. Covered by `test_docx_merged_cell_text_is_not_repeated`.
6. **A few acceptance edges had no direct test.** Added in the same file: missing business fields render `Not Found`, a DOCX zip bomb is `too_large`, a YAML OpenAPI file and a Markdown table publish into the right documents, a Jira ADF table becomes cells, and a registered `.exe` fails as `unsupported`.

### Still open

1. **Flagging the same statement again does not hold the run.** `flag_statement` uses `INSERT OR IGNORE` (`docsync/pipeline/resolve.py`). `_apply_conflicts` (`finalizer.py`, around lines 198–209) applies a remembered `keep` or `merge` and does not open a new conflict. After the operator chooses Keep, a later flag of that same text is a no-op. Fix by comparing `flagged.created_at` with `resolutions.created_at`, and by updating the flag row when the operator flags again.
2. **`queue.renew` is ignored.** `worker.py` line 101 renews the lease once after fetch and does not check the return value. If the lease already expired, the child still parses and `_store` then discards the result. Check the return value and stop when the lease is gone. A parse that can run close to the lease length still has only that one renewal.
3. **Crash recovery always sets `publish_pending`.** `runs.py` around line 161 sets it for every recovered run, including one that stored nothing. The next sync then starts a republish. An unchanged tree makes no commit, so this is extra runs, not a wrong publish. Set the flag only when a job in that run has `changed=1`.
4. **A successful parse with zero statements replaces the previous version.** `_store` always advances `current_version`. The finalizer publishes only the latest version, so an empty successful parse drops that source from the documents. A failed parse correctly keeps the earlier statements (AC13). Treat zero statements from a source that previously had some as a failure, or keep the prior version until the operator accepts the empty result.
5. **Redaction can rewrite ordinary requirement text.** The pair pattern in `docsync/security/redact.py` (around lines 22–25) treats `token`, `secret`, and `password` followed by `:` or `=` as credentials. A sentence such as `token: 123456` in a source becomes `[REDACTED]`. Narrow the pattern to known assignment shapes, or apply it only to lines that look like configuration.

## Suggestions (consider)

1. **CSRF on uploads is a query parameter** (`docsync/web/app.py`, around lines 180 and 194). The token can show up in a proxy log or a `Referer` header. Prefer a form field or a header for the upload as well.
2. **Run and job state names are repeated as string literals** (`Queued`, `Running`, `Claimed`, and the rest) across `runs.py`, `queue.py`, and `worker.py`. One module of constants would make a typo fail at import time.
3. **Statement versions are kept forever.** A source that changes often grows `statements` and `info_items` without a bound. NFR-2 would be easier to hold with a retention cap on versions older than the current one.
4. **The parse child has a time limit and no memory limit.** A large spreadsheet can allocate heavily before the 30-second kill. A statement-count cap inside the child would bound that.

These do not change the acceptance criteria. H1–H5 from the Stage 5 response are still open and are not code defects: rotate the tokens, provide a throwaway docs repo for a live push, provide a real `.doc` sample, name the NFR-1 machine, and optionally provide Confluence and SharePoint items.

## Checklist Results

| Area | Pass/Fail | Notes |
|------|-----------|-------|
| Correctness | Pass | FR-1 through FR-18 and NFR-3, NFR-4, NFR-5, and NFR-7 match the code on the stubbed paths after C1–C3. Conflict detection stays numeric-only, as the design review accepted. Live GitHub, Jira, Confluence, and SharePoint were not called. AC17 (a real browser at 1280 px and 375 px) is still open for Stage 7. |
| Security | Pass | Secrets are redacted before they are stored, logged, or committed. The audit row for C1 stores the exception type only. Host allow-list, same-origin check, signed CSRF, body cap, and the loopback bind are in place. Upload CSRF in the query string and the broad redaction pattern are the open notes above. H1 (rotate the working-session tokens) is still an operator action. |
| Error Handling | Pass | API failures, missing files, an empty repository, a protected branch, and a non-fast-forward push already had fixed messages. C1 closes the hole where an unexpected error wedged the run. C2 closes the hole where a failed push was never retried. |
| Test Coverage | Pass | Happy path, `Not Found` for missing business fields, duplicates, conflicts, redaction, and the new failure cases are covered. 118 tests pass. Still missing: a real `.doc` file, a browser pass, a 200 MB upload, and a live publish. The classifier's 40 cases were labelled by the same author as the rules, so they show consistency, not an independent corpus. |
| Code Clarity | Pass | Names match the roles in `architecture.md` (`RunManager`, `Finalizer`, `SafeClient`). The new lease and republish paths are short and tested. The state-name literals in the suggestions are the main clarity nit. |
| DRY Principle | Pass | Parsing, classification, and publishing each live in one place. The remaining repetition is the state strings and the similar remote-adapter request blocks, which are small enough to leave for now. |
| Dependency Safety | Pass | `pip-audit -r requirements.txt` on 7 December 2026: no known vulnerabilities. Runtime pins include FastAPI 0.165.2, httpx 0.29.0, cryptography 51.0.1, and PyYAML 6.0.4. Playwright is still deferred to Stage 7, as planned. |
| Stack fit | Pass | This is the Python web application in `architecture.md` and `impl-plan.md`: FastAPI, Jinja2, SQLite, a lease queue, and the GitHub Git Data API. The per-job process instead of a `ProcessPoolExecutor` was already recorded in those documents. |

## Recommended Fixes (ordered)

1. Done in this change: C1, C2, C3, and the six fixed warnings above. Re-run `ruff` and `pytest` after any further edit.
2. Make a new flag win over a remembered keep (`resolve.py`, `finalizer.py`).
3. Stop the worker when `queue.renew` returns false (`worker.py`).
4. Set `publish_pending` on recovery only when a job actually stored a version (`runs.py`).
5. Do not replace a previous statement version with an empty successful parse (`worker.py`).
6. Narrow secret redaction so ordinary `token:` sentences survive (`redact.py`).
7. Stage 7: author the Playwright MCP scripts and do the AC17 browser check at 1280 px and 375 px. That stage also remains the place for H1–H5 if you want them closed before Go.

## Ready for Verify Stage? (yes/no)

**yes**

The critical items are fixed in this change and the suite passes. Verify should still wait until you accept this review. Stage 7 adds the Playwright MCP end-to-end scripts; this review did not run a browser.

## PR

https://github.com/vaibhav01M/Cursor_Capstone/pull/7
