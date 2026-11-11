"""Single fail-closed real-time access guard for pinned KB evidence.

The immutable request ``ScopeGrant`` remains the maximum authority.  Current
policy and resource state may only deny a target that the original grant had
already allowed; this service never creates, refreshes, or expands a grant.
Normal active-Release changes are deliberately absent from this control plane.
"""

from __future__ import annotations

from dataclasses import dataclass, fields
from datetime import UTC, datetime
from collections.abc import Callable
from typing import Literal, Protocol, runtime_checkable

from app.domain.knowledge_base.errors import KnowledgeBaseRealtimeAccessDenied
from app.domain.knowledge_base.ports import (
    KnowledgeBaseAdmissionState,
    KnowledgeBaseDocumentAdmissionReader,
    KnowledgeBaseDocumentAdmissionState,
)
from app.domain.query_routing.scope_grant import (
    AuthorizedScopeGrant,
    has_structured_file_lookup_binding,
)
from app.domain.query_routing.hashing import canonical_sha256
from app.domain.query_routing.scope_registry_provider import (
    ScopeRegistryContext,
    ScopeRegistryProvider,
    SourceBindingVersionedScopeRegistryProvider,
)

KnowledgeBaseAccessStage = Literal["backend_read", "evidence_ingress", "delivery"]
_ACCESS_STAGES = frozenset({"backend_read", "evidence_ingress", "delivery"})
_MAX_ACCESS_TARGETS = 1_000
_MAX_ID_LENGTH = 256


def _valid_identifier(value: object, *, max_length: int = _MAX_ID_LENGTH) -> bool:
    return (
        isinstance(value, str)
        and bool(value)
        and value == value.strip()
        and len(value) <= max_length
    )


def _validate_sorted_unique(values: tuple[str, ...], field_name: str) -> None:
    if tuple(sorted(set(values))) != values or any(not _valid_identifier(item) for item in values):
        raise ValueError(f"{field_name} must contain sorted unique identifiers")


@dataclass(frozen=True, slots=True)
class KnowledgeBaseSourceBinding:
    """One exact server-derived source-to-KB binding."""

    source_id: str
    kb_id: str
    document_ids: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        if not _valid_identifier(self.source_id) or not _valid_identifier(
            self.kb_id,
            max_length=64,
        ):
            raise ValueError("knowledge-base source binding identifiers are invalid")
        _validate_sorted_unique(self.document_ids, "source binding document_ids")


@dataclass(frozen=True, slots=True)
class KnowledgeBaseAccessTarget:
    kb_id: str
    document_id: str | None
    source_id: str
    row_policy_refs: tuple[str, ...] = ()
    field_policy_refs: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        if (
            not _valid_identifier(self.kb_id, max_length=64)
            or (
                self.document_id is not None
                and not _valid_identifier(self.document_id, max_length=64)
            )
            or not _valid_identifier(self.source_id)
        ):
            raise ValueError("knowledge-base access target identifiers are invalid")
        _validate_sorted_unique(self.row_policy_refs, "row_policy_refs")
        _validate_sorted_unique(self.field_policy_refs, "field_policy_refs")


