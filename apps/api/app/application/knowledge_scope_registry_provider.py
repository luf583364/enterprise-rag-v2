"""Runtime knowledge catalog adapters for the Query Routing boundary."""

from __future__ import annotations

from collections import OrderedDict
from collections.abc import Callable
from datetime import UTC, datetime
from threading import Lock
from typing import Protocol

from app.domain.agent_run.registry import AgentRunRegistry
from app.domain.knowledge_base.registry import KnowledgeBase
from app.domain.query_routing.hashing import canonical_sha256
from app.domain.query_routing.scope_registry_provider import (
    KnowledgeScopeAuthorizationReader,
    ScopeRegistryContext,
    ScopeRegistryVersionUnavailable,
    source_binding_version,
)
from app.domain.identity.ports import ResourceAuthorizationStorePort


class KnowledgeRegistryReader(Protocol):
    def list(self) -> list[KnowledgeBase]: ...


class StaticScopeRegistryProvider:
    """Compatibility provider preserving the configured registry exactly."""

    def __init__(self, registry: AgentRunRegistry) -> None:
        self._registry = registry.model_copy(deep=True)

    def snapshot(
        self,
        context: ScopeRegistryContext | None = None,
    ) -> AgentRunRegistry:
        del context
        return self._registry


class ActiveKnowledgeScopeRegistryProvider:
    """Merge active logical KBs into enabled knowledge-source registrations.

    This is catalog admission, not an authorization bypass: role capability
    checks and the requested-resource intersection still run afterwards in
    AuthorizedScopeService.  The adapter never mutates the configured base
    registry and can later be replaced by an ACL-backed provider.
    """

    def __init__(
        self,
        *,
        base_registry: AgentRunRegistry,
        knowledge_registry: KnowledgeRegistryReader,
    ) -> None:
        self._base_registry = base_registry.model_copy(deep=True)
        self._knowledge_registry = knowledge_registry

    def snapshot(
        self,
        context: ScopeRegistryContext | None = None,
    ) -> AgentRunRegistry:
        all_knowledge_bases = self._knowledge_registry.list()
        knowledge_bases = all_knowledge_bases
        if context is not None:
            knowledge_bases = [
                kb
                for kb in knowledge_bases
                if kb.owner_actor_id is None or kb.owner_actor_id == context.actor_id
            ]
        active_kb_ids = frozenset(kb.kb_id.strip() for kb in knowledge_bases if kb.kb_id.strip())
        registered_kb_ids = frozenset(
            kb.kb_id.strip() for kb in all_knowledge_bases if kb.kb_id.strip()
        )
        sources = [
            source.model_copy(
                update={
                    "knowledge_base_ids": (source.knowledge_base_ids - registered_kb_ids)
                    | active_kb_ids,
                }
            )
            if source.source_type == "knowledge" and source.status == "enabled"
            else source
            for source in self._base_registry.sources
        ]
        return self._base_registry.model_copy(update={"sources": sources}, deep=True)


