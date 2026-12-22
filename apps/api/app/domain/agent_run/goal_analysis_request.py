"""Sealed, request-local Evidence -> Analysis handoff for document Goals."""

from datetime import datetime
from typing import Literal

from pydantic import Field, model_validator

from app.domain.agent_run.analysis import AnalysisBudget
from app.domain.evidence.goal_evidence_status import GoalEvidenceStatusBatchV1
from app.domain.evidence.goal_evidence_view import (
    GoalDocumentEvidenceViewV1,
    GoalDocumentEvidenceViewV2,
    GoalDocumentEvidenceViewV3,
)
from app.domain.query_routing.analysis_directive import AnalysisDirective, AnalysisDirectiveDecision
from app.domain.query_routing.hashing import canonical_sha256
from app.domain.query_routing.query_envelope import ContractId, ContractModel
from app.domain.query_routing.route_plan import GoalSpecV2, RoutePlanV3
from app.domain.query_routing.continuation_route_plan import RoutePlanV4, RoutePlanV5


class GoalAnalysisEntryV1(ContractModel):
    goal: GoalSpecV2
    directive: AnalysisDirective
    decision: AnalysisDirectiveDecision

    @model_validator(mode="after")
    def _closed(self):
        if (
            self.goal.goal_type not in {"knowledge.question_answer", "business.order.lookup"}
            or self.goal.goal_type == "business.order.lookup"
            and {req.evidence_kind for req in self.goal.evidence_requirements if req.required}
            != {"governed_document"}
            or self.directive.analysis_kind != "grounded_answer"
            or self.directive.goal_refs != (self.goal.goal_id,)
            or self.directive.resolved_query != self.goal.standalone_query
            or self.directive.subject_refs != tuple(item.subject_id for item in self.goal.subjects)
            or self.decision.outcome != "ready"
            or self.decision.directive_ref != self.directive.to_ref()
        ):
            raise ValueError("Goal Analysis directive mismatch")
        return self


class GoalAnalysisRequestV1(ContractModel):
    schema_version: Literal["goal-analysis-request.v1"] = "goal-analysis-request.v1"
    request_id: ContractId
    trace_id: ContractId
    actor_id: ContractId
    release_id: ContractId
    route_plan_id: ContractId
    route_plan_revision: int = Field(ge=1)
    route_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    grant_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    status_batch: GoalEvidenceStatusBatchV1
    evidence_view: GoalDocumentEvidenceViewV1
    entries: tuple[GoalAnalysisEntryV1, ...] = Field(min_length=1, max_length=32)
    budget: AnalysisBudget
    handoff_at: datetime
    content_hash: str = Field(pattern=r"^[0-9a-f]{64}$")

    @classmethod
    def build(cls, **values: object) -> "GoalAnalysisRequestV1":
        payload = {"schema_version": "goal-analysis-request.v1", **values}
        normalized = cls.model_construct(**payload).model_dump(mode="json")
        return cls(**payload, content_hash=canonical_sha256(normalized))

    @model_validator(mode="after")
    def _closed(self):
        status, view = self.status_batch, self.evidence_view
        if (
            self.handoff_at.tzinfo is None
            or self.handoff_at.utcoffset() is None
            or status.outcome != "ready"
            or (
                status.request_id,
                status.trace_id,
                status.actor_id,
                status.release_id,
                status.route_hash,
                status.grant_hash,
                status.evidence_view_hash,
            )
            != (
                self.request_id,
                self.trace_id,
                self.actor_id,
                self.release_id,
                self.route_hash,
                self.grant_hash,
                view.content_hash,
            )
            or (
                view.request_id,
                view.trace_id,
                view.actor_id,
                view.release_id,
                view.route_hash,
                view.grant_hash,
            )
            != (
                self.request_id,
                self.trace_id,
                self.actor_id,
                self.release_id,
                self.route_hash,
                self.grant_hash,
            )
            or view.built_at > self.handoff_at
            or tuple(
                (entry.goal.ordinal, entry.goal.requirement_id, entry.goal.goal_id)
                for entry in self.entries
            )
            != tuple((item.ordinal, item.requirement_id, item.goal_id) for item in status.entries)
            or any(
                (entry.decision.route_plan_id, entry.decision.route_plan_revision)
                != (self.route_plan_id, self.route_plan_revision)
                for entry in self.entries
            )
            or len(view.items) != sum(len(item.evidence_ids) for item in status.entries)
            or self.content_hash
            != canonical_sha256(self.model_dump(mode="json", exclude={"content_hash"}))
        ):
            raise ValueError("Goal Analysis request lineage mismatch")
        for entry, item in zip(self.entries, status.entries):
            cited = tuple(
                evidence for evidence in view.items if evidence.goal_id == entry.goal.goal_id
            )
            if (
                item.outcome != "ready"
                or tuple(evidence.evidence_id for evidence in cited) != item.evidence_ids
                or tuple(evidence.citation.citation_id for evidence in cited) != item.citation_ids
            ):
                raise ValueError("Goal Analysis Evidence scope mismatch")
        return self


