from __future__ import annotations

import inspect
from datetime import UTC, datetime, timedelta

import pytest

from app.application.knowledge_base.knowledge_base_release_builder import (
    KnowledgeBaseReleaseBuilder,
)
from app.domain.knowledge_base.releases import (
    KnowledgeBaseRelease,
    KnowledgeBaseReleaseCandidate,
    KnowledgeBaseWorkflowAuthorizationBinding,
    KnowledgeBaseWorkflowExpectedState,
)


NOW = datetime(2026, 8, 16, 8, tzinfo=UTC)
AUTHORIZATION = KnowledgeBaseWorkflowAuthorizationBinding(
    actor_id="admin-1",
    kb_id="kb-1",
    action="build_release",
    credential_kind="auth_session",
    auth_session_id="session-1",
)
EXPECTED_STATE = KnowledgeBaseWorkflowExpectedState(active_release_id=None, row_version=0)


class _Store:
    def __init__(self, *, next_number: int = 12) -> None:
        self.added: list[KnowledgeBaseReleaseCandidate] = []
        self.active_release_id = "release-active-old"
        self.row_version = 7
        self.next_number = next_number

    def add_release_candidate(
        self,
        kb_id: str,
        candidate: KnowledgeBaseReleaseCandidate,
        *,
        authorization: KnowledgeBaseWorkflowAuthorizationBinding,
        expected_state: KnowledgeBaseWorkflowExpectedState,
    ) -> KnowledgeBaseRelease:
        assert kb_id == candidate.kb_id
        assert authorization == AUTHORIZATION
        assert expected_state == EXPECTED_STATE
        self.added.append(candidate)
        return candidate.numbered(self.next_number)


class _Validator:
    def __init__(self, failure_code: str | None = None) -> None:
        self.failure_code = failure_code
        self.calls: list[KnowledgeBaseRelease] = []

    def validate(self, release: KnowledgeBaseRelease) -> object:
        self.calls.append(release)
        if self.failure_code is not None:
            raise ValueError(self.failure_code)
        return object()


def _build_kwargs() -> dict[str, object]:
    return {
        "kb_id": "kb-1",
        "content_version_id": "content-2",
        "document_index_version_id": "document-index-2",
        "table_fact_index_version_id": "table-index-2",
        "profile_version_id": "profile-1",
        "profile_index_version_id": "profile-index-2",
        "authorization": AUTHORIZATION,
        "expected_state": EXPECTED_STATE,
    }


def _builder(
    store: _Store,
    validator: _Validator,
    *,
    times: tuple[datetime, ...] = (NOW, NOW + timedelta(minutes=20)),
) -> KnowledgeBaseReleaseBuilder:
    clock = iter(times)
    return KnowledgeBaseReleaseBuilder(
        store=store,
        validator=validator,
        now=lambda: next(clock),
        id_factory=lambda prefix: f"{prefix}-server",
    )


def test_builder_persists_ready_candidate_without_moving_active_pointer() -> None:
    store = _Store(next_number=12)
    validator = _Validator()

    result = _builder(store, validator).build(**_build_kwargs())

    assert result.status == "ready"
    assert result.release_id == "release-server"
    assert result.release_number == 12
    assert result.ready_at == NOW + timedelta(minutes=20)
    assert result.retain_until == NOW + timedelta(hours=4, days=360)
    assert len(store.added) == 1
    assert validator.calls[0].release_number == 1
    assert store.active_release_id == "release-active-old"
    assert store.row_version == 7


def test_validation_failure_persists_only_sanitized_failed_candidate() -> None:
    store = _Store()
    result = _builder(store, _Validator("secret=/customer/path")).build(**_build_kwargs())

    assert result.status == "failed"
    assert result.failure_code == "KNOWLEDGE_BASE_RELEASE_VALIDATION_FAILED"
    assert result.ready_at is None
    assert "secret" not in result.model_dump_json()
    assert "/customer/path" not in result.model_dump_json()
    assert store.active_release_id == "release-active-old"


def test_validator_runtime_deadline_persists_failed_candidate() -> None:
    store = _Store()
    validator = _Validator()
    result = _builder(
        store,
        validator,
        times=(NOW, NOW + timedelta(hours=4, seconds=1)),
    ).build(**_build_kwargs())

    assert result.status == "failed"
    assert result.failure_code == "KNOWLEDGE_BASE_RELEASE_BUILD_DEADLINE_EXCEEDED"
    assert len(validator.calls) == 1
    assert store.active_release_id == "release-active-old"


def test_builder_rejects_naive_server_clock_without_persisting() -> None:
    store = _Store()
    with pytest.raises(ValueError, match="timezone-aware"):
        _builder(
            store,
            _Validator(),
            times=(datetime(2026, 8, 16, 8),),
        ).build(**_build_kwargs())
    assert store.added == []


def test_build_surface_has_no_client_controlled_identity_number_or_time() -> None:
    parameters = inspect.signature(KnowledgeBaseReleaseBuilder.build).parameters
    assert "release_id" not in parameters
    assert "release_number" not in parameters
    assert "started_at" not in parameters
    assert "retain_until" not in parameters
