# Architecture

## Overview

Documentation Sync is a local **Python web application**. One operator registers sources, starts a sync, resolves conflicts, and reads status in the browser. No login.

The web process only accepts requests and renders pages. Parsing, classification, and the GitHub push run through a **document queue**, so a second worker process can be added without changing extraction. The default delivery is one operating-system process: the HTTP server and a small worker pool in that process.

A sync run fetches each new or changed source, parses it in an isolated child process, and saves its statements in a durable **statement store**. When every source job in the run has finished, a single **run finalizer** combines those results with the statements already kept for unchanged sources, drops exact duplicates, and checks for conflicts. If a conflict is unresolved, the run stops before any Git commit. After the operator resolves every conflict, the finalizer renders the six Markdown files from the full kept set and pushes one commit to the configured GitHub repository, or reports that nothing changed. Missing values are the literal text `Not Found`. Secrets are redacted before anything is shown, stored in the audit log, or committed.

Stage 7 Playwright tests drive the same server-rendered pages: add a source, run sync, see a hold, resolve a conflict, and see a successful status.

## Goals & Constraints (from requirements)

| Goal or constraint | Architectural consequence |
|--------------------|---------------------------|
| All 14 source types in one run (FR-1, AC1) | One source-adapter interface; a parser behind each type |
| Jira, Confluence, and SharePoint reads (FR-2, FR-3) | Outbound HTTPS only. No writes to those systems |
| Extract business, functional, and non-functional facts (FR-5–FR-8, AC2–AC6) | Shared classifier. Functional and non-functional statements are stored and published separately |
| Exact duplicates are skipped (FR-9, AC7) | Normalize, hash, keep the earliest source, audit the skip |
| Conflicts hold the commit (FR-10, AC8) | Run state `Held for review` blocks the GitHub publisher |
| Six Markdown artifacts and traceability (FR-11, FR-12, AC5, AC9) | One publisher writes a fixed folder in the target repo |
| Change detection and 15-minute poll (FR-14, FR-15, AC10) | Fingerprint per source. Only changed sources are re-extracted. The publisher renders from the full stored statement set, so unchanged sources are still published |
| Dashboard states and safe errors (FR-16, AC16) | Run and source-result rows are the only status source for the UI |
| Append-only audit for 3 years (FR-17, NFR-6, AC11) | Audit table is insert-only. No secret columns |
| 30 seconds to extract one document, UI under 2 seconds (NFR-1) | Request handlers never parse. Parsing runs in a child process that is killed at 30 seconds, so a slow parse cannot stall the web process |
| Up to 200 MB and 100 documents (NFR-2) | Reject oversize before parse. Extra documents stay `Queued` |
| Crash must not lose audit history or the last GitHub publish (NFR-3) | Audit rows commit before the next step. Git history is never rewritten. A `Running` run becomes `Failed` on startup |
| TLS 1.2+, AES-256 at rest, redaction, no path escape (NFR-4, AC14) | Dedicated outbound client, encrypted local secrets, redaction pass, upload-root check |
| Extraction accuracy at least 90% on a fixture (NFR-5, AC15) | Deterministic rules against labeled headings, not a hosted model |
| Desktop 1280 px and mobile 375 px, keyboard (NFR-7, AC17) | Server-rendered pages, no login wall |
| Queue boundary for a second worker (NFR-8) | Workers claim queue rows. Extraction is not called from HTTP handlers |
| Python 3.10+ and Playwright (NFR-9) | FastAPI app. Playwright talks to the running site |

Out of scope stays out of the design: no Jira or Confluence edits, no login or RBAC, no email, no fuzzy duplicate merge.

## Component Diagram (mermaid)

```mermaid
flowchart LR
  operator[Operator browser]
  web[Web UI and API]
  queue[Document queue]
  worker[Worker pool]
  sandbox[Parse child process]
  finalizer[Run finalizer]
  adapters[Source adapters]
  parse[Parsers]
  classify[Classifier]
  review[Duplicate and conflict check]
  publish[Markdown publisher]
  audit[Audit log]
  store[Local store]
  github[GitHub repository]
  remote[Jira Confluence SharePoint]

  operator --> web
  web --> store
  web --> queue
  queue --> worker
  worker --> adapters
  adapters --> remote
  worker --> sandbox
  sandbox --> parse
  parse --> classify
  classify --> store
  worker --> finalizer
  finalizer --> review
  review --> store
  review --> publish
  publish --> github
  worker --> audit
  web --> audit
  audit --> store
```

