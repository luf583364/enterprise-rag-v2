"""Check the explicitly provisioned Playwright Chromium runtime.

This script never installs or downloads a browser. Run it from ``apps/api``::

    .venv/Scripts/python.exe scripts/check_report_pdf.py
"""

from __future__ import annotations

import json

from app.infrastructure.reporting.pdf_renderer import PdfReportRenderer


def main() -> int:
    health = PdfReportRenderer().health_check()
    print(json.dumps(health.__dict__, ensure_ascii=False, sort_keys=True))
    return 0 if health.ready else 1


if __name__ == "__main__":
    raise SystemExit(main())
