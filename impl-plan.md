# Implementation Plan

## Approach Summary

**What is built:** the local Python web application in `architecture.md` (FastAPI, Jinja2, SQLite in WAL mode, a lease-based job queue, parse child processes, a run finalizer, and a GitHub Git Data API publisher), as revised by the approved design review (`design-review.md`, D1–D16). No requirement text changes.

**Plan shape:** 50 tasks in 10 dependency levels (L0–L10). A task starts only when everything in its `Depends On` column is finished. Tasks at the same level do not depend on each other and can be done in any order or in parallel.

**Build order, in plain terms:**

1. **Foundation (L0–L2):** scaffold, configuration, redaction, guards, domain rules (IDs, normalization, number masking), database, audit, queue, test fixtures.
2. **Ingestion (L3–L6):** adapter and parser interfaces, then each source type, then the classifier.
3. **Pipeline (L6–L8):** worker, run manager, duplicate and conflict checkers, run finalizer, Markdown renderer, GitHub publisher.
4. **Web UI (L2–L8):** app shell with Host/Origin/CSRF checks, then Sources, Sync and dashboard, Run and conflict review, Settings.
5. **Verification prep (L4–L9):** stub servers for Jira, Confluence, SharePoint (Graph), and GitHub; integration tests; Playwright setup; UI test-id pass.
6. **Exit (L10):** full suite, security regression, and the Stage 5 exit check.

**Conventions every task follows:**

- Package layout: `docsync/` (`config.py`, `db.py`, `domain/`, `security/`, `adapters/`, `parsers/`, `extract/`, `pipeline/`, `publish/`, `web/`, `poller.py`), `tests/unit`, `tests/integration`, `tests/e2e`, `tests/fixtures`, `tests/stubs`.
- Each task includes its own unit tests. The test tasks below add cross-cutting tests, not a replacement for those.
- Python 3.10+, `ruff` for lint and format, `pytest`, pinned dependencies.
- No secrets in code, fixtures, logs, or generated output. Fixtures use fake tokens.
- Playwright tests use **Python Playwright through `pytest-playwright`**, so one test runner covers unit, integration, and E2E. Stage 7 authors the E2E scripts with Playwright MCP. This plan only prepares for them (T46, T47).

**Decisions this plan assumes** (taken from the approved review and your answers; none blocks a task):

| Decision | Source |
|----------|--------|
| Conflicts are detected for numeric disagreements only (FR-10 read narrowly) | Design review R1, accepted when you approved Stage 3 |
| 60-second job lease. DOCX and XLSX rejected above 1 GB uncompressed | Design review D7, D12 |
| Legacy `.xls` is read with `xlrd`. Legacy `.doc` is read with `olefile` text extraction, best effort, and the source is marked `Best effort` on the dashboard | Your answer this stage. `architecture.md` Technology Choices and Open Trade-offs updated |

**Priority meaning:**

- **P0:** on the path to a first working run (add source, sync, hold on conflict, publish) or a safety rule that every later task relies on.
- **P1:** needed for the remaining acceptance criteria and non-functional requirements.
- **P2:** documentation and polish.

**Status meaning:** `Ready` can start now. `Blocked` cannot start until its `Depends On` tasks finish. `Blocked + human` also needs something only a person can supply (see Blocked Tasks).

## Task List (dependency order)

