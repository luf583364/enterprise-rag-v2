from __future__ import annotations

import pytest

from app.domain.reporting.export_renderer import (
    ExportFormat,
    ExportLimitExceeded,
    ExportRenderer,
)
from app.tests._report_export_fixtures import sample_snapshot


def test_row_limit_rejects_without_truncation():
    with pytest.raises(ExportLimitExceeded, match="行数超过上限.*缩小范围"):
        ExportRenderer(max_rows=1).render(sample_snapshot(), ExportFormat.csv)


def test_file_size_limit_rejects_without_truncation():
    with pytest.raises(ExportLimitExceeded, match="文件超过大小上限.*缩小范围"):
        ExportRenderer(
            max_file_size_bytes=10,
            xlsx_renderer=lambda _snapshot: b"x" * 11,
            xlsx_row_counter=lambda _snapshot: 1,
        ).render(sample_snapshot(), ExportFormat.xlsx)