## Components & Responsibilities

| Component | Responsibility |
|-----------|----------------|
| Web UI | Server-rendered pages for sources, sync, conflicts, settings, and the status dashboard. No login. |
| HTTP API | Validates input, enforces the upload root and the 200 MB limit, enqueues work, and returns in under 2 seconds. |
| Document queue | Durable list of source jobs with a lease. State is `Queued`, `Claimed`, `Done`, or `Failed`. A second process can claim rows. |
| Worker pool | Claims jobs under a lease and fetches the source. Parse and classify run in a child process (4 at a time, 30-second limit each, killed on timeout). The other documents stay `Queued` instead of being dropped. |
| Run finalizer | Runs exactly once per run, after every job of that run is `Done` or `Failed`. Merges the run's results with the kept statements of unchanged sources, then runs the duplicate checker, the conflict checker, and the publisher, and sets the run state. It is claimed the same way as a job, so two processes cannot finalize one run. |
| Poller | Wakes on the configured interval (default 15 minutes, allowed range 1 minute to 24 hours). Only one process runs it (it holds a poller lease). Starts a run when a fingerprint changed. A change found while a run is `Running` or `Held for review` is recorded as pending and starts a run when the current one ends. |
| Source adapters | Jira, Confluence, SharePoint, and local-file fetch. Read-only. Failures are per source. |
| Parsers | PDF, DOC/DOCX, XLS/XLSX, TXT, JSON, Markdown, OpenAPI. Preserve sheet name or operation path for traceability. |
| Classifier | Assigns one category, or `Uncategorized`. Fills business fields or writes `Not Found`. Does not invent values. |
| Duplicate checker | Exact match on category plus the statement after trim, whitespace collapse, and case-folding. Keeps one copy and records the skip. |
| Conflict checker | Same category and the same sentence once numbers are masked, but with different numbers (see Conflict and duplicate rules). Holds the run and stores a short recommendation. Resolutions are remembered, so the same pair never holds a later run. |
| Conflict review | Operator keeps one statement, keeps both, or saves a merged statement. The publisher stays blocked until none remain. |
| Markdown publisher | Renders the six documents deterministically from the full kept statement set, redacts secrets, and commits and pushes only when the rendered files differ from the branch. Commit message lists source IDs. |
| Local store | Sources, fingerprints, runs, jobs, statements, conflicts and their resolutions, and audit rows. The audit table rejects `UPDATE` and `DELETE` through database triggers. |
| Audit log | Append-only history of sources, extractions, operator actions, and sync results. Retained 3 years. |
| Secret guard | Encrypts credentials at rest, redacts output, and refuses paths outside the upload directory. |

### Acceptance criteria mapping

| Criteria | Where it is handled |
|----------|---------------------|
| AC1, AC13 | Adapters, parsers, HTTP validation, dashboard source rows |
| AC2–AC6, AC15 | Classifier and the six-file publisher |
| AC7 | Duplicate checker and audit log |
| AC8 | Conflict checker, review page, publisher gate |
| AC9, AC12 | Markdown publisher and Git commits |
| AC10 | Fingerprints and poller |
| AC11, AC14 | Audit log and secret guard |
| AC16, AC17 | Web UI |

## Data Flow

1. The operator adds a source on the Sources page. The API checks type, size, and path or URL, assigns `SRC-YYYYMMDD-NNNN`, and stores the source. Credentials stay in the encrypted local config, not in the source row.
2. Manual sync, or the poller, creates a run in `Queued` with one queue job for each **new or changed** source. On the first run that is every source. A source whose fingerprint is unchanged is not queued. A manual sync with nothing changed returns `No changes to process`. If a run is already `Running` or `Held for review`, the trigger is refused, the dashboard says why, and a change found by the poller is kept as pending.
3. A worker claims a job under a lease, sets the run to `Running`, and fetches that source. A missing file, empty file, or remote not-found marks that source failed, writes an audit row, and continues the other jobs. Statements already kept for a failed source stay in use, so an outage does not delete requirements that were published earlier.
4. The parse and classify step runs in a child process with a 30-second limit and saves the source's statements as a new **version** in the statement store. Absent fields are `Not Found`. Only a successful extraction replaces the source's previous version.
5. When the last job of the run is `Done` or `Failed`, the run finalizer takes the latest successful version of every source, changed or not, and drops exact duplicates. It then runs the conflict checker. Conflicts the operator already resolved are applied and are not raised again.
6. If any new conflict is open, the run becomes `Held for review`. Nothing is committed. The operator resolves each conflict on the run page. When the last one is resolved, the finalizer continues from step 7 without parsing anything again.
7. The finalizer renders the six files from the kept statements, redacts secrets, and compares them with the files on the branch. If they are identical, the run is `Succeeded` with commit SHA `Not Found` and the note `No changes to publish`. Otherwise it creates one Git commit whose message lists the source IDs and pushes. The run becomes `Succeeded` and stores the commit SHA. A failed push becomes `Failed` with a safe reason and does not claim success. A run where some sources failed and at least one succeeded can still be `Succeeded`, and the dashboard shows the failed count. A run where every source failed is `Failed` and publishes nothing.
8. On process start, any run still `Running` whose jobs hold no live lease is set to `Failed` with the reason `Process restarted before the run finished`. A lease records the owner's process ID and start time, so a lease left by a process that is no longer running counts as expired immediately. Prior audit rows and the last pushed Git commit stay as they are. Any change recorded as pending becomes a new run.

