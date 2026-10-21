from __future__ import annotations

from datetime import date
import importlib.util
from pathlib import Path
import sqlite3

import pytest

from app.domain.reporting.snapshot import report_governance_snapshot, snapshot_content_hash
from app.infrastructure.persistence.db import init_db, make_engine, make_session_factory
from app.infrastructure.persistence.sqlite_report_store import SqliteReportStore
from app.tests._report_export_fixtures import sample_snapshot

_path = (
    Path(__file__).resolve().parents[4] / "scripts/reporting/export_development_sales_preview.py"
)
_spec = importlib.util.spec_from_file_location("development_sales_preview", _path)
preview = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(preview)


def frozen_snapshot(report_id="valid", **updates):
    snapshot = sample_snapshot().model_copy(
        update={
            "report_id": report_id,
            "source_snapshot": {
                "source_profile": "validation_snapshot",
                "production_binding_enabled": False,
                "source_name": "LF_CESHI validation snapshot",
                "source_version": "synthetic-v1",
                "limitations": ["Historical validation only"],
                "analysis_trace": "PRIVATE_TRACE_SENTINEL",
                "password": "PRIVATE_CREDENTIAL_SENTINEL",
            },
            "metric_versions": {"sales_amount_total": "v1", "order_count": "v1"},
            "tables_snapshot": [
                {
                    "section_id": "summary",
                    "items": [{"columns": ["sales_amount_total"], "rows": [["33775.89"]]}],
                },
                {
                    "section_id": "details",
                    "items": [
                        {
                            "columns": ["customer_name", "order_id"],
                            "rows": [["PRIVATE_CUSTOMER_SENTINEL", "PRIVATE_ORDER_SENTINEL"]],
                        }
                    ],
                },
            ],
            "narrative": "PRIVATE_NARRATIVE_SENTINEL",
            **updates,
        }
    )
    return snapshot.model_copy(
        update={
            "content_hash": snapshot_content_hash(
                snapshot.metrics_snapshot,
                snapshot.charts_snapshot,
                snapshot.tables_snapshot,
                snapshot.narrative,
                report_governance_snapshot(snapshot),
            )
        }
    )


def test_readonly_export_excludes_unapproved_incomplete_corrupt_and_removes_private_content(
    tmp_path,
):
    db = tmp_path / "source.db"
    engine = make_engine(f"sqlite:///{db.as_posix()}")
    init_db(engine)
    store = SqliteReportStore(make_session_factory(engine))
    store.save_snapshot(
        frozen_snapshot(
            metrics_snapshot=[
                {
                    "section_id": "summary",
                    "items": [
                        {
                            "metric_id": "sales_amount_total",
                            "label": "sales_amount_total",
                            "value": "33775.89",
                            "display_value": "33,775.89",
                        },
                        {"metric_id": "order_count", "label": "order_count", "value": "12"},
                    ],
                }
            ]
        )
    )
    store.save_snapshot(frozen_snapshot("future", period_end=date(2027, 12, 31)))
    store.save_snapshot(
        frozen_snapshot(
            "unapproved",
            source_snapshot={
                "source_profile": "production",
                "production_binding_enabled": True,
            },
        )
    )
    store.save_snapshot(frozen_snapshot("corrupt"))
    engine.dispose()
    with sqlite3.connect(db) as connection:
        connection.execute(
            "UPDATE report_snapshots SET content_hash=? WHERE report_id=?", ("0" * 64, "corrupt")
        )
    original = db.read_bytes()

    output = tmp_path / "preview"
    summary = preview.export_preview(db, output)
    assert preview.export_preview(db, output) == summary  # unchanged files need no replacement
    assert summary["report_count"] == 1
    assert summary["default_kpi_count"] == 2
    assert db.read_bytes() == original
    assert {path.name for path in output.iterdir()} == {"index.html", "report-1.html"}
    index = (output / "index.html").read_text(encoding="utf-8")
    report = (output / "report-1.html").read_text(encoding="utf-8")
    assert "33,775.89" in index  # frozen display_value copied, not recomputed
    assert "销售总额" in index and "Order count" in index
    assert "企业销售BI" in index and "开发验证·历史对账快照" in index
    assert 'id="report-select"' in index and 'id="snapshot-context"' in index
    assert 'id="report-frame"' in index and 'sandbox=""' in index
    assert 'referrerpolicy="no-referrer"' in index
    assert 'data-kpi-count="2"' in index and "2025-12-01" in index
    assert "LF_CESHI validation snapshot" in index and "2026-07-14" in index
    assert "Historical validation only" in index and "Historical validation only" in report
    assert "connect-src 'none'" in index and "connect-src 'none'" in report
    for forbidden in ("PRIVATE_", "customer_name", "order_id", "/api/", "fetch("):
        assert forbidden not in index + report
    assert "<script" not in report


def test_default_selection_uses_complete_period_then_metric_richness_and_preserves_unknown_file(
    tmp_path,
):
    db = tmp_path / "source.db"
    engine = make_engine(f"sqlite:///{db.as_posix()}")
    init_db(engine)
    store = SqliteReportStore(make_session_factory(engine))
    store.save_snapshot(
        frozen_snapshot("older", period_start=date(2024, 1, 1), period_end=date(2024, 12, 31))
    )
    store.save_snapshot(frozen_snapshot("newer"))
    store.save_snapshot(
        frozen_snapshot(
            "thin",
            metric_versions={"order_count": "v1"},
            metrics_snapshot=[
                {"section_id": "summary", "items": [{"metric_id": "order_count", "value": "0"}]}
            ],
        )
    )
    engine.dispose()
    assert preview.read_snapshots(db)[0].report_id == "newer"
    output = tmp_path / "preview"
    output.mkdir()
    (output / "index.html").write_text("unknown owner", encoding="utf-8")
    with pytest.raises(ValueError, match="unowned"):
        preview.export_preview(db, output)
    assert (output / "index.html").read_text(encoding="utf-8") == "unknown owner"
    assert not (output / "report-1.html").exists()
