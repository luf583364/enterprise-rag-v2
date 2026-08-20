"""Published entity-release projection for Query Routing registry snapshots."""

from __future__ import annotations

from collections import OrderedDict
from threading import Lock

from app.domain.agent_run.registry import AgentRunRegistry, EntityRegistration
from app.domain.agent_run.resolver import EntityReference
from app.domain.entity_registry.matcher import PublishedEntityMatcher
from app.domain.entity_registry.execution_bindings import VersionedEntityBindingSnapshot
from app.domain.entity_registry.models import EntityDraft, EntityRegistrySnapshot
from app.domain.query_routing.hashing import canonical_sha256
from app.domain.query_routing.scope_registry_provider import (
    ScopeRegistryContext,
    ScopeRegistryProvider,
    ScopeRegistryVersionUnavailable,
)
from app.infrastructure.persistence.sqlite_entity_registry_store import (
    SqliteEntityRegistryStore,
    StoredEntityRegistryRelease,
)


VersionedScopeRegistryUnavailable = ScopeRegistryVersionUnavailable


class VersionedEntityScopeRegistryProvider:
    """Overlay only the active immutable entity release on a base registry.

    Drafts are never read. The base provider retains ownership of role/source
    policy and dynamic KB projection; this adapter only replaces `entities`.
    """

    def __init__(
        self,
        *,
        base_provider: ScopeRegistryProvider,
        entity_store: SqliteEntityRegistryStore,
        enabled: bool,
        snapshot_cache_size: int = 256,
    ) -> None:
        if snapshot_cache_size <= 0:
            raise ValueError("snapshot cache size must be positive")
        self._base_provider = base_provider
        self._entity_store = entity_store
        self._enabled = enabled
        self._snapshot_cache_size = snapshot_cache_size
        self._snapshot_cache: OrderedDict[tuple[tuple[str, ...] | None, str], AgentRunRegistry] = (
            OrderedDict()
        )
        self._binding_snapshot_cache: OrderedDict[str, VersionedEntityBindingSnapshot] = (
            OrderedDict()
        )
        self._cache_lock = Lock()

    def snapshot(self, context: ScopeRegistryContext | None = None) -> AgentRunRegistry:
        base = self._base_provider.snapshot(context)
        if not self._enabled:
            return base
        pointer = self._entity_store.get_runtime_pointer()
        if pointer is None or pointer.active_release_id is None:
            return self._remember(base, context)
        release = self._entity_store.get_release(pointer.active_release_id)
        if release is None or release.release_version != pointer.active_release_version:
            raise VersionedScopeRegistryUnavailable("active entity release is unavailable")
        entity_snapshot = _entity_snapshot(release)
        return self._remember(
            _with_release_entities(base, entity_snapshot),
            context,
            entity_snapshot=entity_snapshot,
        )

    def source_binding_version(self, registry: AgentRunRegistry) -> str:
        return _source_binding_version(registry)

    def entity_resolver(self, registry: AgentRunRegistry) -> "PublishedEntityResolver":
        return PublishedEntityResolver(registry)

    def entity_binding_snapshot_for_source_binding_version(
        self,
        source_binding_version: str,
    ) -> VersionedEntityBindingSnapshot:
        with self._cache_lock:
            cached = self._binding_snapshot_cache.get(source_binding_version)
            if cached is not None:
                self._binding_snapshot_cache.move_to_end(source_binding_version)
                return cached.model_copy(deep=True)

        # A cache miss may still be restored when the current base catalog and
        # one immutable entity release reproduce the complete runtime version.
        base = self._base_provider.snapshot(None)
        for release in self._entity_store.list_releases():
            entity_snapshot = _entity_snapshot(release)
            candidate = _with_release_entities(base, entity_snapshot)
            if _source_binding_version(candidate) == source_binding_version:
                versioned = VersionedEntityBindingSnapshot(
                    source_binding_version=source_binding_version,
                    registry=entity_snapshot,
                )
                self._remember_binding_snapshot(versioned)
                return versioned.model_copy(deep=True)
        raise VersionedScopeRegistryUnavailable("entity binding snapshot is unavailable")

    def snapshot_for_source_binding_version(
        self,
        source_binding_version: str,
        context: ScopeRegistryContext | None = None,
    ) -> AgentRunRegistry:
        cached = self._cached(source_binding_version, context)
        if cached is not None:
            return cached
        base = self._base_provider.snapshot(context)
        if not self._enabled:
            return _require_version(base, source_binding_version)

        pointer = self._entity_store.get_runtime_pointer()
        if pointer is None or pointer.active_release_id is None:
            return self._remember(
                _require_version(base, source_binding_version),
                context,
            )
        # A request may be pinned to a release that was subsequently replaced.
        # Search immutable release snapshots against the current base catalog;
        # a catalog mismatch is deliberately not relabelled as an old version.
        for release in self._entity_store.list_releases():
            entity_snapshot = _entity_snapshot(release)
            candidate = _with_release_entities(base, entity_snapshot)
            if _source_binding_version(candidate) == source_binding_version:
                return self._remember(
                    candidate,
                    context,
                    entity_snapshot=entity_snapshot,
                )
        raise VersionedScopeRegistryUnavailable("source binding version is unavailable")

    def _remember(
        self,
        registry: AgentRunRegistry,
        context: ScopeRegistryContext | None,
        entity_snapshot: EntityRegistrySnapshot | None = None,
    ) -> AgentRunRegistry:
        immutable = registry.model_copy(deep=True)
        key = (_context_key(context), _source_binding_version(immutable))
        with self._cache_lock:
            self._snapshot_cache[key] = immutable
            self._snapshot_cache.move_to_end(key)
            while len(self._snapshot_cache) > self._snapshot_cache_size:
                self._snapshot_cache.popitem(last=False)
        if entity_snapshot is not None:
            self._remember_binding_snapshot(
                VersionedEntityBindingSnapshot(
                    source_binding_version=key[1],
                    registry=entity_snapshot,
                )
            )
        return immutable.model_copy(deep=True)

    def _remember_binding_snapshot(
        self,
        snapshot: VersionedEntityBindingSnapshot,
    ) -> None:
        with self._cache_lock:
            self._binding_snapshot_cache[snapshot.source_binding_version] = snapshot.model_copy(
                deep=True
            )
            self._binding_snapshot_cache.move_to_end(snapshot.source_binding_version)
            while len(self._binding_snapshot_cache) > self._snapshot_cache_size:
                self._binding_snapshot_cache.popitem(last=False)

    def _cached(
        self,
        source_binding_version: str,
        context: ScopeRegistryContext | None,
    ) -> AgentRunRegistry | None:
        key = (_context_key(context), source_binding_version)
        with self._cache_lock:
            registry = self._snapshot_cache.get(key)
            if registry is None:
                return None
            self._snapshot_cache.move_to_end(key)
            return registry.model_copy(deep=True)


