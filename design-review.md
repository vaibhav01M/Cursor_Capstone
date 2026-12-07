# Design Review

## Summary

**Reviewed:** `architecture.md` (Stage 2, approved by the human) against the approved `requirements.md` for SUP-3.  
**Date:** 7 December 2026  
**Result:** The component split, stack, and security stance are sound. The review found **5 critical** gaps, **8 warnings**, and **5 suggestions**. Each critical gap would have forced a rework during implementation or broken an acceptance criterion, so `architecture.md` was updated before this document was written. No production code exists yet.

What holds up:

- FastAPI, server-rendered pages, and SQLite are proportionate for one local operator. Nothing needs a broker, a frontend build, or a separate database server.
- Parsing stays off the HTTP request path, and the publisher is gated by run state.
- Secrets are handled in layers: encrypted config, redaction before storage, fixed error messages.
- Playwright can drive every primary flow because each one is a page.

What did not hold up: the design described each source's work well, but not the steps that depend on **all** sources together (duplicates, conflicts, publishing), and not what happens on the **second** run. Those are the parts AC7, AC8, AC10, and AC12 test.

Lenses applied: completeness against the acceptance criteria, fit of the Python web stack, single points of failure, secret leakage, component boundaries, testability (unit and Playwright), operations (retries, empty and missing input), and unnecessary complexity.

## Findings

### Critical

**C1. Nothing owns the steps that need every source's result.**  
*Where:* `architecture.md` Data Flow steps 3–7 and the sequence diagram. *Requirements:* FR-9, FR-10, AC7, AC8.  
Duplicate and conflict checks compare statements across sources, so they can run only after every job in the run has finished. The original flow had "a worker" doing fetch through publish, with no rule for who runs the cross-source steps, when, or how often. With a second worker process (NFR-8), two workers could both publish, or neither.  
*Fix applied:* A **run finalizer** component runs exactly once per run after every job is `Done` or `Failed`. It is claimed through the same lease mechanism as a job. Data Flow and the sequence diagram now show it.

**C2. Incremental sync (FR-14) conflicts with publishing six whole-set documents.**  
*Where:* Data Flow steps 2–7, Local records. *Requirements:* FR-14, AC10, AC12, BR-002.  
Only changed sources are re-extracted, but each of the six files describes **all** sources. The original design never said where the statements of unchanged sources come from, what happens to a source's old statements when it is re-extracted, or what happens to published requirements when a source is temporarily unreachable (a Jira outage would have silently removed that source's requirements from the next commit).  
*Fix applied:* A durable **statement store** with a version per source. Only a successful extraction replaces a source's previous version. The finalizer renders from the latest successful version of every source. A failed source keeps its earlier statements.

**C3. Generated files could change on every run, so AC12 and the "no commit when nothing changed" behavior could not be tested.**  
*Where:* Statement table (`REQ-YYYYMMDD-NNNN`), Published files. *Requirements:* AC12, FR-13.  
A date-and-counter requirement ID is regenerated on each extraction, so the traceability matrix would differ on every run and every run would create a commit. The design also never said what happens when the rendered files match the branch.  
*Fix applied:* Requirement IDs are derived from a hash of source ID, category, and normalized text. Output is sorted and contains no run time. The finalizer compares the rendered files with the branch and, if they match, ends the run as `Succeeded` with commit SHA `Not Found` and the note `No changes to publish` (FR-16 already allows that value).

**C4. The conflict rule would hold runs for no reason and re-hold the same pair forever.**  
*Where:* Conflict and duplicate rules. *Requirements:* FR-10, AC8, BR-006.  
Three problems:

1. The "first eight words" subject key matches unrelated statements. Many requirements begin `The system shall allow users to …`, so unrelated statements would be flagged and publishing would stop for no reason.
2. Source labels collide across sources. SUP-2 and SUP-3 both have an `FR-001` with different meaning. Any matching that used the label, or left the label inside the statement text, would produce false conflicts and also hide true duplicates behind different prefixes.
3. The operator's resolution was not stored. After "keep both", the next run would detect the same pair and hold again. AC8's flow (hold, resolve, success) could not repeat.

