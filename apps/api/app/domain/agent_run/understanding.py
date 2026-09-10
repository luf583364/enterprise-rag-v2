"""Untrusted semantic interpretation for an AgentRun.

The LLM may only fill this candidate DTO. It cannot select a source, assign a
role, form a database query, or produce an executable tool invocation.
"""

from __future__ import annotations

import json
from typing import Annotated, Literal, Protocol

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

from app.domain.agent_run.models import ContextPacket
from app.domain.query_routing.intent_taxonomy import IntentFamily, IntentSubtype


_MAX_UNDERSTANDING_RESPONSE_CHARS = 65_536
ReportCandidateStr = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]


class DeliverableSpec(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    response_mode: Literal["answer_only", "inline_analysis", "report_only", "analysis_and_report"]
    inline_components: list[
        Literal["summary", "kpi", "chart", "table_preview", "citations", "limitations"]
    ] = Field(default_factory=list)
    report_mode: Literal["none", "offer", "auto"] = "none"
    report_type: str | None = None
    report_detail: Literal["summary", "full"] = "summary"
    export_formats: list[Literal["pdf", "xlsx"]] = Field(default_factory=list)


class SlotCandidate(BaseModel):
    """Untrusted semantic slot candidate; never an authoritative slot value."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    slot_type: Literal["business_identifier", "time_scope", "entity", "comparison_basis"]
    value: str = Field(min_length=1, max_length=512)


class GoalUnderstandingCandidate(BaseModel):
    """One untrusted user-outcome candidate emitted by the understanding model."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    candidate_id: str = Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")
    ordinal: int = Field(ge=1, le=32)
    goal_type: str = Field(pattern=r"^[a-z][a-z0-9_]*(?:\.[a-z][a-z0-9_]*)+$")
    objective: str = Field(min_length=1, max_length=1_000)
    standalone_query: str = Field(min_length=1, max_length=16_000)
    entity_mentions: tuple[str, ...] = Field(default_factory=tuple, max_length=16)
    time_expression: str | None = Field(default=None, max_length=256)
    slot_candidates: tuple[SlotCandidate, ...] = Field(default_factory=tuple, max_length=16)
    depends_on_candidate_ids: tuple[str, ...] = Field(default_factory=tuple, max_length=16)
    confidence: float = Field(ge=0.0, le=1.0)


class UnderstandingCandidate(BaseModel):
    """Strict, non-executable candidate emitted by semantic understanding."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    workspace_candidate: Literal["knowledge", "business", "hybrid", "general_chat", "clarify"]
    task_candidate: str
    intent_families: tuple[IntentFamily, ...] = Field(default_factory=tuple, max_length=7)
    intent_subtypes: tuple[IntentSubtype, ...] = Field(default_factory=tuple, max_length=2)
    # Compatibility-only input for the current flag-off policy. New semantic
    # routing must use intent_families/intent_subtypes and the governed maps.
    capability_candidates: list[str] = Field(default_factory=list, max_length=8)
    entity_mentions: list[str] = Field(default_factory=list, max_length=16)
    time_expression: str | None = None
    goal_candidates: tuple[GoalUnderstandingCandidate, ...] = Field(
        default_factory=tuple,
        max_length=32,
    )
    desired_output: Literal["answer", "analysis", "report"] = "answer"
    deliverable_spec: DeliverableSpec
    # Report fields are untrusted semantic candidates. Deterministic resolvers
    # and authorization must produce the governed report_scope separately.
    report_kind: Literal["standard", "ad_hoc"] | None = None
    report_family: ReportCandidateStr | None = Field(default=None, max_length=128)
    report_period: ReportCandidateStr | None = Field(default=None, max_length=256)
    period_mode: Literal["completed", "current_to_date", "exact"] | None = None
    analysis_reference_candidate: ReportCandidateStr | None = Field(
        default=None,
        max_length=512,
    )
    missing_information: list[str] = Field(default_factory=list, max_length=8)
    confidence: float = Field(ge=0.0, le=1.0)

    @model_validator(mode="after")
    def _goal_candidates_form_a_stable_dag(self) -> "UnderstandingCandidate":
        if len(self.intent_families) != len(set(self.intent_families)):
            raise ValueError("intent families must be unique")
        if len(self.intent_subtypes) != len(set(self.intent_subtypes)):
            raise ValueError("intent subtypes must be unique")
        has_analytical_delivery = IntentFamily.ANALYTICAL_DELIVERY in self.intent_families
        if has_analytical_delivery and not self.intent_subtypes:
            raise ValueError("analytical delivery requires a subtype")
        if self.intent_subtypes and not has_analytical_delivery:
            raise ValueError("intent subtype requires analytical delivery")
        if IntentFamily.OTHER in self.intent_families and len(self.intent_families) > 1:
            raise ValueError("other intent family must be exclusive")
        if not self.goal_candidates:
            return self
        candidate_ids = [item.candidate_id for item in self.goal_candidates]
        if len(candidate_ids) != len(set(candidate_ids)):
            raise ValueError("goal candidate ids must be unique")
        ordinals = [item.ordinal for item in self.goal_candidates]
        if ordinals != list(range(1, len(self.goal_candidates) + 1)):
            raise ValueError("goal candidate ordinals must be contiguous")
        known = set(candidate_ids)
        ordinal_by_id = {item.candidate_id: item.ordinal for item in self.goal_candidates}
        for item in self.goal_candidates:
            if set(item.depends_on_candidate_ids) - known:
                raise ValueError("goal candidate dependency must be local")
            if any(
                ordinal_by_id[dependency_id] >= item.ordinal
                for dependency_id in item.depends_on_candidate_ids
            ):
                raise ValueError("goal candidate dependency must precede dependent goal")
        return self

    @classmethod
    def empty(cls) -> "UnderstandingCandidate":
        return cls(
            workspace_candidate="clarify",
            task_candidate="unknown",
            deliverable_spec=DeliverableSpec(response_mode="answer_only"),
            missing_information=["semantic_understanding_unavailable"],
            confidence=0.0,
        )


class SemanticUnderstander(Protocol):
    def generate(self, query: str, memory: list) -> str: ...


class SemanticUnderstanding:
    """Fail-safe adapter around the existing LLM generator seam."""

    def __init__(self, understander: SemanticUnderstander | None = None) -> None:
        self._understander = understander

    def understand(self, packet: ContextPacket) -> UnderstandingCandidate:
        if self._understander is None:
            return UnderstandingCandidate.empty()
        try:
            raw = self._understander.generate(packet.effective_query, packet.selected_turns)
        except Exception:
            return UnderstandingCandidate.empty()
        return parse_understanding_candidate(raw)


def parse_understanding_candidate(raw: str) -> UnderstandingCandidate:
    """Parse one bounded, whole-response JSON object or fail closed."""

    response = str(raw or "")
    if len(response) > _MAX_UNDERSTANDING_RESPONSE_CHARS:
        return UnderstandingCandidate.empty()
    text = response.strip()
    if not text:
        return UnderstandingCandidate.empty()
    try:
        payload = json.loads(text)
    except (TypeError, ValueError, json.JSONDecodeError):
        return UnderstandingCandidate.empty()
    if not isinstance(payload, dict):
        return UnderstandingCandidate.empty()
    try:
        candidate = UnderstandingCandidate.model_validate(payload)
    except (TypeError, ValueError):
        return UnderstandingCandidate.empty()
    return candidate if candidate.confidence >= 0.6 else UnderstandingCandidate.empty()