| ID | Task | Depends On | Priority | Status | Notes |
|----|------|------------|----------|--------|-------|
| T01 | **Scaffold and tooling.** Package layout, `pyproject.toml` with pinned dependencies, `ruff`, `pytest` config, run scripts, and a `.gitignore` that excludes `api-conf.properties`, `create_pr.py`, key files, the database, and the upload directory | none | P0 | Done | L0. There is no `.gitignore` today. Covers NFR-4, NFR-9 |
| T02 | **Configuration loader and startup validation.** Read the local config, validate every key, and fail with a message that names the missing key and never its value. Confluence and SharePoint keys are required only when such a source exists | T01 | P0 | Done | L1. Interfaces / Contracts: Configuration |
| T03 | **Redaction module.** Pattern list from the architecture (`ghp_`, `github_pat_`, `ATATT`, `Authorization` and `Bearer`, `password=` and `secret=`, private-key blocks, JWTs, `sig=` and `token=` queries). Returns the cleaned text and a count | T01 | P0 | Done | L1. FR-11, NFR-4, AC14 |
| T04 | **Path guard and outbound host guard.** Resolve paths and keep them under the upload directory. Allow only the configured hosts by exact match, `https` only, no redirects, reject loopback and private addresses. Loopback `http` is allowed only when `SYNC_TEST_MODE=1` | T01, T02 | P0 | Done | L2. NFR-4, Security D11 |
| T05 | **Encrypted credential store.** AES-256-GCM. The key file path comes from an environment variable. Provide a command to create the key and encrypt the config | T02 | P0 | Done | L2. NFR-4. Reads never return plaintext to the web layer |
| T06 | **Domain rules.** Source ID, text normalization (trim, collapse whitespace, case-fold), stable requirement ID (SHA-256 over source ID, category, and normalized text), number masking, pair key, category enum | T01 | P0 | Done | L1. FR-8, FR-9, FR-12, D3, D4. Pure functions with heavy unit tests |
| T07 | **Database layer.** SQLite WAL, migrations, tables for sources, runs, jobs, statements (versioned), conflicts, audit, settings. Audit table rejects `UPDATE` and `DELETE` through triggers | T01 | P0 | Done | L1. FR-17, NFR-3, D2, D16 |
| T08 | **Audit writer.** Append source, extraction, operator-action, and sync events. Every detail passes through redaction first | T03, T07 | P0 | Done | L2. FR-17, AC11 |
| T09 | **Fixture set and manifest.** One labeled sample per source type, a seeded duplicate pair, a seeded conflict pair (`3 seconds` against `30 seconds`), a seeded fake secret, an oversize stub, and a manifest of the seeded statements and their expected categories. Binary samples are produced by a build script (including `.xls` through `xlwt` as a dev dependency) | T01 | P0 | Done (no real .doc; H3) | L1. Needs one legacy `.doc` sample from a person (H3) |
| T10 | **Adapter interface.** Result type (document bytes plus fingerprint, or a failure code), failure codes (`missing`, `empty`, `unreadable`, `not_found`, `forbidden`, `too_large`, `unsupported`, `timeout`, `parse_error`), fixed message per code, no URL query strings in output | T01, T04 | P0 | Done | L3. FR-1, W5 |
| T11 | **Local file adapter and upload handling.** Stream uploads to the upload directory with a running byte count, reject over 200 MB or unsupported type, delete partial files, check ZIP-based formats for the 1 GB uncompressed limit, fingerprint by size and modification time then SHA-256 | T04, T07, T10 | P0 | Done | L4. FR-1, NFR-2, AC1, W6 |
| T12 | **Parser interface plus TXT, Markdown, and JSON parsers.** Output is text with location hints | T10 | P0 | Done | L4. FR-4 |
| T13 | **PDF parser** (`pypdf`) | T09, T12 | P1 | Done | L5. FR-4. Page number as location |
| T14 | **DOCX parser** (`python-docx`), including tables | T09, T12 | P1 | Done | L5. FR-4. Tables hold most FR and NFR lists |
| T15 | **Legacy DOC parser** (`olefile` text extraction). Marks the source `Best effort` | T09, T12 | P1 | Code done; not tested on a real .doc (H3) | L5. Needs the `.doc` sample (H3). The dashboard label is shown by T37 |
| T16 | **XLSX parser** (`openpyxl`, read-only mode) | T09, T12 | P1 | Done | L5. Sheet name and row as location |
| T17 | **Legacy XLS parser** (`xlrd`) | T09, T12 | P1 | Done | L5. Same location rules as T16 |
| T18 | **OpenAPI parser** (JSON and YAML). Operations and schemas become technical specifications | T09, T12 | P1 | Done | L5. Operation path as location. Goes to `high-level-design-inputs.md` |
| T19 | **`jira-adf` parser.** Flatten Atlassian Document Format paragraphs, lists, and tables to text | T09, T12 | P0 | Done | L5. W7. Needs a captured sample of Jira JSON with a table |
| T20 | **Jira adapter.** Fetch an issue (Story, Task, Epic, Bug, Issue) with summary, description, status, type, and acceptance criteria. Fingerprint is issue key plus `updated` | T05, T10, T19, T41 | P0 | Done (stub only; no live Jira run) | L6. FR-2, AC2. Maps project, reporter, and assignee to Project Name and Stakeholders, otherwise `Not Found` |
| T21 | **Confluence adapter.** Fetch a page by URL, convert storage-format HTML to text. Fingerprint is page ID plus version | T05, T10, T12, T42 | P1 | Done (stub only) | L6. FR-3 |
| T22 | **SharePoint adapter.** Microsoft Graph client-credentials flow, shared-URL encoding, download. Fingerprint is item ID plus `eTag` | T05, T10, T12, T42 | P1 | Done (stub only) | L6. FR-3. Only the stub can verify it unless a tenant exists (H5) |
| T23 | **Classifier.** Heading and label rules, one category per statement or `Uncategorized`, business fields or `Not Found`, source labels moved into the location hint | T06, T12 | P0 | Done | L5. FR-5 to FR-8, AC2 to AC6 |
| T24 | **Classifier accuracy harness.** Run the fixtures through the classifier and fail below 90% | T09, T23 | P1 | Done | L6. NFR-5, AC15. The claim applies to labeled fixtures only |
| T25 | **Queue and leases.** Enqueue, claim by conditional update, renew, expire, states `Queued`, `Claimed`, `Done`, `Failed`. Lease owner is process ID plus start time | T07 | P0 | Done | L2. NFR-8, W2, D7 |
| T26 | **Worker.** Claim loop, fetch, parse and classify in a child process (one spawn process per job, at most 4 at once, killed at 30 seconds; a `ProcessPoolExecutor` cannot kill one stuck task), save a new statement version, mark the job, record a failure code. Failed sources keep earlier statements | T08, T10, T11, T12, T23, T25 | P0 | Done | L6. NFR-1, NFR-2, FR-1, C5, D5, D6 |
| T27 | **Run manager.** Create a run for new or changed sources only, `No changes to process`, refuse when `Running` or `Held for review`, record pending changes, run-state transitions, restart recovery using leases | T08, T25 | P0 | Done | L3. FR-15, NFR-3, W3, D8 |
| T28 | **Duplicate checker.** Exact match on category plus normalized text, keep the earliest Source ID, record skips in the audit log | T06, T07 | P0 | Done | L2. FR-9, AC7, BR-005 |
| T29 | **Conflict checker.** Number-masked comparison, recommendation text with its basis, remembered resolutions by pair key, `Flag for review` single-statement hold, resolution actions | T06, T07, T28 | P0 | Done | L3. FR-10, AC8, BR-006, C4, D4 |
| T30 | **Run finalizer.** Runs once per run after every job is `Done` or `Failed`, merges the latest successful versions, applies duplicates and conflicts, holds the run, resumes after the last resolution without parsing again, applies the run-state rules | T26, T27, T28, T29 | P0 | Done | L7. C1, C2, D1, D2, D8 |
| T31 | **Markdown renderer.** Six files, deterministic order, no changing values, redacted, `Not Found` for empty fields, functional and non-functional kept apart, technical specifications and traceability matrix | T03, T06, T07 | P0 | Done | L2. FR-11, FR-12, AC3 to AC5, C3, D3 |
| T32 | **GitHub publisher.** Git Data API blobs, tree, commit, fast-forward ref update. Compare rendered files with the branch and skip the commit when identical. Non-fast-forward rebuild and retry (3 attempts with backoff). `push_rejected` on protection. No force push | T02, T04, T05, T31, T41 | P0 | Done (stub only; live smoke test not run, H1/H2) | L5. FR-13, AC9, AC12, BR-004, W1 |
| T33 | **Connect the publisher to the finalizer.** Record the commit SHA or `Not Found` and `No changes to publish`. A failed push becomes `Failed` with a safe reason | T30, T32 | P0 | Done | L8. FR-16, BR-007 |
| T34 | **Poller.** Holds a poller lease, uses the configured interval, checks fingerprints, records pending changes, and writes an audit entry for every attempt | T10, T11, T27 | P1 | Done | L5. FR-14, FR-15, AC10, NFR-3. Jira, Confluence, and SharePoint fingerprints plug in as T20 to T22 finish |
| T35 | **App factory and middleware.** `127.0.0.1` binding, `Host` allow-list, `Origin` check, CSRF token, `GET /healthz`, base template with skip link, responsive layout at 1280 px and 375 px, error pages, startup recovery hook | T02, T03, T07 | P0 | Done | L2. NFR-4, NFR-7, W4, D10 |
| T36 | **Sources page.** List and register sources (file upload, Jira issue, Confluence URL, SharePoint URL), show validation errors | T11, T35 | P0 | Done | L5. FR-1, AC1, AC13. Remote source types become selectable as T20 to T22 finish |
| T37 | **Sync trigger and status dashboard.** Start sync, run states, counts (accepted, duplicate-skipped, failed, changed), conflicts waiting, commit SHA or `Not Found`, safe failure reason, previous runs, `Best effort` label | T27, T35 | P0 | Done | L4. FR-15, FR-16, AC16 |
| T38 | **Run page and conflict review.** Source results, open conflicts with both statements, source IDs, recommendation, the four resolution actions, `Flag for review` | T29, T30, T35 | P0 | Done | L8. FR-10, AC8 |
| T39 | **Settings page.** Poll interval from 1 minute to 24 hours, audit entry on change, never shows credentials | T07, T08, T35 | P1 | Done | L3. FR-15, FR-17 |
| T40 | **Test-mode seams.** `SYNC_TEST_MODE`, `POST /__test__/poll`, injectable clock and time limit, loopback allowance, refusal to start in test mode on a non-loopback address | T04, T26, T34, T35 | P1 | Done | L7. S2, D15 |
| T41 | **Stub server framework with Jira and GitHub stubs** (Git Data API behavior including non-fast-forward and protected-branch replies) | T01, T10 | P0 | Done | L4. Test double used by T20, T32, T43, T44, T46 |
| T42 | **Confluence and Graph stubs** | T41 | P1 | Done | L5. Used by T21, T22, T46 |
| T43 | **Pipeline integration tests.** Duplicate skip (AC7), conflict hold and resume (AC8), clean publish (AC9), changed source adds a commit and unchanged rerun adds none (AC10, AC12), failed source keeps statements (AC13), seeded secret never appears (AC14), oversize and unsupported rejected (AC1) | T09, T30, T33, T41 | P0 | Done | L9. Uses a temporary SQLite file and real child processes |
| T44 | **Resilience integration tests.** Lease expiry returns a job, restart marks stale `Running` runs `Failed`, non-fast-forward retry, `push_rejected`, parse timeout with a 1-second limit | T30, T32, T41 | P1 | Done | L8. NFR-3, W1, W2 |
| T45 | **NFR-1 timing harness.** Time each parser on large fixtures against the 30-second limit and the 2-second API budget | T13, T14, T16, T26 | P1 | Partial: smoke only; NFR-1 sign-off needs H4 | L7. Needs the reference machine definition (H4) before it can sign off |
| T46 | **Playwright setup.** `pytest-playwright`, a fixture that starts the app in test mode against the stubs, viewports 1280 px and 375 px, browser install notes | T35, T40, T41, T42 | P1 | Not started (Stage 7) | L8. Stage 7 authors the scripts with Playwright MCP |
| T47 | **UI accessibility and test-id pass.** Labels, keyboard order, focus on errors, a stable `data-testid` for every control the E2E scripts need, 375 px layout check | T36, T37, T38, T39, T46 | P1 | Partial: test ids and labels done; no 375 px browser check yet | L9. NFR-7, AC17. Writes the test-id list into the README |
| T48 | **README and sample config.** Setup, key creation, running the app, running each test layer, a config template with placeholders only | T05, T46 | P2 | Done | L9. NFR-9 |
| T49 | **Security regression suite.** Host and Origin and CSRF rejects, host and path guards, redirect and private-address rejects, a scan that fails if any generated file, log, or commit message contains a seeded secret | T03, T04, T31, T35 | P1 | Partial: checks live in the other suites; no separate seeded-secret scan file | L3. NFR-4, AC14, W4, W5 |
| T50 | **Stage 5 exit check.** Run `ruff`, the unit and integration suites, and the security suite. Write the acceptance-criteria-to-test map for Stage 7. Confirm no secrets in the tree | T43, T44, T45, T47, T48, T49 | P0 | In review: ruff and tests pass; AC map is in the Stage 5 response | L10. Last task of Stage 5 |

