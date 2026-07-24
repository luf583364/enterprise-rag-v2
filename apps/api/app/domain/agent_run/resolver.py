"""Deterministic resolution of an untrusted semantic candidate."""

from __future__ import annotations

import re
import hashlib
from datetime import date
from typing import Literal, Protocol

from pydantic import BaseModel, ConfigDict, Field

from app.domain.agent_run.models import ContextPacket
from app.domain.agent_run.understanding import UnderstandingCandidate
from app.domain.analytics.time_model import TimeRange, resolve_time_expression
from app.domain.db.slots import extract_slots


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
    resolved_slot_refs: list[str] = Field(default_factory=list)
    deterministic_rule_hits: list[str] = Field(default_factory=list)
    candidate_conflicts: list[str] = Field(default_factory=list)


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
        compact_date_range_enabled: bool = False,
        relative_time_enabled: bool = False,
    ) -> None:
        self._entity_registry = entity_registry or EmptyEntityRegistry()
        self._source_binding_registry = source_binding_registry or EmptySourceBindingRegistry()
        self._reference_date = reference_date
        self._compact_date_range_enabled = compact_date_range_enabled
        self._relative_time_enabled = relative_time_enabled

    def resolve(
        self,
        candidate: UnderstandingCandidate,
        packet: ContextPacket,
    ) -> ResolvedUnderstanding:
        missing: list[str] = []
        rule_hits: list[str] = []
        conflicts: list[str] = []
        resolved_slot_refs: list[str] = []

        query_entity_refs = self._entity_registry.resolve([packet.effective_query])
        candidate_mentions = list(
            dict.fromkeys(
                [
                    *candidate.entity_mentions,
                    *(
                        mention
                        for goal in candidate.goal_candidates
                        for mention in goal.entity_mentions
                    ),
                ]
            )
        )
        candidate_entity_refs = self._entity_registry.resolve(candidate_mentions)
        entity_refs = query_entity_refs or candidate_entity_refs
        if query_entity_refs:
            rule_hits.append("ENTITY_REGISTRY_MATCH")
            if candidate_mentions and {item.entity_id for item in query_entity_refs} != {
                item.entity_id for item in candidate_entity_refs
            }:
                conflicts.append("ENTITY_CANDIDATE_OVERRIDDEN")
        if candidate_mentions and not entity_refs:
            missing.append("entity")

        query_time_resolution = resolve_time_expression(
            packet.effective_query,
            reference_date=self._reference_date,
            compact_same_year_ranges=self._compact_date_range_enabled,
            relative_periods=self._relative_time_enabled,
        )
        candidate_time_expression = _candidate_time_expression(candidate)
        candidate_time_resolution = resolve_time_expression(
            candidate_time_expression,
            reference_date=self._reference_date,
            compact_same_year_ranges=self._compact_date_range_enabled,
            relative_periods=self._relative_time_enabled,
        )
        time_resolution = (
            query_time_resolution
            if query_time_resolution.time_range is not None
            else candidate_time_resolution
        )
        if query_time_resolution.time_range is not None:
            rule_hits.append("TIME_EXPRESSION_DETERMINISTIC")
            if (
                candidate_time_resolution.time_range is not None
                and candidate_time_resolution.time_range != query_time_resolution.time_range
            ):
                conflicts.append("TIME_CANDIDATE_OVERRIDDEN")
        missing.extend(time_resolution.missing_slots)
        if time_resolution.time_range is not None:
            resolved_slot_refs.append(
                _slot_ref(
                    "time_scope",
                    f"{time_resolution.time_range.start.isoformat()}:{time_resolution.time_range.end.isoformat()}",
                )
            )

        db_slots = extract_slots(packet.effective_query)
        business_identifier = (
            db_slots.order_number
            or db_slots.express_no
            or db_slots.brand_number
            or db_slots.driver_name
        )
        candidate_identifiers = {
            slot.value
            for goal in candidate.goal_candidates
            for slot in goal.slot_candidates
            if slot.slot_type == "business_identifier"
        }
        if business_identifier:
            rule_hits.append("BUSINESS_IDENTIFIER_DETERMINISTIC")
            resolved_slot_refs.append(_slot_ref("business_identifier", business_identifier))
            if candidate_identifiers and candidate_identifiers != {business_identifier}:
                conflicts.append("BUSINESS_IDENTIFIER_CANDIDATE_OVERRIDDEN")

        if (
            time_resolution.comparison_time_range is not None
            or "同比" in packet.effective_query
            or "环比" in packet.effective_query
        ):
            rule_hits.append("COMPARISON_BASIS_DETERMINISTIC")
            resolved_slot_refs.append(_slot_ref("comparison_basis", packet.effective_query))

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
            resolved_slot_refs=list(dict.fromkeys(resolved_slot_refs)),
            deterministic_rule_hits=list(dict.fromkeys(rule_hits)),
            candidate_conflicts=list(dict.fromkeys(conflicts)),
        )


def _candidate_time_expression(candidate: UnderstandingCandidate) -> str:
    if candidate.time_expression:
        return candidate.time_expression
    return next(
        (item.time_expression for item in candidate.goal_candidates if item.time_expression),
        "",
    )


def _slot_ref(slot_type: str, value: str) -> str:
    digest = hashlib.sha256(value.encode("utf-8")).hexdigest()[:24]
    return f"slot:{slot_type}:{digest}"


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
