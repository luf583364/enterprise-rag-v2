"""Application boundary for atomic KB Release activation and rollback."""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime, timedelta, timezone
from typing import Protocol

from pydantic import Field, model_validator

from app.domain.knowledge_base.errors import (
    KnowledgeBaseActivationAuthorizationDenied,
    KnowledgeBaseActivationValidationError,
)
from app.domain.knowledge_base.ports import KnowledgeBaseReleaseStore
from app.domain.knowledge_base.releases import (
    KnowledgeBaseActivationEvent,
    KnowledgeBaseRelease,
    KnowledgeBaseReleaseAuthorizationBinding,
    ReleaseCredentialKind,
    ReleaseSwitchAction,
)
from app.domain.query_routing.query_envelope import ContractId, ContractModel, NonEmptyStr


_RETENTION = timedelta(days=360)


class KnowledgeBaseReleaseActivationRequest(ContractModel):
    activation_event_id: ContractId
    kb_id: NonEmptyStr = Field(max_length=64)
    release_id: ContractId
    expected_active_release_id: ContractId | None = None
    expected_row_version: int = Field(ge=0)
    actor_id: ContractId
    reason: NonEmptyStr = Field(max_length=512)
    credential_kind: ReleaseCredentialKind = Field(default="auth_session", exclude=True)
    auth_session_id: ContractId | None = Field(default=None, exclude=True)

    @model_validator(mode="after")
    def _target_changes_pointer(self) -> "KnowledgeBaseReleaseActivationRequest":
        if self.expected_active_release_id == self.release_id:
            raise ValueError("activation must change the active release")
        return self


class ReleaseActivationValidator(Protocol):
    def validate(self, release: KnowledgeBaseRelease) -> object: ...


class KnowledgeBaseReleaseAuthorizer(Protocol):
    """Trusted principal/RBAC boundary; implementations fail closed by raising."""

    def assert_can_switch(
        self,
        *,
        kb_id: str,
        actor_id: str,
        action: ReleaseSwitchAction,
        credential_kind: ReleaseCredentialKind,
        auth_session_id: str | None,
    ) -> KnowledgeBaseReleaseAuthorizationBinding: ...


class KnowledgeBaseReleaseService:
    """Validate immutable artifacts, then delegate the only state change to CAS."""

    def __init__(
        self,
        *,
        store: KnowledgeBaseReleaseStore,
        validator: ReleaseActivationValidator,
        authorizer: KnowledgeBaseReleaseAuthorizer,
        clock: Callable[[], datetime] = lambda: datetime.now(timezone.utc),
    ) -> None:
        self._store = store
        self._validator = validator
        self._authorizer = authorizer
        self._clock = clock

    def activate(
        self, request: KnowledgeBaseReleaseActivationRequest
    ) -> KnowledgeBaseActivationEvent:
        return self._switch(request, action="activate")

    def rollback(
        self, request: KnowledgeBaseReleaseActivationRequest
    ) -> KnowledgeBaseActivationEvent:
        return self._switch(request, action="rollback")

    def _switch(
        self,
        request: KnowledgeBaseReleaseActivationRequest,
        *,
        action: ReleaseSwitchAction,
    ) -> KnowledgeBaseActivationEvent:
        try:
            authorization = self._authorizer.assert_can_switch(
                kb_id=request.kb_id,
                actor_id=request.actor_id,
                action=action,
                credential_kind=request.credential_kind,
                auth_session_id=request.auth_session_id,
            )
        except KnowledgeBaseActivationAuthorizationDenied:
            raise
        except Exception as exc:
            raise KnowledgeBaseActivationAuthorizationDenied() from exc
        if (
            not isinstance(authorization, KnowledgeBaseReleaseAuthorizationBinding)
            or authorization.actor_id != request.actor_id
            or authorization.action != action
            or authorization.credential_kind != request.credential_kind
            or authorization.auth_session_id != request.auth_session_id
        ):
            raise KnowledgeBaseActivationAuthorizationDenied()
        if action == "rollback" and request.expected_active_release_id is None:
            raise KnowledgeBaseActivationValidationError(
                "KNOWLEDGE_BASE_ROLLBACK_REQUIRES_ACTIVE_RELEASE"
            )
        release = self._store.get_release(request.kb_id, request.release_id)
        if not isinstance(release, KnowledgeBaseRelease):
            raise KnowledgeBaseActivationValidationError("KNOWLEDGE_BASE_RELEASE_NOT_FOUND")
        # Re-open all immutable physical artifacts before taking SQLite's write lock.
        # The CAS transaction independently re-reads every persisted binding and all
        # mutable KB/document safety state, so this preflight cannot authorize stale DB state.
        self._validator.validate(release)
        occurred_at = self._clock()
        event = KnowledgeBaseActivationEvent(
            activation_event_id=request.activation_event_id,
            kb_id=request.kb_id,
            action=action,
            previous_release_id=request.expected_active_release_id,
            release_id=request.release_id,
            expected_row_version=request.expected_row_version,
            resulting_row_version=request.expected_row_version + 1,
            actor_id=request.actor_id,
            reason=request.reason,
            occurred_at=occurred_at,
            retain_until=occurred_at + _RETENTION,
        )
        return self._store.activate_release_cas(
            request.kb_id,
            event,
            expected_active_release_id=request.expected_active_release_id,
            authorization=authorization,
        )