### Requirement coverage

| Criteria | Tasks |
|----------|-------|
| AC1, AC13 | T10, T11, T12 to T22, T26, T36, T43 |
| AC2 | T19 to T23 |
| AC3, AC4, AC5 | T23, T31 |
| AC6 | T06, T23 |
| AC7 | T28, T43 |
| AC8 | T29, T30, T38, T43 |
| AC9, AC12 | T31, T32, T33, T43 |
| AC10 | T11, T27, T34, T43 |
| AC11, AC14 | T03, T08, T49 |
| AC15 | T09, T24 |
| AC16 | T27, T37 |
| AC17 | T35, T47, T46 |
| NFR-1, NFR-2 | T11, T26, T45 |
| NFR-3 | T25, T27, T44 |
| NFR-4 | T03, T04, T05, T35, T49 |

## Critical Path

The longest chain of dependent work (11 tasks, L0 to L10):

**T01 → T02 → T04 → T10 → T12 → T23 → T26 → T30 → T33 → T43 → T50**

Two more chains of the same length run to the end of the E2E preparation:

**T01 → T02 → T04 → T10 → T12 → T23 → T26 → T40 → T46 → T47 → T50**  
**T01 → T02 → T04 → T10 → T12 → T23 → T26 → T30 → T38 → T47 → T50**

