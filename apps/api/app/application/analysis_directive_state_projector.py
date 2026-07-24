"""Safe state projection for a future graph/checkpoint runtime."""

from __future__ import annotations

from typing import Literal

from pydantic import Field

from app.domain.query_routing.analysis_directive import (
    AnalysisDirective,
    AnalysisDirectiveDecision,
    AnalysisKind,
)
from app.domain.query_routing.query_envelope import ContractId, ContractModel, NonEmptyStr

ANALYSIS_DIRECTIVE_STATE_SCHEMA_VERSION = "analysis-directive-state.v1"


class AnalysisDirectiveStateProjection(ContractModel):
    schema_version: Literal[ANALYSIS_DIRECTIVE_STATE_SCHEMA_VERSION] = (
        ANALYSIS_DIRECTIVE_STATE_SCHEMA_VERSION
    )
    decision_id: ContractId
    outcome: Literal["ready", "not_required", "clarify", "rejected"]
    directive_ref: ContractId | None = None
    directive_hash: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")
    analysis_kind: AnalysisKind | None = None
    subject_count: int = Field(ge=0)
    dimension_requirement_count: int = Field(ge=0)
    reason_codes: tuple[NonEmptyStr, ...] = Field(min_length=1)


def project_analysis_directive_state(
    decision: AnalysisDirectiveDecision,
    directive: AnalysisDirective | None,
) -> AnalysisDirectiveStateProjection:
    if decision.outcome == "ready":
        if directive is None or decision.directive_ref != directive.to_ref():
            raise ValueError("ready Analysis directive state requires the matching artifact")
    elif directive is not None:
        raise ValueError("terminal Analysis directive state cannot carry an artifact")
    return AnalysisDirectiveStateProjection(
        decision_id=decision.decision_id,
        outcome=decision.outcome,
        directive_ref=directive.directive_id if directive is not None else None,
        directive_hash=directive.directive_hash if directive is not None else None,
        analysis_kind=directive.analysis_kind if directive is not None else None,
        subject_count=len(directive.subject_refs) if directive is not None else 0,
        dimension_requirement_count=(
            len(directive.dimension_requirements) if directive is not None else 0
        ),
        reason_codes=decision.reason_codes,
    )