```mermaid
sequenceDiagram
  participant Op as Operator
  participant Web as Web UI
  participant Q as Queue
  participant W as Worker
  participant F as Run finalizer
  participant GH as GitHub

  Op->>Web: Start sync
  Web->>Q: Enqueue sources
  W->>Q: Claim job
  W->>W: Fetch, parse in child process, store statements
  W->>Q: Job Done or Failed
  F->>Q: All jobs of the run finished
  F->>F: Merge, drop duplicates, check conflicts
  alt New conflict found
    F->>Web: Held for review
    Op->>Web: Resolve conflict
  end
  F->>GH: Commit and push when files changed
  F->>Web: Succeeded plus commit SHA or No changes
```

### Local records

| Record | Important fields |
|--------|------------------|
| Source | Source ID, type, location, fingerprint, last checked time |
| Run | State, trigger (`manual` or `poll`), commit SHA or `Not Found`, safe failure reason |
| Job | Source ID, run ID, state (`Queued`, `Claimed`, `Done`, `Failed`), lease owner (process ID and start time) and expiry, failure code |
| Statement | Stable requirement ID, source ID, source version, category, text, location hint, kept or skipped. Older source versions are retained, and only the latest successful version of each source is published |
| Conflict | Both statements, both source IDs, recommendation, operator choice, and a pair key (hash of both normalized statements) so a resolution also applies to later runs |
| Audit event | Time, kind, source or run ID, redacted detail |

### Published files

All six files live under `docs/synced/` in the configured repository:

| File | Contents |
|------|----------|
| `business-requirements.md` | Project, feature, stories, epic, acceptance criteria, rules, assumptions, dependencies, risks, stakeholders |
| `functional-requirements.md` | Features, functional requirements, flows, user actions, system actions, inputs, outputs, validation |
| `non-functional-requirements.md` | Performance, scalability, security, availability, reliability, disaster recovery, accessibility, compliance |
| `high-level-design-inputs.md` | Constraints and uncategorized items the operator did not mark as conflicts |
| `user-story-summary.md` | User stories and epic information |
| `traceability-matrix.md` | Requirement ID, category, statement, source ID, location |

Functional statements are not written into the non-functional file, and the reverse is also true. Technical specifications (OpenAPI operations and other parsed API detail) go into `high-level-design-inputs.md`, with the operation path as the location.

Output is deterministic. Statements are sorted by category, then source ID, then location. No generated file contains a run time or any other value that changes between runs. A rerun on unchanged inputs therefore renders identical files and creates no commit.

### Conflict and duplicate rules

- **Statement text** is the sentence only. A leading source label such as `FR-001 |` or `AC3:` is stored as the location hint and is not part of the text. Labels repeat across sources (SUP-2 and SUP-3 both have an `FR-001`), so labels are never used to match statements.
- **Duplicate:** same category and the same statement after trim, collapsed whitespace, and case-folding. The copy with the earliest Source ID is kept.
- **Conflict:** same category, and the two statements are identical after every number is replaced with `#` (a number is a digit run with an optional unit such as `seconds`, `MB`, `%`, or `years`), while the numbers themselves differ. Example: `process within 3 seconds` and `process within 30 seconds`. Statements that only share an opening phrase are not conflicts. Wording and negation conflicts are not detected in this delivery (see Open Trade-offs).
- **Recommendation:** `These statements disagree on {value A} and {value B}. Source {id} was updated more recently and is recommended.` Recency is the Jira `updated` time, the page or document modified time, or the file modification time. If recency is unknown, the text is `No recommendation: recency is unknown.`
- **Remembered resolutions:** the operator's choice is stored under the pair key. When the same pair appears in a later run, the stored choice is applied and no hold is raised. If either statement's text changes, the pair key changes and the conflict is raised again.
- **Operator actions:** keep the first, keep the second, keep both as separate non-conflicting statements, or replace both with one merged statement.
- **Uncategorized** statements are listed on the run page and do not hold the sync. The operator can use `Flag for review` on one. That creates a single-statement hold that ends when the operator keeps the statement or replaces its text.

