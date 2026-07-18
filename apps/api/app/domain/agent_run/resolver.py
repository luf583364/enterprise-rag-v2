"""Deterministic resolution of an untrusted semantic candidate."""

from __future__ import annotations

import re
from datetime import date
from typing import Literal, Protocol

from pydantic import BaseModel, ConfigDict, Field

from app.domain.agent_run.models import ContextPacket
from app.domain.agent_run.understanding import UnderstandingCandidate
from app.domain.analytics.time_model import TimeRange, resolve_time_expression


class EntityReference(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    entity_id: str
    display_name: str
    entity_type: str


class SourceBindingReference(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    binding_id: str
    status: Literal["draft", "owner_confirmed", "enabled", "unavailable"]


class EvaluationFrame(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    current_period: TimeRange
    benchmarks: list[Literal["previous_period", "year_over_year", "business_target"]]
    evaluation_rule: str


class ResolvedUnderstanding(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    candidate: UnderstandingCandidate
    entity_refs: list[EntityReference] = Field(default_factory=list)
    time_range: TimeRange | None = None
    comparison_time_range: TimeRange | None = None
    source_binding: SourceBindingReference | None = None
    evaluation_frame: EvaluationFrame | None = None
    missing_slots: list[str] = Field(default_factory=list)


class ApprovedEntityRegistry(Protocol):
    def resolve(self, mentions: list[str]) -> list[EntityReference]: ...


class ApprovedSourceBindingRegistry(Protocol):
    def resolve(self, workspace: str) -> SourceBindingReference | None: ...


class EmptyEntityRegistry:
    def resolve(self, mentions: list[str]) -> list[EntityReference]:
        del mentions
        return []


class EmptySourceBindingRegistry:
    def resolve(self, workspace: str) -> SourceBindingReference | None:
        del workspace
        return None


_QUALITY_JUDGMENT_RE = re.compile(r"(?:好不好|怎么样|优[秀异]|差|增长|下降|表现)")


class DeterministicResolver:
    """Binds only approved registry values; it never trusts LLM identifiers."""

    def __init__(
        self,
        *,
        entity_registry: ApprovedEntityRegistry | None = None,
        source_binding_registry: ApprovedSourceBindingRegistry | None = None,
        reference_date: date,
    ) -> None:
        self._entity_registry = entity_registry or EmptyEntityRegistry()
        self._source_binding_registry = source_binding_registry or EmptySourceBindingRegistry()
        self._reference_date = reference_date

    def resolve(
        self, candidate: UnderstandingCandidate, packet: ContextPacket
    ) -> ResolvedUnderstanding:
        missing: list[str] = []
        entity_refs = self._entity_registry.resolve(candidate.entity_mentions)
        if candidate.entity_mentions and not entity_refs:
            missing.append("entity")

        time_resolution = resolve_time_expression(
            candidate.time_expression or "", reference_date=self._reference_date
        )
        missing.extend(time_resolution.missing_slots)

        source_binding = None
        if candidate.workspace_candidate in {"business", "hybrid"}:
            source_binding = self._source_binding_registry.resolve(candidate.workspace_candidate)
            if source_binding is None or source_binding.status != "enabled":
                missing.append("source_binding")

        evaluation_frame = _evaluation_frame(
            query=packet.effective_query,
            time_range=time_resolution.time_range,
            comparison_time_range=time_resolution.comparison_time_range,
            missing=missing,
        )
        return ResolvedUnderstanding(
            candidate=candidate,
            entity_refs=entity_refs,
            time_range=time_resolution.time_range,
            comparison_time_range=time_resolution.comparison_time_range,
            source_binding=source_binding,
            evaluation_frame=evaluation_frame,
            missing_slots=list(dict.fromkeys(missing)),
        )


def _evaluation_frame(
    *,
    query: str,
    time_range: TimeRange | None,
    comparison_time_range: TimeRange | None,
    missing: list[str],
) -> EvaluationFrame | None:
    if not _QUALITY_JUDGMENT_RE.search(query):
        return None
    benchmarks: list[Literal["previous_period", "year_over_year", "business_target"]] = []
    if "同比" in query or comparison_time_range is not None:
        benchmarks.append("year_over_year")
    if "环比" in query:
        benchmarks.append("previous_period")
    if "目标" in query:
        benchmarks.append("business_target")
    if not benchmarks:
        missing.append("evaluation_benchmark")
        return None
    if time_range is None:
        return None
    return EvaluationFrame(
        current_period=time_range,
        benchmarks=benchmarks,
        evaluation_rule=";".join(benchmarks),
    )
