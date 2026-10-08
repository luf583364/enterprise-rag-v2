"""Versioned, request-bound Execution target; legacy route is a projection only."""

from __future__ import annotations

from datetime import date
from typing import Literal
from types import MappingProxyType

from pydantic import BaseModel, ConfigDict, Field, model_validator
from app.domain.query_routing.hashing import canonical_sha256
from app.domain.query_routing.route_plan import UnmappedRequirementRefV1
from app.domain.context.temporary_attachment_scope import (
    TEMPORARY_ATTACHMENT_FULL_TEXT_GOAL,
    TEMPORARY_ATTACHMENT_TARGETED_GOAL,
)
from app.domain.query_routing.query_handling_policy import ExecutionCompatibility

ExecutionTarget = Literal[
    "conversation",
    "document",
    "record_lookup",
    "business_analysis",
    "legacy_hybrid",
    "knowledge_record",
    "web_search",
]
LEGACY_ROUTE_BY_TARGET = MappingProxyType(
    {
        "conversation": "chat",
        "document": "doc",
        "record_lookup": "db",
        "business_analysis": "business",
        "legacy_hybrid": "hybrid",
        "knowledge_record": "hybrid",
        "web_search": "web_search",
    }
)
TARGET_BY_LEGACY_ROUTE = MappingProxyType(
    {
        route: target
        for target, route in LEGACY_ROUTE_BY_TARGET.items()
        if target not in {"knowledge_record", "web_search"}
    }
)


class ExecutionResolutionError(PermissionError):
    def __init__(self, code: str) -> None:
        self.code = code
        super().__init__(code)


def target_for_goal_types(
    goal_types: set[str],
    *,
    structured_file_lookup: bool = False,
    legacy_hybrid_enabled: bool = True,
    knowledge_record_enabled: bool = False,
) -> ExecutionTarget:
    """One governed support declaration for QR facts and Execution binding."""
    conversation = {"conversation.social_reply", "conversation.history_recall"}
    analysis = {"business.descriptive_analysis", "business.comparison", "delivery.report_request"}
    known = (
        conversation
        | analysis
        | {
            "knowledge.question_answer",
            "business.order.lookup",
            "web.search",
        }
    )
    if not goal_types or not goal_types.issubset(known):
        raise ExecutionResolutionError("GOAL_MAPPING_NOT_AVAILABLE")
    if goal_types.issubset(conversation):
        return "conversation"
    if goal_types == {"knowledge.question_answer"}:
        return "document"
    if goal_types == {"web.search"}:
        return "web_search"
    if goal_types == {"business.order.lookup"}:
        return "document" if structured_file_lookup else "record_lookup"
    if goal_types == {"knowledge.question_answer", "business.order.lookup"}:
        if knowledge_record_enabled:
            return "knowledge_record"
        if not legacy_hybrid_enabled:
            raise ExecutionResolutionError("COMPOSITE_GOAL_MAPPING_NOT_AVAILABLE")
        return "legacy_hybrid"
    if goal_types.issubset(analysis):
        return "business_analysis"
    raise ExecutionResolutionError("COMPOSITE_GOAL_MAPPING_NOT_AVAILABLE")


def execution_compatibility_for_goals(
    goal_types: tuple[str, ...],
    *,
    legacy_hybrid_enabled: bool = True,
    knowledge_record_enabled: bool = False,
) -> ExecutionCompatibility:
    if goal_types in {
        (TEMPORARY_ATTACHMENT_FULL_TEXT_GOAL,),
        (TEMPORARY_ATTACHMENT_TARGETED_GOAL,),
    }:
        return ExecutionCompatibility(outcome="available")
    try:
        target_for_goal_types(
            set(goal_types),
            legacy_hybrid_enabled=legacy_hybrid_enabled,
            knowledge_record_enabled=knowledge_record_enabled,
        )
    except ExecutionResolutionError as exc:
        return ExecutionCompatibility(outcome="unavailable", reason_codes=(exc.code,))
    return ExecutionCompatibility(outcome="available")