@dataclass(frozen=True, slots=True)
class CurrentKnowledgeBaseAuthorizationState:
    """Raw current-policy facts; the guard owns the allow decision.

    Empty ``document_ids`` means the currently authorized KBs are not narrowed
    to an explicit document subset.  A non-empty tuple is a strict allowlist.
    """

    grant_id: str
    actor_id: str
    role: str
    workspace: str
    actor_active: bool
    grant_active: bool
    authorized_goal_types: tuple[str, ...]
    authorized_capability_ids: tuple[str, ...]
    source_knowledge_base_bindings: tuple[KnowledgeBaseSourceBinding, ...]
    knowledge_base_ids: tuple[str, ...]
    document_ids: tuple[str, ...]
    row_policy_refs: tuple[str, ...]
    field_policy_refs: tuple[str, ...]
    auth_session_id: str = "test-auth-session"
    identity_version: str = "identity.v1"
    source_binding_version: str = "binding-v1"

    def __post_init__(self) -> None:
        if type(self.actor_active) is not bool or type(self.grant_active) is not bool:
            raise ValueError("current authorization activity flags must be booleans")
        for value, name in (
            (self.grant_id, "grant_id"),
            (self.actor_id, "actor_id"),
            (self.role, "role"),
            (self.workspace, "workspace"),
            (self.auth_session_id, "auth_session_id"),
            (self.identity_version, "identity_version"),
            (self.source_binding_version, "source_binding_version"),
        ):
            if not _valid_identifier(value):
                raise ValueError(f"{name} is invalid")
        for field_name in (
            "authorized_goal_types",
            "authorized_capability_ids",
            "knowledge_base_ids",
            "document_ids",
            "row_policy_refs",
            "field_policy_refs",
        ):
            _validate_sorted_unique(getattr(self, field_name), field_name)
        binding_keys = tuple(
            (binding.source_id, binding.kb_id, binding.document_ids)
            for binding in self.source_knowledge_base_bindings
            if type(binding) is KnowledgeBaseSourceBinding
        )
        if len(binding_keys) != len(self.source_knowledge_base_bindings) or binding_keys != tuple(
            sorted(set(binding_keys))
        ):
            raise ValueError("source_knowledge_base_bindings must be typed, sorted, and unique")


@dataclass(frozen=True, slots=True)
class KnowledgeBaseAccessApproval:
    """Proof of a bounded check, not a replacement authorization grant."""

    stage: KnowledgeBaseAccessStage
    grant_id: str
    grant_hash: str
    targets: tuple[KnowledgeBaseAccessTarget, ...]
    checked_at: datetime


class CurrentKnowledgeBaseAuthorizationReader(Protocol):
    """Read current actor/RBAC/source/policy state without issuing a grant."""

    def inspect_current_authorization(
        self,
        *,
        grant_id: str,
        actor_id: str,
        role: str,
        workspace: str,
        authorization_revision: int = 0,
        auth_session_id: str | None = None,
        identity_version: str | None = None,
    ) -> CurrentKnowledgeBaseAuthorizationState: ...


class CurrentIdentitySecurityReader(Protocol):
    def get_session(self, session_id: str): ...

    def get_user(self, user_id: str): ...

    def get_primary_department(self, user_id: str): ...