Anything on these chains that slips moves the end of Stage 5. These tasks are also the riskiest: T26 (child processes and the 30-second kill) and T30 (finalizer and resume).

Work that is off the critical path and has slack: T13 to T18 and T21 to T22 (parsers and remote adapters), T24, T39, T42, T45, T48, T49.

**Start order by level** (everything at a level can run in parallel):

| Level | Tasks |
|-------|-------|
| L0 | T01 |
| L1 | T02, T03, T06, T07, T09 |
| L2 | T04, T05, T08, T25, T28, T31, T35 |
| L3 | T10, T27, T29, T39, T49 |
| L4 | T11, T12, T37, T41 |
| L5 | T13, T14, T15, T16, T17, T18, T19, T23, T32, T34, T36, T42 |
| L6 | T20, T21, T22, T24, T26 |
| L7 | T30, T40, T45 |
| L8 | T33, T38, T44, T46 |
| L9 | T43, T47, T48 |
| L10 | T50 |

## Blocked Tasks

### Blocked by another task

Only **T01** can start today. Every other task waits for at least one task below. These are the blocks that matter most:

| Blocked task | Cannot start until | Why |
|--------------|--------------------|-----|
| T02, T03, T06, T07, T09 | T01 | Need the package layout and tooling |
| T05, T08, T25, T28, T29, T31, T35 | T02, T03, T06, or T07 (see each row) | Need configuration, redaction, domain rules, or the database first |
| T04 | T02 | The host guard reads the configured hosts |
| T10 | T04 | Adapters must use the guards from the first line |
| T11, T12 | T10 | They implement the adapter and parser contracts |
| T13 to T19, T23 | T12 (and T09 for fixtures) | Share the parser interface and need the labeled fixtures |
| T20 | T19, T41, T05 | Needs the ADF parser, the Jira stub, and the credential store |
| T21, T22 | T42, T05, T12 | Need their stubs and credentials |
| T26 | T23, T25, T11, T12, T08, T10 | The worker calls the adapters, parsers, classifier, queue, and audit writer |
| T29 | T28 | The conflict checker runs on the duplicate-free set |
| T30 | T26, T27, T28, T29 | The finalizer needs worker output, run states, and both checkers |
| T32 | T31, T41 | Needs the renderer's output and the GitHub stub |
| T33 | T30, T32 | Joins the finalizer to the publisher |
| T34 | T27 | Starts runs through the run manager |
| T36, T37, T38, T39 | T35 (T38 also T30, T29) | Need the app shell and its request checks |
| T40 | T34, T26, T35 | Exposes the poll tick and the injectable time limit |
| T43 | T33, T41, T09 | Needs a working publish path, the stubs, and fixtures |
| T46 | T40, T42, T41, T35 | The Playwright fixture starts the app in test mode against the stubs |
| T47 | T36, T37, T38, T39, T46 | Needs every page to exist |
| T50 | T43, T44, T45, T47, T48, T49 | Final gate |

