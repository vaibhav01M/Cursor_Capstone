"""Duplicate checker (T28) and conflict checker (T29). Pure functions over statement dicts.

A statement dict has: req_id, source_id, source_seq, recency, category, subtype, text, location.
"""

from __future__ import annotations

from dataclasses import dataclass
from itertools import combinations

from docsync.domain import rules


def dedupe(statements: list[dict]) -> tuple[list[dict], list[tuple[dict, dict]]]:
    """Exact duplicates (same category, same normalized text) are dropped.

    The copy with the earliest Source ID is kept. Returns (kept, [(skipped, kept_copy)]).
    """
    ordered = sorted(statements, key=lambda s: (s["source_seq"], s["location"], s["req_id"]))
    seen: dict[tuple[str, str], dict] = {}
    kept: list[dict] = []
    skipped: list[tuple[dict, dict]] = []
    for s in ordered:
        key = (s["category"], rules.normalize_text(s["text"]))
        if key in seen:
            skipped.append((s, seen[key]))
        else:
            seen[key] = s
            kept.append(s)
    return kept, skipped


@dataclass
class Candidate:
    pair_key: str
    kind: str  # "numeric" or "flag"
    a: dict
    b: dict | None
    recommendation: str


def recommend(a: dict, b: dict, va: str, vb: str) -> str:
    ra, rb = a.get("recency") or "", b.get("recency") or ""
    if not ra or not rb:
        return f"These statements disagree on {va} and {vb}. No recommendation: recency is unknown."
    if ra == rb:
        return (
            f"These statements disagree on {va} and {vb}. "
            "No recommendation: both sources were updated at the same time."
        )
    newer = a if ra > rb else b
    return (
        f"These statements disagree on {va} and {vb}. Source {newer['source_id']} was updated "
        f"more recently ({max(ra, rb)}) and is recommended."
    )


def detect_conflicts(statements: list[dict]) -> list[Candidate]:
    """Same category, same sentence once unit-bearing numbers are masked, different numbers."""
    buckets: dict[tuple[str, str], list[dict]] = {}
    for s in statements:
        if s["category"] == rules.UNCATEGORIZED:
            continue
        masked, values = rules.mask_numbers(s["text"])
        if values:
            buckets.setdefault((s["category"], masked), []).append(s)
    out: list[Candidate] = []
    for group in buckets.values():
        group.sort(key=lambda s: (s["source_seq"], s["location"], s["req_id"]))
        for a, b in combinations(group, 2):
            diff = rules.numeric_conflict(a["category"], a["text"], b["category"], b["text"])
            if diff:
                out.append(
                    Candidate(
                        rules.pair_key(a["text"], b["text"]),
                        "numeric",
                        a,
                        b,
                        recommend(a, b, *diff),
                    )
                )
    return out


def apply_pair_resolution(kept: list[dict], a: dict, b: dict, action: str, merged: str | None) -> list[dict]:
    """Apply an operator choice to a conflicting pair. Returns the new kept list."""
    ids = {a["req_id"], b["req_id"]}
    present = {s["req_id"] for s in kept}
    if not ids <= present:
        return kept  # an earlier resolution already removed one of them
    if action == "keep_first":
        return [s for s in kept if s["req_id"] != b["req_id"]]
    if action == "keep_second":
        return [s for s in kept if s["req_id"] != a["req_id"]]
    if action == "keep_both":
        return kept
    if action == "merge" and merged:
        rest = [s for s in kept if s["req_id"] not in ids]
        rest.append(merged_statement(a, merged, f"operator merge of {a['req_id']}, {b['req_id']}"))
        return rest
    return kept


def merged_statement(base: dict, text: str, location: str) -> dict:
    return {
        "req_id": rules.requirement_id(base["source_id"], base["category"], text),
        "source_id": base["source_id"],
        "source_seq": base["source_seq"],
        "recency": base.get("recency", ""),
        "category": base["category"],
        "subtype": base.get("subtype", ""),
        "text": " ".join(text.split()),
        "location": location,
    }


def apply_flag_resolution(kept: list[dict], s: dict, action: str, merged: str | None) -> list[dict]:
    if action == "merge" and merged:
        return [
            merged_statement(s, merged, f"operator edit of {s['req_id']}") if x["req_id"] == s["req_id"] else x
            for x in kept
        ]
    return kept
