"""Versioned, request-bound Execution target; legacy route is a projection only."""

from __future__ import annotations

from datetime import date
from typing import Literal
from types import MappingProxyType

from pydantic import BaseModel, ConfigDict, Field
from app.domain.context.temporary_attachment_scope import (
    TEMPORARY_ATTACHMENT_FULL_TEXT_GOAL,
    TEMPORARY_ATTACHMENT_TARGETED_GOAL,
)
from app.domain.query_routing.query_handling_policy import ExecutionCompatibility

ExecutionTarget = Literal[
    "conversation", "document", "record_lookup", "business_analysis", "legacy_hybrid"
]
LEGACY_ROUTE_BY_TARGET = MappingProxyType(
    {
        "conversation": "chat",
        "document": "doc",
        "record_lookup": "db",
        "business_analysis": "business",
        "legacy_hybrid": "hybrid",
    }
)
TARGET_BY_LEGACY_ROUTE = MappingProxyType({v: k for k, v in LEGACY_ROUTE_BY_TARGET.items()})


class ExecutionResolutionError(PermissionError):
    def __init__(self, code: str) -> None:
        self.code = code
        super().__init__(code)


def target_for_goal_types(
    goal_types: set[str],
    *,
    structured_file_lookup: bool = False,
) -> ExecutionTarget:
    """One governed support declaration for QR facts and Execution binding."""
    conversation = {"conversation.social_reply", "conversation.history_recall"}
    analysis = {"business.descriptive_analysis", "business.comparison", "delivery.report_request"}
    known = conversation | analysis | {"knowledge.question_answer", "business.order.lookup"}
    if not goal_types or not goal_types.issubset(known):
        raise ExecutionResolutionError("GOAL_MAPPING_NOT_AVAILABLE")
    if goal_types.issubset(conversation):
        return "conversation"
    if goal_types == {"knowledge.question_answer"}:
        return "document"
    if goal_types == {"business.order.lookup"}:
        return "document" if structured_file_lookup else "record_lookup"
    if goal_types == {"knowledge.question_answer", "business.order.lookup"}:
        return "legacy_hybrid"
    if goal_types.issubset(analysis):
        return "business_analysis"
    raise ExecutionResolutionError("COMPOSITE_GOAL_MAPPING_NOT_AVAILABLE")


def execution_compatibility_for_goals(goal_types: tuple[str, ...]) -> ExecutionCompatibility:
    if goal_types in {
        (TEMPORARY_ATTACHMENT_FULL_TEXT_GOAL,),
        (TEMPORARY_ATTACHMENT_TARGETED_GOAL,),
    }:
        return ExecutionCompatibility(outcome="available")
    try:
        target_for_goal_types(set(goal_types))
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
