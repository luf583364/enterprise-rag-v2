"""Deterministic narrowing of an authorized knowledge-resource scope.

This module belongs to Execution.  It consumes only safe routing signals and
an already-authorized resource ID set.  It does not authorize, retrieve, call a
model, or compose Evidence.
"""

from __future__ import annotations

from typing import Annotated, Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    field_validator,
    model_validator,
)

from app.domain.query_routing.hashing import canonical_sha256

AUTO_MAX_SELECTED = 3

RESOURCE_DESCRIPTOR_SCHEMA_VERSION = "resource-descriptor.v2"
RESOURCE_SELECTION_PLAN_SCHEMA_VERSION = "resource-selection-plan.v1"
AUTHORIZED_RESOURCE_SELECTOR_VERSION = "authorized-resource-selector.v1"
AUTHORIZED_RESOURCE_SEMANTIC_SELECTOR_VERSION = "authorized-resource-semantic-selector.v1"

NonEmptyStr = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]
ContractId = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1, max_length=256),
]
RetrievalCapability = Literal["dense", "sparse", "hybrid", "table_fact", "graph"]
SelectionStrategy = Literal[
    "explicit_scope_ranked",
    "deterministic_ranked",
    "bounded_authorized_fanout",
    "no_candidate",
]
AuthorizedResourceSelectorVersion = Literal[
    "authorized-resource-selector.v1",
    "authorized-resource-semantic-selector.v1",
]