class ScopeRegistryCurrentKnowledgeBaseAuthorizationReader:
    """Re-open the exact auth session plus the current ACL/source catalog."""

    def __init__(
        self,
        *,
        registry_provider: ScopeRegistryProvider,
        identity_reader: CurrentIdentitySecurityReader,
        clock: Callable[[], datetime] | None = None,
        expected_identity_version: str = "identity.v1",
    ) -> None:
        self._registry_provider = registry_provider
        self._identity_reader = identity_reader
        self._clock = clock or (lambda: datetime.now(UTC))
        self._expected_identity_version = expected_identity_version

    def inspect_current_authorization(
        self,
        *,
        grant_id: str,
        actor_id: str,
        role: str,
        workspace: str,
        authorization_revision: int = 0,
        auth_session_id: str | None = None,
        identity_version: str | None = None,
    ) -> CurrentKnowledgeBaseAuthorizationState:
        if not auth_session_id or not identity_version:
            raise ValueError("exact identity session is required")
        checked_at = self._clock()
        if checked_at.tzinfo is None or checked_at.utcoffset() is None:
            raise ValueError("identity security clock must be timezone-aware")
        session = self._identity_reader.get_session(auth_session_id)
        user = self._identity_reader.get_user(actor_id)
        identity_active = bool(
            session is not None
            and user is not None
            and getattr(session, "session_id", None) == auth_session_id
            and getattr(session, "user_id", None) == actor_id
            and getattr(session, "revoked_at", None) is None
            and getattr(session, "expires_at", checked_at) > checked_at
            and getattr(user, "user_id", None) == actor_id
            and getattr(user, "is_active", False) is True
            and identity_version == self._expected_identity_version
        )
        read_primary_department = getattr(
            self._identity_reader,
            "get_primary_department",
            None,
        )
        primary_department = (
            read_primary_department(actor_id) if callable(read_primary_department) else None
        )
        context = ScopeRegistryContext(
            actor_id=actor_id,
            role=role,
            workspace_preference=workspace,
            authorization_revision=authorization_revision,
            auth_session_id=auth_session_id,
            identity_version=identity_version,
            primary_department_id=(
                getattr(primary_department, "department_id", None) if identity_active else None
            ),
        )
        registry = self._registry_provider.snapshot(context)
        source_binding_version = (
            self._registry_provider.source_binding_version(registry)
            if isinstance(
                self._registry_provider,
                SourceBindingVersionedScopeRegistryProvider,
            )
            else "source-binding.sha256:"
            + canonical_sha256(
                {
                    "sources": [item.model_dump(mode="json") for item in registry.sources],
                    "entities": [item.model_dump(mode="json") for item in registry.entities],
                }
            )
        )
        policy = registry.role_policy(role)
        capabilities = tuple(sorted(policy.capabilities)) if policy is not None else ()
        knowledge_sources = registry.enabled_sources("knowledge")
        if any(
            source.document_ids and len(source.knowledge_base_ids) != 1
            for source in knowledge_sources
        ):
            raise ValueError("document-scoped source must bind exactly one knowledge base")
        bindings = tuple(
            sorted(
                (
                    KnowledgeBaseSourceBinding(
                        source_id=source.source_id,
                        kb_id=kb_id,
                        document_ids=tuple(sorted(source.document_ids)),
                    )
                    for source in knowledge_sources
                    for kb_id in source.knowledge_base_ids
                ),
                key=lambda item: (item.source_id, item.kb_id, item.document_ids),
            )
        )
        knowledge_base_ids = tuple(sorted({item.kb_id for item in bindings}))
        document_ids = tuple(
            sorted(
                {document_id for source in knowledge_sources for document_id in source.document_ids}
            )
        )
        policy_active = policy is not None and "knowledge_search" in capabilities
        authorized_goals = {"knowledge.question_answer"} if policy_active else set()
        if policy_active and "business_lookup" in capabilities:
            authorized_goals.add("business.order.lookup")
        return CurrentKnowledgeBaseAuthorizationState(
            grant_id=grant_id,
            actor_id=actor_id,
            role=role,
            workspace=workspace,
            actor_active=identity_active,
            grant_active=identity_active and policy_active,
            authorized_goal_types=tuple(sorted(authorized_goals)),
            authorized_capability_ids=capabilities,
            source_knowledge_base_bindings=bindings,
            knowledge_base_ids=knowledge_base_ids,
            document_ids=document_ids,
            row_policy_refs=(tuple(sorted(policy.row_policy_refs)) if policy is not None else ()),
            field_policy_refs=(
                tuple(sorted(policy.field_policy_refs)) if policy is not None else ()
            ),
            auth_session_id=auth_session_id,
            identity_version=identity_version,
            source_binding_version=source_binding_version,
        )


@runtime_checkable
class KnowledgeBaseAccessGuard(Protocol):
    """The only cross-layer protocol for all three real-time safety checks."""

    def require_access(
        self,
        *,
        stage: KnowledgeBaseAccessStage,
        grant: AuthorizedScopeGrant,
        actor_id: str,
        auth_session_id: str | None = None,
        identity_version: str | None = None,
        targets: tuple[KnowledgeBaseAccessTarget, ...],
        source_bindings: tuple[KnowledgeBaseSourceBinding, ...],
        checked_at: datetime,
    ) -> KnowledgeBaseAccessApproval: ...


