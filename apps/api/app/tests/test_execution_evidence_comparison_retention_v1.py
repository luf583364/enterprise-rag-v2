from __future__ import annotations

from datetime import timedelta
from pathlib import Path

from app.application.execution_evidence_comparison_service import (
    ExecutionEvidenceComparisonEngine,
)
from app.infrastructure.persistence.db import init_db, make_engine, make_session_factory
from app.infrastructure.persistence.sqlite_execution_evidence_comparison_store import (
    SqliteExecutionEvidenceComparisonStore,
)
from app.tests._evidence_ingress_fixtures import NOW
from app.tests._execution_evidence_comparison_fixtures import comparison_input


def test_expired_records_are_hidden_before_bounded_cleanup(tmp_path: Path) -> None:
    sessions = _sessions(tmp_path)
    writer = SqliteExecutionEvidenceComparisonStore(sessions, clock=lambda: NOW)
    record = ExecutionEvidenceComparisonEngine().compare(
        comparison_input(created_at=NOW).model_copy(update={"retention_days": 1})
    )
    writer.append(record)
    later = SqliteExecutionEvidenceComparisonStore(
        sessions,
        clock=lambda: NOW + timedelta(days=2),
    )

    assert later.get(record.comparison_id) is None
    assert later.list_page(page=1, page_size=20).total == 0
    assert later.aggregate().total == 0
    assert later.purge_expired(limit=1) == 1
    assert later.purge_expired(limit=1) == 0


def test_service_owned_retention_overrides_caller_value(tmp_path: Path) -> None:
    from app.application.execution_evidence_comparison_service import (
        ExecutionEvidenceComparisonService,
    )

    store = SqliteExecutionEvidenceComparisonStore(
        _sessions(tmp_path),
        clock=lambda: NOW,
    )
    service = ExecutionEvidenceComparisonService(store, retention_days=30)

    record = service.record(
        comparison_input(created_at=NOW).model_copy(update={"retention_days": 1})
    )

    assert record.expires_at == NOW + timedelta(days=30)


def _sessions(tmp_path: Path):
    engine = make_engine(f"sqlite:///{(tmp_path / 'retention.db').as_posix()}")
    init_db(engine)
    return make_session_factory(engine)
