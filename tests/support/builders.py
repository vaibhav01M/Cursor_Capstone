"""Builds the sample inputs for tests in code, so no binary fixtures are committed (T09)."""

from __future__ import annotations

import json
import zipfile
from pathlib import Path

REQ_TEXT = """# Project: Acme Portal
Feature: Customer reporting
Epic: Reporting Revamp
Stakeholders: Dana Lee (Product), Sam Ortiz (Engineering)

## Business Requirements
BR-001: The portal shall reduce onboarding time for new customers.

## Functional Requirements
FR-001: The system shall allow users to export reports as PDF.
FR-002: The system shall send an email notification when a report is ready.

## Non-Functional Requirements
NFR-001: The system shall respond to search requests within 2 seconds.
NFR-002: The system shall encrypt all data at rest using AES-256.

## User Stories
As a manager, I want to export reports so that I can share them with my team.

## Acceptance Criteria
AC-001: Given a report exists, when I click export, then a PDF file is downloaded.
"""

OTHER_TEXT = """## Functional Requirements
FR-001: The system shall allow users to export reports as PDF.
FR-009: The system shall let administrators disable accounts.

## Non-Functional Requirements
NFR-001: The system shall respond to search requests within 5 seconds.
"""

SECRET_TEXT = """## Functional Requirements
FR-001: The system shall call the billing API with token=abcd1234secretvalue9999 for each invoice.
"""


def build_txt(path: Path, text: str = REQ_TEXT) -> Path:
    path.write_text(text, encoding="utf-8")
    return path


def build_json(path: Path) -> Path:
    path.write_text(
        json.dumps({"requirements": ["The system shall log every login attempt."]}), encoding="utf-8"
    )
    return path


def build_openapi(path: Path) -> Path:
    spec = {
        "openapi": "3.0.0",
        "info": {"title": "Reports API", "version": "1"},
        "paths": {"/reports": {"get": {"summary": "List reports"}, "post": {"summary": "Create a report"}}},
        "components": {"schemas": {"Report": {"properties": {"id": {}, "title": {}}}}},
    }
    path.write_text(json.dumps(spec), encoding="utf-8")
    return path


def build_docx(path: Path, text: str = REQ_TEXT) -> Path:
    import docx

    d = docx.Document()
    for line in text.splitlines():
        if line.startswith("## "):
            d.add_heading(line[3:], level=2)
        elif line.startswith("# "):
            d.add_heading(line[2:], level=1)
        elif line.strip():
            d.add_paragraph(line)
    d.save(path)
    return path


def build_xlsx(path: Path) -> Path:
    import openpyxl

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Functional Requirements"
    ws.append(["ID", "Requirement"])
    ws.append(["FR-020", "The system shall support single sign-on."])
    ws2 = wb.create_sheet("Non-Functional Requirements")
    ws2.append(["ID", "Requirement"])
    ws2.append(["NFR-020", "The system shall be available 99.9% of the time."])
    wb.save(path)
    return path


def build_xls(path: Path) -> Path:
    import xlwt

    wb = xlwt.Workbook()
    ws = wb.add_sheet("Functional Requirements")
    ws.write(0, 0, "ID")
    ws.write(0, 1, "Requirement")
    ws.write(1, 0, "FR-030")
    ws.write(1, 1, "The system shall print receipts.")
    wb.save(str(path))
    return path


def build_pdf(path: Path) -> Path:
    from reportlab.lib.pagesizes import letter
    from reportlab.pdfgen import canvas

    c = canvas.Canvas(str(path), pagesize=letter)
    y = 750
    for line in [
        "Functional Requirements",
        "FR-040: The system shall archive closed reports after 90 days.",
        "Non-Functional Requirements",
        "NFR-040: The system shall support 500 concurrent users.",
    ]:
        c.drawString(72, y, line)
        y -= 20
    c.save()
    return path


def build_zip_bomb_docx(path: Path, uncompressed: int) -> Path:
    """A zip that claims to expand past the limit, with the .docx name."""
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("word/document.xml", b"0" * uncompressed)
    return path
