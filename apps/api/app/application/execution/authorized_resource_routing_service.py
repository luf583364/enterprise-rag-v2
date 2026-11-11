"""Primary Execution seam for request-scoped authorized resource selection."""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime
import logging
import time
from app.domain.retrieval.business_terms import search_terms
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from app.application.knowledge_base.authorized_knowledge_base_snapshot_service import (
    AuthorizedKnowledgeBaseSnapshotService,
)
from app.application.access.knowledge_base_access_guard import KnowledgeBaseSourceBinding
from app.application.query_routing.eligible_knowledge_base_resolver import (
    EligibleKnowledgeBaseResolver,
    EligibleKnowledgeBaseResolverError,
    build_retrieval_targets,
)
from app.application.execution.authorized_resource_catalog import (
    AuthorizedResourceCatalog,
    ResourceCatalogError,
    is_active_index_version,
)
from app.application.query_routing.knowledge_base_semantic_selector import (
    KnowledgeBaseSemanticSelector,
    KnowledgeBaseSemanticSelectorError,
)
from app.application.query_routing.route_plan_service import RoutePlanningResult
from app.domain.agent_run.resource_selection import (
    AUTO_MAX_SELECTED,
    AUTHORIZED_RESOURCE_SEMANTIC_SELECTOR_VERSION,
    AuthorizedResourceRankSeed,
    AuthorizedResourceSelector,
    ResourceDescriptor,
    ResourceSelectionError,
    ResourceSelectionPlan,
    ResourceSelectionSignals,
)
from app.domain.agent_run.execution_result import ArtifactRef
from app.domain.knowledge_base.snapshots import AuthorizedKnowledgeBaseCatalogSnapshot
from app.domain.knowledge_base.registry import KnowledgeBase
from app.domain.skill_runtime.knowledge_scope import KnowledgeSkillScopeV1, KnowledgeSkillSourceV1
from app.domain.query_routing.query_envelope import QueryEnvelope, ResourceSelectionMode
from app.domain.query_routing.scope_grant import (
    AuthorizedScopeGrant,
    has_structured_file_lookup_binding,
    has_knowledge_record_composite_binding,
)
from app.domain.query_routing.scope_registry_provider import (
    ScopeRegistryContext,
    ScopeRegistryProvider,
    ScopeRegistryVersionUnavailable,
    SourceBindingVersionedScopeRegistryProvider,
)

ALL_AUTHORIZED_MAX_SELECTED = 10
logger = logging.getLogger(__name__)


class AuthorizedResourceRoutingError(ValueError):
    """Safe fail-closed runtime error without hidden catalog details."""

    def __init__(self, code: str) -> None:
        self.code = code
        super().__init__(code)


