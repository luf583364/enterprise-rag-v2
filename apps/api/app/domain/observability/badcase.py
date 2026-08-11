"""Offline bad-case queue and train-promotion isolation checks.

The live path never reads this queue. Promotion is a human action and must pass
the frozen-eval isolation gate before a case can enter training data.
"""

from __future__ import annotations

import re
import uuid
from collections import Counter
from datetime import datetime, timezone
from threading import RLock
from typing import Any, Literal

from pydantic import BaseModel, Field

from app.domain.observability.models import SCHEMA_VERSION
from app.domain.observability.badcase_review_link import (
    BADCASE_REVIEW_METADATA_KEY,
    BadCaseReviewLinkV1,
)

OVERLAP_JACCARD_BLOCK_THRESHOLD = 0.8
_SPACE_RE = re.compile(r"\s+")
_ASCII_TOKEN_RE = re.compile(r"[A-Za-z0-9_]+")
_CJK_CHAR_RE = re.compile(r"[\u4e00-\u9fff]")


class IsolationBlocked(Exception):
    def __init__(self, reason: str, *, matched_text: str = "", score: float = 1.0) -> None:
        super().__init__(reason)
        self.reason = reason
        self.matched_text = matched_text
        self.score = score


class BadCaseNotPending(Exception):
    """A case already promoted or rejected cannot transition again (P2-4)."""

    def __init__(self, case_id: str, current_status: str) -> None:
        super().__init__(f"badcase {case_id} is {current_status}, not pending")
        self.case_id = case_id
        self.current_status = current_status


class BadCaseReviewConflict(Exception):
    """A governed review write did not match the durable review revision."""

    def __init__(
        self,
        case_id: str,
        *,
        expected_revision: int | None,
        current_revision: int | None,
        reason: str = "review_revision_conflict",
    ) -> None:
        super().__init__(
            f"badcase {case_id} review conflict: {reason} "
            f"(expected={expected_revision}, current={current_revision})"
        )
        self.case_id = case_id
        self.expected_revision = expected_revision
        self.current_revision = current_revision
        self.reason = reason


class BadCaseRecord(BaseModel):
    case_id: str
    status: Literal["pending", "promoted", "rejected"] = "pending"
    query: str
    label: str = ""
    metadata: dict[str, Any] = Field(default_factory=dict)
    created_at: str = Field(default_factory=lambda: datetime.now(timezone.utc).isoformat())
    promoted_at: str | None = None
    schema_version: int = SCHEMA_VERSION


class BadCaseStore:
    """In-memory pending queue. Durable review storage can replace this seam in P4-C."""

    def __init__(self) -> None:
        self._cases: dict[str, BadCaseRecord] = {}
        self._lock = RLock()

    def capture_pending(
        self, query: str, *, label: str = "", metadata: dict[str, Any] | None = None
    ) -> BadCaseRecord:
        record = BadCaseRecord(
            case_id=str(uuid.uuid4()),
            query=query,
            label=label,
            metadata=metadata or {},
        )
        with self._lock:
            self._cases[record.case_id] = record
        return record

    def list(self, *, status: str | None = None) -> list[BadCaseRecord]:
        with self._lock:
            records = list(self._cases.values())
            if status:
                records = [record for record in records if record.status == status]
            return records

    def get(self, case_id: str) -> BadCaseRecord | None:
        with self._lock:
            return self._cases.get(case_id)

    def update_review(
        self,
        case_id: str,
        *,
        label: str | None = None,
        metadata: dict[str, Any] | None = None,
    ) -> BadCaseRecord:
        with self._lock:
            record = self._cases[case_id]
            if record.status != "pending":
                raise BadCaseNotPending(case_id, record.status)
            next_metadata = dict(record.metadata)
            if metadata:
                next_metadata.update(metadata)
            update: dict[str, Any] = {"metadata": next_metadata}
            if label is not None:
                update["label"] = label
            reviewed = record.model_copy(update=update)
            self._cases[case_id] = reviewed
            return reviewed

    def save_governed_review(
        self,
        case_id: str,
        *,
        review: BadCaseReviewLinkV1,
        expected_revision: int | None,
    ) -> BadCaseRecord:
        with self._lock:
            record = self._cases[case_id]
            reviewed = apply_governed_review(
                record,
                review=review,
                expected_revision=expected_revision,
            )
            self._cases[case_id] = reviewed
            return reviewed

    def promote(self, case_id: str, *, frozen_eval_texts: list[str]) -> BadCaseRecord:
        with self._lock:
            record = self._cases[case_id]
            if record.status != "pending":
                raise BadCaseNotPending(case_id, record.status)
            assert_isolated(record.query, frozen_eval_texts)
            promoted = record.model_copy(
                update={
                    "status": "promoted",
                    "promoted_at": datetime.now(timezone.utc).isoformat(),
                }
            )
            self._cases[case_id] = promoted
            return promoted

    def promote_governed(
        self,
        case_id: str,
        *,
        expected_review_revision: int,
        frozen_eval_texts: list[str],
    ) -> BadCaseRecord:
        with self._lock:
            record = self._cases[case_id]
            if record.status != "pending":
                raise BadCaseNotPending(case_id, record.status)
            require_governed_review_revision(record, expected_review_revision)
            assert_isolated(record.query, frozen_eval_texts)
            promoted = record.model_copy(
                update={
                    "status": "promoted",
                    "promoted_at": datetime.now(timezone.utc).isoformat(),
                }
            )
            self._cases[case_id] = promoted
            return promoted

    def reject(self, case_id: str) -> BadCaseRecord:
        """Terminal, no isolation check (rejecting never touches frozen eval)."""
        with self._lock:
            record = self._cases[case_id]
            if record.status != "pending":
                raise BadCaseNotPending(case_id, record.status)
            rejected = record.model_copy(update={"status": "rejected"})
            self._cases[case_id] = rejected
            return rejected

    def reject_governed(
        self,
        case_id: str,
        *,
        expected_review_revision: int,
    ) -> BadCaseRecord:
        with self._lock:
            record = self._cases[case_id]
            if record.status != "pending":
                raise BadCaseNotPending(case_id, record.status)
            require_governed_review_revision(record, expected_review_revision)
            rejected = record.model_copy(update={"status": "rejected"})
            self._cases[case_id] = rejected
            return rejected