### Blocked by a person (cannot be finished by code alone)

| ID | Needed from you | Blocks | What happens if it is late |
|----|-----------------|--------|----------------------------|
| H1 | Revoke and replace the tokens in `api-conf.properties` and `create_pr.py`, and remove the token from `create_pr.py` (design review R6) | Any push of this repository. The live smoke test for T32 | No code task waits on it, but T32's live smoke and T50 must not run with the old tokens |
| H2 | The documentation repository and a throwaway branch for the live publish check, plus a token that can push to it only | The live smoke test for T32, and T50's manual smoke | The publisher is verified against the GitHub stub only |
| H3 | One legacy binary `.doc` file with a table and at least one FR-style list | T15 tests, and the `.doc` part of T09, T24, and T45 | T15 can be written but cannot be verified. `.doc` stays unproven for AC1 |
| H4 | The reference machine for NFR-1 (CPU, memory, disk) | T45 sign-off | The timing harness runs but cannot pass or fail NFR-1 (design review R2) |
| H5 | Optional: a Confluence page and a SharePoint document for a live check | Live checks for T21, T22 | These are verified against stubs only. Carry this into Known Limitations |

### Not blocked, but sequence matters

- **T41 before the adapters and publisher.** The stubs define the request shapes those tasks are tested against. Build the Jira and GitHub stubs first (L4) so T20 and T32 are not written blind.
- **T35 before any page.** The Host, Origin, and CSRF checks must exist before a form does, so no page is ever served without them.
- **T06 before T23, T28, T29, and T31.** The ID, normalization, and number-mask functions must be fixed first. Changing them later changes every requirement ID and every stored pair key.

