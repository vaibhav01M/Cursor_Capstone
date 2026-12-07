"""Timing smoke (T45, partial). This is a sanity bound on the developer machine, NOT the NFR-1
acceptance measurement, which needs the reference machine (human-gated item H4)."""

from __future__ import annotations

import time

from tests.support import builders


def big_text(n: int) -> str:
    lines = ["## Functional Requirements"]
    lines += [f"FR-{i}: The system shall support capability number {i} for customers." for i in range(n)]
    lines += ["## Non-Functional Requirements"]
    lines += [f"NFR-{i}: The system shall handle load profile {i} within {i % 50 + 1} seconds." for i in range(n)]
    return "\n".join(lines) + "\n"


def test_mid_size_text_source_syncs_within_a_generous_bound(env, gh):
    env.add_file("big.txt", text=big_text(2000))
    start = time.time()
    run_id, _ = env.sync()
    elapsed = time.time() - start
    assert env.run(run_id)["state"] == "Succeeded"
    assert elapsed < 30, f"took {elapsed:.1f}s"
    assert "capability number 1999" in gh.files()["docs/synced/functional-requirements.md"]


def test_rendering_is_deterministic(env, gh):
    env.add_file("a.txt", text=builders.REQ_TEXT)
    env.sync()
    first = dict(gh.files())
    # force a fresh full render without a source change
    run_id = env.svc.runs.start_review_run()
    env.svc.finalizer.run_now(run_id)
    assert env.run(run_id)["note"] == "No changes to publish"
    assert gh.files() == first
