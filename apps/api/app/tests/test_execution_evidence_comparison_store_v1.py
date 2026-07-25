from __future__ import annotations

from pathlib import Path

from alembic import command
from alembic.config import Config
from sqlalchemy import inspect

from app.application.execution_evidence_comparison_service import (
    ExecutionEvidenceComparisonService,
)
from app.infrastructure.persistence.db import init_db, make_engine, make_session_factory
from app.infrastructure.persistence.sqlite_execution_evidence_comparison_store import (
    SqliteExecutionEvidenceComparisonStore,
)
from app.tests._execution_evidence_comparison_fixtures import (
    comparison_input,
    graph_view,
)


def test_sqlite_store_roundtrip_pagination_filter_summary_and_graph(tmp_path: Path) -> None:
    store, db_path = _store(tmp_path)
    graph = graph_view()
    service = ExecutionEvidenceComparisonService(store)
    first = service.record(comparison_input(graph=graph), graph=graph)
    second_source = comparison_input(v1_fingerprint="2" * 64)
    second = service.record(second_source)

    assert service.detail(first.comparison_id) == first
    assert service.graph(first.comparison_id) == graph
    assert service.record(comparison_input(graph=graph), graph=graph) == first

    page = service.list_page(page=1, page_size=1)
    assert page.total == 2
    assert page.pages == 2
    assert len(page.items) == 1
    mismatch = service.list_page(
        page=1,
        page_size=20,
        verdict="mismatch",
        capability_id="descriptive_analytics",
    )
    assert [item.comparison_id for item in mismatch.items] == [second.comparison_id]

    summary = service.summary()
    assert summary.total == 2
    assert summary.expected_governance_delta == 1
    assert summary.mismatch == 1
    assert summary.p95_latency_delta_ms == 7

    raw = db_path.read_bytes().lower()
    for forbidden in (
        b"select * from",
        b"oracle://",
        b"customer contract body",
        b"secret-margin",
    ):
        assert forbidden not in raw


def test_comparison_migration_is_additive_and_reversible(tmp_path: Path) -> None:
    db_path = tmp_path / "comparison-migration.db"
    cfg = Config()
    cfg.set_main_option(
        "script_location",
        str(Path(__file__).resolve().parents[2] / "alembic"),
    )
    cfg.set_main_option("sqlalchemy.url", f"sqlite:///{db_path.as_posix()}")

    command.upgrade(cfg, "20260722_0017")
    assert (
        "execution_evidence_comparisons"
        not in inspect(make_engine(f"sqlite:///{db_path.as_posix()}")).get_table_names()
    )
    command.upgrade(cfg, "head")
    assert (
        "execution_evidence_comparisons"
        in inspect(make_engine(f"sqlite:///{db_path.as_posix()}")).get_table_names()
    )
    command.downgrade(cfg, "20260722_0017")
    assert (
        "execution_evidence_comparisons"
        not in inspect(make_engine(f"sqlite:///{db_path.as_posix()}")).get_table_names()
    )


def _store(tmp_path: Path):
    db_path = tmp_path / "comparison.db"
    engine = make_engine(f"sqlite:///{db_path.as_posix()}")
    init_db(engine)
    return (
        SqliteExecutionEvidenceComparisonStore(make_session_factory(engine)),
        db_path,
    )
