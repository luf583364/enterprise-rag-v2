"""SQLite review store for AN-06 human Analysis Shadow judgements."""

from __future__ import annotations

from datetime import UTC, datetime

from sqlalchemy import select

from app.domain.observability.analysis_shadow_evaluation import (
    AnalysisShadowReview,
    AnalysisShadowReviewStore,
    AnalysisShadowReviewVersionConflict,
)
from app.infrastructure.persistence.db import SessionFactory
from app.infrastructure.persistence.tables import AnalysisShadowReviewRow


class SqliteAnalysisShadowReviewStore(AnalysisShadowReviewStore):
    def __init__(self, sessions: SessionFactory) -> None:
        self._sessions = sessions

    def get(self, comparison_id: str) -> AnalysisShadowReview | None:
        now = datetime.now(UTC).isoformat()
        with self._sessions() as session:
            row = session.scalar(
                select(AnalysisShadowReviewRow).where(
                    AnalysisShadowReviewRow.comparison_id == comparison_id,
                    AnalysisShadowReviewRow.expires_at > now,
                )
            )
        return (
            AnalysisShadowReview.model_validate(row.record_json)
            if row is not None
            else None
        )

    def save(
        self,
        review: AnalysisShadowReview,
        *,
        expected_revision: int | None,
    ) -> AnalysisShadowReview:
        with self._sessions.begin() as session:
            row = session.scalar(
                select(AnalysisShadowReviewRow).where(
                    AnalysisShadowReviewRow.comparison_id == review.comparison_id
                )
            )
            if row is None:
                if expected_revision is not None or review.revision != 1:
                    raise AnalysisShadowReviewVersionConflict(
                        "new Analysis review revision conflict"
                    )
                session.add(_to_row(review))
                return review
            if expected_revision != row.revision:
                raise AnalysisShadowReviewVersionConflict(
                    "Analysis review revision conflict"
                )
            if review.revision != row.revision + 1:
                raise AnalysisShadowReviewVersionConflict(
                    "Analysis review revision must increment exactly once"
                )
            row.revision = review.revision
            row.judgement = review.judgement
            row.reviewer_actor_id = review.reviewer_actor_id
            row.fault_layers_json = list(review.fault_layers)
            row.record_hash = review.record_hash
            row.record_json = review.model_dump(mode="json")
            row.updated_at = _utc_iso(review.updated_at)
            row.expires_at = _utc_iso(review.expires_at)
        return review

    def list_records(self) -> list[AnalysisShadowReview]:
        now = datetime.now(UTC).isoformat()
        with self._sessions() as session:
            rows = list(
                session.scalars(
                    select(AnalysisShadowReviewRow)
                    .where(AnalysisShadowReviewRow.expires_at > now)
                    .order_by(
                        AnalysisShadowReviewRow.updated_at.desc(),
                        AnalysisShadowReviewRow.review_id.desc(),
                    )
                )
            )
        return [
            AnalysisShadowReview.model_validate(row.record_json)
            for row in rows
        ]


def _to_row(review: AnalysisShadowReview) -> AnalysisShadowReviewRow:
    return AnalysisShadowReviewRow(
        review_id=review.review_id,
        comparison_id=review.comparison_id,
        revision=review.revision,
        judgement=review.judgement,
        reviewer_actor_id=review.reviewer_actor_id,
        fault_layers_json=list(review.fault_layers),
        record_hash=review.record_hash,
        record_json=review.model_dump(mode="json"),
        created_at=_utc_iso(review.created_at),
        updated_at=_utc_iso(review.updated_at),
        expires_at=_utc_iso(review.expires_at),
    )


def _utc_iso(value: datetime) -> str:
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError("Analysis review timestamps must be timezone-aware")
    return value.astimezone(UTC).isoformat()
