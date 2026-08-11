"""Governed BadCase review writes and payload-free runtime associations."""

from __future__ import annotations

from collections.abc import Callable, Iterable, Sequence
from datetime import UTC, datetime
from typing import Protocol, cast, get_args

from app.domain.observability.badcase import (
    BadCaseRecord,
    BadCaseReviewConflict,
    read_governed_review,
)
from app.domain.observability.badcase_review_link import (
    BadCaseDispositionInputV1,
    BadCaseReviewArtifactRefV1,
    BadCaseReviewAssociationV1,
    BadCaseReviewCaseV1,
    BadCaseReviewInputV1,
    BadCaseReviewLinkV1,
    BadCaseTargetModule,
)
from app.domain.observability.analysis_shadow_evaluation import AnalysisShadowEvaluationPage
from app.domain.observability.execution_evidence_comparison import (
    ExecutionEvidenceComparisonPage,
)
from app.domain.observability.operation_snapshot import OperationSnapshotV1

_PAGE_SIZE = 200
_MAX_PAGES = 5
_MAX_ARTIFACTS = 32
_TARGET_MODULES = frozenset(get_args(BadCaseTargetModule))


class BadCaseReviewStore(Protocol):
    def list(self, *, status: str | None = None) -> list[BadCaseRecord]: ...

    def get(self, case_id: str) -> BadCaseRecord | None: ...

    def save_governed_review(
        self,
        case_id: str,
        *,
        review: BadCaseReviewLinkV1,
        expected_revision: int | None,
    ) -> BadCaseRecord: ...

    def promote_governed(
        self,
        case_id: str,
        *,
        expected_review_revision: int,
        frozen_eval_texts: list[str],
    ) -> BadCaseRecord: ...

    def reject_governed(
        self,
        case_id: str,
        *,
        expected_review_revision: int,
    ) -> BadCaseRecord: ...


class OperationSnapshotReader(Protocol):
    def detail(self, request_id: str) -> OperationSnapshotV1: ...


class ExecutionComparisonReader(Protocol):
    def list_page(self, *, page: int, page_size: int) -> ExecutionEvidenceComparisonPage: ...


class AnalysisEvaluationReader(Protocol):
    def list_page(self, *, page: int, page_size: int) -> AnalysisShadowEvaluationPage: ...


class BadCaseReviewProjectionUnavailable(RuntimeError):
    """Persisted review data cannot be projected without inventing facts."""