*Fix applied:* The statement text excludes the source label (it becomes the location hint). A conflict is two statements that are identical after numbers are masked but whose numbers differ (`3 seconds` against `30 seconds`). Resolutions are stored under a pair key and applied in later runs. Wording and negation conflicts are no longer claimed (see Residual Risks, R1).

**C5. Parsing in the web process cannot meet NFR-1 or be tested.**  
*Where:* Components (Worker pool), Technology Choices. *Requirements:* NFR-1 (30-second parse, 2-second API), NFR-2.  
The design says "worker pool inside the default process". A thread cannot be stopped when the 30-second limit passes. A large PDF parse in a thread also holds the interpreter lock, which would stall the HTTP handlers and break the 2-second API budget. SQLite calls inside `async` handlers would block the event loop in the same way. Zip-based formats (DOCX, XLSX) also allow a small file to expand to a very large one.  
*Fix applied:* Parse and classify run in a `ProcessPoolExecutor` of 4 child processes that are killed at 30 seconds (`timeout` failure code). Route handlers are plain `def` functions. DOCX and XLSX files whose declared uncompressed size is over 1 GB are rejected.

### Warnings

**W1. GitHub publish failure modes were incomplete.** *Where:* Failure Modes, Technology Choices (httpx). Someone else pushing between "read tip" and "update ref" makes the update a non-fast-forward, which a plain retry repeats forever. A protected branch rejects the push outright. *Fix applied:* non-fast-forward rebuilds the tree on the new tip and retries (within the 3 attempts); branch protection ends the run as `Failed` with `push_rejected`.

**W2. Queue claims had no lease, so a crashed worker strands a job, and the restart rule would fail runs another worker is still processing.** *Where:* Document queue, Data Flow step 8. NFR-8 allows a second worker; "on start, mark every `Running` run `Failed`" would break that run. The poller would also run twice with two processes. *Fix applied:* jobs carry a lease (owner process ID and start time, 60-second expiry, renewed while working). Restart fails only runs whose jobs have no live lease. The poller holds its own lease.

**W3. Poll and manual-run behavior while busy or partial was undefined.** *Where:* Poller, Data Flow steps 2 and 7. *Requirements:* FR-15, AC10, AC13. A change detected while a run was held would be lost. A manual sync on unchanged sources had no defined result. A run where some sources failed and others succeeded had no defined final state. *Fix applied:* pending changes are recorded and start a run afterward; a manual sync queues only new or changed sources and says `No changes to process` otherwise; a run is `Succeeded` if at least one source succeeded and publish worked, and `Failed` if every source failed.

**W4. An unauthenticated localhost app is reachable from any page open in the operator's browser.** *Where:* Security & Secret Handling. The app holds a GitHub write token and starts pushes. Without checks, a web page can send `POST /sync` to `localhost`, or use DNS rebinding to read responses. *Fix applied:* `Host` header allow-list (`localhost`, `127.0.0.1`), `Origin` check, and a signed CSRF token on every `POST`; bind to `127.0.0.1`.

**W5. Outbound calls accepted user-supplied URLs, and error text could leak credentials.** *Where:* Security, Adapter result. A redirect could carry the `Authorization` header to another host. Pre-signed SharePoint URLs carry their credential in the query string, and HTTP-library exception text includes the URL. *Fix applied:* exact host comparison after parsing, no automatic redirects, the `Authorization` header only to its configured host, rejection of loopback and private addresses, fixed message per failure code, and no URL query strings in logs or on screen.

**W6. The 200 MB limit could be bypassed.** *Where:* Interfaces (Pages). `Content-Length` can be wrong or missing. *Fix applied:* the limit applies to bytes actually received while streaming to disk; partial files are deleted on rejection.

**W7. The Jira adapter's output was not parseable as designed, and the Confluence and SharePoint credential contract was missing.** *Where:* Technology Choices, Configuration. Jira returns descriptions as Atlassian Document Format JSON, not text; the original design had no step to flatten it, including tables, which hold the FR and NFR lists in SUP-2 and SUP-3. SharePoint through Microsoft Graph needs an app-only credential flow that the configuration list did not describe. `.cursor/MCP.md` has no Confluence or SharePoint keys. *Fix applied:* a `jira-adf` parser, the client-credentials flow with a narrowly scoped read-only permission, and startup validation that names the missing key.

