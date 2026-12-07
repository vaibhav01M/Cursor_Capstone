# Stage 3 Response — Design Review

## Summary

Stage 2 was approved. This stage reviewed `architecture.md` against the approved SUP-3 requirements before any production code exists. The review found 5 critical gaps, 8 warnings, and 5 suggestions. The critical gaps were: no owner for cross-source steps, incremental sync that could drop earlier requirements, generated files that would change on every run, a conflict rule that raises false holds and re-holds resolved pairs, and parsing inside the web process. `architecture.md` was updated for all of them. No requirement text was changed.

## Artifacts

- `design-review.md` — findings, agreed decisions, architecture updates, residual risks
- `architecture.md` — updated (run finalizer, statement store, deterministic output, new conflict rule, child-process parsing, leases, request checks, test seams)
- `docs/sdlc/03-design-review-response.md` — this stage response

## Key Decisions

- A **run finalizer** does merge, duplicate check, conflict check, and publish once per run.
- A **versioned statement store** is the source of truth. A failed source keeps its earlier statements.
- Requirement IDs are **content hashes** and output is deterministic, so an unchanged rerun makes no commit.
- A **conflict** is the same sentence with different numbers. Source labels (`FR-001`) are never matched. Operator resolutions are remembered.
- Parsing runs in **child processes** killed at 30 seconds.
- `Host`, `Origin`, and CSRF checks protect the no-login localhost app. Outbound calls go only to the configured hosts.
- Two values were chosen by the reviewer and can be changed: a 60-second job lease and a 1 GB uncompressed limit for DOCX and XLSX.

## Open Questions / Blockers

- **FR-10 scope (R1):** the design detects numeric conflicts only. Wording and negation conflicts are not detected. Accept this, or ask for FR-10 to change.
- **NFR-1 feasibility (R2):** 30 seconds for a 200 MB document may not hold for every format, and the reference machine is not defined. Stage 4 must define the fixture and machine.
- **Possible committed secrets (R6):** `api-conf.properties` and `create_pr.py` contain live-looking tokens. Whether they reached GitHub was not verified. Rotate both tokens.

## PR

https://github.com/vaibhav01M/Cursor_Capstone/pull/4

## Ready for Human Approval

Yes. Confirm the critical fixes and decisions D1–D16, answer the FR-10 question, and rotate the tokens before Stage 4 (Implementation Planning).