def read_governed_review(
    metadata: dict[str, Any],
    *,
    case_id: str,
) -> BadCaseReviewLinkV1 | None:
    payload = metadata.get(BADCASE_REVIEW_METADATA_KEY)
    if payload is None:
        return None
    try:
        review = BadCaseReviewLinkV1.model_validate(payload)
    except Exception as exc:
        raise BadCaseReviewConflict(
            case_id,
            expected_revision=None,
            current_revision=None,
            reason="invalid_governed_review",
        ) from exc
    if review.case_id != case_id:
        raise BadCaseReviewConflict(
            case_id,
            expected_revision=review.revision,
            current_revision=review.revision,
            reason="case_binding_mismatch",
        )
    source_request_id = metadata.get("source_request_id")
    if not isinstance(source_request_id, str) or review.request_id != source_request_id:
        raise BadCaseReviewConflict(
            case_id,
            expected_revision=review.revision,
            current_revision=review.revision,
            reason="request_binding_mismatch",
        )
    return review


def apply_governed_review(
    record: BadCaseRecord,
    *,
    review: BadCaseReviewLinkV1,
    expected_revision: int | None,
) -> BadCaseRecord:
    if record.status != "pending":
        raise BadCaseNotPending(record.case_id, record.status)
    current = read_governed_review(record.metadata, case_id=record.case_id)
    current_revision = current.revision if current is not None else None
    expected_next_revision = 1 if current is None else current.revision + 1
    if expected_revision != current_revision or review.revision != expected_next_revision:
        raise BadCaseReviewConflict(
            record.case_id,
            expected_revision=expected_revision,
            current_revision=current_revision,
        )
    if review.case_id != record.case_id:
        raise BadCaseReviewConflict(
            record.case_id,
            expected_revision=expected_revision,
            current_revision=current_revision,
            reason="case_binding_mismatch",
        )
    source_request_id = record.metadata.get("source_request_id")
    if not isinstance(source_request_id, str) or review.request_id != source_request_id:
        raise BadCaseReviewConflict(
            record.case_id,
            expected_revision=expected_revision,
            current_revision=current_revision,
            reason="request_binding_mismatch",
        )
    if current is not None and review.created_at != current.created_at:
        raise BadCaseReviewConflict(
            record.case_id,
            expected_revision=expected_revision,
            current_revision=current_revision,
            reason="created_at_mismatch",
        )
    if current is not None and review.updated_at < current.updated_at:
        raise BadCaseReviewConflict(
            record.case_id,
            expected_revision=expected_revision,
            current_revision=current_revision,
            reason="updated_at_regression",
        )

    next_metadata = dict(record.metadata)
    next_metadata.update(
        {
            BADCASE_REVIEW_METADATA_KEY: review.model_dump(mode="json"),
            "target_module": review.target_module,
            "expected_answer": review.expected_answer,
            "review_note": review.note,
        }
    )
    return record.model_copy(update={"label": review.label, "metadata": next_metadata})


def require_governed_review_revision(
    record: BadCaseRecord,
    expected_review_revision: int,
) -> BadCaseReviewLinkV1:
    current = read_governed_review(record.metadata, case_id=record.case_id)
    current_revision = current.revision if current is not None else None
    if current is None or current.revision != expected_review_revision:
        raise BadCaseReviewConflict(
            record.case_id,
            expected_revision=expected_review_revision,
            current_revision=current_revision,
        )
    return current


def assert_isolated(candidate: str, frozen_eval_texts: list[str]) -> None:
    normalized = _normalize(candidate)
    candidate_terms = _terms(candidate)
    for frozen in frozen_eval_texts:
        frozen_normalized = _normalize(frozen)
        if normalized and normalized == frozen_normalized:
            raise IsolationBlocked("exact_or_normalized_overlap", matched_text=frozen, score=1.0)
        score = literal_jaccard(candidate_terms, _terms(frozen))
        if score >= OVERLAP_JACCARD_BLOCK_THRESHOLD:
            raise IsolationBlocked("literal_jaccard_overlap", matched_text=frozen, score=score)


def literal_jaccard(left: Counter[str], right: Counter[str]) -> float:
    if not left and not right:
        return 1.0
    intersection = sum((left & right).values())
    union = sum((left | right).values())
    return intersection / union if union else 0.0


def _normalize(text: str) -> str:
    return _SPACE_RE.sub("", text).casefold()


def _terms(text: str) -> Counter[str]:
    tokens = _ASCII_TOKEN_RE.findall(text.casefold())
    tokens.extend(_CJK_CHAR_RE.findall(text))
    if tokens:
        return Counter(tokens)
    return Counter(_normalize(text))