### Fingerprints

| Source | Fingerprint |
|--------|-------------|
| Uploaded or local file | SHA-256 of the bytes |
| Jira issue | Issue key plus the Jira `updated` timestamp |
| Confluence page | Page ID plus the Confluence version number |
| SharePoint document | Item ID plus the `eTag` or last-modified time |

Unchanged fingerprints are not parsed again. A file is copied into the upload directory when it is registered, so a file source changes only when the operator uploads it again or the copy in the upload directory changes. A local file check compares size and modification time first and hashes the bytes only when either differs.

## Technology Choices (with rationale)

**Python 3.10+ web application.** Required by the approved requirements.

**FastAPI with Jinja2 templates, served by Uvicorn.** The UI has to answer in under 2 seconds while a document may take 30 seconds to parse. FastAPI keeps HTTP on the request thread and leaves parsing to the worker. Jinja2 pages are enough for one operator and are straightforward for Playwright. Flask could serve the same pages, but it would not improve the queue split. Django’s admin, auth, and ORM fight the decision to ship with no login and no RBAC. Route handlers are plain `def` functions, so Starlette runs them in its thread pool and the blocking SQLite calls never run on the event loop.

**SQLite through the standard library, WAL mode.** One local operator, a durable queue, and a 3-year audit log do not need a separate database server. WAL lets the web process and a second worker read and write the same file. The queue claim is a conditional update (`Queued` to `Claimed`, with a lease owner and a 60-second expiry that the worker renews while it works). An expired lease returns the job to `Queued`, so a crashed worker does not strand it. That is the scale-out boundary in NFR-8.

**Worker pool with child processes.** The default process claims jobs and fetches sources, then hands parse and classify to a child process, with at most 4 running at once. *(Stage 5 change: this started as a `ProcessPoolExecutor`. A pool cannot kill one stuck task, so each job now gets its own `multiprocessing` spawn process that the parent terminates at 30 seconds. Behavior and limits are unchanged.)* Threads cannot be stopped when the 30-second limit expires, and they would hold the interpreter lock while a large PDF parses, which would break the 2-second API budget. A child process can be killed and does not share the lock. Further documents remain `Queued` and visible. A second OS process can run the same claim loop against the same database file.

**httpx for Jira, Confluence, SharePoint, and GitHub.** One client with TLS 1.2 as the minimum. Jira uses `/rest/api/3/issue/{key}`. The description comes back as Atlassian Document Format (JSON), so a `jira-adf` parser flattens paragraphs, lists, and tables to text before classification. Confluence uses the page API identified by the page ID in the URL. SharePoint uses Microsoft Graph to download the document for a shared URL, with the app-only client-credentials flow (tenant, client ID, and client secret in local configuration) and a read-only application permission scoped as narrowly as the tenant allows (for example `Sites.Selected` granted to one site). GitHub uses the Git Data API to create blobs, a tree, a commit, and a fast-forward update of the configured branch. The app does not force-push and does not rewrite history.

**Parsers:** `pypdf` for PDF, `python-docx` for DOCX, `olefile` text extraction for legacy binary DOC (best effort), `openpyxl` in read-only mode for XLSX, `xlrd` for legacy binary XLS, and the standard library for TXT, JSON, Markdown, and OpenAPI JSON or YAML (`PyYAML` only for YAML specs).

**cryptography for AES-256-GCM.** The key file stays outside the repository. Local config is the only place credentials are stored.

**Classifier is deterministic rules.** Headings and labels such as `FR-`, `NFR-`, `Acceptance Criteria`, and `Business Rule` map to categories. This is how the 90% fixture stays repeatable. A hosted language model is not part of this design.

**pytest and Playwright.** Unit and integration tests cover duplicate skip, `Not Found`, oversize rejection, and redaction. Playwright covers the primary UI flows in NFR-9 against the running app.

