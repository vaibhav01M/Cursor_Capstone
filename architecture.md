# Architecture

## Overview

Documentation Sync is a local **Python web application**. One operator registers sources, starts a sync, resolves conflicts, and reads status in the browser. No login.

The web process only accepts requests and renders pages. Parsing, classification, and the GitHub push run through a **document queue**, so a second worker process can be added without changing extraction. The default delivery is one operating-system process: the HTTP server and a small worker pool in that process.

A sync run fetches each source, parses it, classifies statements, drops exact duplicates, and stops before any Git commit if a conflict is unresolved. After the operator resolves every conflict, the app writes six Markdown files and pushes one commit to the configured GitHub repository. Missing values are the literal text `Not Found`. Secrets are redacted before anything is shown, stored in the audit log, or committed.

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
| Change detection and 15-minute poll (FR-14, FR-15, AC10) | Fingerprint per source. Poller enqueues a run only when a fingerprint changes |
| Dashboard states and safe errors (FR-16, AC16) | Run and source-result rows are the only status source for the UI |
| Append-only audit for 3 years (FR-17, NFR-6, AC11) | Audit table is insert-only. No secret columns |
| 30 seconds to extract one document, UI under 2 seconds (NFR-1) | Request handlers never parse. Parse time is excluded from the 2-second budget |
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
  worker --> parse
  parse --> classify
  classify --> review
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
| Document queue | Durable list of source jobs. Status is `Queued` or claimed. A second process can claim rows. |
| Worker pool | Claims jobs, runs fetch, parse, and classify. Default cap is 4 in-flight parses so 100 documents stay queued instead of being dropped. |
| Poller | Wakes on the configured interval (default 15 minutes, allowed range 1 minute to 24 hours). Starts a run only when a fingerprint changed and no run is `Running` or `Held for review`. |
| Source adapters | Jira, Confluence, SharePoint, and local-file fetch. Read-only. Failures are per source. |
| Parsers | PDF, DOC/DOCX, XLS/XLSX, TXT, JSON, Markdown, OpenAPI. Preserve sheet name or operation path for traceability. |
| Classifier | Assigns one category, or `Uncategorized`. Fills business fields or writes `Not Found`. Does not invent values. |
| Duplicate checker | Exact match on category plus the statement after trim, whitespace collapse, and case-folding. Keeps one copy and records the skip. |
| Conflict checker | Same category and same subject with different normative text. Holds the run and stores a short recommendation. |
| Conflict review | Operator keeps one statement, keeps both, or saves a merged statement. The publisher stays blocked until none remain. |
| Markdown publisher | Writes the six documents, redacts secrets, commits, and pushes. Commit message lists source IDs. |
| Local store | Sources, fingerprints, runs, requirements, conflicts, and audit rows. |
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
2. Manual sync, or the poller after a fingerprint change, inserts a run in `Queued` and one queue job per source. If a run is already `Running` or `Held for review`, the new trigger is refused and the dashboard says why.
3. A worker claims a job, sets the run to `Running`, and fetches that source. A missing file, empty file, or remote not-found marks that source failed, writes an audit row, and continues the other jobs.
4. The parser produces text with location hints. The classifier emits statements and business fields. Absent fields are `Not Found`.
5. The duplicate checker drops exact copies. The conflict checker either records a hold or lets the run continue.
6. If any conflict is open, the run becomes `Held for review`. Nothing is committed. The operator resolves each conflict on the run page.
7. When no conflicts remain, the publisher redacts the six Markdown files, creates one Git commit whose message lists the source IDs, and pushes. The run becomes `Succeeded` and stores the commit SHA. A failed push becomes `Failed` with a safe reason and does not claim success.
8. On process start, any run still `Running` is set to `Failed` with the reason `Process restarted before the run finished`. Prior audit rows and the last pushed Git commit stay as they are.

```mermaid
sequenceDiagram
  participant Op as Operator
  participant Web as Web UI
  participant Q as Queue
  participant W as Worker
  participant GH as GitHub

  Op->>Web: Start sync
  Web->>Q: Enqueue sources
  W->>Q: Claim job
  W->>W: Fetch parse classify
  alt Conflict found
    W->>Web: Held for review
    Op->>Web: Resolve conflict
  end
  W->>GH: Commit and push six Markdown files
  W->>Web: Succeeded plus commit SHA
```

### Local records

| Record | Important fields |
|--------|------------------|
| Source | Source ID, type, location, fingerprint, last checked time |
| Run | State, trigger (`manual` or `poll`), commit SHA or `Not Found`, safe failure reason |
| Statement | Requirement ID, category, text, source ID, location hint, kept or skipped |
| Conflict | Both statements, both source IDs, recommendation, operator choice |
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

Functional statements are not written into the non-functional file, and the reverse is also true.

### Conflict and duplicate rules

- **Duplicate:** same category and the same statement after trim, collapsed whitespace, and case-folding. The copy with the earliest Source ID is kept.
- **Conflict:** same category, same subject key (the labeled metric name, or the first eight words), and different text after that same normalization. Recommendation text is `These statements disagree. The later source {source id} is recommended.`
- **Operator actions:** keep the first, keep the second, keep both as separate non-conflicting statements, or replace both with one merged statement.
- **Uncategorized** statements are listed for review and do not hold the sync unless the operator marks them as a conflict.

