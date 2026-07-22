"""Strict candidate contract for optional LLM semantic mapping.

The model has no SQL/tool authority. A candidate is untrusted until the normal
planner validation and governed query builder both accept it.
"""

from __future__ import annotations

from datetime import date
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.domain.analytics.time_model import ComparisonType


class SemanticPlanCandidate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    analysis_type: Literal[
        "total",
        "trend",
        "ranking",
        "distribution",
        "contribution",
        "listing",
    ]
    metric_ids: list[str]
    dimension_ids: list[str] = Field(default_factory=list)
    time_expression: str
    comparison: ComparisonType = ComparisonType.none
    top_n: int | None = Field(default=None, ge=1, le=100)
    filters: dict[str, str] = Field(default_factory=dict)
    clarification_reason: str | None = None

    @field_validator("metric_ids")
    @classmethod
    def _require_unique_metrics(cls, value: list[str]) -> list[str]:
        if not value or len(value) != len(set(value)):
            raise ValueError("metric_ids must be non-empty and unique")
        return value

    @field_validator("dimension_ids")
    @classmethod
    def _require_unique_dimensions(cls, value: list[str]) -> list[str]:
        if len(value) != len(set(value)):
            raise ValueError("dimension_ids must be unique")
        return value


def candidate_to_plan_payload(
    candidate: SemanticPlanCandidate,
    *,
    reference_date: date,
    requested_by_role: str,
    plan_id: str,
    relative_time_enabled: bool = False,
) -> dict:
    """Resolve candidate time through the deterministic parser.

    Returning a plain payload keeps this module independent from planner.py;
    AnalyticsQueryPlan performs the final schema validation in the caller.
    """

    from app.domain.analytics.time_model import resolve_time_expression

    resolution = resolve_time_expression(
        candidate.time_expression,
        reference_date=reference_date,
        relative_periods=relative_time_enabled,
    )
    if resolution.time_range is None or resolution.missing_slots:
        raise ValueError(
            "semantic candidate has unresolved time: " + ",".join(resolution.missing_slots)
        )
    comparison = candidate.comparison
    if resolution.comparison_time_range is not None:
        comparison = ComparisonType.explicit_period
    return {
        "plan_id": plan_id,
        "analysis_type": candidate.analysis_type,
        "metric_ids": candidate.metric_ids,
        "dimension_ids": candidate.dimension_ids,
        "time_range": resolution.time_range,
        "comparison": comparison,
        "comparison_time_range": resolution.comparison_time_range,
        "granularity": resolution.granularity,
        "top_n": candidate.top_n,
        "filters": candidate.filters,
        "requested_by_role": requested_by_role,
    }
