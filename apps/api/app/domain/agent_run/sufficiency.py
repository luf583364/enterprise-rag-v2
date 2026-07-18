"""Deterministic evidence sufficiency checks; no LLM or session-memory access."""

from __future__ import annotations

from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from app.domain.agent_run.evidence import EvidenceBundle

SufficiencyOutcome = Literal[
    "sufficient", "requery", "clarify", "conflict", "stop_with_limitations"
]


class SufficiencyScope(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    permission_scope: str
    entity_refs: list[str] = Field(default_factory=list)
    period_start: date | None = None
    period_end: date | None = None
    minimum_data_as_of: datetime | None = None


class SufficiencyDecision(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    outcome: SufficiencyOutcome
    requirement_coverage: dict[str, Literal["covered", "missing"]]
    missing_requirement_ids: list[str] = Field(default_factory=list)
    reason_codes: list[str] = Field(default_factory=list)


class EvidenceSufficiencyJudge:
    """Checks only declared evidence requirements and governed scope."""

    def judge(
        self,
        bundle: EvidenceBundle,
        scope: SufficiencyScope,
        *,
        new_evidence_available: bool = True,
    ) -> SufficiencyDecision:
        if _has_scope_mismatch(bundle, scope):
            return SufficiencyDecision(
                outcome="clarify",
                requirement_coverage=bundle.requirement_coverage,
                reason_codes=["EVIDENCE_SCOPE_MISMATCH"],
            )
        if _has_conflict(bundle):
            return SufficiencyDecision(
                outcome="conflict",
                requirement_coverage=bundle.requirement_coverage,
                reason_codes=["EVIDENCE_NUMERIC_CONFLICT"],
            )
        missing = [
            requirement_id
            for requirement_id, status in bundle.requirement_coverage.items()
            if status != "covered"
        ]
        if not missing:
            return SufficiencyDecision(
                outcome="sufficient",
                requirement_coverage=bundle.requirement_coverage,
            )
        if not new_evidence_available:
            return SufficiencyDecision(
                outcome="stop_with_limitations",
                requirement_coverage=bundle.requirement_coverage,
                missing_requirement_ids=missing,
                reason_codes=["NO_NEW_EVIDENCE_AVAILABLE"],
            )
        return SufficiencyDecision(
            outcome="requery",
            requirement_coverage=bundle.requirement_coverage,
            missing_requirement_ids=missing,
            reason_codes=["REQUIREMENT_EVIDENCE_MISSING"],
        )


def _has_scope_mismatch(bundle: EvidenceBundle, scope: SufficiencyScope) -> bool:
    for item in bundle.items:
        if (
            item.permission_scope != scope.permission_scope
            or item.entity_refs != scope.entity_refs
            or item.period_start != scope.period_start
            or item.period_end != scope.period_end
            or item.data_as_of is None
            or (scope.minimum_data_as_of is not None and item.data_as_of < scope.minimum_data_as_of)
        ):
            return True
    return False


def _has_conflict(bundle: EvidenceBundle) -> bool:
    values: dict[tuple[str, str], set[str]] = {}
    for item in bundle.items:
        for metric_id, value in _numeric_values(item.content):
            values.setdefault((item.requirement_id, metric_id), set()).add(value)
    return any(len(distinct_values) > 1 for distinct_values in values.values())


def _numeric_values(content: object) -> list[tuple[str, str]]:
    if not isinstance(content, dict):
        return []
    result = content.get("result")
    if not isinstance(result, dict):
        return []
    kpis = result.get("kpis")
    if not isinstance(kpis, list):
        return []
    return [
        (str(kpi.get("id")), str(kpi.get("value")))
        for kpi in kpis
        if isinstance(kpi, dict) and kpi.get("id") is not None and kpi.get("value") is not None
    ]
