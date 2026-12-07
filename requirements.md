# Requirements

## User Story

**Ticket:** [SUP-3](https://vaibhav-mhaskar.atlassian.net/browse/SUP-3)  
**Title:** Extract, Synchronize, Version, and Publish Requirements Documentation from Multiple Sources  
**Type:** Task  
**Status when captured:** Open  
**Priority:** Medium

As a Business Analyst, Product Owner, Technical Lead, or Project Stakeholder, I want to provide project documentation from multiple sources such as Jira stories, Jira tasks, Jira issues, Confluence pages, Word/PDF documents, Excel files, text files, JSON files, and URLs so that the system can automatically extract, normalize, synchronize, version-control, and publish all project requirements and documentation into a centralized GitHub repository.

**Business requirement:** Organizations keep requirements and project documentation in disconnected systems (Jira, Confluence, SharePoint, Word, Excel, PDF, architecture documents, API specifications, test cases, and release notes). That produces duplicate information, inconsistent requirements, outdated documentation, traceability gaps, audit problems, and manual documentation work.

The Documentation Sync application shall collect documentation from the supported sources, extract structured project information, identify functional requirements, non-functional requirements, acceptance criteria, business rules, risks, dependencies, and technical specifications, and synchronize the generated outputs into a GitHub repository.

**Delivery constraint (pipeline):** This story is delivered as a **Python web application** and verified with **Playwright** end-to-end tests plus unit/integration tests. One local operator uses the application. Login and role-based access control are not part of this delivery.

## Clarifications (Q&A summary)

| Question | Decision |
|----------|----------|
| Which ticket? | **SUP-3** (the documentation-sync story). SUP-2 (Hotel Check-Out) is not this requirements set. |
| Which input sources are in scope? | **All sources in SUP-3 AC1:** Jira Story, Jira Task, Jira Epic, Jira Bug, Jira Issue, Confluence page URL, PDF, DOC/DOCX, XLS/XLSX, TXT, JSON, Markdown, OpenAPI/Swagger, and SharePoint document URL. |
| What happens to duplicates? | **Exact duplicates are skipped automatically** and are not committed. An exact duplicate is the same category and the same requirement statement after trim, whitespace collapse, and case-folding. |
| What happens to conflicts? | **The sync is held** until the operator reviews the conflict. The system shows both statements, their source IDs, and a short recommendation. The operator keeps one, keeps both as separate non-conflicting statements, or records a merged statement. No GitHub commit or push for that run until every conflict in the run is resolved. |
| Who can use the app? | **One local operator, no login.** Jira NFR-010 (RBAC) is deferred and is not an acceptance test for this delivery. |
| How is the operator notified of sync failure? | **On the synchronization status dashboard** for that run (status, source, safe error reason). No separate email channel in this delivery. |
| Where do credentials live? | Jira, Confluence, SharePoint, and GitHub credentials are supplied through **local configuration** outside generated documentation. Generated docs and commits must not contain tokens, passwords, or API keys. |
| Missing or unreadable inputs? | The run **fails that source gracefully**, records the failure, and continues other sources. Missing extracted fields are written as **`Not Found`**. The system does not invent values. |
| Automatic sync cadence? | **Manual trigger** plus **automatic resync when a registered source change is detected**. Remote sources are polled every **15 minutes** by default. The operator can set the poll interval in local configuration (minimum 1 minute, maximum 24 hours). |
| What counts as 90% extraction accuracy? | Measured on a checked-in fixture with at least one sample per in-scope source type. A run passes when **at least 90%** of seeded functional and non-functional statements appear in the correct category in the generated documents. |

## Functional Requirements

### FR-1. Accept every in-scope source

The system shall accept and process all of the following in one synchronization run:

1. Jira Story
2. Jira Task
3. Jira Epic
4. Jira Bug
5. Jira Issue
6. Confluence page URL
7. PDF document
8. DOC/DOCX document
9. XLS/XLSX document
10. TXT file
11. JSON file
12. Markdown file
13. API specification (OpenAPI/Swagger)
14. SharePoint document URL

Uploaded files larger than **200 MB** are rejected with a clear message and are not parsed. Unsupported types are rejected with a clear message. A missing, empty, or unreadable file is reported for that source and does not abort unrelated sources.

### FR-2. Retrieve Jira content

The system shall connect to the Jira REST API and retrieve the selected Story, Task, Epic, Bug, or Issue, including summary, description, status, issue type, and acceptance criteria when present.

### FR-3. Retrieve Confluence and SharePoint content

The system shall retrieve the body of a Confluence page from its URL and the document body of a SharePoint document from its URL. If the remote item is missing or the caller is not allowed to read it, that source is marked failed and the reason is shown without secrets.

### FR-4. Parse structured and unstructured documents

The system shall parse PDF, DOC/DOCX, XLS/XLSX, TXT, JSON, Markdown, and OpenAPI/Swagger into text that can be classified. Spreadsheet rows and OpenAPI operations remain traceable to their sheet name or path.

### FR-5. Extract business information

For each source the system shall extract, when present:

- Project name
- Feature name
- User stories
- Epic information
- Acceptance criteria
- Business rules
- Assumptions
- Dependencies
- Risks
- Stakeholders

Any of these that cannot be found is recorded as **`Not Found`**.

### FR-6. Extract functional requirements

The system shall identify and extract:

- Features
- Functional requirements
- Business flows
- User actions
- System actions
- Input fields
- Output fields
- Validation rules

Each item is stored as a functional requirement (or as a traceable child of one) and is not mixed into the non-functional document.

### FR-7. Extract non-functional requirements

The system shall identify and extract:

- Performance requirements
- Scalability requirements
- Security requirements
- Availability requirements
- Reliability requirements
- Disaster recovery requirements
- Accessibility requirements
- Compliance requirements

Each item is stored only in the non-functional requirements document.

### FR-8. Categorize extracted statements

The system shall classify every extracted statement into exactly one of:

- Functional
- Non-Functional
- Business Rule
- Assumption
- Constraint
- Dependency
- Risk

Statements that do not fit are labeled **Uncategorized** and listed for operator review. They do not block sync unless the operator marks them as a conflict.

### FR-9. Detect and skip exact duplicates

The system shall compare requirements across all sources in the run. An exact duplicate (same category and same statement after trim, whitespace collapse, and case-folding) is omitted from the GitHub commit. The audit log records which source was kept and which copies were skipped. Near-matches that are not exact are listed on the dashboard and do not, by themselves, hold the sync.

### FR-10. Detect conflicts and hold the sync

The system shall identify conflicting requirements (two statements in the same category that cannot both be true) and show:

- Both statements
- Source ID of each
- A short recommendation

Until the operator resolves every conflict in the run (keep one, keep both as separate non-conflicting statements, or save a merged statement), the system shall **not** create the GitHub commit and shall **not** push. The dashboard status for that run is **Held for review**.

### FR-11. Generate standardized Markdown

After a run is free of unresolved conflicts, the system shall generate these Markdown artifacts:

- Business Requirement Document (BRD)
- Functional Requirement Specification (FRS)
- Non-Functional Requirement Specification (NFR)
- High-Level Design inputs
- User Story summary
- Traceability matrix

Functional and non-functional requirements are written to separate files. Each generated requirement includes its source ID and source location. Fields with no extracted value contain **`Not Found`**. Secrets in source text are redacted before anything is written or committed.

### FR-12. Traceability

- Every source document receives a unique Source ID.
- Every generated requirement keeps a link to that Source ID and a location hint (issue key, URL, page, sheet, or heading).
- The traceability matrix lists requirement ID, category, statement, source ID, and source location.

### FR-13. Synchronize to GitHub

The system shall:

1. Create the documentation folders in the configured repository if they are absent.
2. Commit the generated Markdown with a message that includes the source IDs included in that run.
3. Push the commit to the configured branch.

An empty repository is valid: the first successful run creates the folders and the initial documents. Skipped duplicates are not part of the commit. A failed push is logged, shown on the dashboard, and does not report success.

The GitHub owner, repository, and branch come from local configuration. Tokens are never written into generated files, commit messages, or the dashboard.

### FR-14. Change detection and incremental sync

The system shall remember the last successful fingerprint of each source. When a later manual run or a poll detects a change, only the affected sources are re-extracted and the generated documents are updated. Unchanged sources are not reprocessed. If a changed source introduces a conflict, FR-10 holds the sync.

### FR-15. Manual and automatic triggers

- The operator can start a synchronization from the web UI.
- The system also starts a synchronization when the 15-minute poll (or the configured interval) finds a change in a registered source.
- A second run does not start while a run is in progress or held for review.

### FR-16. Status dashboard

The system shall show, for the current and previous runs:

- Run state: Queued, Running, Held for review, Succeeded, Failed
- Sources accepted, skipped as duplicates, failed, and changed
- Conflicts waiting for the operator
- Commit SHA when a push succeeds, or `Not Found` when no commit was created
- A safe failure reason (no tokens or secret values)

### FR-17. Audit history

The system shall keep an append-only local audit log of:

- Source document history (Source ID, type, location, fingerprint, time)
- Requirement extraction history (requirement ID, category, source ID)
- Operator actions (manual sync, conflict resolution choice, configuration change of the poll interval)
- Synchronization history (trigger, result, commit SHA or failure reason)

Audit records are retained for **3 years** or until the operator deletes the local data directory. The log itself must not contain secrets.

### FR-18. Business rules enforced by the system

| ID | Rule |
|----|------|
| BR-001 | Every source document has a unique Source ID. |
| BR-002 | Every generated requirement keeps source traceability. |
| BR-003 | Functional and non-functional requirements are stored in separate documents. |
| BR-004 | GitHub commit messages include the source IDs for that run. |
| BR-005 | Exact duplicate requirements are not committed. |
| BR-006 | Conflicting requirements are flagged and block the commit until the operator reviews them. |
| BR-007 | Synchronization failures are written to the audit log and shown on the dashboard. |

## Non-Functional Requirements

### NFR-1. Performance

- A single document of 200 MB or smaller is processed within **30 seconds** on the reference fixture machine (measured from the start of parse to the end of extraction, excluding GitHub network time).
- API responses served by the Python web application, other than an in-progress document parse, return within **2 seconds**.

### NFR-2. Capacity

- The system accepts files up to **200 MB** and rejects larger files.
- The system supports **100 documents** processing concurrently (queued or in parallel workers) without dropping a source silently. Overflow is queued and shown on the dashboard.

### NFR-3. Availability and recovery

- The availability target recorded from SUP-3 is **99.9%** of scheduled poll attempts completing a status update (success, hold, or a logged failure). A crash mid-run must not lose already written audit records or previously pushed GitHub versions.
- After process restart, a run that was **Running** is marked **Failed** with a visible reason, and the last successful GitHub documents remain intact.

### NFR-4. Security and privacy

- Data in transit uses **TLS 1.2 or higher** for Jira, Confluence, SharePoint, and GitHub calls.
- Credentials and other sensitive values stored on the host are encrypted at rest with **AES-256**.
- Generated Markdown, commit messages, logs, and the dashboard redact secrets. Redaction is noted in the run summary.
- The operator does not log in. RBAC is **out of scope** for this delivery (see Out of Scope).
- User-supplied paths and URLs are validated before they are read or fetched. Path inputs cannot escape the configured upload directory.

### NFR-5. Synchronization reliability

- GitHub synchronization success rate on retries of transient failures is **greater than 99%** of runs that are free of conflicts and source errors, measured on the fixture suite.
- Requirement extraction accuracy is **at least 90%** on the fixture defined in Clarifications.

### NFR-6. Audit retention

Audit records are retained for **3 years** in the local audit store.

### NFR-7. Client

The web UI is usable at desktop width **1280 px** and mobile width **375 px** in current Chrome and Edge. Primary actions (add source, start sync, resolve conflict, read status) are reachable by keyboard.

### NFR-8. Scale-out shape

The application is structured so more than one worker process can consume the document queue. This delivery may run as a **single local process**; the queue boundary must exist so a second worker can be added without rewriting extraction.

### NFR-9. Maintainability and verification

- Python 3.10+ web application.
- No secrets in source, tests, or generated samples.
- Playwright covers the primary UI flows: add a source, run sync, see a hold on conflict, resolve it, and see a successful sync status.
- Unit or integration tests cover duplicate skip, `Not Found` fields, oversize rejection, and secret redaction.

## Acceptance Criteria

- [ ] AC1. A run can include each source type listed in FR-1. An unsupported file and a file over 200 MB are rejected with a visible reason.
- [ ] AC2. From a Jira issue, Confluence page, SharePoint document, and each file type, the system fills the business fields in FR-5 or writes `Not Found`.
- [ ] AC3. Functional items in FR-6 appear in the FRS and not in the NFR document.
- [ ] AC4. Non-functional items in FR-7 appear in the NFR document and not in the FRS.
- [ ] AC5. The run produces the BRD, FRS, NFR specification, high-level design inputs, user story summary, and traceability matrix as Markdown.
- [ ] AC6. Every extracted statement has exactly one category from FR-8, or **Uncategorized**.
- [ ] AC7. Two sources with the same category and the same normalized statement produce one committed requirement. The audit log shows the skipped duplicate.
- [ ] AC8. A known conflicting pair sets the run to **Held for review**, shows both statements, source IDs, and a recommendation, and does not commit or push until the operator resolves it.
- [ ] AC9. After a clean run, the configured GitHub repository contains the generated folders and files, and the commit message lists the source IDs.
- [ ] AC10. Changing one registered source and waiting for the poll (or using manual sync) reprocesses that source and leaves unchanged sources unprocessed.
- [ ] AC11. The audit log contains source, extraction, operator action, and synchronization entries for the run, with no secret values.
- [ ] AC12. A second successful sync of changed content adds a new Git commit. The previous commit remains in Git history.
- [ ] AC13. A missing file, an empty file, and a remote **Not Found** source show a failed source on the dashboard and still allow other sources in the same run to complete.
- [ ] AC14. Seeded secrets in a fixture document do not appear in generated Markdown, the commit message, or the dashboard.
- [ ] AC15. On the accuracy fixture, at least 90% of seeded functional and non-functional statements are extracted into the correct category.
- [ ] AC16. The status dashboard shows Queued, Running, Held for review, Succeeded, and Failed, and shows the commit SHA after a successful push.
- [ ] AC17. The UI supports the primary flows at 1280 px and 375 px without requiring login.

## Out of Scope

- Editing Jira tickets
- Editing Confluence pages
- Manual requirement authoring as a substitute for extraction
- Administration of Jira, Confluence, SharePoint, or GitHub (users, permissions, project setup)
- CI/CD deployment pipelines
- Source-document authoring tools
- Source-repository administration beyond creating documentation folders and pushing generated Markdown
- Login, accounts, and role-based access control (Jira NFR-010 is deferred)
- Email or chat notification of failures (dashboard and audit log only)
- Semantic or fuzzy duplicate merging beyond the exact normalized match in FR-9
- Hotel booking or hotel check-out behavior (SUP-1 and SUP-2)

## Open Questions (if any remain)

None that block Stage 1. The poll-interval default (15 minutes) and the exact-match duplicate rule are recorded decisions above. Change them before Stage 2 if they are wrong.

**Requirements status:** Ready for human approval before Architecture (Stage 2).  
**Captured:** 7 December 2026  
**Source:** SUP-3