**W8. Two requirement behaviors had no mechanism.** *Where:* Interfaces. FR-8 says an Uncategorized statement does not block the sync "unless the operator marks it as a conflict", but no page action existed to do that. Technical specifications (OpenAPI operations, which SUP-3 asks the system to identify) had no home among the six files. *Fix applied:* a `Flag for review` action that creates a single-statement hold, and technical specifications are written to `high-level-design-inputs.md`.

### Suggestions

**S1.** The audit table should reject `UPDATE` and `DELETE` through database triggers so "append-only" is enforced, not just intended. *Applied* in the Local store row.

**S2.** Test seams were not designed in. The `https`-only rule would also have blocked local stub servers for Playwright, and a 1-minute minimum poll cannot be waited on in a test. *Applied:* `SYNC_TEST_MODE`, a test-only `POST /__test__/poll`, injectable clock and time limit, `GET /healthz`, and a fixture list.

**S3.** Put the recommendation basis in the conflict text (which source is newer, and by what time) so the recommendation is not arbitrary. *Applied.*

**S4.** Split the commit message into a short subject and a body that lists the source IDs, so 100 IDs do not make an unreadable first line. *Not yet applied; record for Stage 4.*

**S5.** Consider a "remove source" action later. Without one, a retired source's statements stay published. This is outside the approved requirements, so it is only noted.

## Decisions Agreed

These are the reviewer's decisions, written into `architecture.md`. They count as agreed once the human accepts this review (see Approval Status). Items marked **(choice)** are values the reviewer picked and the human may change.

| ID | Decision | Resolves |
|----|----------|----------|
| D1 | A single run finalizer performs merge, duplicate check, conflict check, and publish, once per run. | C1 |
| D2 | A versioned statement store is the source of truth. Only a successful extraction replaces a source's statements. | C2 |
| D3 | Requirement IDs are content hashes. Output is deterministic. No change means no commit. | C3 |
| D4 | Conflict means identical sentence after number masking, with different numbers. Source labels are not statement text. Resolutions are remembered by pair key. | C4 |
| D5 | Parse runs in 4 child processes killed at 30 seconds. Handlers are synchronous `def`. | C5 |
| D6 | A failed or unreachable source keeps its earlier statements in the next publish. | C2, W3 |
| D7 | Jobs and the poller use leases. Restart recovery checks the lease. **(choice)** 60-second lease. | W2 |
| D8 | A run is `Succeeded` if at least one source succeeded and publish worked. `Failed` if every source failed or publish failed. | W3 |
| D9 | Non-fast-forward is retried on the new tip. Branch protection fails the run with `push_rejected`. | W1 |
| D10 | `Host`, `Origin`, and CSRF checks on a `127.0.0.1` server. | W4 |
| D11 | Exact-host outbound calls, no auto-redirects, fixed failure messages, no URL query strings in output. | W5 |
| D12 | Upload size is enforced on received bytes. **(choice)** DOCX and XLSX are rejected above 1 GB uncompressed. | W6, C5 |
| D13 | `jira-adf` parser, client-credentials flow for SharePoint, configuration validated at startup. | W7 |
| D14 | `Flag for review` for Uncategorized statements. Technical specifications go to `high-level-design-inputs.md`. | W8 |
| D15 | Test seams: `SYNC_TEST_MODE`, `/__test__/poll`, `/healthz`, injectable clock, fixture set in Stage 4. | S2 |
| D16 | Audit table is insert-only through triggers. | S1 |

## Architecture Updates Made

All edits are in `architecture.md`. No requirement was changed.