No task needs a requirement change. Two items could still produce one: the FR-10 reading (already accepted) and NFR-1 on large PDF and XLSX files (see Test Strategy Preview).

## Test Strategy Preview

**Three layers, one runner (`pytest`):**

| Layer | What it covers | Where | Tasks |
|-------|----------------|-------|-------|
| Unit | Normalization, ID hashing, number masking, pair key, redaction, path and host guards, each parser against its fixture, classifier rules, duplicate and conflict checkers, renderer determinism, lease logic, config validation | `tests/unit` | Inside T02 to T34 |
| Integration | The full pipeline with a temporary SQLite file, real child processes, and local stub servers for Jira, Confluence, Graph, and GitHub | `tests/integration` | T41 to T44, T49 |
| End to end (Playwright) | The UI against a running app in test mode | `tests/e2e` | Prepared in T46 and T47. Scripts are authored in Stage 7 with Playwright MCP |

**Fixtures (T09)** are the contract between the layers: one labeled sample per source type, a seeded duplicate pair, a seeded numeric conflict pair, a seeded fake secret, an oversize stub, and a manifest of expected categories. The 90% accuracy check (T24), the redaction checks, and the integration tests all read the same manifest.

**What the Playwright scripts will cover in Stage 7** (listed now so T47 adds the right test ids):