## Interfaces / Contracts

### Pages

| Method and path | Behavior |
|-----------------|----------|
| `GET /` | Dashboard: run state, source counts, conflicts, commit SHA or `Not Found`, safe error |
| `GET /sources` and `POST /sources` | List and register a source |
| `POST /sync` | Manual run. Refuses when a run is `Running` or `Held for review` |
| `GET /runs/{run_id}` | Source results and open conflicts |
| `POST /runs/{run_id}/conflicts/{conflict_id}` | `keep_first`, `keep_second`, `keep_both`, or `merge` with the merged text |
| `POST /runs/{run_id}/statements/{requirement_id}/flag` | `Flag for review` on an Uncategorized statement. Creates a single-statement hold |
| `GET /settings` and `POST /settings` | Read or update the poll interval inside 1 minute to 24 hours. Never returns stored credentials |
| `GET /healthz` | 200 once the database is migrated and the workers are running |

Every `POST` requires a matching `Origin` header and the CSRF token embedded in the form (see Security & Secret Handling).

Unknown file types and files over 200 MB return a visible error and create no queue job. Uploads are streamed to the upload directory with `python-multipart`. The size check uses the bytes actually received, not only the `Content-Length` header, and a rejected partial file is deleted. DOCX and XLSX files are also rejected when their declared uncompressed size is over 1 GB.

### Adapter result

Each adapter returns either document bytes plus a fingerprint, or a failure code the dashboard can show: `missing`, `empty`, `unreadable`, `not_found`, `forbidden`, `too_large`, `unsupported`, `timeout`, `parse_error`. The dashboard text comes from a fixed message for each code. Exception text, response bodies, and URLs with a query string are never shown or logged, because a pre-signed SharePoint URL carries its credential in the query string.

### Statement

| Field | Rule |
|-------|------|
| Requirement ID | `REQ-` plus the first 10 hex characters of the SHA-256 of source ID, category, and normalized text. The same statement keeps the same ID in every run |
| Category | One of Functional, Non-Functional, Business Rule, Assumption, Constraint, Dependency, Risk, or Uncategorized |
| Text | Redacted before save |
| Source ID | Required |
| Location | Issue key, URL, page, sheet, heading, or `Not Found` |

### GitHub commit

- Branch, owner, and repository come from local configuration.
- One new commit per successful publish. Parents are the current branch tip.
- Message shape: `Sync requirements from sources: SRC-...`
- Paths are only the six files under `docs/synced/`.

### Configuration

Local file outside the git checkout, plus an environment variable for the AES key path. Keys: Jira base URL, email, and token; Confluence base URL and token; SharePoint tenant and app credentials; GitHub owner, repository, branch, and token; upload directory; poll interval; database file path. None of these values are written to generated Markdown, commit messages, logs, or tests. The app validates the configuration at startup and refuses to start with a message that names the missing key, never its value. Confluence and SharePoint keys are required only when a source of that type is registered.

### Testability seams

- Each adapter and the GitHub client read their base URL from configuration, so Playwright and integration tests point them at local stub servers. `https` is required, except for loopback hosts when `SYNC_TEST_MODE=1`, which only the test configuration sets.
- With `SYNC_TEST_MODE=1` the app also exposes `POST /__test__/poll`, which runs one poll tick immediately (the real minimum interval is 1 minute). The route does not exist otherwise, and the server refuses to start in test mode on a non-loopback address.
- The clock and the extraction time limit are injectable, so the 30-second timeout can be tested with a 1-second limit.
- A fixture set is a Stage 4 task: one labeled sample per source type, a seeded duplicate pair, a seeded conflict pair (`3 seconds` against `30 seconds`), a seeded fake secret, and an oversize stub. The 90% accuracy check and the NFR-1 timing are measured against it.

## Security & Secret Handling

