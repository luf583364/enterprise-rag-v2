"""Additive Evidence/Analysis/Delivery contracts for one original-plan selection."""

from typing import Literal

from pydantic import model_validator

from app.domain.agent_run.goal_analysis_request import GoalAnalysisRequestV1
from app.domain.agent_run.goal_analysis_result import GoalAnalysisBatchV2
from app.domain.agent_run.goal_delivery import GoalDeliveryRequestV2, GoalDeliveryProjectionV2
from app.domain.agent_run.goal_selection import SelectionCoverageContextV1
from app.domain.evidence.goal_evidence_status import GoalEvidenceStatusBatchV2
from app.domain.evidence.goal_evidence_view import GoalDocumentEvidenceViewV3
from app.domain.query_routing.hashing import canonical_sha256
from app.domain.query_routing.route_plan import RoutePlanV3


class GoalDocumentEvidenceViewV6(GoalDocumentEvidenceViewV3):
    schema_version: Literal["goal-document-evidence-view.v6"] = "goal-document-evidence-view.v6"
    selection_context: SelectionCoverageContextV1

    @classmethod
    def build(cls, **values):
        payload = {"schema_version": cls.model_fields["schema_version"].default, **values}
        return cls(
            **payload,
            content_hash=canonical_sha256(cls.model_construct(**payload).model_dump(mode="json")),
        )

    @model_validator(mode="after")
    def _selected_only(self):
        context = self.selection_context
        refs = {(ref.goal_id, ref.requirement_id) for ref in context.requirement_refs}
        if (
            self.route_hash != context.parent_route_ref.artifact_hash
            or self.grant_hash != context.parent_grant_ref.artifact_hash
            or not set(self.eligible_goal_ids) <= set(context.selected_goal_ids)
            or any((item.goal_id, item.requirement_id) not in refs for item in self.items)
        ):
            raise ValueError("GOAL_SELECTION_VIEW_COVERAGE_MISMATCH")
        return self


class GoalAnalysisRequestV6(GoalAnalysisRequestV1):
    schema_version: Literal["goal-analysis-request.v6"] = "goal-analysis-request.v6"
    route_plan: RoutePlanV3
    status_batch: GoalEvidenceStatusBatchV2
    evidence_view: GoalDocumentEvidenceViewV6
    selection_context: SelectionCoverageContextV1

    @classmethod
    def build(cls, **values):
        payload = {"schema_version": cls.model_fields["schema_version"].default, **values}
        return cls(
            **payload,
            content_hash=canonical_sha256(cls.model_construct(**payload).model_dump(mode="json")),
        )

    @model_validator(mode="after")
    def _closed(self):
        status, view, route, context = (
            self.status_batch,
            self.evidence_view,
            self.route_plan,
            self.selection_context,
        )
        selected = set(context.selected_goal_ids)
        goals = {goal.goal_id: goal for goal in route.goals}
        entries = {entry.goal.goal_id: entry for entry in self.entries}
        expected_status = tuple(
            (goal.ordinal, goal.goal_id, goal.requirement_id)
            for goal in sorted(route.goals, key=lambda item: item.ordinal)
            if goal.goal_id in selected
        )
        if (
            self.handoff_at.tzinfo is None
            or self.handoff_at.utcoffset() is None
            or route.disposition != "proceed"
            or canonical_sha256(route) != self.route_hash
            or (route.route_plan_id, route.revision)
            != (self.route_plan_id, self.route_plan_revision)
            or (route.request_ref.request_id, route.request_ref.trace_id)
            != (self.request_id, self.trace_id)
            or route.scope.authorized_scope_grant_ref is None
            or route.scope.authorized_scope_grant_ref.grant_hash != self.grant_hash
            or context != status.selection_context
            or context != view.selection_context
            or context.parent_route_ref.artifact_hash != self.route_hash
            or (context.parent_route_ref.artifact_id, context.parent_route_ref.revision)
            != (route.route_plan_id, route.revision)
            or context.parent_grant_ref.artifact_hash != self.grant_hash
            or context.parent_grant_ref.artifact_id
            != route.scope.authorized_scope_grant_ref.grant_id
            or context.parent_grant_ref.revision != 1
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
            or tuple(entries) != view.eligible_goal_ids
            or len(entries) != len(self.entries)
            or expected_status
            != tuple((item.ordinal, item.goal_id, item.requirement_id) for item in status.entries)
            or {(ref.goal_id, ref.requirement_id) for ref in context.requirement_refs}
            != {
                (goal.goal_id, goal.requirement_id)
                for goal in route.goals
                if goal.goal_id in selected
            }
            or any(
                entry.goal != goals.get(entry.goal.goal_id)
                or entry.goal.goal_type != "knowledge.question_answer"
                or (entry.decision.route_plan_id, entry.decision.route_plan_revision)
                != (self.route_plan_id, self.route_plan_revision)
                for entry in self.entries
            )
            or len(view.items) != sum(len(item.evidence_ids) for item in status.entries)
            or self.content_hash
            != canonical_sha256(self.model_dump(mode="json", exclude={"content_hash"}))
        ):
            raise ValueError("GOAL_SELECTION_ANALYSIS_LINEAGE_MISMATCH")
        dependency_ids = {ref.source_goal_id for ref in context.dependency_result_refs}
        for item in status.entries:
            evidence = tuple(part for part in view.items if part.goal_id == item.goal_id)
            if (
                item.outcome not in {"ready", "failed", "blocked", "unsupported"}
                or (item.outcome == "ready") != (item.goal_id in entries)
                or tuple(part.evidence_id for part in evidence) != item.evidence_ids
                or tuple(part.citation.citation_id for part in evidence) != item.citation_ids
                or item.outcome == "ready"
                and not set(goals[item.goal_id].depends_on_goal_ids) <= selected | dependency_ids
            ):
                raise ValueError("GOAL_SELECTION_ANALYSIS_EVIDENCE_MISMATCH")
        return self