class GoalAnalysisRequestV2(ContractModel):
    """Keep the complete request; only covered, successful Goals enter Analysis."""

    schema_version: Literal["goal-analysis-request.v2"] = "goal-analysis-request.v2"
    request_id: ContractId
    trace_id: ContractId
    actor_id: ContractId
    release_id: ContractId
    route_plan_id: ContractId
    route_plan_revision: int = Field(ge=1)
    route_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    grant_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    status_batch: GoalEvidenceStatusBatchV1
    evidence_view: GoalDocumentEvidenceViewV2
    ready_entries: tuple[GoalAnalysisEntryV1, ...] = Field(min_length=1, max_length=32)
    terminal_goals: tuple[GoalSpecV2, ...] = Field(min_length=1, max_length=32)
    budget: AnalysisBudget
    handoff_at: datetime
    content_hash: str = Field(pattern=r"^[0-9a-f]{64}$")

    @classmethod
    def build(cls, **values: object) -> "GoalAnalysisRequestV2":
        payload = {"schema_version": "goal-analysis-request.v2", **values}
        normalized = cls.model_construct(**payload).model_dump(mode="json")
        return cls(**payload, content_hash=canonical_sha256(normalized))

    @model_validator(mode="after")
    def _closed(self):
        status, view = self.status_batch, self.evidence_view
        ready = {entry.goal.goal_id: entry for entry in self.ready_entries}
        terminal = {goal.goal_id: goal for goal in self.terminal_goals}
        if (
            self.handoff_at.tzinfo is None
            or self.handoff_at.utcoffset() is None
            or status.outcome != "not_ready"
            or (
                status.request_id,
                status.trace_id,
                status.actor_id,
                status.release_id,
                status.route_hash,
                status.grant_hash,
                status.evidence_view_hash,
            )
            != (
                self.request_id,
                self.trace_id,
                self.actor_id,
                self.release_id,
                self.route_hash,
                self.grant_hash,
                view.content_hash,
            )
            or (
                view.request_id,
                view.trace_id,
                view.actor_id,
                view.release_id,
                view.route_hash,
                view.grant_hash,
            )
            != (
                self.request_id,
                self.trace_id,
                self.actor_id,
                self.release_id,
                self.route_hash,
                self.grant_hash,
            )
            or view.built_at > self.handoff_at
            or tuple(ready) != view.eligible_goal_ids
            or len(ready) != len(self.ready_entries)
            or len(terminal) != len(self.terminal_goals)
            or set(ready) & set(terminal)
            or len(status.entries) != len(ready) + len(terminal)
            or tuple(entry.goal.ordinal for entry in self.ready_entries)
            != tuple(sorted(entry.goal.ordinal for entry in self.ready_entries))
            or tuple(goal.ordinal for goal in self.terminal_goals)
            != tuple(sorted(goal.ordinal for goal in self.terminal_goals))
            or any(
                (entry.decision.route_plan_id, entry.decision.route_plan_revision)
                != (self.route_plan_id, self.route_plan_revision)
                for entry in self.ready_entries
            )
            or self.content_hash
            != canonical_sha256(self.model_dump(mode="json", exclude={"content_hash"}))
        ):
            raise ValueError("Goal Analysis V2 request lineage mismatch")
        for item in status.entries:
            goal = ready.get(item.goal_id) or terminal.get(item.goal_id)
            if goal is None:
                raise ValueError("Goal Analysis V2 Goal missing")
            spec = goal.goal if isinstance(goal, GoalAnalysisEntryV1) else goal
            cited = tuple(evidence for evidence in view.items if evidence.goal_id == item.goal_id)
            if (
                (spec.ordinal, spec.requirement_id) != (item.ordinal, item.requirement_id)
                or spec.depends_on_goal_ids
                or (item.outcome == "ready") != (item.goal_id in ready)
                or item.outcome not in {"ready", "failed"}
                or tuple(evidence.evidence_id for evidence in cited) != item.evidence_ids
                or tuple(evidence.citation.citation_id for evidence in cited) != item.citation_ids
            ):
                raise ValueError("Goal Analysis V2 Evidence scope mismatch")
        return self