- The site binds to `127.0.0.1` for this delivery. There is no login form and no session cookie that grants a role. Because any page open in the operator's browser can reach localhost, every request must carry a `Host` header of `localhost` or `127.0.0.1` (this blocks DNS rebinding), and every `POST` must carry an `Origin` header that matches the site plus a signed CSRF token embedded in the form.
- Outbound calls use TLS 1.2 or higher. Certificate verification stays on.
- Credentials on disk are encrypted with AES-256-GCM. The key file is not in the project tree and is not committed. The key and the encrypted file sit on the same machine, so this protects against a copied project folder or a committed file, not against someone using the operator's account. That is accepted for a single local operator.
- Before a statement is stored, rendered, logged, or committed, a redaction pass replaces token-like strings with `[REDACTED]`: GitHub `ghp_` and `github_pat_` tokens, Atlassian `ATATT` tokens, `Authorization` and `Bearer` values, `password=` or `secret=` pairs, private-key blocks, JWTs, and URLs with a `sig=` or `token=` query. Pattern matching is best-effort. The run summary records how many redactions happened, not the original values.
- Upload and local-file paths are resolved and must stay under the configured upload directory.
- Source URLs must be `https`. The adapters call only the configured Jira, Confluence, SharePoint, and GitHub hosts. Hosts are compared exactly after the URL is parsed, redirects are not followed automatically, and each `Authorization` header is sent only to the host it was configured for. A source URL that points at any other host, including loopback and private addresses, is rejected.
- Audit rows store source IDs, categories, and redacted summaries. They do not store raw credentials.
- Sample fixtures and tests use fake tokens that the redaction pass is expected to remove.

## Failure Modes & Resilience

| Failure | Behavior |
|---------|----------|
| Missing, empty, or unreadable file | That source is `Failed`. Other sources in the run continue. |
| Remote not found or forbidden | That source is `Failed` with a safe reason. The run can still succeed for the remaining sources. |
| File over 200 MB or unknown type | Rejected at the API. No parse. |
| Operator starts a second run | Refused while the current run is `Running` or `Held for review`. |
| Conflict open | No commit and no push. Status stays `Held for review`. |
| Parse exceeds 30 seconds or the child process dies | The child is killed. That source is `Failed` with code `timeout` or `parse_error`, and its previous statements stay in use. |
| Source unreachable in a later run | Statements kept earlier for that source are still published. The dashboard shows the failed source. |
| GitHub timeout or 5xx | Retry up to 3 times with backoff. Then `Failed`. The previous Git commit is left in place. |
| GitHub rejects the update as not a fast-forward (someone else pushed) | Read the new branch tip, rebuild the tree on it, and retry. This counts toward the 3 attempts. |
| Branch protection rejects the push | `Failed` with `push_rejected`. History is not changed. The operator allows the app's token to push, or configures another branch. |
| Worker dies while holding a job | The lease expires, the job returns to `Queued`, and another claim picks it up. |
| Change found while a run is busy | Recorded as pending. A new run starts after the current run ends. |
| Process crash mid-run | On the next start, `Running` becomes `Failed`. Audit rows already committed remain. The last successful push remains the branch tip. |
| SQLite busy | Retry the claim. The job stays `Queued` rather than disappearing. |
| Poll attempt | Every attempt writes a status update: a new run, an unchanged poll, a poll skipped because a run is busy (the change is kept as pending), or a logged failure. |

Availability is counted as scheduled poll attempts that finish with one of those status updates. The target from the requirements is 99.9% of those attempts.

## Open Trade-offs

| Topic | Choice in this design | Alternative |
|-------|----------------------|-------------|
| Extraction | Deterministic heading and label rules, so the 90% fixture is repeatable and source text stays on the machine | A language model may recall more wording and may also invent values, which FR-5 forbids |
| Queue | SQLite on one machine, optional second local process | Redis or another broker if workers must run on several hosts |
| Parallel parses | 4 in flight, the rest queued | A higher cap finishes 100 small files sooner and risks memory on 200 MB files |
| UI | Server-rendered HTML | A separate frontend adds a build step Playwright does not need here |
| Conflict match | Same sentence with different numbers | Wording and negation conflicts (`shall` against `shall not`) are missed in this delivery. A looser matcher would raise false conflicts and block publishing, so the operator must accept this narrower reading of FR-10 |
| Parse isolation | Child processes, killed at 30 seconds | Threads are simpler, cannot be stopped, and share the interpreter lock with the web server |
| Legacy `.doc` | Pure-Python `olefile` text extraction. Text from tables and text boxes may be incomplete, and the source is marked `Best effort` on the dashboard | LibreOffice headless conversion is more faithful and needs LibreOffice installed on the operator's machine |
| Credential key | Key file on the same machine | An OS credential store protects better but ties the app to one operating system |
| SharePoint | Microsoft Graph download | A pre-signed direct URL is simpler and is not enough for the tenant files the story includes |

These choices stay inside the approved requirements. Change them in design review before implementation if the trade-off should go the other way.
