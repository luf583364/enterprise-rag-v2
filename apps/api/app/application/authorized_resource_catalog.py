"""Safe request-scoped projection from logical KBs to Execution descriptors."""

from __future__ import annotations

from collections.abc import Mapping, Sequence

from app.domain.agent_run.registry import AgentRunRegistry
from app.domain.agent_run.resource_selection import ResourceDescriptor
from app.domain.knowledge_base.registry import KnowledgeBase
from app.domain.query_routing.scope_grant import AuthorizedScopeGrant


class ResourceCatalogError(ValueError):
    """Safe fail-closed catalog projection error."""

    def __init__(self, code: str) -> None:
        self.code = code
        super().__init__(code)


class AuthorizedResourceCatalog:
    """Build descriptors only for KBs admitted by one verified ScopeGrant.

    The caller must pass the same immutable registry snapshot used by
    authorization.  This projector never reads a database and intentionally
    omits collection names and ownership metadata.
    """

    def build(
        self,
        *,
        grant: AuthorizedScopeGrant,
        registry: AgentRunRegistry,
        knowledge_bases: Sequence[KnowledgeBase],
        release_id: str,
        index_versions_by_kb: Mapping[str, str] | None = None,
    ) -> tuple[ResourceDescriptor, ...]:
        if grant.scope_outcome == "denied":
            raise ResourceCatalogError("RESOURCE_CATALOG_SCOPE_DENIED")
        if "knowledge.question_answer" not in grant.authorized_goal_types:
            raise ResourceCatalogError("RESOURCE_CATALOG_KNOWLEDGE_GOAL_NOT_AUTHORIZED")
        if "knowledge_search" not in grant.authorized_capability_ids:
            raise ResourceCatalogError("RESOURCE_CATALOG_CAPABILITY_NOT_AUTHORIZED")

        kb_by_id: dict[str, KnowledgeBase] = {}
        for kb in knowledge_bases:
            kb_id = kb.kb_id.strip()
            if not kb_id:
                raise ResourceCatalogError("RESOURCE_CATALOG_KB_ID_INVALID")
            if kb_id in kb_by_id:
                raise ResourceCatalogError("RESOURCE_CATALOG_DUPLICATE_KB")
            kb_by_id[kb_id] = kb

        authorized_kbs = set(grant.knowledge_base_ids)
        authorized_sources = set(grant.authorized_source_ids)
        versions = index_versions_by_kb or {}
        descriptors: list[ResourceDescriptor] = []
        for kb_id in sorted(authorized_kbs):
            kb = kb_by_id.get(kb_id)
            if kb is None:
                continue
            source_id = _authorized_source_for_kb(
                kb_id,
                registry=registry,
                authorized_source_ids=authorized_sources,
            )
            if source_id is None:
                continue
            index_version = str(versions.get(kb_id, "unavailable")).strip()
            if not index_version:
                raise ResourceCatalogError("RESOURCE_CATALOG_INDEX_VERSION_INVALID")
            descriptors.append(
                ResourceDescriptor(
                    resource_id=kb_id,
                    source_id=source_id,
                    name=kb.name,
                    description="",
                    retrieval_capabilities=("dense",),
                    priority=0,
                    release_id=release_id,
                    index_version=index_version,
                )
            )
        return tuple(descriptors)


def _authorized_source_for_kb(
    kb_id: str,
    *,
    registry: AgentRunRegistry,
    authorized_source_ids: set[str],
) -> str | None:
    matches = sorted(
        source.source_id
        for source in registry.enabled_sources("knowledge")
        if source.source_id in authorized_source_ids and kb_id in source.knowledge_base_ids
    )
    return matches[0] if matches else None
