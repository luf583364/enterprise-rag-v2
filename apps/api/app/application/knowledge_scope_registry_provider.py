"""Runtime knowledge catalog adapters for the Query Routing boundary."""

from __future__ import annotations

from typing import Protocol

from app.domain.agent_run.registry import AgentRunRegistry
from app.domain.knowledge_base.registry import KnowledgeBase
from app.domain.query_routing.scope_registry_provider import ScopeRegistryContext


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
        if context is not None and context.role.strip().lower() != "admin":
            knowledge_bases = [
                kb
                for kb in knowledge_bases
                if kb.owner_actor_id is None or kb.owner_actor_id == context.actor_id
            ]
        active_kb_ids = frozenset(
            kb.kb_id.strip() for kb in knowledge_bases if kb.kb_id.strip()
        )
        registered_kb_ids = frozenset(
            kb.kb_id.strip() for kb in all_knowledge_bases if kb.kb_id.strip()
        )
        sources = [
            source.model_copy(
                update={
                    "knowledge_base_ids": (
                        source.knowledge_base_ids - registered_kb_ids
                    )
                    | active_kb_ids,
                }
            )
            if source.source_type == "knowledge" and source.status == "enabled"
            else source
            for source in self._base_registry.sources
        ]
        return self._base_registry.model_copy(update={"sources": sources}, deep=True)
