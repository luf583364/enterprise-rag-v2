"""Create immutable KB Release candidates without activating them."""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime, timedelta
from typing import Protocol

from app.domain.knowledge_base.releases import (
    KnowledgeBaseRelease,
    KnowledgeBaseReleaseCandidate,
    KnowledgeBaseWorkflowAuthorizationBinding,
    KnowledgeBaseWorkflowExpectedState,
)


_BUILD_DEADLINE = timedelta(hours=4)
_RELEASE_RETENTION = timedelta(days=360)


class ReleaseCandidateStore(Protocol):
    def add_release_candidate(
        self,
        kb_id: str,
        candidate: KnowledgeBaseReleaseCandidate,
        *,
        authorization: KnowledgeBaseWorkflowAuthorizationBinding,
        expected_state: KnowledgeBaseWorkflowExpectedState,
    ) -> KnowledgeBaseRelease: ...


class ReleaseCandidateValidator(Protocol):
    def validate(self, release: KnowledgeBaseRelease) -> object: ...


class KnowledgeBaseReleaseBuilder:
    """Build from logical refs; the atomic store owns identity authority and numbering."""

    def __init__(
        self,
        *,
        store: ReleaseCandidateStore,
        validator: ReleaseCandidateValidator,
        now: Callable[[], datetime],
        id_factory: Callable[[str], str],
    ) -> None:
        self._store = store
        self._validator = validator
        self._now = now
        self._id_factory = id_factory

    def build(
        self,
        *,
        kb_id: str,
        content_version_id: str,
        document_index_version_id: str,
        table_fact_index_version_id: str,
        profile_version_id: str,
        profile_index_version_id: str,
        authorization: KnowledgeBaseWorkflowAuthorizationBinding,
        expected_state: KnowledgeBaseWorkflowExpectedState,
    ) -> KnowledgeBaseRelease:
        started_at = self._aware_now()
        release_id = self._id_factory("release")
        retain_until = started_at + _BUILD_DEADLINE + _RELEASE_RETENTION
        validation_candidate = self._candidate(
            release_id=release_id,
            kb_id=kb_id,
            content_version_id=content_version_id,
            document_index_version_id=document_index_version_id,
            table_fact_index_version_id=table_fact_index_version_id,
            profile_version_id=profile_version_id,
            profile_index_version_id=profile_index_version_id,
            created_at=started_at,
            ready_at=started_at,
            retain_until=retain_until,
        )
        try:
            # This provisional number is never persisted. Validation concerns the
            # immutable logical bindings; SQLite allocates the authority number.
            self._validator.validate(validation_candidate.numbered(1))
        except Exception:
            return self._persist_failed(
                candidate=validation_candidate,
                authorization=authorization,
                expected_state=expected_state,
                failure_code="KNOWLEDGE_BASE_RELEASE_VALIDATION_FAILED",
            )

        finalized_at = self._aware_now()
        if finalized_at < started_at:
            raise ValueError("release build clock cannot precede started_at")
        if finalized_at - started_at > _BUILD_DEADLINE:
            return self._persist_failed(
                candidate=validation_candidate,
                authorization=authorization,
                expected_state=expected_state,
                failure_code="KNOWLEDGE_BASE_RELEASE_BUILD_DEADLINE_EXCEEDED",
            )
        candidate = validation_candidate.model_copy(update={"ready_at": finalized_at})
        return self._store.add_release_candidate(
            kb_id,
            candidate,
            authorization=authorization,
            expected_state=expected_state,
        )

    def _persist_failed(
        self,
        *,
        candidate: KnowledgeBaseReleaseCandidate,
        authorization: KnowledgeBaseWorkflowAuthorizationBinding,
        expected_state: KnowledgeBaseWorkflowExpectedState,
        failure_code: str,
    ) -> KnowledgeBaseRelease:
        failed = candidate.model_copy(
            update={
                "status": "failed",
                "ready_at": None,
                "failure_code": failure_code,
            }
        )
        return self._store.add_release_candidate(
            candidate.kb_id,
            failed,
            authorization=authorization,
            expected_state=expected_state,
        )

    def _aware_now(self) -> datetime:
        value = self._now()
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("release build clock must be timezone-aware")
        return value

    @staticmethod
    def _candidate(
        *,
        release_id: str,
        kb_id: str,
        content_version_id: str,
        document_index_version_id: str,
        table_fact_index_version_id: str,
        profile_version_id: str,
        profile_index_version_id: str,
        created_at: datetime,
        ready_at: datetime,
        retain_until: datetime,
    ) -> KnowledgeBaseReleaseCandidate:
        return KnowledgeBaseReleaseCandidate(
            release_id=release_id,
            kb_id=kb_id,
            status="ready",
            content_version_id=content_version_id,
            document_index_version_id=document_index_version_id,
            table_fact_index_version_id=table_fact_index_version_id,
            profile_version_id=profile_version_id,
            profile_index_version_id=profile_index_version_id,
            created_at=created_at,
            ready_at=ready_at,
            retain_until=retain_until,
        )