class ResourceRoutingDecision(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    selection_mode: ResourceSelectionMode
    plan: ResourceSelectionPlan
    selected_resource_names: tuple[str, ...]
    duration_ms: int
    knowledge_base_snapshot_ref: ArtifactRef | None = None
    knowledge_base_snapshot: AuthorizedKnowledgeBaseCatalogSnapshot | None = Field(
        default=None,
        exclude=True,
    )
    scope_grant: AuthorizedScopeGrant | None = Field(default=None, exclude=True)
    selected_source_bindings: tuple[KnowledgeBaseSourceBinding, ...] = Field(
        default=(),
        exclude=True,
    )
    auth_session_id: str | None = Field(default=None, exclude=True)
    identity_version: str | None = Field(default=None, exclude=True)

    def to_knowledge_scope(
        self,
        *,
        grant: AuthorizedScopeGrant,
        envelope: QueryEnvelope,
    ) -> KnowledgeSkillScopeV1:
        """Bind the sealed selection to its original parent authority."""
        if (
            self.scope_grant != grant
            or self.auth_session_id != envelope.actor_context.auth_session_id
            or self.identity_version != envelope.actor_context.identity_version
            or grant.actor_id != envelope.actor_context.actor_id
            or grant.role != envelope.actor_context.role
            or grant.request_id != envelope.request_context.request_id
            or grant.trace_id != envelope.request_context.trace_id
            or self.plan.request_id != grant.request_id
            or self.plan.trace_id != grant.trace_id
            or self.plan.scope_grant_id != grant.grant_id
            or self.plan.scope_grant_hash != grant.grant_hash
        ):
            raise AuthorizedResourceRoutingError("RESOURCE_ROUTING_SCOPE_MISMATCH")
        by_kb = {binding.kb_id: binding for binding in self.selected_source_bindings}
        if (
            len(by_kb) != len(self.selected_source_bindings)
            or set(by_kb) != set(self.plan.selected_resource_ids)
            or any(
                candidate.resource_id not in by_kb
                or candidate.source_id != by_kb[candidate.resource_id].source_id
                for candidate in self.plan.candidates
            )
        ):
            raise AuthorizedResourceRoutingError("RESOURCE_ROUTING_SCOPE_MISMATCH")
        try:
            scope = KnowledgeSkillScopeV1(
                grant=grant,
                snapshot=self.knowledge_base_snapshot,
                sources=tuple(
                    KnowledgeSkillSourceV1(
                        source_id=by_kb[kb].source_id,
                        kb_id=kb,
                        document_ids=by_kb[kb].document_ids,
                    )
                    for kb in self.plan.selected_resource_ids
                ),
                auth_session_id=self.auth_session_id,
                identity_version=self.identity_version,
            )
        except (ValueError, KeyError) as exc:
            raise AuthorizedResourceRoutingError("RESOURCE_ROUTING_SCOPE_INVALID") from exc
        requested = envelope.requested_resources
        if requested.selection_mode == "scoped" and not {
            item.kb_id for item in scope.sources
        } <= set(requested.knowledge_base_ids):
            raise AuthorizedResourceRoutingError("RESOURCE_ROUTING_SCOPE_MISMATCH")
        return scope


class AuthorizedResourceRoutingService:
    """Bind one verified RoutePlan/ScopeGrant to a bounded retrieval subset."""

    def __init__(
        self,
        *,
        registry_provider: ScopeRegistryProvider,
        knowledge_bases: Callable[[], list[KnowledgeBase]] | None = None,
        release_id: str | None = None,
        index_version_for_kb: Callable[[str], str] | None = None,
        require_active_index_versions: bool = False,
        snapshot_service: AuthorizedKnowledgeBaseSnapshotService | None = None,
        snapshot_pinning_enabled: bool = False,
        clock: Callable[[], datetime] | None = None,
        catalog: AuthorizedResourceCatalog | None = None,
        selector: AuthorizedResourceSelector | None = None,
        semantic_routing_enabled: bool = False,
        semantic_selector: KnowledgeBaseSemanticSelector | None = None,
        eligible_knowledge_base_resolver: EligibleKnowledgeBaseResolver | None = None,
    ) -> None:
        self._registry_provider = registry_provider
        if release_id is None or not release_id.strip():
            raise ValueError("application release_id is required")
        self._release_id = release_id.strip()
        if snapshot_pinning_enabled:
            if snapshot_service is None:
                raise ValueError("snapshot pinning requires snapshot service")
            self._knowledge_bases = None
            self._index_version_for_kb = None
        else:
            if knowledge_bases is None or index_version_for_kb is None:
                raise ValueError("legacy resource routing dependencies are required")
            self._knowledge_bases = knowledge_bases
            self._index_version_for_kb = index_version_for_kb
        self._require_active_index_versions = require_active_index_versions
        self._snapshot_service = snapshot_service
        self._snapshot_pinning_enabled = snapshot_pinning_enabled
        self._clock = clock or (lambda: datetime.now(UTC))
        self._catalog = catalog or AuthorizedResourceCatalog()
        self._selector = selector or AuthorizedResourceSelector()
        self._semantic_routing_enabled = semantic_routing_enabled
        self._semantic_selector = semantic_selector
        self._eligible_knowledge_base_resolver = eligible_knowledge_base_resolver

    def select(
        self,
        *,
        envelope: QueryEnvelope,
        route_planning: RoutePlanningResult,
    ) -> ResourceRoutingDecision:
        started = time.monotonic()
        plan = route_planning.plan
        grant = route_planning.grant
        if route_planning.status != "planned" or plan is None or grant is None:
            raise AuthorizedResourceRoutingError("RESOURCE_ROUTING_ROUTE_PLAN_UNAVAILABLE")
        if plan.disposition != "proceed":
            raise AuthorizedResourceRoutingError("RESOURCE_ROUTING_ROUTE_NOT_EXECUTABLE")
        knowledge_goal_requested = any(
            goal.goal_type == "knowledge.question_answer" for goal in plan.goals
        )
        structured_business_lookup = has_structured_file_lookup_binding(grant)
        if not knowledge_goal_requested and not structured_business_lookup:
            raise AuthorizedResourceRoutingError("RESOURCE_ROUTING_KNOWLEDGE_GOAL_MISSING")
        if (
            grant.request_id != envelope.request_context.request_id
            or grant.trace_id != envelope.request_context.trace_id
            or grant.actor_id != envelope.actor_context.actor_id
        ):
            raise AuthorizedResourceRoutingError("RESOURCE_ROUTING_REQUEST_BINDING_MISMATCH")
        grant_ref = plan.scope.authorized_scope_grant_ref
        if grant_ref is None or grant_ref != grant.to_ref():
            raise AuthorizedResourceRoutingError("RESOURCE_ROUTING_GRANT_BINDING_MISMATCH")
        if self._clock() >= grant.expires_at:
            raise AuthorizedResourceRoutingError("RESOURCE_ROUTING_GRANT_EXPIRED")
        requested = envelope.requested_resources
        if requested != plan.scope.scope_intent.requested_resource_refs:
            raise AuthorizedResourceRoutingError("RESOURCE_ROUTING_SCOPE_INTENT_MISMATCH")

        context = ScopeRegistryContext(
            actor_id=envelope.actor_context.actor_id,
            role=envelope.actor_context.role,
            workspace_preference=envelope.workspace_preference,
            authorization_revision=envelope.actor_context.authorization_revision,
            auth_session_id=envelope.actor_context.auth_session_id,
            identity_version=envelope.actor_context.identity_version,
            primary_department_id=envelope.actor_context.primary_department_id,
        )
        mainline_targets_enabled = (
            self._snapshot_pinning_enabled and self._eligible_knowledge_base_resolver is not None
        )
        try:
            if isinstance(
                self._registry_provider,
                SourceBindingVersionedScopeRegistryProvider,
            ):
                if mainline_targets_enabled:
                    registry = self._registry_provider.snapshot(context)
                    if (
                        self._registry_provider.source_binding_version(registry)
                        != envelope.runtime_snapshot.source_binding_version
                    ):
                        raise AuthorizedResourceRoutingError(
                            "RESOURCE_ROUTING_AUTHORIZATION_CHANGED"
                        )
                else:
                    registry = self._registry_provider.snapshot_for_source_binding_version(
                        envelope.runtime_snapshot.source_binding_version,
                        context,
                    )
            else:
                registry = self._registry_provider.snapshot(context)
        except ScopeRegistryVersionUnavailable as exc:
            raise AuthorizedResourceRoutingError(
                "RESOURCE_ROUTING_AUTHORIZATION_UNAVAILABLE"
            ) from exc
        capture = None
        retrieval_target_ids: tuple[str, ...] = ()
        if self._snapshot_pinning_enabled:
            if self._snapshot_service is None:
                raise AuthorizedResourceRoutingError(
                    "RESOURCE_ROUTING_SNAPSHOT_SERVICE_UNAVAILABLE"
                )
            try:
                if self._eligible_knowledge_base_resolver is not None:
                    eligible = self._eligible_knowledge_base_resolver.resolve(grant=grant)
                    targets = build_retrieval_targets(eligible.knowledge_base_ids)
                    retrieval_target_ids = targets.knowledge_base_ids
                else:
                    # Compatibility seam for isolated legacy tests and admin tooling.
                    # The production Container always injects the resolver.
                    retrieval_target_ids = tuple(sorted(set(grant.knowledge_base_ids)))
                if retrieval_target_ids:
                    capture_kwargs = dict(
                        request_id=envelope.request_context.request_id,
                        trace_id=envelope.request_context.trace_id,
                        grant=grant,
                        retrieval_target_ids=retrieval_target_ids,
                    )
                    if structured_business_lookup:
                        capture_kwargs["allow_structured_business_lookup"] = True
                    capture = self._snapshot_service.capture(**capture_kwargs)
                    versions = {
                        item.kb_id: item.document_index_version_id
                        for item in capture.snapshot.knowledge_bases
                    }
                    descriptors = self._catalog.build_from_snapshot(
                        grant=grant,
                        registry=registry,
                        capture=capture,
                        release_id=self._release_id,
                        allow_structured_business_lookup=structured_business_lookup,
                    )
                    if tuple(item.resource_id for item in descriptors) != retrieval_target_ids:
                        raise AuthorizedResourceRoutingError(
                            "RESOURCE_ROUTING_RETRIEVAL_TARGET_BINDING_MISMATCH"
                        )
                else:
                    versions = {}
                    descriptors = ()
            except EligibleKnowledgeBaseResolverError as exc:
                raise AuthorizedResourceRoutingError(exc.code) from exc
            except ResourceCatalogError as exc:
                raise AuthorizedResourceRoutingError(exc.code) from exc
            except Exception as exc:
                code = getattr(exc, "code", "RESOURCE_ROUTING_SNAPSHOT_UNAVAILABLE")
                raise AuthorizedResourceRoutingError(str(code)) from exc
        else:
            try:
                if self._index_version_for_kb is None or self._knowledge_bases is None:
                    raise RuntimeError("legacy routing dependency unavailable")
                versions = {
                    kb_id: self._index_version_for_kb(kb_id) for kb_id in grant.knowledge_base_ids
                }
            except Exception as exc:
                raise AuthorizedResourceRoutingError(
                    "RESOURCE_ROUTING_INDEX_VERSION_UNAVAILABLE"
                ) from exc
            try:
                descriptors = self._catalog.build(
                    grant=grant,
                    registry=registry,
                    knowledge_bases=self._knowledge_bases(),
                    release_id=str(self._release_id),
                    index_versions_by_kb=versions,
                    require_active_index_versions=self._require_active_index_versions,
                    allow_structured_business_lookup=structured_business_lookup,
                )
            except ResourceCatalogError as exc:
                raise AuthorizedResourceRoutingError(exc.code) from exc
        selection_mode: ResourceSelectionMode = (
            "all_authorized" if mainline_targets_enabled else requested.selection_mode
        )
        hard_scope = selection_mode == "scoped"
        if self._semantic_routing_enabled and hard_scope:
            explicitly_requested_kb_ids = frozenset(requested.knowledge_base_ids)
            descriptors = tuple(
                descriptor
                for descriptor in descriptors
                if descriptor.resource_id in explicitly_requested_kb_ids
            )
        active_resource_ids = tuple(descriptor.resource_id for descriptor in descriptors)
        requested_ids = active_resource_ids if hard_scope else ()
        knowledge_queries = tuple(
            goal.standalone_query
            for goal in plan.goals
            if goal.goal_type == "knowledge.question_answer"
        )
        selection_query = (
            "\n".join(knowledge_queries)
            if has_knowledge_record_composite_binding(grant) and knowledge_queries
            else plan.query_resolution.effective_query
        )
        signals = (
            ResourceSelectionSignals()
            if self._semantic_routing_enabled or selection_mode == "all_authorized"
            else _signals_from_route(selection_query, descriptors)
        )
        has_unready_resource = capture is None and any(
            not is_active_index_version(index_version) for index_version in versions.values()
        )
        if self._require_active_index_versions and has_unready_resource:
            has_active_match = bool(
                signals.routing_terms or signals.business_domains or signals.entity_types
            )
            if selection_mode == "auto" and not has_active_match:
                raise AuthorizedResourceRoutingError("RESOURCE_ROUTING_INDEX_CATALOG_INCOMPLETE")
        max_selected = (
            AUTO_MAX_SELECTED
            if self._semantic_routing_enabled
            else (
                ALL_AUTHORIZED_MAX_SELECTED
                if selection_mode == "all_authorized"
                else (
                    min(ALL_AUTHORIZED_MAX_SELECTED, max(1, len(requested_ids)))
                    if hard_scope
                    else AUTO_MAX_SELECTED
                )
            )
        )
        ranked_candidates: tuple[AuthorizedResourceRankSeed, ...] | None = None
        selector_version = None
        semantic_degraded = False
        if self._semantic_routing_enabled:
            try:
                ranked_candidates = (
                    self._semantic_ranked_candidates(
                        capture=capture,
                        allowed_kb_ids=active_resource_ids,
                        query=selection_query,
                        max_selected=max_selected,
                    )
                    if active_resource_ids
                    else ()
                )
                selector_version = AUTHORIZED_RESOURCE_SEMANTIC_SELECTOR_VERSION
            except AuthorizedResourceRoutingError as exc:
                if exc.code not in {
                    "KNOWLEDGE_BASE_SEMANTIC_SELECTION_UNAVAILABLE",
                    "RESOURCE_ROUTING_SEMANTIC_UNAVAILABLE",
                }:
                    raise
                semantic_degraded = True
                # The downstream KnowledgeSkillScopeV1 contract accepts the same
                # bounded auto-selection width.  Keep the fallback inside that
                # contract instead of expanding to the all-authorized fanout.
                max_selected = AUTO_MAX_SELECTED
                logger.warning(
                    "semantic knowledge-base selection unavailable; using bounded authorized fanout",
                    extra={
                        "request_id": envelope.request_context.request_id,
                        "reason_code": exc.code,
                    },
                )
        try:
            selector_values: dict[str, Any] = dict(
                request_id=envelope.request_context.request_id,
                trace_id=envelope.request_context.trace_id,
                route_plan_id=plan.route_plan_id,
                route_plan_revision=plan.revision,
                scope_grant_id=grant.grant_id,
                scope_grant_hash=grant.grant_hash,
                authorized_resource_ids=active_resource_ids,
                requested_resource_ids=requested_ids,
                hard_scope_applied=hard_scope,
                descriptors=descriptors,
                signals=signals,
                max_selected=max_selected,
            )
            if selector_version is not None:
                selector_values["selector_version"] = selector_version
                selector_values["ranked_candidates"] = ranked_candidates
            selection = self._selector.select(**selector_values)
        except ResourceSelectionError as exc:
            raise AuthorizedResourceRoutingError(exc.code) from exc
        if semantic_degraded:
            selection = selection.model_copy(
                update={
                    "reason_codes": tuple(
                        sorted(
                            {
                                *selection.reason_codes,
                                "RESOURCE_SELECTION_SEMANTIC_DEGRADED",
                            }
                        )
                    )
                }
            )
        if (
            mainline_targets_enabled
            and not self._semantic_routing_enabled
            and tuple(selection.selected_resource_ids) != retrieval_target_ids
        ):
            raise AuthorizedResourceRoutingError(
                "RESOURCE_ROUTING_RETRIEVAL_TARGET_SELECTION_MISMATCH"
            )
        if capture is not None and not set(selection.selected_resource_ids).issubset(
            item.kb_id for item in capture.snapshot.knowledge_bases
        ):
            raise AuthorizedResourceRoutingError("RESOURCE_ROUTING_SELECTION_OUTSIDE_SNAPSHOT")
        descriptor_by_id = {item.resource_id: item for item in descriptors}
        snapshot = capture.snapshot if capture is not None else None
        snapshot_ref = (
            ArtifactRef(
                artifact_id=snapshot.snapshot_id,
                revision=1,
                artifact_hash=snapshot.snapshot_hash,
            )
            if snapshot is not None
            else None
        )
        return ResourceRoutingDecision(
            selection_mode=selection_mode,
            plan=selection,
            selected_resource_names=tuple(
                descriptor_by_id[resource_id].name
                for resource_id in selection.selected_resource_ids
                if resource_id in descriptor_by_id
            ),
            duration_ms=max(0, int((time.monotonic() - started) * 1000)),
            knowledge_base_snapshot_ref=snapshot_ref,
            knowledge_base_snapshot=snapshot,
            scope_grant=(grant if snapshot is not None else None),
            selected_source_bindings=(
                tuple(
                    sorted(
                        (
                            KnowledgeBaseSourceBinding(
                                source_id=descriptor_by_id[resource_id].source_id,
                                kb_id=resource_id,
                                document_ids=_document_ids_for_source(
                                    registry,
                                    descriptor_by_id[resource_id].source_id,
                                ),
                            )
                            for resource_id in selection.selected_resource_ids
                        ),
                        key=lambda item: (item.source_id, item.kb_id, item.document_ids),
                    )
                )
                if snapshot is not None
                else ()
            ),
            auth_session_id=(
                envelope.actor_context.auth_session_id if snapshot is not None else None
            ),
            identity_version=(
                envelope.actor_context.identity_version if snapshot is not None else None
            ),
        )

    def _semantic_ranked_candidates(
        self,
        *,
        capture: Any,
        allowed_kb_ids: tuple[str, ...],
        query: str,
        max_selected: int,
    ) -> tuple[AuthorizedResourceRankSeed, ...]:
        if capture is None or self._semantic_selector is None:
            raise AuthorizedResourceRoutingError("RESOURCE_ROUTING_SEMANTIC_UNAVAILABLE")
        if not allowed_kb_ids:
            return ()
        refs_by_kb = {item.kb_id: item for item in capture.snapshot.knowledge_bases}
        if not set(allowed_kb_ids).issubset(refs_by_kb):
            raise AuthorizedResourceRoutingError("RESOURCE_ROUTING_SEMANTIC_UNAVAILABLE")
        try:
            matches = self._semantic_selector.select(
                profile_index_version_ids_by_kb={
                    kb_id: refs_by_kb[kb_id].profile_index_version_id for kb_id in allowed_kb_ids
                },
                query=query,
                allowed_kb_ids=allowed_kb_ids,
                top_k=max_selected,
                expected_profile_version_ids_by_kb={
                    kb_id: refs_by_kb[kb_id].profile_version_id for kb_id in allowed_kb_ids
                },
            )
        except KnowledgeBaseSemanticSelectorError as exc:
            raise AuthorizedResourceRoutingError(exc.code) from exc
        allowed = set(allowed_kb_ids)
        if (
            len(matches) > max_selected
            or len({item.kb_id for item in matches}) != len(matches)
            or not {item.kb_id for item in matches}.issubset(allowed)
            or any(
                match.profile_version_id != refs_by_kb[match.kb_id].profile_version_id
                for match in matches
            )
        ):
            raise AuthorizedResourceRoutingError("RESOURCE_ROUTING_SEMANTIC_OUT_OF_BOUNDS")
        if not matches:
            return ()
        # ProfileIndex is already the governed semantic model for this boundary.
        # Preserve its frozen-snapshot cosine order instead of exporting profile
        # metadata to a second chat model with a different source-lineage contract.
        return tuple(
            AuthorizedResourceRankSeed(
                resource_id=match.kb_id,
                score=_confidence_score((match.similarity_score + 1.0) / 2.0),
                reason_codes=("RESOURCE_MATCH_SEMANTIC_PROFILE",),
            )
            for match in matches
        )

    @staticmethod
    def bind_answer_service(
        answer_service: Any,
        decision: ResourceRoutingDecision,
    ) -> Any:
        if answer_service is None:
            raise AuthorizedResourceRoutingError("RESOURCE_ROUTING_RETRIEVER_UNAVAILABLE")
        if decision.plan.outcome != "selected":
            raise AuthorizedResourceRoutingError("RESOURCE_ROUTING_NO_CANDIDATE")
        return _ResourceBoundAnswerService(
            answer_service,
            decision,
        )


class _ResourceBoundAnswerService:
    def __init__(self, delegate: Any, decision: ResourceRoutingDecision) -> None:
        self._delegate = delegate
        self._decision = decision

    def answer(self, query: str, kb_id: str, **kwargs: Any) -> Any:
        bound_kwargs = dict(kwargs)
        if self._decision.knowledge_base_snapshot is not None:
            bound_kwargs["knowledge_base_snapshot"] = self._decision.knowledge_base_snapshot
            bound_kwargs["knowledge_base_scope_grant"] = self._decision.scope_grant
            bound_kwargs["knowledge_base_source_bindings"] = self._decision.selected_source_bindings
            bound_kwargs["knowledge_base_auth_session_id"] = self._decision.auth_session_id
            bound_kwargs["knowledge_base_identity_version"] = self._decision.identity_version
        result = self._delegate.answer(
            query,
            kb_id,
            resource_ids=self._decision.plan.selected_resource_ids,
            **bound_kwargs,
        )
        result.resource_routing_decision = self._decision
        return result

    def stream_answer(self, query: str, kb_id: str, **kwargs: Any) -> Any:
        bound_kwargs = dict(kwargs)
        if self._decision.knowledge_base_snapshot is not None:
            bound_kwargs["knowledge_base_snapshot"] = self._decision.knowledge_base_snapshot
            bound_kwargs["knowledge_base_scope_grant"] = self._decision.scope_grant
            bound_kwargs["knowledge_base_source_bindings"] = self._decision.selected_source_bindings
            bound_kwargs["knowledge_base_auth_session_id"] = self._decision.auth_session_id
            bound_kwargs["knowledge_base_identity_version"] = self._decision.identity_version
        result = self._delegate.stream_answer(
            query,
            kb_id,
            resource_ids=self._decision.plan.selected_resource_ids,
            **bound_kwargs,
        )
        result.resource_routing_decision = self._decision
        return result

    def __getattr__(self, name: str) -> Any:
        return getattr(self._delegate, name)


def _document_ids_for_source(registry: Any, source_id: str) -> tuple[str, ...]:
    source = registry.enabled_source(source_id)
    if source is None:
        raise AuthorizedResourceRoutingError("RESOURCE_ROUTING_SOURCE_BINDING_UNAVAILABLE")
    if source.document_ids and len(source.knowledge_base_ids) != 1:
        raise AuthorizedResourceRoutingError("RESOURCE_ROUTING_DOCUMENT_SCOPE_AMBIGUOUS")
    return tuple(sorted(source.document_ids))


def _signals_from_route(
    effective_query: str,
    descriptors: tuple[ResourceDescriptor, ...],
) -> ResourceSelectionSignals:
    normalized_query = _normalize(effective_query)
    terms: set[str] = set()
    domains: set[str] = set()
    entity_types: set[str] = set()
    for descriptor in descriptors:
        equivalent = {
            _normalize(term) for term in search_terms(effective_query, descriptor.resource_id)
        }
        candidates = (
            descriptor.name,
            *descriptor.routing_terms,
            *descriptor.business_domains,
            *descriptor.entity_types,
        )
        for candidate in candidates:
            normalized_candidate = _normalize(candidate)
            if normalized_candidate and (
                normalized_candidate in normalized_query or normalized_candidate in equivalent
            ):
                terms.add(candidate)
        domains.update(
            domain
            for domain in descriptor.business_domains
            if _normalize(domain) in normalized_query
        )
        entity_types.update(
            entity_type
            for entity_type in descriptor.entity_types
            if _normalize(entity_type) in normalized_query
        )
    return ResourceSelectionSignals(
        routing_terms=tuple(sorted(terms)),
        business_domains=tuple(sorted(domains)),
        entity_types=tuple(sorted(entity_types)),
    )


def _normalize(value: str) -> str:
    return "".join(value.strip().lower().split())


def _confidence_score(value: float) -> int:
    bounded = max(0.0, min(1.0, float(value)))
    return int(round(bounded * 1_000_000))
