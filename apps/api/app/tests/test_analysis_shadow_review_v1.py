from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from app.application.analysis_shadow_evaluation_service import (
    AnalysisShadowEvaluationService,
    AnalysisShadowReviewConflict,
)
from app.domain.observability.analysis_shadow_evaluation import (
    AnalysisShadowReviewInput,
)
from app.infrastructure.persistence.db import init_db, make_engine, make_session_factory
from app.infrastructure.persistence.sqlite_analysis_shadow_review_store import (
    SqliteAnalysisShadowReviewStore,
)
from app.infrastructure.persistence.sqlite_analysis_shadow_store import (
    SqliteAnalysisShadowComparisonStore,
)
from app.tests.test_analysis_shadow_evaluation_v1 import _record


def test_review_is_separate_revisioned_and_summarized(tmp_path) -> None:
    now = datetime(2026, 7, 25, 8, tzinfo=UTC)
    service = _service(tmp_path, now=now)
    comparison = _record().model_copy(
        update={
            "created_at": now - timedelta(minutes=1),
            "expires_at": now + timedelta(days=30),
        }
    )
    service._comparisons.append(comparison)

    first = service.save_review(
        comparison.comparison_id,
        AnalysisShadowReviewInput(
            judgement="worse",
            fault_layers=("analysis", "delivery"),
            note="answer incomplete",
        ),
        reviewer_actor_id="admin-1",
    )
    second = service.save_review(
        comparison.comparison_id,
        AnalysisShadowReviewInput(
            judgement="equivalent",
            fault_layers=(),
            note="reviewed again",
            expected_revision=1,
        ),
        reviewer_actor_id="admin-2",
    )

    assert first.revision == 1
    assert second.revision == 2
    assert second.reviewer_actor_id == "admin-2"
    assert service.detail(comparison.comparison_id).review == second
    summary = service.summary()
    assert summary.total == 1
    assert summary.reviewed == 1
    assert summary.equivalent == 1


def test_review_uses_optimistic_revision_and_sanitizes_note(tmp_path) -> None:
    now = datetime(2026, 7, 25, 8, tzinfo=UTC)
    service = _service(tmp_path, now=now)
    comparison = _record().model_copy(
        update={
            "created_at": now - timedelta(minutes=1),
            "expires_at": now + timedelta(days=30),
        }
    )
    service._comparisons.append(comparison)
    review = service.save_review(
        comparison.comparison_id,
        AnalysisShadowReviewInput(
            judgement="better",
            note=r"call 13800000000 at C:\private\secret.txt",
        ),
        reviewer_actor_id="admin-1",
    )

    assert "[phone]" in review.note
    assert "[path]" in review.note
    with pytest.raises(AnalysisShadowReviewConflict):
        service.save_review(
            comparison.comparison_id,
            AnalysisShadowReviewInput(
                judgement="equivalent",
                expected_revision=99,
            ),
            reviewer_actor_id="admin-1",
        )


def test_worse_review_requires_a_fault_layer() -> None:
    with pytest.raises(ValueError, match="fault layer"):
        AnalysisShadowReviewInput(judgement="worse")


def _service(tmp_path, *, now: datetime) -> AnalysisShadowEvaluationService:
    engine = make_engine(f"sqlite:///{(tmp_path / 'reviews.db').as_posix()}")
    init_db(engine)
    sessions = make_session_factory(engine)
    comparison_store = SqliteAnalysisShadowComparisonStore(
        sessions,
        clock=lambda: now,
    )
    return AnalysisShadowEvaluationService(
        comparison_store,
        SqliteAnalysisShadowReviewStore(sessions),
        clock=lambda: now,
    )