class DefaultKnowledgeBaseAccessGuard:
    """Revalidate current policy and KB/document kill switches fail closed."""

    def __init__(
        self,
        *,
        authorization_reader: CurrentKnowledgeBaseAuthorizationReader,
        document_state_reader: KnowledgeBaseDocumentAdmissionReader,
        require_identity_session: bool = False,
    ) -> None:
        self._authorization_reader = authorization_reader
        self._document_state_reader = document_state_reader
        self._require_identity_session = bool(require_identity_session)

    def require_access(
        self,
        *,
        stage: KnowledgeBaseAccessStage,
        grant: AuthorizedScopeGrant,
        actor_id: str,
        auth_session_id: str | None = None,
        identity_version: str | None = None,
        targets: tuple[KnowledgeBaseAccessTarget, ...],
        source_bindings: tuple[KnowledgeBaseSourceBinding, ...],
        checked_at: datetime,
    ) -> KnowledgeBaseAccessApproval:
        self._validate_context(
            stage=stage,
            grant=grant,
            actor_id=actor_id,
            auth_session_id=auth_session_id,
            identity_version=identity_version,
            targets=targets,
            source_bindings=source_bindings,
            checked_at=checked_at,
        )
        current = self._read_current_authorization(
            grant=grant,
            actor_id=actor_id,
            auth_session_id=auth_session_id,
            identity_version=identity_version,
        )
        self._validate_current_authorization(
            current=current,
            grant=grant,
            targets=targets,
            auth_session_id=auth_session_id,
            identity_version=identity_version,
        )
        for target in targets:
            if target.document_id is None:
                kb_state = self._read_knowledge_base_state(target)
                self._validate_knowledge_base_state(state=kb_state, target=target)
            else:
                state = self._read_document_state(target)
                self._validate_document_state(state=state, target=target)
        return KnowledgeBaseAccessApproval(
            stage=stage,
            grant_id=grant.grant_id,
            grant_hash=grant.grant_hash,
            targets=targets,
            checked_at=checked_at,
        )

    def _validate_context(
        self,
        *,
        stage: object,
        grant: object,
        actor_id: object,
        auth_session_id: object,
        identity_version: object,
        targets: object,
        source_bindings: object,
        checked_at: object,
    ) -> None:
        if (
            not isinstance(stage, str)
            or stage not in _ACCESS_STAGES
            or not isinstance(grant, AuthorizedScopeGrant)
            or not _valid_identifier(actor_id)
            or actor_id != grant.actor_id
            or (
                self._require_identity_session
                and (
                    not _valid_identifier(auth_session_id)
                    or not _valid_identifier(identity_version)
                )
            )
            or not isinstance(checked_at, datetime)
            or checked_at.tzinfo is None
            or checked_at.utcoffset() is None
            or not isinstance(targets, tuple)
            or not targets
            or len(targets) > _MAX_ACCESS_TARGETS
            or any(type(target) is not KnowledgeBaseAccessTarget for target in targets)
            or not isinstance(source_bindings, tuple)
            or not source_bindings
            or len(source_bindings) > 64
            or any(type(binding) is not KnowledgeBaseSourceBinding for binding in source_bindings)
        ):
            raise KnowledgeBaseRealtimeAccessDenied("KNOWLEDGE_BASE_ACCESS_CONTEXT_INVALID")
        target_keys = tuple(self._target_sort_key(target) for target in targets)
        if target_keys != tuple(sorted(set(target_keys))):
            raise KnowledgeBaseRealtimeAccessDenied("KNOWLEDGE_BASE_ACCESS_CONTEXT_INVALID")
        binding_keys = tuple(
            (binding.source_id, binding.kb_id, binding.document_ids) for binding in source_bindings
        )
        if binding_keys != tuple(sorted(set(binding_keys))):
            raise KnowledgeBaseRealtimeAccessDenied("KNOWLEDGE_BASE_ACCESS_CONTEXT_INVALID")
        if checked_at >= grant.expires_at:
            raise KnowledgeBaseRealtimeAccessDenied("KNOWLEDGE_BASE_SCOPE_EXPIRED")
        if (
            grant.scope_outcome not in {"full", "partial"}
            or (
                "knowledge.question_answer" not in grant.authorized_goal_types
                and not has_structured_file_lookup_binding(grant)
            )
            or "knowledge_search" not in grant.authorized_capability_ids
            or not grant.authorized_source_ids
        ):
            raise KnowledgeBaseRealtimeAccessDenied("KNOWLEDGE_BASE_ACCESS_REVOKED")
        for binding in source_bindings:
            if (
                binding.source_id not in grant.authorized_source_ids
                or binding.kb_id not in grant.knowledge_base_ids
            ):
                raise KnowledgeBaseRealtimeAccessDenied("KNOWLEDGE_BASE_ACCESS_CONTEXT_INVALID")
        allowed_bindings = {
            (binding.source_id, binding.kb_id): binding for binding in source_bindings
        }
        for target in targets:
            binding = allowed_bindings.get((target.source_id, target.kb_id))
            if (
                target.kb_id not in grant.knowledge_base_ids
                or target.source_id not in grant.authorized_source_ids
                or binding is None
                or (
                    binding.document_ids
                    and (
                        target.document_id is None or target.document_id not in binding.document_ids
                    )
                )
                or target.row_policy_refs != grant.row_policy_refs
                or target.field_policy_refs != grant.field_policy_refs
                or (
                    grant.document_ids
                    and (target.document_id is None or target.document_id not in grant.document_ids)
                )
            ):
                raise KnowledgeBaseRealtimeAccessDenied("KNOWLEDGE_BASE_ACCESS_CONTEXT_INVALID")

    @staticmethod
    def _target_sort_key(
        target: KnowledgeBaseAccessTarget,
    ) -> tuple[str, str, str, tuple[str, ...], tuple[str, ...]]:
        return (
            target.kb_id,
            target.document_id or "",
            target.source_id,
            target.row_policy_refs,
            target.field_policy_refs,
        )

    def _read_current_authorization(
        self,
        *,
        grant: AuthorizedScopeGrant,
        actor_id: str,
        auth_session_id: str | None,
        identity_version: str | None,
    ) -> CurrentKnowledgeBaseAuthorizationState:
        try:
            kwargs = dict(
                grant_id=grant.grant_id,
                actor_id=actor_id,
                role=grant.role,
                workspace=grant.workspace,
                authorization_revision=grant.authorization_revision,
                auth_session_id=auth_session_id,
                identity_version=identity_version,
            )
            state = self._authorization_reader.inspect_current_authorization(**kwargs)
        except Exception:
            raise KnowledgeBaseRealtimeAccessDenied(
                "KNOWLEDGE_BASE_SECURITY_STATE_UNAVAILABLE"
            ) from None
        if type(state) is not CurrentKnowledgeBaseAuthorizationState:
            raise KnowledgeBaseRealtimeAccessDenied("KNOWLEDGE_BASE_SECURITY_STATE_INVALID")
        return state

    @staticmethod
    def _validate_current_authorization(
        *,
        current: CurrentKnowledgeBaseAuthorizationState,
        grant: AuthorizedScopeGrant,
        targets: tuple[KnowledgeBaseAccessTarget, ...],
        auth_session_id: str | None,
        identity_version: str | None,
    ) -> None:
        if (
            current.grant_id != grant.grant_id
            or current.actor_id != grant.actor_id
            or current.role != grant.role
            or current.workspace != grant.workspace
            or (auth_session_id is not None and current.auth_session_id != auth_session_id)
            or (identity_version is not None and current.identity_version != identity_version)
        ):
            raise KnowledgeBaseRealtimeAccessDenied("KNOWLEDGE_BASE_SECURITY_STATE_INVALID")
        if current.source_binding_version != grant.source_binding_version:
            raise KnowledgeBaseRealtimeAccessDenied("KNOWLEDGE_BASE_ACCESS_REVOKED")
        structured_lookup = has_structured_file_lookup_binding(grant)
        required_goal = (
            "business.order.lookup" if structured_lookup else "knowledge.question_answer"
        )
        if (
            not current.actor_active
            or not current.grant_active
            or required_goal not in current.authorized_goal_types
            or "knowledge_search" not in current.authorized_capability_ids
            or (structured_lookup and "business_lookup" not in current.authorized_capability_ids)
        ):
            raise KnowledgeBaseRealtimeAccessDenied("KNOWLEDGE_BASE_ACCESS_REVOKED")
        for target in targets:
            current_bindings = {
                (binding.source_id, binding.kb_id): binding
                for binding in current.source_knowledge_base_bindings
            }
            binding = current_bindings.get((target.source_id, target.kb_id))
            if (
                target.kb_id not in current.knowledge_base_ids
                or binding is None
                or not set(target.row_policy_refs).issubset(current.row_policy_refs)
                or not set(target.field_policy_refs).issubset(current.field_policy_refs)
                or (
                    binding is not None
                    and binding.document_ids
                    and (
                        target.document_id is None or target.document_id not in binding.document_ids
                    )
                )
            ):
                raise KnowledgeBaseRealtimeAccessDenied("KNOWLEDGE_BASE_ACCESS_REVOKED")

    def _read_knowledge_base_state(
        self,
        target: KnowledgeBaseAccessTarget,
    ) -> KnowledgeBaseAdmissionState:
        try:
            state = self._document_state_reader.inspect_knowledge_base_admission_state(target.kb_id)
        except Exception:
            raise KnowledgeBaseRealtimeAccessDenied(
                "KNOWLEDGE_BASE_SECURITY_STATE_UNAVAILABLE"
            ) from None
        if type(state) is not KnowledgeBaseAdmissionState:
            raise KnowledgeBaseRealtimeAccessDenied("KNOWLEDGE_BASE_SECURITY_STATE_INVALID")
        return state

    def _read_document_state(
        self,
        target: KnowledgeBaseAccessTarget,
    ) -> KnowledgeBaseDocumentAdmissionState:
        if target.document_id is None:
            raise KnowledgeBaseRealtimeAccessDenied("KNOWLEDGE_BASE_ACCESS_CONTEXT_INVALID")
        try:
            state = self._document_state_reader.inspect_document_admission_state(
                target.kb_id,
                target.document_id,
            )
        except Exception:
            raise KnowledgeBaseRealtimeAccessDenied(
                "KNOWLEDGE_BASE_SECURITY_STATE_UNAVAILABLE"
            ) from None
        if type(state) is not KnowledgeBaseDocumentAdmissionState:
            raise KnowledgeBaseRealtimeAccessDenied("KNOWLEDGE_BASE_SECURITY_STATE_INVALID")
        return state

    @staticmethod
    def _validate_knowledge_base_state(
        *,
        state: KnowledgeBaseAdmissionState,
        target: KnowledgeBaseAccessTarget,
    ) -> None:
        if state.kb_id != target.kb_id:
            raise KnowledgeBaseRealtimeAccessDenied("KNOWLEDGE_BASE_SECURITY_STATE_INVALID")
        if (
            state.kb_status != "active"
            or state.migration_state not in {"legacy", "release_v1"}
            or state.kb_emergency_disabled
        ):
            raise KnowledgeBaseRealtimeAccessDenied("KNOWLEDGE_BASE_RESOURCE_UNAVAILABLE")

    @staticmethod
    def _validate_document_state(
        *,
        state: KnowledgeBaseDocumentAdmissionState,
        target: KnowledgeBaseAccessTarget,
    ) -> None:
        if state.kb_id != target.kb_id or state.document_id != target.document_id:
            raise KnowledgeBaseRealtimeAccessDenied("KNOWLEDGE_BASE_SECURITY_STATE_INVALID")
        if (
            state.kb_status != "active"
            or state.migration_state not in {"legacy", "release_v1"}
            or state.kb_emergency_disabled
            or state.document_status != "active"
            or state.document_emergency_disabled
        ):
            raise KnowledgeBaseRealtimeAccessDenied("KNOWLEDGE_BASE_RESOURCE_UNAVAILABLE")


class LateBoundKnowledgeBaseAccessGuard:
    """Container-only one-time binding seam that fails closed before wiring."""

    def __init__(self) -> None:
        self._delegate: KnowledgeBaseAccessGuard | None = None

    def bind(self, delegate: KnowledgeBaseAccessGuard) -> None:
        if self._delegate is not None or delegate is self:
            raise RuntimeError("knowledge-base access guard is already bound")
        self._delegate = delegate

    def require_access(self, **kwargs) -> KnowledgeBaseAccessApproval:
        delegate = self._delegate
        if delegate is None:
            raise KnowledgeBaseRealtimeAccessDenied("KNOWLEDGE_BASE_SECURITY_STATE_UNAVAILABLE")
        return delegate.require_access(**kwargs)


# Guard against accidental schema drift when this file is refactored: the
# current-policy DTO deliberately contains no release/version/backend fields.
assert {field.name for field in fields(CurrentKnowledgeBaseAuthorizationState)}.isdisjoint(
    {"active_release_id", "release_id", "backend_ref", "collection_name"}
)