class BadCaseReviewLinkService:
    """Application seam for review mutation and read-only artifact discovery.

    The service never invokes a runtime capability. Readers expose only durable
    operational records, and the returned contract carries IDs/hashes rather
    than Comparison, Evaluation, prompt, SQL, evidence, or customer payloads.
    """

    def __init__(
        self,
        *,
        badcase_store: BadCaseReviewStore,
        operation_snapshot_reader: OperationSnapshotReader | None = None,
        execution_comparison_reader: ExecutionComparisonReader | None = None,
        analysis_evaluation_reader: AnalysisEvaluationReader | None = None,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        self._badcases = badcase_store
        self._operation_snapshots = operation_snapshot_reader
        self._execution_comparisons = execution_comparison_reader
        self._analysis_evaluations = analysis_evaluation_reader
        self._clock = clock or (lambda: datetime.now(UTC))

    def list_cases(self, *, status: str | None = None) -> list[BadCaseReviewCaseV1]:
        return [self._project(record) for record in self._badcases.list(status=status)]

    def get_case(self, case_id: str) -> BadCaseReviewCaseV1:
        record = self._badcases.get(case_id)
        if record is None:
            raise KeyError(case_id)
        return self._project(record)

    def save_review(
        self,
        case_id: str,
        review_input: BadCaseReviewInputV1,
        *,
        reviewer_actor_id: str,
    ) -> BadCaseReviewCaseV1:
        record = self._badcases.get(case_id)
        if record is None:
            raise KeyError(case_id)
        source_request_id = _source_request_id(record.metadata)
        if source_request_id is None:
            raise BadCaseReviewConflict(
                case_id,
                expected_revision=review_input.expected_revision,
                current_revision=None,
                reason="source_request_not_recorded",
            )
        current = read_governed_review(record.metadata, case_id=case_id)
        now = self._clock()
        link = BadCaseReviewLinkV1(
            case_id=case_id,
            request_id=source_request_id,
            revision=1 if current is None else current.revision + 1,
            label=review_input.label,
            target_module=review_input.target_module,
            expected_answer=review_input.expected_answer,
            note=review_input.note,
            reviewer_actor_id=reviewer_actor_id,
            created_at=now if current is None else current.created_at,
            updated_at=now,
        )
        reviewed = self._badcases.save_governed_review(
            case_id,
            review=link,
            expected_revision=review_input.expected_revision,
        )
        return self._project(reviewed)

    def promote(
        self,
        case_id: str,
        disposition: BadCaseDispositionInputV1,
        *,
        frozen_eval_texts: list[str],
    ) -> BadCaseReviewCaseV1:
        promoted = self._badcases.promote_governed(
            case_id,
            expected_review_revision=disposition.expected_review_revision,
            frozen_eval_texts=frozen_eval_texts,
        )
        return self._project(promoted)

    def reject(
        self,
        case_id: str,
        disposition: BadCaseDispositionInputV1,
    ) -> BadCaseReviewCaseV1:
        rejected = self._badcases.reject_governed(
            case_id,
            expected_review_revision=disposition.expected_review_revision,
        )
        return self._project(rejected)

    def _project(self, record: BadCaseRecord) -> BadCaseReviewCaseV1:
        source_request_id = _source_request_id(record.metadata)
        try:
            review_link = read_governed_review(record.metadata, case_id=record.case_id)
        except BadCaseReviewConflict as exc:
            raise BadCaseReviewProjectionUnavailable(record.case_id) from exc

        if review_link is not None:
            if review_link.request_id != source_request_id:
                raise BadCaseReviewProjectionUnavailable(record.case_id)
            authority = "governed"
            label = review_link.label
            target_module = review_link.target_module
            expected_answer = review_link.expected_answer
            note = review_link.note
        else:
            label = _bounded_string(record.label, 120)
            target_module = _legacy_target_module(record.metadata.get("target_module"))
            expected_answer = _metadata_string(record.metadata, "expected_answer", 4000)
            note = _metadata_string(record.metadata, "review_note", 1000)
            authority = "legacy" if any((label, target_module, expected_answer, note)) else "none"

        return BadCaseReviewCaseV1(
            case_id=record.case_id,
            case_status=record.status,
            query=_required_bounded_string(record.query, 16000, field="query"),
            source_request_id=source_request_id,
            review_authority=authority,
            label=label,
            target_module=target_module,
            expected_answer=expected_answer,
            note=note,
            review_link=review_link,
            associations=self._associations(source_request_id),
            created_at=_aware_timestamp(record.created_at, field="created_at"),
            promoted_at=(
                _aware_timestamp(record.promoted_at, field="promoted_at")
                if record.promoted_at is not None
                else None
            ),
        )

    def _associations(
        self,
        request_id: str | None,
    ) -> tuple[
        BadCaseReviewAssociationV1,
        BadCaseReviewAssociationV1,
        BadCaseReviewAssociationV1,
    ]:
        if request_id is None:
            return (
                _status("operation_snapshot", "not_recorded", "SOURCE_REQUEST_NOT_RECORDED"),
                _status(
                    "execution_evidence_comparison",
                    "not_recorded",
                    "SOURCE_REQUEST_NOT_RECORDED",
                ),
                _status(
                    "analysis_shadow_evaluation",
                    "not_recorded",
                    "SOURCE_REQUEST_NOT_RECORDED",
                ),
            )
        return (
            _operation_association(self._operation_snapshots, request_id),
            _comparison_association(self._execution_comparisons, request_id),
            _evaluation_association(self._analysis_evaluations, request_id),
        )


def _operation_association(
    reader: OperationSnapshotReader | None,
    request_id: str,
) -> BadCaseReviewAssociationV1:
    if reader is None:
        return _status("operation_snapshot", "disabled", "OPERATION_SNAPSHOT_DISABLED")
    try:
        snapshot = reader.detail(request_id)
    except LookupError:
        return _status("operation_snapshot", "not_recorded", "OPERATION_SNAPSHOT_NOT_RECORDED")
    except Exception:
        return _status("operation_snapshot", "unavailable", "OPERATION_SNAPSHOT_UNAVAILABLE")
    if getattr(snapshot, "request_id", None) != request_id:
        return _status("operation_snapshot", "mismatch", "OPERATION_SNAPSHOT_REQUEST_MISMATCH")
    artifact = _artifact(request_id)
    if artifact is None:
        return _status("operation_snapshot", "mismatch", "OPERATION_SNAPSHOT_ARTIFACT_MISMATCH")
    return _available("operation_snapshot", "OPERATION_SNAPSHOT_AVAILABLE", (artifact,))


def _comparison_association(
    reader: ExecutionComparisonReader | None,
    request_id: str,
) -> BadCaseReviewAssociationV1:
    if reader is None:
        return _status(
            "execution_evidence_comparison",
            "disabled",
            "EXECUTION_EVIDENCE_COMPARISON_DISABLED",
        )
    try:
        records = _read_pages(reader)
        matches = [
            item
            for item in records
            if getattr(getattr(item, "request_ref", None), "request_id", None) == request_id
        ]
        artifact_result = _artifacts(
            (getattr(item, "comparison_id", None), getattr(item, "record_hash", None))
            for item in matches
        )
    except Exception:
        return _status(
            "execution_evidence_comparison",
            "unavailable",
            "EXECUTION_EVIDENCE_COMPARISON_UNAVAILABLE",
        )
    if not matches:
        return _status(
            "execution_evidence_comparison",
            "not_recorded",
            "EXECUTION_EVIDENCE_COMPARISON_NOT_RECORDED",
        )
    if artifact_result is None:
        return _status(
            "execution_evidence_comparison",
            "mismatch",
            "EXECUTION_EVIDENCE_COMPARISON_ARTIFACT_MISMATCH",
        )
    artifacts, truncated = artifact_result
    return _available(
        "execution_evidence_comparison",
        "EXECUTION_EVIDENCE_COMPARISON_AVAILABLE",
        artifacts,
        truncated=truncated,
    )


def _evaluation_association(
    reader: AnalysisEvaluationReader | None,
    request_id: str,
) -> BadCaseReviewAssociationV1:
    if reader is None:
        return _status(
            "analysis_shadow_evaluation",
            "disabled",
            "ANALYSIS_SHADOW_EVALUATION_DISABLED",
        )
    try:
        views = _read_pages(reader)
        evaluations = [getattr(item, "evaluation", None) for item in views]
        matches = [item for item in evaluations if getattr(item, "request_id", None) == request_id]
        artifact_result = _artifacts(
            (getattr(item, "evaluation_id", None), getattr(item, "evaluation_hash", None))
            for item in matches
        )
    except Exception:
        return _status(
            "analysis_shadow_evaluation",
            "unavailable",
            "ANALYSIS_SHADOW_EVALUATION_UNAVAILABLE",
        )
    if not matches:
        return _status(
            "analysis_shadow_evaluation",
            "not_recorded",
            "ANALYSIS_SHADOW_EVALUATION_NOT_RECORDED",
        )
    if artifact_result is None:
        return _status(
            "analysis_shadow_evaluation",
            "mismatch",
            "ANALYSIS_SHADOW_EVALUATION_ARTIFACT_MISMATCH",
        )
    artifacts, truncated = artifact_result
    return _available(
        "analysis_shadow_evaluation",
        "ANALYSIS_SHADOW_EVALUATION_AVAILABLE",
        artifacts,
        truncated=truncated,
    )


def _read_pages(
    reader: ExecutionComparisonReader | AnalysisEvaluationReader,
) -> list[object]:
    records: list[object] = []
    for page_number in range(1, _MAX_PAGES + 1):
        page = reader.list_page(page=page_number, page_size=_PAGE_SIZE)
        items = getattr(page, "items", None)
        pages = getattr(page, "pages", None)
        returned_page = getattr(page, "page", None)
        returned_page_size = getattr(page, "page_size", None)
        if not isinstance(items, Sequence) or isinstance(items, (str, bytes)):
            raise ValueError("association page items are invalid")
        if not isinstance(pages, int) or pages < 0:
            raise ValueError("association page count is invalid")
        if returned_page != page_number or returned_page_size != _PAGE_SIZE:
            raise ValueError("association page identity is invalid")
        records.extend(items)
        if page_number >= pages:
            break
    return records


def _artifacts(
    candidates: Iterable[tuple[object, object]],
) -> tuple[tuple[BadCaseReviewArtifactRefV1, ...], bool] | None:
    by_id: dict[str, BadCaseReviewArtifactRefV1] = {}
    for artifact_id, artifact_hash in candidates:
        artifact = _artifact(artifact_id, artifact_hash)
        if artifact is None:
            return None
        existing = by_id.get(artifact.artifact_id)
        if existing is not None and existing != artifact:
            return None
        by_id[artifact.artifact_id] = artifact
    ordered = tuple(by_id[key] for key in sorted(by_id))
    return ordered[:_MAX_ARTIFACTS], len(ordered) > _MAX_ARTIFACTS


def _artifact(
    artifact_id: object,
    artifact_hash: object = None,
) -> BadCaseReviewArtifactRefV1 | None:
    if not isinstance(artifact_id, str):
        return None
    if artifact_hash is not None and not isinstance(artifact_hash, str):
        return None
    try:
        return BadCaseReviewArtifactRefV1(
            artifact_id=artifact_id,
            artifact_hash=artifact_hash,
        )
    except Exception:
        return None


def _available(
    kind: str,
    reason: str,
    artifacts: tuple[BadCaseReviewArtifactRefV1, ...],
    *,
    truncated: bool = False,
) -> BadCaseReviewAssociationV1:
    return BadCaseReviewAssociationV1.model_validate(
        {
            "kind": kind,
            "status": "available",
            "artifacts": artifacts,
            "reason_codes": ((reason, "ASSOCIATION_RESULTS_TRUNCATED") if truncated else (reason,)),
        }
    )


def _status(kind: str, status: str, reason: str) -> BadCaseReviewAssociationV1:
    return BadCaseReviewAssociationV1.model_validate(
        {"kind": kind, "status": status, "reason_codes": (reason,)}
    )


def _source_request_id(metadata: dict[str, object]) -> str | None:
    candidate = metadata.get("source_request_id")
    artifact = _artifact(candidate)
    return artifact.artifact_id if artifact is not None else None


def _legacy_target_module(value: object) -> BadCaseTargetModule | None:
    if isinstance(value, str) and value in _TARGET_MODULES:
        return cast(BadCaseTargetModule, value)
    return None


def _metadata_string(metadata: dict[str, object], key: str, limit: int) -> str:
    value = metadata.get(key)
    return _bounded_string(value, limit) if isinstance(value, str) else ""


def _bounded_string(value: object, limit: int) -> str:
    return value.strip()[:limit] if isinstance(value, str) else ""


def _required_bounded_string(value: object, limit: int, *, field: str) -> str:
    bounded = _bounded_string(value, limit)
    if not bounded:
        raise BadCaseReviewProjectionUnavailable(f"invalid {field}")
    return bounded


def _aware_timestamp(value: str, *, field: str) -> datetime:
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except (TypeError, ValueError) as exc:
        raise BadCaseReviewProjectionUnavailable(f"invalid {field}") from exc
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise BadCaseReviewProjectionUnavailable(f"invalid {field}")
    return parsed