### Fingerprints

| Source | Fingerprint |
|--------|-------------|
| Uploaded or local file | SHA-256 of the bytes |
| Jira issue | Issue key plus the Jira `updated` timestamp |
| Confluence page | Page ID plus the Confluence version number |
| SharePoint document | Item ID plus the `eTag` or last-modified time |

Unchanged fingerprints are not parsed again.

## Technology Choices (with rationale)

**Python 3.10+ web application.** Required by the approved requirements.

**FastAPI with Jinja2 templates, served by Uvicorn.** The UI has to answer in under 2 seconds while a document may take 30 seconds to parse. FastAPI keeps HTTP on the request thread and leaves parsing to the worker. Jinja2 pages are enough for one operator and are straightforward for Playwright. Flask could serve the same pages, but it would not improve the queue split. Django’s admin, auth, and ORM fight the decision to ship with no login and no RBAC.

**SQLite through the standard library, WAL mode.** One local operator, a durable queue, and a 3-year audit log do not need a separate database server. WAL lets the web process and a second worker read and write the same file. The queue claim is a conditional update (`Queued` to claimed). That is the scale-out boundary in NFR-8.

**Worker pool inside the default process.** In-flight parses are capped at 4. Further documents remain `Queued` and visible. A second OS process can run the same claim loop against the same database file.

**httpx for Jira, Confluence, SharePoint, and GitHub.** One client with TLS 1.2 as the minimum. Jira uses `/rest/api/3/issue/{key}`. Confluence uses the page API identified by the page ID in the URL. SharePoint uses Microsoft Graph to download the document for a shared URL. GitHub uses the Git Data API to create blobs, a tree, a commit, and a fast-forward update of the configured branch. The app does not force-push and does not rewrite history.

**Parsers:** `pypdf` for PDF, `python-docx` for DOC/DOCX, `openpyxl` for XLS/XLSX, and the standard library for TXT, JSON, Markdown, and OpenAPI JSON or YAML (`PyYAML` only for YAML specs).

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
| `GET /settings` and `POST /settings` | Read or update the poll interval inside 1 minute to 24 hours |

Unknown file types and files over 200 MB return a visible error and create no queue job.

### Adapter result

Each adapter returns either document bytes plus a fingerprint, or a failure code the dashboard can show: `missing`, `empty`, `unreadable`, `not_found`, `forbidden`, `too_large`, `unsupported`. The message must not include tokens or response headers that carry credentials.

### Statement

| Field | Rule |
|-------|------|
| Requirement ID | `REQ-YYYYMMDD-NNNN` |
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

Local file outside the git checkout, plus an environment variable for the AES key path. Keys: Jira base URL, email, and token; Confluence base URL and token; SharePoint tenant and app credentials; GitHub owner, repository, branch, and token; upload directory; poll interval; database file path. None of these values are written to generated Markdown, commit messages, logs, or tests.

## Security & Secret Handling

- The site binds to localhost for this delivery. There is no login form and no session cookie that grants a role.
- Outbound calls use TLS 1.2 or higher. Certificate verification stays on.
- Credentials on disk are encrypted with AES-256-GCM. The key file is not in the project tree and is not committed.
- Before a statement is stored, rendered, logged, or committed, a redaction pass replaces token-like strings (including GitHub and Atlassian token prefixes and `Authorization` values) with `[REDACTED]`. The run summary records how many redactions happened, not the original values.
- Upload and local-file paths are resolved and must stay under the configured upload directory.
- Source URLs must be `https`. The adapters call only the configured Jira, Confluence, SharePoint, and GitHub hosts.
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
| GitHub timeout or 5xx | Retry up to 3 times with backoff. Then `Failed`. The previous Git commit is left in place. |
| Process crash mid-run | On the next start, `Running` becomes `Failed`. Audit rows already committed remain. The last successful push remains the branch tip. |
| SQLite busy | Retry the claim. The job stays `Queued` rather than disappearing. |
| Poll attempt | Every attempt writes a status update: a new run, a skipped unchanged poll, a hold, or a logged failure. |

Availability is counted as scheduled poll attempts that finish with one of those status updates. The target from the requirements is 99.9% of those attempts.

## Open Trade-offs

| Topic | Choice in this design | Alternative |
|-------|----------------------|-------------|
| Extraction | Deterministic heading and label rules, so the 90% fixture is repeatable and source text stays on the machine | A language model may recall more wording and may also invent values, which FR-5 forbids |
| Queue | SQLite on one machine, optional second local process | Redis or another broker if workers must run on several hosts |
| Parallel parses | 4 in flight, the rest queued | A higher cap finishes 100 small files sooner and risks memory on 200 MB files |
| UI | Server-rendered HTML | A separate frontend adds a build step Playwright does not need here |
| Conflict match | Subject key plus different normalized text | A stricter matcher misses conflicts; a looser one holds more runs for review |
| SharePoint | Microsoft Graph download | A pre-signed direct URL is simpler and is not enough for the tenant files the story includes |

These choices stay inside the approved requirements. Change them in design review before implementation if the trade-off should go the other way.
