# Report Skill Visual Audit Implementation Plan

> **For Claude:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task.

**Goal:** Generate deterministic offline HTML, PDF, and XLSX samples that let the owner visually audit the incubated report Skill delivery result.

**Architecture:** A standalone API-side script builds three synthetic immutable `ReportSnapshot` scenarios and passes each through the existing production render model and format renderers. A focused test exercises HTML generation and boundary invariants without connecting runtime services.

**Tech Stack:** Python 3.11, Pydantic v2, Jinja report template, Playwright Chromium PDF renderer, openpyxl XLSX renderer, pytest.

---

### Task 1: Define the audit fixtures and generator

**Files:**
- Create: `apps/api/scripts/report_skill_visual_audit.py`

1. Define complete, limited, and chart-degraded synthetic snapshots.
2. Seal every snapshot with the canonical governance-aware content hash.
3. Render all scenarios through the existing HTML/PDF/XLSX services.
4. Write a local index and manifest next to the generated artifacts.

### Task 2: Add focused boundary tests

**Files:**
- Create: `apps/api/app/tests/test_report_skill_visual_audit.py`

1. Generate HTML-only artifacts in a pytest temporary directory.
2. Assert three scenarios exist and contain no external URL or script.
3. Assert the limited and degraded states remain visible and truthful.

### Task 3: Generate and inspect the audit bundle

**Files:**
- Generate: `docs/examples/report-skill-audit/*`

1. Run the focused pytest test.
2. Run the generator with persistent output enabled.
3. Capture the complete report as a full-page PNG.
4. Inspect the screenshot before handoff.

### Task 4: Final scope and regression check

1. Run the existing formal HTML preview tests.
2. Confirm no runtime route, DTO, configuration, Feature Flag, or business data source changed.
3. Hand off clickable HTML/PDF/XLSX and screenshot paths.
