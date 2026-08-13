# Consulting Report Layout Implementation Plan

> 2026-08-12 refinement implemented: added a formal cover, optional sealed
> narrative slots, removed internal follow-up tasks from formal delivery, and
> consolidated governance under the data-definition appendix.

> **For Claude:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task.

**Goal:** Re-render the formal report as a compact consulting-style management document with stronger tables and fewer under-filled pages.

**Architecture:** Keep `ReportSnapshot` and `ReportRenderModel` unchanged. Refine the presentation-only HTML view planner to group related frozen blocks, update the Jinja template and CSS, and remove the duplicate browser-level PDF footer.

**Tech Stack:** Python 3.11, Jinja2, CSS print layout, Playwright Chromium, pytest, PyMuPDF visual inspection.

---

### Task 1: Lock page-grouping tests

**Files:**
- Modify: `apps/api/app/tests/test_report_html_preview.py`
- Modify: `apps/api/app/tests/test_report_pdf_renderer.py`

1. Update page-count expectations for the compact information architecture.
2. Add assertions that trend chart and its frozen table share the performance page.
3. Add a PDF assertion preventing duplicated browser header/footer content.

### Task 2: Refine the presentation view

**Files:**
- Modify: `apps/api/app/infrastructure/reporting/html_renderer.py`

1. Group KPI, trend charts, and trend tables as one performance page.
2. Exclude already-presented trend tables from structural dimension pages.
3. Combine observations and follow-ups as one management-attention page.
4. Combine methodology and lineage as one governance page.

### Task 3: Rebuild the template and visual system

**Files:**
- Modify: `apps/api/app/infrastructure/reporting/templates/sales_analysis_v1/report.html.j2`
- Modify: `apps/api/app/infrastructure/reporting/templates/sales_analysis_v1/report.css`
- Modify: `apps/api/app/infrastructure/reporting/templates/sales_analysis_v1/report_print.css`

1. Replace separate KPI/trend pages with one asymmetric performance layout.
2. Render numeric table columns with deterministic alignment classes.
3. Add consulting-style hierarchy, restrained surfaces, and compact page rhythm.
4. Preserve empty, limited, degraded, mobile, accessibility, and print states.

### Task 4: Remove duplicate PDF chrome

**Files:**
- Modify: `apps/api/app/infrastructure/reporting/pdf_renderer.py`

1. Disable browser-level header/footer because the template owns pagination.
2. Preserve offline policy, margins, timeouts, and PDF validation.

### Task 5: Verify and regenerate audit artifacts

1. Run focused HTML/PDF/report-audit tests.
2. Regenerate three HTML/PDF/XLSX audit scenarios.
3. Inspect 3–5 representative pages and correct visible defects.
4. Confirm no business contracts, runtime routes, Feature Flags, or data access changed.