class GrantBackedKnowledgeScopeRegistryProvider:
    """Project current canonical QUERY grants into the existing scope registry."""

    def __init__(
        self,
        *,
        base_registry: AgentRunRegistry,
        knowledge_registry: KnowledgeRegistryReader,
        authorization_reader: KnowledgeScopeAuthorizationReader,
        snapshot_cache_size: int = 256,
    ) -> None:
        if snapshot_cache_size <= 0:
            raise ValueError("snapshot cache size must be positive")
        self._base_registry = base_registry.model_copy(deep=True)
        self._knowledge_registry = knowledge_registry
        self._authorization_reader = authorization_reader
        self._snapshot_cache_size = snapshot_cache_size
        self._cache: OrderedDict[tuple[tuple[str, ...], str], AgentRunRegistry] = OrderedDict()
        self._cache_lock = Lock()

    def snapshot(
        self,
        context: ScopeRegistryContext | None = None,
    ) -> AgentRunRegistry:
        if context is None:
            raise ScopeRegistryVersionUnavailable("trusted identity context is required")
        authorization = self._authorization_reader.read_authorized_scope(context)
        # Reading the registry is intentionally not an eligibility filter. It
        # only proves the configured mutable catalog is available; the Grant FK
        # remains authoritative even for PENDING or currently unready KBs.
        self._knowledge_registry.list()
        allowed = frozenset(authorization.knowledge_base_ids)
        sources = [
            source.model_copy(
                update={
                    "knowledge_base_ids": allowed,
                    "authorization_fingerprint": authorization.authorization_fingerprint,
                }
            )
            if source.source_type == "knowledge" and source.status == "enabled"
            else source
            for source in self._base_registry.sources
        ]
        registry = self._base_registry.model_copy(update={"sources": sources}, deep=True)
        version = self.source_binding_version(registry)
        self._remember(context, version, registry)
        return registry

    def source_binding_version(self, registry: AgentRunRegistry) -> str:
        return source_binding_version(registry)

    def snapshot_for_source_binding_version(
        self,
        source_binding_version: str,
        context: ScopeRegistryContext | None = None,
    ) -> AgentRunRegistry:
        if context is None:
            raise ScopeRegistryVersionUnavailable("trusted identity context is required")
        key = (_context_key(context), source_binding_version)
        with self._cache_lock:
            registry = self._cache.get(key)
            if registry is None:
                raise ScopeRegistryVersionUnavailable("source binding version is unavailable")
            self._cache.move_to_end(key)
            return registry.model_copy(deep=True)

    def _remember(
        self,
        context: ScopeRegistryContext,
        source_binding_version: str,
        registry: AgentRunRegistry,
    ) -> None:
        key = (_context_key(context), source_binding_version)
        with self._cache_lock:
            self._cache[key] = registry.model_copy(deep=True)
            self._cache.move_to_end(key)
            while len(self._cache) > self._snapshot_cache_size:
                self._cache.popitem(last=False)