| Section | Change |
|---------|--------|
| Overview | Describes the statement store and the run finalizer. |
| Goals & Constraints | FR-14 and NFR-1 rows now name the stored statement set and the child-process time limit. |
| Component Diagram | Added the parse child process and the run finalizer. |
| Components & Responsibilities | Added the Run finalizer. Updated Document queue (lease, states), Worker pool, Poller (lease, pending changes), Conflict checker, Markdown publisher, and Local store. |
| Data Flow | Rewrote steps 2–8: new-or-changed sources only, failed sources keep earlier statements, source versions, finalizer step, no-change outcome, run-state rules, lease-based restart recovery. Sequence diagram now includes the finalizer. |
| Local records | Added Job. Statement carries version and a stable ID. Conflict carries a pair key. |
| Published files | Deterministic output rule. Technical specifications placed in `high-level-design-inputs.md`. |
| Conflict and duplicate rules | Rewritten (label stripping, number-masked conflict, recommendation basis, remembered resolutions, `Flag for review`). |
| Fingerprints | File-source change detection described. |
| Technology Choices | Child-process pool, leases, synchronous handlers, `jira-adf`, SharePoint credential flow. |
| Interfaces / Contracts | Added the flag route, `/healthz`, `Origin` and CSRF requirement, streamed upload limits, two failure codes (`timeout`, `parse_error`), fixed failure messages, stable requirement ID, startup configuration check, and a Testability seams subsection. |
| Security & Secret Handling | Host, Origin, and CSRF checks. Exact-host outbound rule. Longer redaction list. Honest statement of what the encrypted key file does and does not protect. |
| Failure Modes & Resilience | Added six rows (parse timeout, source unreachable, non-fast-forward, branch protection, dead worker, change while busy). Poll row updated. |
| Open Trade-offs | Conflict match row rewritten. Added parse isolation and credential key rows. |

## Residual Risks

| ID | Risk | Why it remains | Mitigation or owner |
|----|------|----------------|---------------------|
| R1 | **FR-10 says conflicts are statements that "cannot both be true". The design detects numeric disagreements only.** Wording and negation conflicts (`shall` against `shall not`) will be published without a hold. | A matcher that reads meaning needs a language model, which the architecture rejects, or it raises false conflicts that block publishing. | **Human decision needed.** Accept the narrower reading, or ask for a Stage 1 change to FR-10. AC8 is testable as designed. |
| R2 | **NFR-1 (30 seconds for up to 200 MB) may not be reachable for every format.** `pypdf` and `openpyxl` on a 200 MB file can exceed it. The requirements do not define the "reference fixture machine". | Parser speed depends on content and hardware. | Stage 4 defines the fixture and the machine. A source that exceeds 30 seconds fails with `timeout`; the run continues. Use read-only spreadsheet mode and measure early. |
| R3 | Extraction accuracy (90%) is measured on labeled fixtures. Free-form Word or PDF text with no labels will mostly be `Uncategorized`. | Rules key off headings and labels. | The accuracy claim is limited to the fixture. State this in the final PR's Known Limitations. |
| R4 | Redaction is pattern-based. A secret with an unknown format can pass through. | No pattern list covers every token format. | Fixture includes seeded fake secrets. Add patterns as formats appear. Commit messages and documents contain only extracted statements, which limits exposure. |
| R5 | The AES key and the encrypted config live on the same machine. | A single local operator has no better trust boundary. | Accepted. An OS credential store is the upgrade path. |
| R6 | **Possible committed secrets (not verified).** `api-conf.properties` and `create_pr.py` hold live-looking Jira and GitHub tokens in plain text. This review did not check whether either file reached the GitHub repository. | The check needs a read of the remote tree and was not completed. | Revoke and replace both tokens now. Delete the token from `create_pr.py`. Verify the repository history. Keep both files out of every commit. |
| R7 | Branch protection on the target branch blocks the push. | It is a GitHub setting outside the app. | The run fails with `push_rejected` and a clear message. |
| R8 | The design adds a finalizer, leases, and a statement store. This is more moving parts than the first draft. | Each answers a requirement (FR-14, NFR-8, AC12). | None of it needs new infrastructure. Keep each piece small and test it directly. |

## Approval Status

**Pending human acceptance.** Implementation planning (Stage 4) does not start until you accept this review.

Please confirm:

1. The five critical fixes and the decisions D1–D16, including the two reviewer choices (60-second lease, 1 GB uncompressed limit).
2. **R1:** the design detects numeric conflicts only. Accept that reading of FR-10, or ask for FR-10 to change.
3. **R6:** revoke and replace the tokens in `api-conf.properties` and `create_pr.py`.
