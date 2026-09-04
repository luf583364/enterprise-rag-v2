"""Pure, deterministic disposition policy for Query Routing.

The policy consumes already-governed facts.  It does not read conversation
memory or natural-language queries, and it cannot call a model, registry,
database, retriever, authorization service, or execution tool.
"""

from __future__ import annotations

from typing import Literal, TypeAlias

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.domain.agent_run.understanding import UnderstandingCandidate
from app.domain.query_routing.intent_taxonomy import (
    IntentFamily,
    UNSUPPORTED_INTENT_SUBTYPES,
)

QueryHandlingAction: TypeAlias = Literal[
    "route",
    "route_composite",
    "governed_plan",
    "unsupported",
    "clarify",
    "reject",
    "unavailable",
    "direct_answer_no_tools",
]

SEMANTIC_UNDERSTANDING_UNAVAILABLE = "SEMANTIC_UNDERSTANDING_UNAVAILABLE"


class GoalMappingFacts(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    goal_types: tuple[str, ...] = Field(default_factory=tuple, max_length=32)
    mapping_origin: Literal["explicit_candidate", "taxonomy", "none"] = "none"
    all_registered: bool = False
    dag_valid: bool = False

    @model_validator(mode="after")
    def _mapping_shape_is_consistent(self) -> "GoalMappingFacts":
        if len(self.goal_types) != len(set(self.goal_types)):
            raise ValueError("goal types must be unique")
        if self.mapping_origin == "none" and self.goal_types:
            raise ValueError("unmapped facts cannot contain goal types")
        if self.mapping_origin != "none" and not self.goal_types:
            raise ValueError("mapped facts require goal types")
        return self


class SlotResolutionFacts(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    missing_requirements: tuple[str, ...] = Field(default_factory=tuple, max_length=32)


class ExecutionCompatibility(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    outcome: Literal["available", "unavailable", "not_applicable"]
    reason_codes: tuple[str, ...] = Field(default_factory=tuple, max_length=16)


class PolicyAccessFacts(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    outcome: Literal["not_evaluated", "full", "partial", "denied", "prohibited"]
    reason_codes: tuple[str, ...] = Field(default_factory=tuple, max_length=16)


class QueryHandlingDecision(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    action: QueryHandlingAction
    goal_types: tuple[str, ...] = Field(default_factory=tuple, max_length=32)
    reason_codes: tuple[str, ...] = Field(min_length=1, max_length=32)
    missing_requirements: tuple[str, ...] = Field(default_factory=tuple, max_length=32)


def decide_query_handling(
    *,
    candidate: UnderstandingCandidate,
    goal_mapping: GoalMappingFacts,
    slot_resolution: SlotResolutionFacts,
    execution_compatibility: ExecutionCompatibility,
    policy_access: PolicyAccessFacts,
) -> QueryHandlingDecision:
    """Select one controlled action from immutable facts."""

    goals = goal_mapping.goal_types
    if policy_access.outcome == "prohibited":
        return _decision(
            "reject",
            goals,
            policy_access.reason_codes or ("OPERATION_PROHIBITED",),
        )
    if candidate.confidence < 0.6 or candidate.workspace_candidate == "clarify":
        return _decision(
            "clarify",
            goals,
            ("SEMANTIC_CANDIDATE_UNAVAILABLE",),
            missing=("semantic_understanding",),
        )
    if _is_understood_but_unsupported(candidate, goal_mapping):
        return _decision("unsupported", goals, ("CAPABILITY_NOT_AVAILABLE",))
    if not goal_mapping.all_registered or not goal_mapping.dag_valid:
        return _decision("unsupported", goals, ("CAPABILITY_NOT_AVAILABLE",))
    if slot_resolution.missing_requirements:
        return _decision(
            "clarify",
            goals,
            ("REQUIRED_SLOT_MISSING",),
            missing=slot_resolution.missing_requirements,
        )
    if policy_access.outcome == "denied":
        return _decision(
            "reject",
            goals,
            policy_access.reason_codes or ("SCOPE_NOT_AVAILABLE",),
        )
    if (
        policy_access.outcome == "partial"
        and "AUTHORIZED_GOALS_LIMITED" in policy_access.reason_codes
    ):
        return _decision("reject", goals, ("AUTHORIZED_GOALS_LIMITED",))
    if execution_compatibility.outcome == "unavailable":
        return _decision(
            "unsupported",
            goals,
            execution_compatibility.reason_codes or ("CAPABILITY_NOT_AVAILABLE",),
        )
    if goals == ("conversation.social_reply",):
        return _decision(
            "direct_answer_no_tools",
            goals,
            ("DIRECT_ANSWER_NO_TOOLS",),
        )
    if goal_mapping.mapping_origin == "taxonomy":
        return _decision("governed_plan", goals, ("TAXONOMY_GOAL_MAPPED",))
    if len(goals) > 1:
        return _decision(
            "route_composite",
            goals,
            ("REGISTERED_COMPOSITE_GOALS_ROUTED",),
        )
    return _decision("route", goals, ("REGISTERED_GOAL_ROUTED",))


def _is_understood_but_unsupported(
    candidate: UnderstandingCandidate,
    mapping: GoalMappingFacts,
) -> bool:
    del mapping
    return IntentFamily.OTHER in candidate.intent_families or bool(
        set(candidate.intent_subtypes) & UNSUPPORTED_INTENT_SUBTYPES
    )


def _decision(
    action: QueryHandlingAction,
    goal_types: tuple[str, ...],
    reason_codes: tuple[str, ...],
    *,
    missing: tuple[str, ...] = (),
) -> QueryHandlingDecision:
    return QueryHandlingDecision(
        action=action,
        goal_types=goal_types,
        reason_codes=tuple(dict.fromkeys(reason_codes)),
        missing_requirements=tuple(dict.fromkeys(missing)),
    )
