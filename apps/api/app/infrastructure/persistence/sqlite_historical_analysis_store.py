"""SQLite store for exact historical Analysis output revisions."""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from app.domain.query_routing.query_envelope import AnalysisOutputArtifactRefV2
from app.domain.query_routing.hashing import canonical_sha256
from app.domain.reporting.historical_analysis import HistoricalAnalysisArtifactV1
from app.infrastructure.persistence.db import SessionFactory
from app.infrastructure.persistence.tables import HistoricalAnalysisArtifactRow


class HistoricalAnalysisConflict(RuntimeError):
    pass


class SqliteHistoricalAnalysisStore:
    def __init__(self, session_factory: SessionFactory) -> None:
        self._sessions = session_factory

    def put(self, artifact: HistoricalAnalysisArtifactV1) -> HistoricalAnalysisArtifactV1:
        resolved = HistoricalAnalysisArtifactV1.model_validate(artifact.model_dump())
        output = resolved.analysis_output
        row = HistoricalAnalysisArtifactRow(
            analysis_output_id=output.analysis_output_id,
            revision=output.revision,
            organization_id=resolved.organization_id,
            owner_actor_id=resolved.owner_actor_id,
            analysis_output_hash=output.content_hash,
            closure_hash=resolved.content_hash,
            artifact_payload_json=resolved.model_dump(mode="json"),
            scope_projection_hash=canonical_sha256(resolved.frozen_scope),
            produced_at=output.produced_at.isoformat(),
            stored_at=resolved.stored_at.isoformat(),
        )
        try:
            with self._sessions() as session, session.begin():
                existing = session.get(
                    HistoricalAnalysisArtifactRow,
                    (output.analysis_output_id, output.revision),
                )
                if existing is not None:
                    if (
                        existing.organization_id != resolved.organization_id
                        or existing.owner_actor_id != resolved.owner_actor_id
                        or existing.analysis_output_hash != output.content_hash
                        or existing.closure_hash != resolved.content_hash
                    ):
                        raise HistoricalAnalysisConflict(
                            "historical Analysis revision already exists with different content"
                        )
                    return _from_row(existing)
                session.add(row)
        except IntegrityError as exc:
            raise HistoricalAnalysisConflict("historical Analysis revision already exists") from exc
        return resolved

    def get_exact(
        self,
        *,
        organization_id: str,
        owner_actor_id: str,
        analysis_output_ref: AnalysisOutputArtifactRefV2,
    ) -> HistoricalAnalysisArtifactV1 | None:
        with self._sessions() as session:
            row = session.get(
                HistoricalAnalysisArtifactRow,
                (analysis_output_ref.artifact_id, analysis_output_ref.revision),
            )
            if (
                row is None
                or row.organization_id != organization_id
                or row.owner_actor_id != owner_actor_id
                or row.analysis_output_hash != analysis_output_ref.artifact_hash
            ):
                return None
            artifact = _from_row(row)
        output_ref = artifact.analysis_output.to_ref()
        if (
            output_ref.artifact_id != analysis_output_ref.artifact_id
            or output_ref.artifact_schema_version != analysis_output_ref.artifact_schema_version
            or output_ref.revision != analysis_output_ref.revision
            or output_ref.artifact_hash != analysis_output_ref.artifact_hash
        ):
            return None
        return artifact

    def list_owned(
        self,
        *,
        organization_id: str,
        owner_actor_id: str,
        limit: int = 50,
    ) -> tuple[HistoricalAnalysisArtifactV1, ...]:
        if not 1 <= limit <= 100:
            raise ValueError("historical Analysis limit must be between 1 and 100")
        with self._sessions() as session:
            rows = session.scalars(
                select(HistoricalAnalysisArtifactRow)
                .where(
                    HistoricalAnalysisArtifactRow.organization_id == organization_id,
                    HistoricalAnalysisArtifactRow.owner_actor_id == owner_actor_id,
                )
                .order_by(HistoricalAnalysisArtifactRow.produced_at.desc())
                .limit(limit)
            ).all()
            return tuple(_from_row(row) for row in rows)


def _from_row(row: HistoricalAnalysisArtifactRow) -> HistoricalAnalysisArtifactV1:
    artifact = HistoricalAnalysisArtifactV1.model_validate(row.artifact_payload_json)
    if (
        artifact.analysis_output.content_hash != row.analysis_output_hash
        or artifact.content_hash != row.closure_hash
        or artifact.organization_id != row.organization_id
        or artifact.owner_actor_id != row.owner_actor_id
        or canonical_sha256(artifact.frozen_scope) != row.scope_projection_hash
    ):
        raise HistoricalAnalysisConflict("historical Analysis persisted metadata mismatch")
    return artifact


__all__ = [
    "HistoricalAnalysisConflict",
    "SqliteHistoricalAnalysisStore",
]