def _require_version(registry: AgentRunRegistry, expected: str) -> AgentRunRegistry:
    if _source_binding_version(registry) != expected:
        raise VersionedScopeRegistryUnavailable("source binding version is unavailable")
    return registry


def _with_release_entities(
    base: AgentRunRegistry,
    snapshot: EntityRegistrySnapshot,
) -> AgentRunRegistry:
    entities = [
        EntityRegistration(
            entity_id=item.entity_id,
            entity_type=item.entity_type,
            canonical_name=item.canonical_name,
            aliases=[alias.value for alias in item.aliases],
            # Batch 5 needs only approved entity-to-source association for
            # ScopeGrant. Batch 6 owns logical field/match-value execution.
            source_ids={binding.source_id: "approved" for binding in item.source_bindings},
            status="enabled" if item.enabled else "disabled",
        )
        for item in snapshot.entities
    ]
    return base.model_copy(update={"entities": entities}, deep=True)


def _entity_snapshot(release: StoredEntityRegistryRelease) -> EntityRegistrySnapshot:
    try:
        return EntityRegistrySnapshot.model_validate(release.snapshot_json)
    except Exception as exc:  # corrupted durable state must never become live scope
        raise VersionedScopeRegistryUnavailable("entity release snapshot is invalid") from exc


def _source_binding_version(registry: AgentRunRegistry) -> str:
    return "source-binding.sha256:" + canonical_sha256(
        {
            "sources": [item.model_dump(mode="json") for item in registry.sources],
            "entities": [item.model_dump(mode="json") for item in registry.entities],
        }
    )


def _context_key(context: ScopeRegistryContext | None) -> tuple[str, ...] | None:
    if context is None:
        return None
    return (
        context.actor_id,
        context.role,
        context.workspace_preference,
        context.auth_session_id or "",
        context.identity_version or "",
        context.primary_department_id or "",
    )


class PublishedEntityResolver:
    """Compatibility adapter from the Batch 3 matcher to EntityReference."""

    def __init__(self, registry: AgentRunRegistry) -> None:
        snapshot = EntityRegistrySnapshot(
            entities=tuple(
                EntityDraft(
                    entity_id=entity.entity_id,
                    revision=1,
                    canonical_name=entity.canonical_name,
                    entity_type=entity.entity_type,
                    aliases=tuple({"value": alias} for alias in entity.aliases),
                    source_bindings=(),
                    enabled=entity.status == "enabled",
                    created_at="runtime-snapshot",
                    updated_at="runtime-snapshot",
                )
                for entity in registry.entities
            )
        )
        self._matcher = PublishedEntityMatcher(snapshot)

    def resolve(self, mentions: list[str]) -> list[EntityReference]:
        resolved: dict[str, EntityReference] = {}
        for mention in mentions:
            for match in self._matcher.match(mention):
                resolved.setdefault(
                    match.entity_id,
                    EntityReference(
                        entity_id=match.entity_id,
                        display_name=match.display_name,
                        entity_type=match.entity_type,
                    ),
                )
        return list(resolved.values())