class GoalAnalysisBatchV4(GoalAnalysisBatchV2):
    schema_version: Literal["goal-analysis-batch.v4"] = "goal-analysis-batch.v4"
    selection_context: SelectionCoverageContextV1

    @classmethod
    def build(cls, **values):
        payload = {"schema_version": cls.model_fields["schema_version"].default, **values}
        return cls(
            **payload,
            content_hash=canonical_sha256(cls.model_construct(**payload).model_dump(mode="json")),
        )

    def _expected_ordinals(self):
        return tuple(sorted({entry.ordinal for entry in self.entries}))

    def _external_dependency_ids(self):
        return {ref.source_goal_id for ref in self.selection_context.dependency_result_refs}

    @model_validator(mode="after")
    def _selected_only(self):
        if (
            {(entry.goal_id, entry.requirement_id) for entry in self.entries}
            != {
                (ref.goal_id, ref.requirement_id) for ref in self.selection_context.requirement_refs
            }
            or self.route_hash != self.selection_context.parent_route_ref.artifact_hash
            or self.grant_hash != self.selection_context.parent_grant_ref.artifact_hash
        ):
            raise ValueError("GOAL_SELECTION_ANALYSIS_BATCH_MISMATCH")
        return self


class GoalDeliveryRequestV5(GoalDeliveryRequestV2):
    schema_version: Literal["goal-delivery-request.v5"] = "goal-delivery-request.v5"
    analysis_batch: GoalAnalysisBatchV4
    analysis_request: GoalAnalysisRequestV6

    @classmethod
    def build(cls, **values):
        payload = {"schema_version": cls.model_fields["schema_version"].default, **values}
        return cls(
            **payload,
            content_hash=canonical_sha256(cls.model_construct(**payload).model_dump(mode="json")),
        )

    @model_validator(mode="after")
    def _selection_binding(self):
        if (
            self.analysis_batch.analysis_request_hash != self.analysis_request.content_hash
            or self.analysis_batch.selection_context != self.analysis_request.selection_context
        ):
            raise ValueError("GOAL_SELECTION_DELIVERY_REQUEST_MISMATCH")
        return self


class GoalDeliveryProjectionV4(GoalDeliveryProjectionV2):
    schema_version: Literal["goal-delivery-projection.v4"] = "goal-delivery-projection.v4"
    selection_context: SelectionCoverageContextV1

    @classmethod
    def build(cls, **values):
        payload = {"schema_version": cls.model_fields["schema_version"].default, **values}
        return cls(
            **payload,
            content_hash=canonical_sha256(cls.model_construct(**payload).model_dump(mode="json")),
        )

    def _expected_ordinals(self):
        return tuple(sorted({entry.ordinal for entry in self.entries}))

    @model_validator(mode="after")
    def _selected_only(self):
        if {(entry.goal_id, entry.requirement_id) for entry in self.entries} != {
            (ref.goal_id, ref.requirement_id) for ref in self.selection_context.requirement_refs
        }:
            raise ValueError("GOAL_SELECTION_DELIVERY_PROJECTION_MISMATCH")
        return self
