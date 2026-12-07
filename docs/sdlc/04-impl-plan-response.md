# Stage 4 Response — Implementation Planning

## Summary

Stage 3 was approved. This stage breaks the approved `architecture.md` into 50 tasks in 10 dependency levels for the Python web application. Only T01 (scaffold) can start now. The critical path runs T01 → T02 → T04 → T10 → T12 → T23 → T26 → T30 → T33 → T43 → T50. One question was asked and answered: legacy `.doc` and `.xls` files will be read with `olefile` and `xlrd` (best effort for `.doc`). No production code was written.

## Artifacts

- `impl-plan.md` — approach, 50-task table, critical path, blocked tasks, test strategy, definition of done
- `architecture.md` — two small edits recording the legacy-format decision (Technology Choices and Open Trade-offs)
- `docs/sdlc/04-impl-plan-response.md` — this stage response

## Key Decisions

- Every task lists its dependencies, so the order comes from the dependencies and not from convenience.
- Playwright tests use **Python Playwright through `pytest-playwright`**, so one runner covers all three test layers. Stage 7 authors the scripts with Playwright MCP.
- Stub servers for Jira, Confluence, Microsoft Graph, and GitHub are built before the adapters and publisher (T41, T42), so those tasks are not written blind.
- The Host, Origin, and CSRF checks (T35) come before any page.
- Legacy `.xls` uses `xlrd`. Legacy `.doc` uses `olefile` text extraction, is marked `Best effort`, and needs a human-supplied sample.

## Open Questions / Blockers

Blocked by a person (details in `impl-plan.md`, Blocked Tasks):

- **H1:** revoke and replace the tokens in `api-conf.properties` and `create_pr.py`. Gates any push of this repository and the live GitHub check.
- **H2:** a target documentation repository and a throwaway branch with a push-only token, for the live publish check.
- **H3:** one legacy `.doc` sample. Blocks T15 verification.
- **H4:** the reference machine for NFR-1. Blocks the timing sign-off (T45).
- **H5:** optional Confluence and SharePoint test items. Without them those adapters are verified against stubs only.

Risks carried forward: NFR-1 for a 200 MB PDF or XLSX may not be reachable, and `.doc` extraction quality is unproven until H3.

## PR

https://github.com/vaibhav01M/Cursor_Capstone/pull/5

## Ready for Human Approval

Yes. Confirm the task order and priorities in `impl-plan.md`, and say when H1 to H5 are done or should be skipped, before Stage 5 (Implementation) begins. No code is written until you approve.