class V2GrantBackedKnowledgeScopeRegistryProvider:
    """Project the Batch 4 Grant truth into the existing ScopeGrant registry.

    This provider is selected only by Batch 5 ``enforce`` mode. It deliberately
    does not inspect the V1 reader or owner/shared metadata, so a failure cannot
    become a legacy authorization fallback.
    """

    def __init__(
        self,
        *,
        base_registry: AgentRunRegistry,
        knowledge_registry: KnowledgeRegistryReader,
        authorization_store: ResourceAuthorizationStorePort,
        authorization_context_reader,
        snapshot_cache_size: int = 256,
        enterprise_resource_authorization_enabled: bool = False,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        if snapshot_cache_size <= 0:
            raise ValueError("snapshot cache size must be positive")
        self._base_registry = base_registry.model_copy(deep=True)
        self._knowledge_registry = knowledge_registry
        self._authorization_store = authorization_store
        self._authorization_context_reader = authorization_context_reader
        self._enterprise_enabled = enterprise_resource_authorization_enabled
        self._clock = clock or (lambda: datetime.now(UTC))
        self._snapshot_cache_size = snapshot_cache_size
        self._cache: OrderedDict[tuple[tuple[str, ...], str], AgentRunRegistry] = OrderedDict()
        self._cache_lock = Lock()

    def snapshot(self, context: ScopeRegistryContext | None = None) -> AgentRunRegistry:
        if context is None or not context.auth_session_id or not context.identity_version:
            raise ScopeRegistryVersionUnavailable("trusted identity context is required")
        try:
            result = self._authorization_store.resolve(
                actor_id=context.actor_id,
                evaluated_at=self._clock(),
            )
            formal = self._authorization_context_reader.resolve_user_authorization(context.actor_id)
        except Exception as exc:
            raise ScopeRegistryVersionUnavailable("resource authorization unavailable") from exc
        if result.authorization_revision != context.authorization_revision:
            raise ScopeRegistryVersionUnavailable("authorization revision changed")
        if result.actor_id != context.actor_id:
            raise ScopeRegistryVersionUnavailable("authorization actor changed")
        if (
            getattr(formal, "authorization_revision", result.authorization_revision)
            != context.authorization_revision
        ):
            raise ScopeRegistryVersionUnavailable("functional authorization revision changed")
        has_query_capability = "knowledge.query.execute" in formal.capability_keys
        has_business_capability = "business.analytics.execute" in formal.capability_keys
        has_web_search_capability = "network.web_search.use" in formal.capability_keys
        # Release/snapshot availability belongs after authorization. Re-reading
        # the KB catalog here added no authority and made independent database
        # queries depend on a second KB service being healthy.
        allowed = frozenset(result.knowledge_base_ids() if has_query_capability else ())
        allowed_databases = frozenset(
            result.database_source_ids() if has_business_capability else ()
        )
        fingerprint = canonical_sha256(
            {
                "mode": "enforce",
                "revision": result.authorization_revision,
                "resources": sorted(allowed),
                "database_resources": sorted(allowed_databases) if self._enterprise_enabled else [],
                "revalidate_at": (
                    result.authorization_revalidate_at.isoformat()
                    if result.authorization_revalidate_at is not None
                    else None
                ),
            }
        )
        sources = [
            source.model_copy(
                update={
                    "knowledge_base_ids": allowed,
                    "authorization_fingerprint": f"v2:{fingerprint}",
                }
            )
            if source.source_type == "knowledge" and source.status == "enabled"
            else source
            for source in self._base_registry.sources
        ]
        if self._enterprise_enabled:
            sources = [
                source.model_copy(
                    update={
                        "status": source.status
                        if source.source_id in allowed_databases
                        else "disabled",
                        "authorization_fingerprint": f"v2:{fingerprint}",
                    }
                )
                if source.source_type == "analytics"
                else source
                for source in sources
            ]
        # ``AuthorizedScopeService`` still consumes the frozen V1 registry
        # capability spelling (``knowledge_search``).  In enforce mode it is
        # only a compatibility projection of the already-verified formal V2
        # ``knowledge.query.execute`` decision; it cannot grant a KB because
        # the source binding above is solely the V2 resolver result.
        roles = dict(self._base_registry.roles)
        compatibility_policy = roles.get(context.role)
        if has_query_capability and compatibility_policy is not None:
            roles[context.role] = compatibility_policy.model_copy(
                update={
                    "capabilities": set(compatibility_policy.capabilities) | {"knowledge_search"}
                }
            )
        if self._enterprise_enabled and compatibility_policy is not None:
            capabilities = set(roles[context.role].capabilities)
            capabilities.difference_update(
                {"knowledge_search", "business_lookup", "descriptive_analytics", "web.search"}
            )
            if has_query_capability:
                capabilities.add("knowledge_search")
            if has_business_capability:
                capabilities.update({"business_lookup", "descriptive_analytics"})
            if has_web_search_capability:
                capabilities.add("web.search")
            roles[context.role] = compatibility_policy.model_copy(
                update={"capabilities": capabilities}
            )
        registry = self._base_registry.model_copy(
            update={"sources": sources, "roles": roles}, deep=True
        )
        version = self.source_binding_version(registry)
        self._remember(context, version, registry)
        return registry

    def source_binding_version(self, registry: AgentRunRegistry) -> str:
        return source_binding_version(registry)

    def snapshot_for_source_binding_version(
        self,
        source_binding_version: str,
        context: ScopeRegistryContext | None = None,
    ) -> AgentRunRegistry:
        if context is None:
            raise ScopeRegistryVersionUnavailable("trusted identity context is required")
        key = (_context_key(context), source_binding_version)
        with self._cache_lock:
            registry = self._cache.get(key)
            if registry is None:
                raise ScopeRegistryVersionUnavailable("source binding version is unavailable")
            self._cache.move_to_end(key)
            return registry.model_copy(deep=True)

    def _remember(
        self,
        context: ScopeRegistryContext,
        source_binding_version: str,
        registry: AgentRunRegistry,
    ) -> None:
        key = (_context_key(context), source_binding_version)
        with self._cache_lock:
            self._cache[key] = registry.model_copy(deep=True)
            self._cache.move_to_end(key)
            while len(self._cache) > self._snapshot_cache_size:
                self._cache.popitem(last=False)


def _context_key(context: ScopeRegistryContext) -> tuple[str, ...]:
    return (
        context.actor_id,
        str(context.authorization_revision),
        context.workspace_preference,
        context.auth_session_id or "",
        context.identity_version or "",
        context.primary_department_id or "",
    )