1. Register a file source and a Jira source, and see them listed.
2. Start a sync and watch the state move from `Queued` to `Running`.
3. A seeded conflict puts the run in `Held for review`, with both statements, source IDs, and a recommendation.
4. Resolve the conflict, see the run continue, and see `Succeeded` with a commit SHA.
5. Rerun with no change and see `No changes to publish`.
6. A missing file, an oversize file, and an unsupported file each show a clear message and do not stop other sources.
7. Run the primary flows at 1280 px and 375 px, with keyboard only for the main actions.

**Time-dependent behavior** (15-minute polling, 30-second parse limit) is tested through the seams in T40: a test-only poll route and an injectable limit. Real intervals are never waited on.

**Known gaps in this strategy:**

- NFR-1 for a 200 MB PDF or XLSX may not be reachable. T45 measures it and reports the result. If it fails, a requirement or a parser mode must change, and that goes back to a person.
- `.doc` extraction quality can only be judged with the sample from H3.
- Remote systems are exercised against stubs, so a change in a real Jira, Confluence, SharePoint, or GitHub response would not be caught until a live check (H2, H5).

**Commands the plan expects to exist** (they are defined in T01 and T46, and have not been run yet):

```text
ruff check .
pytest tests/unit
pytest tests/integration
pytest tests/e2e
```

## Definition of Done (per task / overall)

### Per task

A task is done only when all of these hold:

- The behavior described in its row works and traces to the requirement or design decision named in its notes.
- Its unit tests exist and pass, and cover the failure path as well as the success path (`Not Found`, missing, empty, oversize, timeout where they apply).
- `ruff check .` is clean.
- No secret appears in code, fixtures, logs, or output. Fixtures use fake tokens.
- Any new failure is shown with its fixed message and a failure code. No exception text or URL query string reaches the screen or a log.
- It meets the architecture: no parsing on a request handler, no write to Jira, Confluence, or SharePoint, no force push.
- If it adds a page control, the control has a label and a stable `data-testid`.
- Anything that changes `architecture.md` is made there first and noted in the stage response.

### Overall (Stage 5 exit, T50)

- Every task T01 to T49 is done, or has a written reason and an owner in the stage response.
- `ruff check .`, `pytest tests/unit`, `pytest tests/integration`, and the security suite all pass, with the output pasted into the stage response.
- Each acceptance criterion AC1 to AC17 has at least one passing test, or is listed as a known gap with the reason. The map is written for Stage 7.
- The classifier meets the 90% fixture threshold (T24).
- A clean run publishes six files to the GitHub stub, and an unchanged rerun creates no commit.
- A seeded conflict holds the run, and the resolution is remembered on the next run.
- A secret scan of the repository and of every generated file, log, and commit message finds nothing.
- `api-conf.properties`, `create_pr.py`, key files, the database, and the upload directory are not tracked.
- The README lets a new person install, configure, run, and test the app.
- Open items H1 to H5 are either closed or listed in the stage response with their effect.
- The human approves the implementation before Code Review (Stage 6).
