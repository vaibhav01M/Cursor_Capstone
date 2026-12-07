"""Classifier accuracy harness (T24): labeled statements, pass mark 90 percent."""

from __future__ import annotations

from docsync.domain import rules
from docsync.extract.classifier import classify
from docsync.parsers.base import Block, ParsedDocument

F, N, B = rules.FUNCTIONAL, rules.NON_FUNCTIONAL, rules.BUSINESS_RULE
A, C, D, R, U = rules.ASSUMPTION, rules.CONSTRAINT, rules.DEPENDENCY, rules.RISK, rules.UNCATEGORIZED

# (heading above the line or None, the line, expected category or expected info kind)
CASES: list[tuple[str | None, str, str]] = [
    ("Functional Requirements", "The system shall allow users to export reports as PDF.", F),
    ("Functional Requirements", "Users can upload files up to 10 MB each.", F),
    ("Functional Requirements", "The application displays a confirmation after saving.", F),
    ("Functional Requirements", "FR-12: The system shall validate the email format.", F),
    ("Features", "Search results are sorted by relevance.", F),
    ("Non-Functional Requirements", "The system shall respond within 2 seconds.", N),
    ("Non-Functional Requirements", "All data shall be encrypted at rest.", N),
    ("NFR", "The service shall be available 99.9% of the time.", N),
    ("Performance Requirements", "Pages load in under 3 seconds on a broadband link.", N),
    ("Security Requirements", "Passwords must be hashed with a salt.", N),
    (None, "NFR-3: The system shall support 500 concurrent users.", N),
    (None, "FR-7: The system shall send a welcome email.", F),
    (None, "NFR-9 - Backups shall run nightly.", N),
    ("Business Rules", "Orders above 500 dollars require manager approval.", B),
    ("Business Rules", "A customer may hold at most three open invoices.", B),
    (None, "BR-2: Refunds are only allowed within 30 days.", B),
    ("Assumptions", "Users have a modern browser.", A),
    ("Assumptions", "The network is available during business hours.", A),
    ("Constraints", "The solution must run on Windows Server.", C),
    ("Constraints", "The budget is fixed for this phase.", C),
    ("Dependencies", "Depends on the identity provider being available.", D),
    ("Dependencies", "Requires the billing API v2.", D),
    ("Risks", "Vendor delays could postpone the launch.", R),
    ("Risks", "Data volume may exceed current estimates.", R),
    (None, "The platform should integrate with the existing CRM.", U),
    (None, "The team will review the design weekly with stakeholders present.", U),
    (None, "As a manager, I want to export reports so that I can share them.", "user_story"),
    ("User Stories", "As an admin, I need to disable accounts so that access stays controlled.", "user_story"),
    ("Acceptance Criteria", "Given a report exists, when I click export, then a PDF downloads.", "acceptance_criterion"),
    (None, "AC-4: The export finishes without an error message.", "acceptance_criterion"),
    ("Business Requirements", "BR-1: The portal shall reduce onboarding time.", "business_requirement"),
    ("Business Requirements", "Reduce support calls by a third.", "business_requirement"),
    ("Stakeholders", "Dana Lee, Product Owner", "stakeholder"),
    (None, "Epic: Reporting Revamp", "epic"),
    (None, "Project: Acme Portal", "project_name"),
    (None, "Feature: Customer reporting", "feature_name"),
    ("Out of Scope", "The system shall support mobile apps.", "skipped"),
    (None, "See the appendix for details.", "skipped"),
    (None, "Version 1.2, reviewed by the team", "skipped"),
    ("Functional Requirements", "Contents:", "skipped"),
]


def label_of(text: str, heading: str | None) -> str:
    blocks = []
    if heading:
        blocks.append(Block(heading, "h1", is_heading=True, level=2))
    blocks.append(Block(text, "line 2"))
    out = classify(ParsedDocument(blocks, title=""))
    if out.statements:
        return out.statements[0]["category"]
    if out.info:
        return out.info[0]["kind"]
    return "skipped"


def test_classifier_accuracy_is_at_least_90_percent():
    wrong = []
    for heading, line, expected in CASES:
        got = label_of(line, heading)
        if got != expected:
            wrong.append((heading, line, expected, got))
    accuracy = 1 - len(wrong) / len(CASES)
    assert accuracy >= 0.90, f"{accuracy:.0%} accuracy; wrong: {wrong}"


def test_label_is_removed_from_statement_and_kept_as_location():
    out = classify(ParsedDocument([Block("FR-12: The system shall validate the email format.", "line 5")], title=""))
    s = out.statements[0]
    assert s["text"] == "The system shall validate the email format."
    assert "FR-12" in s["location"] and "line 5" in s["location"]


def test_nothing_is_invented_from_empty_input():
    out = classify(ParsedDocument([], title=""))
    assert out.statements == [] and out.info == []


def test_table_rows_use_first_cell_as_label():
    block = Block("NFR-1 | The system shall log every request.", "table 1 row 2", cells=["NFR-1", "The system shall log every request."])
    out = classify(ParsedDocument([block], title=""))
    assert out.statements[0]["category"] == N
    assert out.statements[0]["text"] == "The system shall log every request."
