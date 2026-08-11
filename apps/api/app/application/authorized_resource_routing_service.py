"""Primary Execution seam for request-scoped authorized resource selection."""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime
import time
from typing import Any

from pydantic import BaseModel, ConfigDict

from app.application.authorized_resource_catalog import (
    AuthorizedResourceCatalog,
    ResourceCatalogError,
    is_active_index_version,
)
from app.application.route_plan_service import RoutePlanningResult
from app.domain.agent_run.resource_selection import (
    AuthorizedResourceSelector,
    ResourceDescriptor,
    ResourceSelectionError,
    ResourceSelectionPlan,
    ResourceSelectionSignals,
)
from app.domain.knowledge_base.registry import KnowledgeBase
from app.domain.query_routing.query_envelope import QueryEnvelope, ResourceSelectionMode
from app.domain.query_routing.scope_registry_provider import (
    ScopeRegistryContext,
    ScopeRegistryProvider,
)

AUTO_MAX_SELECTED = 3
ALL_AUTHORIZED_MAX_SELECTED = 10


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


class AuthorizedResourceRoutingService:
    """Bind one verified RoutePlan/ScopeGrant to a bounded retrieval subset."""

    def __init__(
        self,
        *,
        registry_provider: ScopeRegistryProvider,
        knowledge_bases: Callable[[], list[KnowledgeBase]],
        release_id: str,
        index_version_for_kb: Callable[[str], str],
        require_active_index_versions: bool = False,
        clock: Callable[[], datetime] | None = None,
        catalog: AuthorizedResourceCatalog | None = None,
        selector: AuthorizedResourceSelector | None = None,
    ) -> None:
        self._registry_provider = registry_provider
        self._knowledge_bases = knowledge_bases
        self._release_id = release_id
        self._index_version_for_kb = index_version_for_kb
        self._require_active_index_versions = require_active_index_versions
        self._clock = clock or (lambda: datetime.now(UTC))
        self._catalog = catalog or AuthorizedResourceCatalog()
        self._selector = selector or AuthorizedResourceSelector()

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
        if not any(goal.goal_type == "knowledge.question_answer" for goal in plan.goals):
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

        registry = self._registry_provider.snapshot(
            ScopeRegistryContext(
                actor_id=envelope.actor_context.actor_id,
                role=envelope.actor_context.role,
                workspace_preference=envelope.workspace_preference,
            )
        )
        try:
            versions = {
                kb_id: self._index_version_for_kb(kb_id)
                for kb_id in grant.knowledge_base_ids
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
                release_id=self._release_id,
                index_versions_by_kb=versions,
                require_active_index_versions=self._require_active_index_versions,
            )
        except ResourceCatalogError as exc:
            raise AuthorizedResourceRoutingError(exc.code) from exc
        selection_mode = requested.selection_mode
        hard_scope = selection_mode == "scoped"
        active_resource_ids = tuple(descriptor.resource_id for descriptor in descriptors)
        requested_ids = active_resource_ids if hard_scope else ()
        signals = (
            ResourceSelectionSignals()
            if selection_mode == "all_authorized"
            else _signals_from_route(plan.query_resolution.effective_query, descriptors)
        )
        has_unready_resource = any(
            not is_active_index_version(index_version)
            for index_version in versions.values()
        )
        if self._require_active_index_versions and has_unready_resource:
            has_active_match = bool(
                signals.routing_terms or signals.business_domains or signals.entity_types
            )
            if selection_mode == "auto" and not has_active_match:
                raise AuthorizedResourceRoutingError(
                    "RESOURCE_ROUTING_INDEX_CATALOG_INCOMPLETE"
                )
        max_selected = (
            ALL_AUTHORIZED_MAX_SELECTED
            if selection_mode == "all_authorized"
            else (
                min(ALL_AUTHORIZED_MAX_SELECTED, max(1, len(requested_ids)))
                if hard_scope
                else AUTO_MAX_SELECTED
            )
        )
        try:
            selection = self._selector.select(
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
        except ResourceSelectionError as exc:
            raise AuthorizedResourceRoutingError(exc.code) from exc
        descriptor_by_id = {item.resource_id: item for item in descriptors}
        return ResourceRoutingDecision(
            selection_mode=selection_mode,
            plan=selection,
            selected_resource_names=tuple(
                descriptor_by_id[resource_id].name
                for resource_id in selection.selected_resource_ids
                if resource_id in descriptor_by_id
            ),
            duration_ms=max(0, int((time.monotonic() - started) * 1000)),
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
        result = self._delegate.answer(
            query,
            kb_id,
            resource_ids=self._decision.plan.selected_resource_ids,
            **kwargs,
        )
        result.resource_routing_decision = self._decision
        return result

    def stream_answer(self, query: str, kb_id: str, **kwargs: Any) -> Any:
        result = self._delegate.stream_answer(
            query,
            kb_id,
            resource_ids=self._decision.plan.selected_resource_ids,
            **kwargs,
        )
        result.resource_routing_decision = self._decision
        return result

    def __getattr__(self, name: str) -> Any:
        return getattr(self._delegate, name)


def _signals_from_route(
    effective_query: str,
    descriptors: tuple[ResourceDescriptor, ...],
) -> ResourceSelectionSignals:
    normalized_query = _normalize(effective_query)
    terms: set[str] = set()
    domains: set[str] = set()
    entity_types: set[str] = set()
    for descriptor in descriptors:
        candidates = (
            descriptor.name,
            *descriptor.routing_terms,
            *descriptor.business_domains,
            *descriptor.entity_types,
        )
        for candidate in candidates:
            normalized_candidate = _normalize(candidate)
            if normalized_candidate and normalized_candidate in normalized_query:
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
