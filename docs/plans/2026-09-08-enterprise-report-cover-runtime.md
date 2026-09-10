# Enterprise Report Cover Runtime Implementation Plan

> **For Claude:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task.

**Goal:** Promote the approved V8 enterprise report cover from a temporary preview into the existing governed HTML/PDF report renderer.

**Architecture:** Keep `ReportSnapshot` and `ReportRenderModel` unchanged. Replace only the cover markup and presentation inside the server-owned `sales_analysis_v1` template, embed a packaged DHE seal through the existing offline renderer, and bump the visual template version so old artifacts are not silently reused.

**Tech Stack:** Python 3.11, Jinja2, packaged resources, HTML/CSS print layout, Playwright Chromium, pytest.

---

### Task 1: Lock the governed cover contract

**Files:**
- Modify: `apps/api/app/tests/test_report_html_preview.py`
- Modify: `apps/api/app/tests/test_report_render_foundation.py`

1. Add a test requiring the approved Chinese cover labels and forbidding the superseded English cover copy.
2. Require the DHE seal to be embedded as a local `data:image/png;base64` resource.
3. Require the render model to use the bumped template version while preserving the snapshot hash.
4. Run the focused tests and confirm they fail against the old dark-green cover.

### Task 2: Package the controlled brand asset

**Files:**
- Create: `apps/api/app/infrastructure/reporting/templates/sales_analysis_v1/dhe-brand-seal-transparent.png`
- Modify: `apps/api/app/infrastructure/reporting/template_loader.py`
- Modify: `apps/api/pyproject.toml`

1. Copy the already approved DHE seal into the server-owned report template package.
2. Add an allowlisted binary-resource reader that returns a fixed MIME data URI.
3. Include PNG report assets in Python package data.
4. Do not accept caller-provided paths, URLs, MIME types, or filenames.

### Task 3: Replace the cover presentation

**Files:**
- Modify: `apps/api/app/infrastructure/reporting/html_renderer.py`
- Modify: `apps/api/app/infrastructure/reporting/templates/sales_analysis_v1/report.html.j2`
- Modify: `apps/api/app/infrastructure/reporting/templates/sales_analysis_v1/report.css`
- Modify: `apps/api/app/infrastructure/reporting/templates/sales_analysis_v1/report_print.css`
- Modify: `apps/api/app/domain/reporting/template_models.py`

1. Pass the packaged seal data URI into the auto-escaped Jinja template.
2. Implement the approved warm-white A4 cover, Chinese hierarchy, section preview, decorative grid/nodes/flow lines, metadata and governed footer.
3. Bind only existing render-model fields: title, subtitle, data-as-of, template version, report ID and source name.
4. Keep decorative graphics presentation-only and ensure they cannot obscure text or represent business meaning.
5. Bump `sales_analysis_v1` from `2.4.0` to `2.5.0`.

### Task 4: Verify the runtime output

**Files:**
- Test: `apps/api/app/tests/test_report_html_preview.py`
- Test: `apps/api/app/tests/test_report_pdf_renderer.py`
- Test: `apps/api/app/tests/test_report_render_foundation.py`

1. Run focused HTML, PDF, template-loader and render-model tests.
2. Run the report visual-audit generator against synthetic frozen snapshots.
3. Inspect the generated cover at A4 scale for clipping, hierarchy, Chinese copy and offline-resource compliance.
4. Run formatting and diff checks for touched text files.
