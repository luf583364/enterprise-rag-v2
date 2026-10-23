"""Replaceable source-binding snapshot boundary for Query Routing.

The provider is deliberately independent from any workflow engine.  A future
LangGraph adapter consumes the resulting RoutePlan/ScopeGrant and must not own
resource discovery or authorization.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol, runtime_checkable

from app.domain.agent_run.registry import AgentRunRegistry
from app.domain.agent_run.resolver import ApprovedEntityRegistry
from app.domain.query_routing.hashing import canonical_sha256


def capability_registry_version(registry: AgentRunRegistry) -> str:
    """Hash the exact capability inventory frozen into an ingress envelope."""
    return "capability-registry.sha256:" + canonical_sha256(
        {role: policy.model_dump(mode="json") for role, policy in sorted(registry.roles.items())}
    )


def source_binding_version(registry: AgentRunRegistry) -> str:
    """Hash source/entity content consistently at every request boundary.

    Registry models canonicalize set-valued fields. Source and entity list
    order remains significant because compatibility selection uses that order.
    """
    return "source-binding.sha256:" + canonical_sha256(
        {
            "sources": [item.model_dump(mode="json") for item in registry.sources],
            "entities": [item.model_dump(mode="json") for item in registry.entities],
        }
    )


class ScopeRegistryVersionUnavailable(RuntimeError):
    """The source-binding registry version pinned by a request is unavailable."""


@dataclass(frozen=True, slots=True)
class ScopeRegistryContext:
    """Trusted identity hints available to an ACL-aware provider.

    ``role`` is a deprecated compatibility trace only. It must not be read by
    resource authorization, cache keys, or identity validation. Formal
    authorization is pinned by ``authorization_revision``; V1 resource scope
    remains active primary Department plus active QUERY grants.
    """

    actor_id: str
    role: str
    workspace_preference: str
    authorization_revision: int = 0
    auth_session_id: str | None = None
    identity_version: str | None = None
    primary_department_id: str | None = None


@dataclass(frozen=True, slots=True)
class KnowledgeScopeAuthorizationSnapshot:
    """Server-authoritative QUERY grants resolved for one exact identity."""

    knowledge_base_ids: tuple[str, ...]
    authorization_fingerprint: str


class KnowledgeScopeAuthorizationReader(Protocol):
    def read_authorized_scope(
        self,
        context: ScopeRegistryContext,
    ) -> KnowledgeScopeAuthorizationSnapshot:
        """Resolve current active grants without applying runtime readiness filters."""


class ScopeRegistryProvider(Protocol):
    def snapshot(
        self,
        context: ScopeRegistryContext | None = None,
    ) -> AgentRunRegistry:
        """Return one immutable registry snapshot for a request boundary."""


@runtime_checkable
class SourceBindingVersionedScopeRegistryProvider(ScopeRegistryProvider, Protocol):
    """Optional extension for a registry that can restore a frozen version."""

    def snapshot_for_source_binding_version(
        self,
        source_binding_version: str,
        context: ScopeRegistryContext | None = None,
    ) -> AgentRunRegistry:
        """Return the exact registry used to create a request snapshot.

        Implementations must fail closed rather than return a newer registry
        under an old version label.
        """

    def source_binding_version(self, registry: AgentRunRegistry) -> str:
        """Return the version token for one immutable registry snapshot."""


@runtime_checkable
class EntityResolvingScopeRegistryProvider(ScopeRegistryProvider, Protocol):
    """Optional extension exposing a deterministic resolver for one snapshot."""

    def entity_resolver(self, registry: AgentRunRegistry) -> ApprovedEntityRegistry:
        """Build a resolver bound to exactly this request-pinned registry."""
