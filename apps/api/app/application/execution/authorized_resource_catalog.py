"""Safe request-scoped projection from logical KBs to Execution descriptors."""

from __future__ import annotations

from collections.abc import Mapping, Sequence

from app.domain.agent_run.registry import AgentRunRegistry, SourceRegistration
from app.domain.agent_run.resource_selection import ResourceDescriptor
from app.application.knowledge_base.authorized_knowledge_base_snapshot_service import (
    AuthorizedKnowledgeBaseSnapshotCapture,
)
from app.domain.knowledge_base.registry import KnowledgeBase
from app.domain.query_routing.scope_grant import AuthorizedScopeGrant

_UNAVAILABLE_INDEX_VERSIONS = frozenset({"legacy", "none", "unavailable"})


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
        require_active_index_versions: bool = False,
        allow_structured_business_lookup: bool = False,
    ) -> tuple[ResourceDescriptor, ...]:
        if grant.scope_outcome == "denied":
            raise ResourceCatalogError("RESOURCE_CATALOG_SCOPE_DENIED")
        knowledge_access = "knowledge.question_answer" in grant.authorized_goal_types
        structured_access = (
            allow_structured_business_lookup
            and "business.order.lookup" in grant.authorized_goal_types
        )
        if not knowledge_access and not structured_access:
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
        source_bound_count = 0
        for kb_id in sorted(authorized_kbs):
            kb = kb_by_id.get(kb_id)
            if kb is None:
                continue
            source = _authorized_source_for_kb(
                kb_id,
                registry=registry,
                authorized_source_ids=authorized_sources,
            )
            if source is None:
                continue
            source_id = source.source_id
            source_bound_count += 1
            index_version = str(versions.get(kb_id, "unavailable")).strip()
            if not index_version:
                raise ResourceCatalogError("RESOURCE_CATALOG_INDEX_VERSION_INVALID")
            if require_active_index_versions and not is_active_index_version(index_version):
                continue
            descriptors.append(
                ResourceDescriptor(
                    resource_id=kb_id,
                    source_id=source_id,
                    name=kb.name,
                    description="",
                    retrieval_capabilities=("dense",),
                    capability_ids=tuple(sorted(source.capability_ids())),
                    priority=0,
                    release_id=release_id,
                    index_version=index_version,
                )
            )
        if require_active_index_versions and source_bound_count and not descriptors:
            raise ResourceCatalogError("RESOURCE_CATALOG_INDEX_NOT_READY")
        return tuple(descriptors)

    def build_from_snapshot(
        self,
        *,
        grant: AuthorizedScopeGrant,
        registry: AgentRunRegistry,
        capture: AuthorizedKnowledgeBaseSnapshotCapture,
        release_id: str,
        allow_structured_business_lookup: bool = False,
    ) -> tuple[ResourceDescriptor, ...]:
        """Project Profile metadata bound to the already-captured KB Release refs.

        ``ResourceDescriptor.release_id`` remains the application/runtime release
        identifier defined by resource-selection v1.  The immutable KB release is
        carried only by the request snapshot reference.
        """

        if grant.scope_outcome == "denied":
            raise ResourceCatalogError("RESOURCE_CATALOG_SCOPE_DENIED")
        knowledge_access = "knowledge.question_answer" in grant.authorized_goal_types
        structured_access = (
            allow_structured_business_lookup
            and "business.order.lookup" in grant.authorized_goal_types
        )
        if not knowledge_access and not structured_access:
            raise ResourceCatalogError("RESOURCE_CATALOG_KNOWLEDGE_GOAL_NOT_AUTHORIZED")
        if "knowledge_search" not in grant.authorized_capability_ids:
            raise ResourceCatalogError("RESOURCE_CATALOG_CAPABILITY_NOT_AUTHORIZED")
        snapshot = capture.snapshot
        if (
            snapshot.scope_grant_id != grant.grant_id
            or snapshot.scope_grant_hash != grant.grant_hash
            or snapshot.request_id != grant.request_id
            or snapshot.trace_id != grant.trace_id
        ):
            raise ResourceCatalogError("RESOURCE_CATALOG_SNAPSHOT_GRANT_MISMATCH")
        refs = {item.kb_id: item for item in snapshot.knowledge_bases}
        metadata = {item.kb_id: item for item in capture.routing_metadata}
        authorized_kbs = set(grant.knowledge_base_ids)
        target_kbs = set(refs)
        if not target_kbs or not target_kbs.issubset(authorized_kbs) or set(metadata) != target_kbs:
            raise ResourceCatalogError("RESOURCE_CATALOG_SNAPSHOT_SCOPE_MISMATCH")

        descriptors: list[ResourceDescriptor] = []
        authorized_sources = set(grant.authorized_source_ids)
        for kb_id in sorted(target_kbs):
            source = _authorized_source_for_kb(
                kb_id,
                registry=registry,
                authorized_source_ids=authorized_sources,
            )
            if source is None:
                continue
            source_id = source.source_id
            ref = refs[kb_id]
            routing = metadata[kb_id]
            descriptors.append(
                ResourceDescriptor(
                    resource_id=kb_id,
                    source_id=source_id,
                    name=routing.name,
                    description="",
                    business_domains=routing.business_domains,
                    entity_types=routing.entity_types,
                    routing_terms=routing.routing_terms,
                    retrieval_capabilities=("dense", "table_fact"),
                    capability_ids=tuple(
                        sorted({*source.capability_ids(), "structured_file_lookup"})
                    ),
                    priority=0,
                    release_id=release_id,
                    index_version=ref.document_index_version_id,
                )
            )
        return tuple(descriptors)


def is_active_index_version(value: str) -> bool:
    normalized = str(value or "").strip().lower()
    return bool(normalized) and normalized not in _UNAVAILABLE_INDEX_VERSIONS


def _authorized_source_for_kb(
    kb_id: str,
    *,
    registry: AgentRunRegistry,
    authorized_source_ids: set[str],
) -> SourceRegistration | None:
    matches = sorted(
        (
            source
            for source in registry.enabled_sources("knowledge")
            if source.source_id in authorized_source_ids and kb_id in source.knowledge_base_ids
        ),
        key=lambda source: source.source_id,
    )
    return matches[0] if matches else None