class ExecutionIntentBinding(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    route_plan_id: str
    route_plan_revision: int
    route_plan_hash: str
    grant_id: str
    grant_hash: str
    request_id: str
    trace_id: str
    actor_id: str
    role: str
    workspace: Literal["knowledge", "business", "hybrid", "conversation"]
    release_id: str
    capability_registry_version: str
    data_profile_version: str
    source_binding_version: str
    authorized_capability_ids: tuple[str, ...]
    authorized_source_ids: tuple[str, ...]
    authorized_entity_ids: tuple[str, ...]
    knowledge_base_ids: tuple[str, ...]
    document_ids: tuple[str, ...]
    attachment_refs: tuple[str, ...]
    row_policy_refs: tuple[str, ...]
    field_policy_refs: tuple[str, ...]
    period_start: date | None = None
    period_end: date | None = None
    reason_codes: tuple[str, ...]


class GoalExecutionResolution(ExecutionIntentBinding):
    schema_version: Literal["goal-execution-resolution.v1"] = "goal-execution-resolution.v1"
    target: ExecutionTarget
    goal_ids: tuple[str, ...] = Field(min_length=1, max_length=32)

    @property
    def route(self) -> str:
        """Compatibility presentation only; never the native dispatch input."""
        return LEGACY_ROUTE_BY_TARGET[self.target]


class GoalCapabilityBindingV1(BaseModel):
    """One authorized Goal instance, before any executable node is compiled."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    goal_id: str
    requirement_id: str
    ordinal: int = Field(ge=1, le=32)
    goal_type: str
    goal_grant_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    capability_ids: tuple[str, ...]
    disposition: Literal[
        "candidate",
        "analysis_only",
        "delivery_only",
        "unavailable",
        "needs_clarification",
        "blocked",
    ]

    @model_validator(mode="after")
    def _capability_shape(self) -> "GoalCapabilityBindingV1":
        if self.capability_ids != tuple(sorted(set(self.capability_ids))):
            raise ValueError("goal capability ids must be sorted and unique")
        if self.disposition != "candidate" and self.capability_ids:
            raise ValueError("non-candidate goal cannot advertise executable capabilities")
        if self.disposition == "candidate" and not self.capability_ids:
            raise ValueError("candidate goal must name a capability")
        return self


class GoalExecutionResolutionV2(BaseModel):
    """Non-executable instance binding; legacy single-target resolution stays intact."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    schema_version: Literal["goal-execution-resolution.v2"] = "goal-execution-resolution.v2"
    request_id: str
    trace_id: str
    actor_id: str
    route_plan_id: str
    route_plan_revision: int = Field(ge=1)
    route_plan_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    route_disposition: Literal["proceed", "clarify"] = "proceed"
    pending_state_id: str | None = None
    pending_state_hash: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")
    grant_id: str
    grant_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    release_id: str
    capability_registry_version: str
    bindings: tuple[GoalCapabilityBindingV1, ...] = Field(min_length=1, max_length=32)
    unmapped_requirements: tuple[UnmappedRequirementRefV1, ...] = ()
    content_hash: str = Field(pattern=r"^[0-9a-f]{64}$")

    @classmethod
    def build(cls, **values: object) -> "GoalExecutionResolutionV2":
        payload = {
            "schema_version": "goal-execution-resolution.v2",
            "route_disposition": "proceed",
            "pending_state_id": None,
            "pending_state_hash": None,
            **values,
        }
        payload["bindings"] = [item.model_dump(mode="json") for item in values["bindings"]]
        payload["unmapped_requirements"] = [
            item.model_dump(mode="json") for item in values.get("unmapped_requirements", ())
        ]
        return cls(**payload, content_hash=canonical_sha256(payload))

    @model_validator(mode="after")
    def _preserve_every_instance(self) -> "GoalExecutionResolutionV2":
        if (self.route_disposition == "clarify") != (self.pending_state_id is not None):
            raise ValueError("clarification binding requires pending state identity")
        if (self.pending_state_id is None) != (self.pending_state_hash is None):
            raise ValueError("pending state id and hash must be paired")
        partial_statuses = {"needs_clarification", "blocked"}
        if self.route_disposition == "proceed" and any(
            item.disposition in partial_statuses for item in self.bindings
        ):
            raise ValueError("proceed binding cannot contain pending goals")
        if self.route_disposition == "clarify" and not any(
            item.disposition == "needs_clarification" for item in self.bindings
        ):
            raise ValueError("clarification binding must retain a missing goal")
        if len(set(self.goal_ids)) != len(self.bindings):
            raise ValueError("goal binding ids must be unique")
        requirements = (*self.bindings, *self.unmapped_requirements)
        if len({item.requirement_id for item in requirements}) != len(requirements):
            raise ValueError("goal binding requirement ids must be unique")
        ordinals = tuple(item.ordinal for item in self.bindings)
        if len(set(ordinals)) != len(ordinals) or ordinals != tuple(sorted(ordinals)):
            raise ValueError("goal binding ordinals must be ordered and unique")
        if sorted(item.ordinal for item in requirements) != list(range(1, len(requirements) + 1)):
            raise ValueError("all requirement ordinals must be preserved")
        if self.content_hash != canonical_sha256(self.model_dump(exclude={"content_hash"})):
            raise ValueError("goal execution resolution content hash mismatch")
        return self

    @property
    def goal_ids(self) -> tuple[str, ...]:
        return tuple(binding.goal_id for binding in self.bindings)
