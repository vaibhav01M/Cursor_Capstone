# Stage 2 Response — Architecture

## Summary

Stage 1 was approved. This stage proposes a local Python web application for SUP-3. FastAPI serves the operator UI. A SQLite queue separates HTTP from parse and publish so a second worker can be added later. Exact duplicates are dropped, conflicts block the GitHub commit, and a successful run pushes six Markdown files under `docs/synced/`.

## Artifacts

- `architecture.md` — components, data flow, technology choices, contracts, security, and failure modes
- `docs/sdlc/02-architecture-response.md` — this stage response

## Key Decisions

- **FastAPI and Jinja2**, not Django or Flask. Pages stay simple for Playwright, and request handlers do not parse documents.
- **SQLite WAL queue** is the scale-out boundary. Default delivery is one process with at most 4 parses in flight. Further documents stay `Queued`.
- **Deterministic classifiers** target the 90% fixture. A hosted language model is not used.
- **Publisher gate:** unresolved conflicts produce no commit and no push.
- **Secrets** stay in an encrypted local config outside the repository. Output is redacted. Missing fields are `Not Found`.
- **Read-only** Jira, Confluence, and SharePoint adapters. GitHub receives only the six generated files, as a new commit.

## Open Questions / Blockers

None that block design review. The open trade-offs in `architecture.md` (rules versus a model, SQLite versus a multi-host broker, conflict strictness) can be changed in Stage 3 before implementation.

## PR

https://github.com/vaibhav01M/Cursor_Capstone/pull/3

## Ready for Human Approval

Yes. Confirm `architecture.md` before Stage 3 (Design Review). In particular: FastAPI, the SQLite queue with 4 in-flight parses, rule-based extraction, and holding the GitHub push until conflicts are resolved.