class GoalAnalysisRequestV3(GoalAnalysisRequestV1):
    """Full signed route and requirement order, with a fact-free terminal remainder."""

    schema_version: Literal["goal-analysis-request.v3"] = "goal-analysis-request.v3"
    route_plan: RoutePlanV3 | RoutePlanV4 | RoutePlanV5
    evidence_view: GoalDocumentEvidenceViewV3

    @classmethod
    def build(cls, **values: object) -> "GoalAnalysisRequestV3":
        payload = {"schema_version": "goal-analysis-request.v3", **values}
        normalized = cls.model_construct(**payload).model_dump(mode="json")
        return cls(**payload, content_hash=canonical_sha256(normalized))

    @model_validator(mode="after")
    def _closed(self):
        status, view, route = self.status_batch, self.evidence_view, self.route_plan
        goals = {goal.goal_id: goal for goal in route.goals}
        unmapped = {item.requirement_id: item for item in route.unmapped_requirements}
        ready = {entry.goal.goal_id: entry for entry in self.entries}
        requirements = sorted(
            (*route.goals, *route.unmapped_requirements), key=lambda item: item.ordinal
        )
        if (
            self.handoff_at.tzinfo is None
            or self.handoff_at.utcoffset() is None
            or status.outcome
            not in (
                {"not_ready"}
                if self.schema_version == "goal-analysis-request.v3"
                else {"ready", "not_ready"}
            )
            or route.disposition != "proceed"
            or canonical_sha256(route) != self.route_hash
            or (route.request_ref.request_id, route.request_ref.trace_id)
            != (self.request_id, self.trace_id)
            or route.scope.authorized_scope_grant_ref is None
            or route.scope.authorized_scope_grant_ref.grant_hash != self.grant_hash
            or (route.route_plan_id, route.revision)
            != (self.route_plan_id, self.route_plan_revision)
            or (
                status.request_id,
                status.trace_id,
                status.actor_id,
                status.release_id,
                status.route_hash,
                status.grant_hash,
                status.evidence_view_hash,
            )
            != (
                self.request_id,
                self.trace_id,
                self.actor_id,
                self.release_id,
                self.route_hash,
                self.grant_hash,
                view.content_hash,
            )
            or (
                view.request_id,
                view.trace_id,
                view.actor_id,
                view.release_id,
                view.route_hash,
                view.grant_hash,
            )
            != (
                self.request_id,
                self.trace_id,
                self.actor_id,
                self.release_id,
                self.route_hash,
                self.grant_hash,
            )
            or view.built_at > self.handoff_at
            or tuple(ready) != view.eligible_goal_ids
            or len(ready) != len(self.entries)
            or len(requirements) != len(status.entries)
            or tuple((item.ordinal, item.requirement_id) for item in requirements)
            != tuple((item.ordinal, item.requirement_id) for item in status.entries)
            or any(
                entry.goal != goals.get(entry.goal.goal_id)
                or entry.goal.depends_on_goal_ids
                and self.schema_version
                not in {"goal-analysis-request.v5", "goal-analysis-request.v7"}
                or (entry.decision.route_plan_id, entry.decision.route_plan_revision)
                != (self.route_plan_id, self.route_plan_revision)
                for entry in self.entries
            )
            or len(view.items) != sum(len(item.evidence_ids) for item in status.entries)
            or self.content_hash
            != canonical_sha256(self.model_dump(mode="json", exclude={"content_hash"}))
        ):
            raise ValueError("Goal Analysis V3 request lineage mismatch")
        for item in status.entries:
            source = (
                goals.get(item.goal_id)
                if item.goal_id is not None
                else unmapped.get(item.requirement_id)
            )
            cited = tuple(evidence for evidence in view.items if evidence.goal_id == item.goal_id)
            if (
                source is None
                or (source.ordinal, source.requirement_id) != (item.ordinal, item.requirement_id)
                or item.outcome not in {"ready", "failed", "unsupported", "blocked"}
                or (item.outcome == "ready") != (item.goal_id in ready)
                or tuple(evidence.evidence_id for evidence in cited) != item.evidence_ids
                or tuple(evidence.citation.citation_id for evidence in cited) != item.citation_ids
            ):
                raise ValueError("Goal Analysis V3 Evidence scope mismatch")
        return self


def require_goal_analysis_request(
    request: GoalAnalysisRequestV1 | GoalAnalysisRequestV2 | GoalAnalysisRequestV3,
) -> GoalAnalysisRequestV1 | GoalAnalysisRequestV2 | GoalAnalysisRequestV3:
    """Exact version dispatch; never cast a newer handoff into an old schema."""
    supported = {GoalAnalysisRequestV1, GoalAnalysisRequestV2, GoalAnalysisRequestV3}
    if getattr(request, "schema_version", None) == "goal-analysis-request.v4":
        from app.domain.agent_run.goal_revision_analysis_request import GoalAnalysisRequestV4

        supported.add(GoalAnalysisRequestV4)
    if getattr(request, "schema_version", None) == "goal-analysis-request.v5":
        from app.domain.agent_run.goal_catalog_analysis_request import GoalAnalysisRequestV5

        supported.add(GoalAnalysisRequestV5)
    if getattr(request, "schema_version", None) == "goal-analysis-request.v6":
        from app.domain.agent_run.goal_selection_analysis import GoalAnalysisRequestV6

        supported.add(GoalAnalysisRequestV6)
    if getattr(request, "schema_version", None) == "goal-analysis-request.v7":
        from app.domain.agent_run.goal_product_analysis_request import GoalAnalysisRequestV7

        supported.add(GoalAnalysisRequestV7)
    if getattr(request, "schema_version", None) == "goal-analysis-request.v8":
        from app.domain.agent_run.goal_supplement_analysis import GoalAnalysisRequestV8

        supported.add(GoalAnalysisRequestV8)
    if type(request) not in supported:
        raise ValueError("GOAL_ANALYSIS_REQUEST_VERSION_UNSUPPORTED")
    return type(request).model_validate(request.model_dump(mode="json"))