class _ContractModel(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class ResourceDescriptor(_ContractModel):
    """Safe catalog metadata for one logical knowledge resource."""

    schema_version: Literal[RESOURCE_DESCRIPTOR_SCHEMA_VERSION] = RESOURCE_DESCRIPTOR_SCHEMA_VERSION
    resource_id: ContractId
    source_id: ContractId
    name: NonEmptyStr
    description: str = Field(default="", max_length=2_000)
    business_domains: tuple[NonEmptyStr, ...] = Field(default_factory=tuple, max_length=32)
    entity_types: tuple[NonEmptyStr, ...] = Field(default_factory=tuple, max_length=32)
    routing_terms: tuple[NonEmptyStr, ...] = Field(default_factory=tuple, max_length=128)
    retrieval_capabilities: tuple[RetrievalCapability, ...] = Field(
        min_length=1,
        max_length=5,
    )
    capability_ids: tuple[NonEmptyStr, ...] = Field(default_factory=tuple, max_length=8)
    priority: int = Field(default=0, ge=0, le=100)
    release_id: NonEmptyStr
    index_version: NonEmptyStr

    @field_validator(
        "business_domains",
        "entity_types",
        "routing_terms",
        "retrieval_capabilities",
        "capability_ids",
    )
    @classmethod
    def _normalize_set_fields(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        if len(value) != len(set(value)):
            raise ValueError("descriptor set fields must be sorted and unique")
        return tuple(sorted(value))

    @field_validator("description")
    @classmethod
    def _strip_description(cls, value: str) -> str:
        return value.strip()


class ResourceSelectionSignals(_ContractModel):
    """Governed semantic hints produced before the Execution selection step."""

    routing_terms: tuple[NonEmptyStr, ...] = Field(default_factory=tuple, max_length=64)
    business_domains: tuple[NonEmptyStr, ...] = Field(default_factory=tuple, max_length=16)
    entity_types: tuple[NonEmptyStr, ...] = Field(default_factory=tuple, max_length=16)

    @field_validator("routing_terms", "business_domains", "entity_types")
    @classmethod
    def _normalize_set_fields(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        if len(value) != len(set(value)):
            raise ValueError("selection signals must be sorted and unique")
        return tuple(sorted(value))


class ResourceSelectionCandidate(_ContractModel):
    resource_id: ContractId
    source_id: ContractId
    rank: int = Field(ge=1)
    score: int = Field(ge=0)
    priority: int = Field(ge=0, le=100)
    reason_codes: tuple[NonEmptyStr, ...] = Field(default_factory=tuple, max_length=16)

    @field_validator("reason_codes")
    @classmethod
    def _reason_codes_are_sorted_unique(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        if value != tuple(sorted(set(value))):
            raise ValueError("candidate reason codes must be sorted and unique")
        return value


class AuthorizedResourceRankSeed(_ContractModel):
    """Safe ordered seed; the authoritative selector still creates the Plan."""

    resource_id: ContractId
    score: int = Field(ge=0, le=1_000_000)
    reason_codes: tuple[NonEmptyStr, ...] = Field(default_factory=tuple, max_length=16)

    @field_validator("reason_codes")
    @classmethod
    def _reason_codes_are_sorted_unique(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        if value != tuple(sorted(set(value))):
            raise ValueError("rank seed reason codes must be sorted and unique")
        return value


class ResourceSelectionPlan(_ContractModel):
    """Immutable, request-scoped plan that can only narrow a ScopeGrant."""

    schema_version: Literal[RESOURCE_SELECTION_PLAN_SCHEMA_VERSION] = (
        RESOURCE_SELECTION_PLAN_SCHEMA_VERSION
    )
    selection_plan_id: ContractId
    request_id: ContractId
    trace_id: ContractId
    route_plan_id: ContractId
    route_plan_revision: int = Field(ge=1)
    scope_grant_id: ContractId
    scope_grant_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    selector_version: AuthorizedResourceSelectorVersion = AUTHORIZED_RESOURCE_SELECTOR_VERSION
    catalog_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    strategy: SelectionStrategy
    outcome: Literal["selected", "no_candidate"]
    hard_scope_applied: bool
    eligible_resource_ids: tuple[ContractId, ...] = Field(default_factory=tuple)
    selected_resource_ids: tuple[ContractId, ...] = Field(default_factory=tuple)
    candidates: tuple[ResourceSelectionCandidate, ...] = Field(default_factory=tuple)
    max_selected: int = Field(ge=1, le=10)
    reason_codes: tuple[NonEmptyStr, ...] = Field(default_factory=tuple, max_length=16)

    @field_validator("eligible_resource_ids", "reason_codes")
    @classmethod
    def _set_fields_are_sorted_unique(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        if value != tuple(sorted(set(value))):
            raise ValueError("selection plan set fields must be sorted and unique")
        return value

    @field_validator("selected_resource_ids")
    @classmethod
    def _ranked_ids_are_unique(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        if len(value) != len(set(value)):
            raise ValueError("selected resource IDs must be unique")
        return value

    @model_validator(mode="after")
    def _validate_plan(self) -> "ResourceSelectionPlan":
        if self.request_id != self.trace_id:
            raise ValueError("request_id must equal trace_id during compatibility rollout")
        if len(self.selected_resource_ids) > self.max_selected:
            raise ValueError("selected resources exceed max_selected")
        if not set(self.selected_resource_ids).issubset(self.eligible_resource_ids):
            raise ValueError("selected resources must be a subset of eligible resources")
        candidate_ids = tuple(candidate.resource_id for candidate in self.candidates)
        if candidate_ids != self.selected_resource_ids:
            raise ValueError("candidate order must match selected resource order")
        if tuple(candidate.rank for candidate in self.candidates) != tuple(
            range(1, len(self.candidates) + 1)
        ):
            raise ValueError("candidate ranks must be contiguous")
        if self.outcome == "selected":
            if not self.selected_resource_ids:
                raise ValueError("selected outcome requires resources")
            if self.strategy == "no_candidate":
                raise ValueError("selected outcome cannot use no_candidate strategy")
        else:
            if self.selected_resource_ids or self.candidates:
                raise ValueError("no_candidate outcome cannot select resources")
            if self.strategy != "no_candidate":
                raise ValueError("no_candidate outcome requires no_candidate strategy")
        return self

    @property
    def plan_hash(self) -> str:
        return canonical_sha256(self)


class ResourceSelectionError(ValueError):
    """Safe fail-closed selector error."""

    def __init__(self, code: str) -> None:
        self.code = code
        super().__init__(code)


class AuthorizedResourceSelector:
    """Rank a bounded subset without crossing the authorized resource set."""

    def select(
        self,
        *,
        request_id: str,
        trace_id: str,
        route_plan_id: str,
        route_plan_revision: int,
        scope_grant_id: str,
        scope_grant_hash: str,
        authorized_resource_ids: tuple[str, ...],
        requested_resource_ids: tuple[str, ...],
        hard_scope_applied: bool,
        descriptors: tuple[ResourceDescriptor, ...],
        signals: ResourceSelectionSignals,
        max_selected: int = 3,
        selector_version: AuthorizedResourceSelectorVersion = AUTHORIZED_RESOURCE_SELECTOR_VERSION,
        ranked_candidates: tuple[AuthorizedResourceRankSeed, ...] | None = None,
    ) -> ResourceSelectionPlan:
        if not 1 <= max_selected <= 10:
            raise ResourceSelectionError("RESOURCE_SELECTION_LIMIT_INVALID")
        authorized = _as_unique_set(
            authorized_resource_ids,
            error_code="AUTHORIZED_RESOURCE_SCOPE_INVALID",
        )
        requested = _as_unique_set(
            requested_resource_ids,
            error_code="REQUESTED_RESOURCE_SCOPE_INVALID",
        )
        if not requested.issubset(authorized):
            raise ResourceSelectionError("REQUESTED_RESOURCE_OUTSIDE_AUTHORIZED_SCOPE")
        if requested and not hard_scope_applied:
            raise ResourceSelectionError("REQUESTED_RESOURCE_SCOPE_MODE_INVALID")
        semantic_ranking = selector_version == AUTHORIZED_RESOURCE_SEMANTIC_SELECTOR_VERSION
        if selector_version not in {
            AUTHORIZED_RESOURCE_SELECTOR_VERSION,
            AUTHORIZED_RESOURCE_SEMANTIC_SELECTOR_VERSION,
        }:
            raise ResourceSelectionError("RESOURCE_SELECTION_SELECTOR_VERSION_INVALID")
        if semantic_ranking != (ranked_candidates is not None):
            raise ResourceSelectionError("RESOURCE_SELECTION_RANKING_MODE_INVALID")

        descriptor_by_id: dict[str, ResourceDescriptor] = {}
        for descriptor in descriptors:
            if descriptor.resource_id in descriptor_by_id:
                raise ResourceSelectionError("RESOURCE_DESCRIPTOR_DUPLICATE")
            if descriptor.resource_id not in authorized:
                raise ResourceSelectionError("RESOURCE_DESCRIPTOR_OUTSIDE_AUTHORIZED_SCOPE")
            descriptor_by_id[descriptor.resource_id] = descriptor

        eligible = requested if hard_scope_applied else authorized
        eligible_ids = tuple(sorted(eligible))
        eligible_descriptors = tuple(
            descriptor_by_id[resource_id]
            for resource_id in eligible_ids
            if resource_id in descriptor_by_id
        )
        catalog_hash = canonical_sha256(
            [
                item.model_dump(mode="json")
                for item in sorted(
                    descriptors,
                    key=lambda descriptor: descriptor.resource_id,
                )
            ]
        )

        if semantic_ranking:
            assert ranked_candidates is not None
            ranked_ids = tuple(item.resource_id for item in ranked_candidates)
            if len(ranked_ids) != len(set(ranked_ids)):
                raise ResourceSelectionError("RESOURCE_SELECTION_RANK_DUPLICATE")
            if len(ranked_ids) > max_selected:
                raise ResourceSelectionError("RESOURCE_SELECTION_LIMIT_EXCEEDED")
            if not set(ranked_ids).issubset(eligible) or any(
                resource_id not in descriptor_by_id for resource_id in ranked_ids
            ):
                raise ResourceSelectionError("RESOURCE_SELECTION_RANK_OUT_OF_BOUNDS")
            ranked = tuple(
                _ScoredDescriptor(
                    descriptor_by_id[seed.resource_id],
                    score=seed.score,
                    reason_codes=seed.reason_codes,
                )
                for seed in ranked_candidates
            )
            return _plan(
                request_id=request_id,
                trace_id=trace_id,
                route_plan_id=route_plan_id,
                route_plan_revision=route_plan_revision,
                scope_grant_id=scope_grant_id,
                scope_grant_hash=scope_grant_hash,
                catalog_hash=catalog_hash,
                selector_version=selector_version,
                strategy=(
                    "no_candidate"
                    if not ranked
                    else "explicit_scope_ranked"
                    if hard_scope_applied
                    else "deterministic_ranked"
                ),
                outcome="selected" if ranked else "no_candidate",
                hard_scope_applied=hard_scope_applied,
                eligible_resource_ids=eligible_ids,
                ranked=ranked,
                max_selected=max_selected,
                reason_codes=(
                    ("RESOURCE_SELECTION_SEMANTIC",)
                    if ranked
                    else ("RESOURCE_SELECTION_NO_CANDIDATE",)
                ),
                signals=signals,
            )

        if not eligible_descriptors:
            return _plan(
                request_id=request_id,
                trace_id=trace_id,
                route_plan_id=route_plan_id,
                route_plan_revision=route_plan_revision,
                scope_grant_id=scope_grant_id,
                scope_grant_hash=scope_grant_hash,
                catalog_hash=catalog_hash,
                selector_version=selector_version,
                strategy="no_candidate",
                outcome="no_candidate",
                hard_scope_applied=hard_scope_applied,
                eligible_resource_ids=eligible_ids,
                ranked=(),
                max_selected=max_selected,
                reason_codes=("RESOURCE_SELECTION_NO_CANDIDATE",),
                signals=signals,
            )

        scored = tuple(
            _score_descriptor(descriptor, signals) for descriptor in eligible_descriptors
        )
        ranked_all = tuple(
            sorted(
                scored,
                key=lambda item: (
                    -item.score,
                    -item.descriptor.priority,
                    item.descriptor.resource_id,
                ),
            )
        )
        if hard_scope_applied:
            strategy: SelectionStrategy = "explicit_scope_ranked"
            ranked = ranked_all[:max_selected]
            reason_codes = ("RESOURCE_SELECTION_EXPLICIT_SCOPE",)
        else:
            positive = tuple(item for item in ranked_all if item.score > 0)
            if positive:
                strategy = "deterministic_ranked"
                ranked = positive[:max_selected]
                reason_codes = ("RESOURCE_SELECTION_DETERMINISTIC",)
            else:
                strategy = "bounded_authorized_fanout"
                ranked = ranked_all[:max_selected]
                reason_codes = ("RESOURCE_SELECTION_BOUNDED_FANOUT",)

        return _plan(
            request_id=request_id,
            trace_id=trace_id,
            route_plan_id=route_plan_id,
            route_plan_revision=route_plan_revision,
            scope_grant_id=scope_grant_id,
            scope_grant_hash=scope_grant_hash,
            catalog_hash=catalog_hash,
            selector_version=selector_version,
            strategy=strategy,
            outcome="selected",
            hard_scope_applied=hard_scope_applied,
            eligible_resource_ids=eligible_ids,
            ranked=ranked,
            max_selected=max_selected,
            reason_codes=reason_codes,
            signals=signals,
        )


class _ScoredDescriptor:
    def __init__(
        self,
        descriptor: ResourceDescriptor,
        *,
        score: int,
        reason_codes: tuple[str, ...],
    ) -> None:
        self.descriptor = descriptor
        self.score = score
        self.reason_codes = reason_codes


def _score_descriptor(
    descriptor: ResourceDescriptor,
    signals: ResourceSelectionSignals,
) -> _ScoredDescriptor:
    name = _normalize(descriptor.name)
    description = _normalize(descriptor.description)
    domains = {_normalize(item) for item in descriptor.business_domains}
    entity_types = {_normalize(item) for item in descriptor.entity_types}
    descriptor_terms = {_normalize(item) for item in descriptor.routing_terms}
    score = 0
    reasons: set[str] = set()

    for term in (_normalize(item) for item in signals.routing_terms):
        if any(
            term == candidate or term in candidate or candidate in term
            for candidate in descriptor_terms
        ):
            score += 12
            reasons.add("RESOURCE_MATCH_ROUTING_TERM")
        if term and term in name:
            score += 8
            reasons.add("RESOURCE_MATCH_NAME")
        if any(term == domain or term in domain or domain in term for domain in domains):
            score += 6
            reasons.add("RESOURCE_MATCH_BUSINESS_DOMAIN")
        if term and term in description:
            score += 2
            reasons.add("RESOURCE_MATCH_DESCRIPTION")

    for domain in (_normalize(item) for item in signals.business_domains):
        if domain in domains:
            score += 10
            reasons.add("RESOURCE_MATCH_BUSINESS_DOMAIN")

    for entity_type in (_normalize(item) for item in signals.entity_types):
        if entity_type in entity_types:
            score += 8
            reasons.add("RESOURCE_MATCH_ENTITY_TYPE")

    return _ScoredDescriptor(
        descriptor,
        score=score,
        reason_codes=tuple(sorted(reasons)),
    )


def _plan(
    *,
    request_id: str,
    trace_id: str,
    route_plan_id: str,
    route_plan_revision: int,
    scope_grant_id: str,
    scope_grant_hash: str,
    catalog_hash: str,
    selector_version: AuthorizedResourceSelectorVersion,
    strategy: SelectionStrategy,
    outcome: Literal["selected", "no_candidate"],
    hard_scope_applied: bool,
    eligible_resource_ids: tuple[str, ...],
    ranked: tuple[_ScoredDescriptor, ...],
    max_selected: int,
    reason_codes: tuple[str, ...],
    signals: ResourceSelectionSignals,
) -> ResourceSelectionPlan:
    selected_ids = tuple(item.descriptor.resource_id for item in ranked)
    selection_plan_id = (
        "resource-selection-"
        + canonical_sha256(
            {
                "request_id": request_id,
                "route_plan_id": route_plan_id,
                "route_plan_revision": route_plan_revision,
                "scope_grant_id": scope_grant_id,
                "scope_grant_hash": scope_grant_hash,
                "catalog_hash": catalog_hash,
                "selector_version": selector_version,
                "strategy": strategy,
                "eligible_resource_ids": eligible_resource_ids,
                "selected_resource_ids": selected_ids,
                "ranked_candidates": [
                    {
                        "resource_id": item.descriptor.resource_id,
                        "score": item.score,
                        "reason_codes": item.reason_codes,
                    }
                    for item in ranked
                ],
                "max_selected": max_selected,
                "signals": signals.model_dump(mode="json"),
            }
        )[:24]
    )
    return ResourceSelectionPlan(
        selection_plan_id=selection_plan_id,
        request_id=request_id,
        trace_id=trace_id,
        route_plan_id=route_plan_id,
        route_plan_revision=route_plan_revision,
        scope_grant_id=scope_grant_id,
        scope_grant_hash=scope_grant_hash,
        selector_version=selector_version,
        catalog_hash=catalog_hash,
        strategy=strategy,
        outcome=outcome,
        hard_scope_applied=hard_scope_applied,
        eligible_resource_ids=eligible_resource_ids,
        selected_resource_ids=selected_ids,
        candidates=tuple(
            ResourceSelectionCandidate(
                resource_id=item.descriptor.resource_id,
                source_id=item.descriptor.source_id,
                rank=rank,
                score=item.score,
                priority=item.descriptor.priority,
                reason_codes=item.reason_codes,
            )
            for rank, item in enumerate(ranked, start=1)
        ),
        max_selected=max_selected,
        reason_codes=tuple(sorted(reason_codes)),
    )


def _as_unique_set(values: tuple[str, ...], *, error_code: str) -> set[str]:
    cleaned = tuple(value.strip() for value in values)
    if any(not value for value in cleaned) or len(cleaned) != len(set(cleaned)):
        raise ResourceSelectionError(error_code)
    return set(cleaned)


def _normalize(value: str) -> str:
    return "".join(value.strip().lower().split())
