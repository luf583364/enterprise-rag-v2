"""Batch 5 mode-aware Resource Authorization decoration for ScopeGrant."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Literal

from app.domain.identity.ports import ResourceAuthorizationStorePort
from app.domain.identity.resource_authorization import ResourceAuthorizationComparison
from app.domain.query_routing.query_envelope import QueryEnvelope
from app.domain.query_routing.scope_grant import AuthorizedScopeGrant

RuntimeAuthorizationMode = Literal["legacy", "shadow", "enforce"]


class RuntimeResourceAuthorizationUnavailable(RuntimeError):
    """V2 could not provide a safe production authorization decision."""


@dataclass(frozen=True, slots=True)
class RuntimeAuthorizationDecoration:
    grant: AuthorizedScopeGrant
    shadow_comparison: ResourceAuthorizationComparison | None = None
    shadow_error: str | None = None


class ResourceAuthorizationRuntimeService:
    """Attach Batch 5 metadata while leaving the existing ScopeGrant carrier intact."""

    def __init__(
        self,
        *,
        mode: RuntimeAuthorizationMode,
        authorization_store: ResourceAuthorizationStorePort | None = None,
        authorization_context_reader=None,
    ) -> None:
        self._mode = mode
        self._store = authorization_store
        self._formal = authorization_context_reader
        if mode != "legacy" and (
            authorization_store is None or authorization_context_reader is None
        ):
            raise ValueError("V2 runtime mode requires resource authorization dependencies")

    @property
    def mode(self) -> RuntimeAuthorizationMode:
        return self._mode

    def decorate(
        self,
        *,
        envelope: QueryEnvelope,
        grant: AuthorizedScopeGrant,
        issued_at: datetime,
    ) -> RuntimeAuthorizationDecoration:
        base = grant.model_copy(
            update={
                "authorization_mode": self._mode,
                "authorization_revision": envelope.actor_context.authorization_revision,
            }
        )
        if self._mode == "legacy":
            return RuntimeAuthorizationDecoration(grant=base)
        if self._mode == "shadow":
            try:
                assert self._store is not None and self._formal is not None
                formal = self._formal.resolve_user_authorization(envelope.actor_context.actor_id)
                # Shadow keeps the V1 resource set authoritative, but the
                # downstream governed executor still needs the independently
                # verified functional permission carried in this exact grant.
                # This flag cannot add a KB, source, document, goal, or tool.
                base = base.model_copy(
                    update={
                        "knowledge_query_capability_granted": (
                            "knowledge.query.execute" in formal.capability_keys
                        )
                    }
                )
                comparison = self._store.compare_v1_and_v2(actor_id=envelope.actor_context.actor_id)
            except Exception as exc:  # Shadow must not alter the V1 outcome.
                return RuntimeAuthorizationDecoration(grant=base, shadow_error=type(exc).__name__)
            return RuntimeAuthorizationDecoration(grant=base, shadow_comparison=comparison)

        try:
            assert self._store is not None and self._formal is not None
            result = self._store.resolve(actor_id=envelope.actor_context.actor_id)
            formal = self._formal.resolve_user_authorization(envelope.actor_context.actor_id)
        except Exception as exc:
            raise RuntimeResourceAuthorizationUnavailable("SECURITY_STATE_UNAVAILABLE") from exc
        if result.authorization_revision != envelope.actor_context.authorization_revision:
            raise RuntimeResourceAuthorizationUnavailable("AUTHORIZATION_REVISION_CHANGED")
        if result.actor_id != envelope.actor_context.actor_id:
            raise RuntimeResourceAuthorizationUnavailable("AUTHORIZATION_ACTOR_MISMATCH")
        if (
            getattr(formal, "authorization_revision", result.authorization_revision)
            != result.authorization_revision
        ):
            raise RuntimeResourceAuthorizationUnavailable("AUTHORIZATION_REVISION_CHANGED")
        has_knowledge_query = "knowledge.query.execute" in formal.capability_keys
        # Functional permissions are independent. A database-only lookup,
        # conversation, or privately owned attachment does not use the KB
        # query capability. The registry already removes unauthorized KB
        # sources; this final check protects only grants that actually execute
        # knowledge_search (including record lookup over published files).
        if not has_knowledge_query and "knowledge_search" in base.authorized_capability_ids:
            return RuntimeAuthorizationDecoration(
                grant=_deny_knowledge_scope(base, "KNOWLEDGE_QUERY_CAPABILITY_DENIED")
            )
        revalidate_at = result.authorization_revalidate_at
        if revalidate_at is not None and revalidate_at > base.expires_at:
            revalidate_at = base.expires_at
        source_kinds = tuple(
            sorted(
                {
                    source.source_kind.value
                    for resource in result.authorized_resources
                    for source in resource.sources
                }
            )
        )
        resource_types = tuple(
            sorted({resource.resource_type.value for resource in result.authorized_resources})
        )
        resource_actions = tuple(
            sorted(
                {
                    action.value
                    for resource in result.authorized_resources
                    for action in resource.actions
                }
            )
        )
        return RuntimeAuthorizationDecoration(
            grant=base.model_copy(
                update={
                    "knowledge_query_capability_granted": has_knowledge_query,
                    "authorization_source_kinds": source_kinds,
                    "authorized_resource_types": resource_types,
                    "authorized_resource_actions": resource_actions,
                    "authorization_revalidate_at": revalidate_at,
                }
            )
        )


def _deny_knowledge_scope(grant: AuthorizedScopeGrant, code: str) -> AuthorizedScopeGrant:
    """Return a fail-closed ScopeGrant without inventing a legacy fallback."""

    return grant.model_copy(
        update={
            "authorized_goal_types": (),
            "authorized_capability_ids": (),
            "authorized_source_ids": (),
            "authorized_entity_ids": (),
            "knowledge_base_ids": (),
            "document_ids": (),
            "attachment_refs": (),
            "row_policy_refs": (),
            "field_policy_refs": (),
            "scope_outcome": "denied",
            "limitation_codes": (),
            "denied_reason_codes": (code,),
            "knowledge_query_capability_granted": False,
            "authorization_source_kinds": (),
            "authorized_resource_types": (),
            "authorized_resource_actions": (),
        }
    )
