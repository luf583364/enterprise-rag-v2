"""Offline bad-case queue and train-promotion isolation checks.

The live path never reads this queue. Promotion is a human action and must pass
the frozen-eval isolation gate before a case can enter training data.
"""

from __future__ import annotations

import re
import uuid
from collections import Counter
from datetime import datetime, timezone
from typing import Any, Literal

from pydantic import BaseModel, Field

from app.domain.observability.models import SCHEMA_VERSION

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

    def capture_pending(
        self, query: str, *, label: str = "", metadata: dict[str, Any] | None = None
    ) -> BadCaseRecord:
        record = BadCaseRecord(
            case_id=str(uuid.uuid4()),
            query=query,
            label=label,
            metadata=metadata or {},
        )
        self._cases[record.case_id] = record
        return record

    def list(self, *, status: str | None = None) -> list[BadCaseRecord]:
        records = list(self._cases.values())
        if status:
            records = [record for record in records if record.status == status]
        return records

    def update_review(
        self,
        case_id: str,
        *,
        label: str | None = None,
        metadata: dict[str, Any] | None = None,
    ) -> BadCaseRecord:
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

    def promote(self, case_id: str, *, frozen_eval_texts: list[str]) -> BadCaseRecord:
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

    def reject(self, case_id: str) -> BadCaseRecord:
        """Terminal, no isolation check (rejecting never touches frozen eval)."""
        record = self._cases[case_id]
        if record.status != "pending":
            raise BadCaseNotPending(case_id, record.status)
        rejected = record.model_copy(update={"status": "rejected"})
        self._cases[case_id] = rejected
        return rejected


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
