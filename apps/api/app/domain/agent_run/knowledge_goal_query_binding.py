"""Analysis-local question binding to one approved Goal in the original input."""

from typing import Literal

from app.domain.agent_run.analysis import AnalysisInputV1
from app.domain.agent_run.execution_result import ArtifactRef
from app.domain.query_routing.hashing import canonical_sha256
from app.domain.query_routing.query_envelope import ContractId, ContractModel, NonEmptyStr
from app.domain.query_routing.route_plan import RoutePlan
from app.domain.query_routing.scope_grant import KNOWLEDGE_RECORD_GOAL_TYPES


class KnowledgeGoalQueryBindingError(ValueError):
    code = "KNOWLEDGE_GOAL_QUERY_BINDING_MISMATCH"


class KnowledgeGoalQueryBindingV1(ContractModel):
    """Retain the approved route for independent validation; never sent to a model."""

    schema_version: Literal["knowledge-goal-query-binding.v1"] = "knowledge-goal-query-binding.v1"
    analysis_input_ref: ArtifactRef
    route_plan: RoutePlan
    goal_id: ContractId
    question: NonEmptyStr

    @classmethod
    def create(cls, analysis_input: AnalysisInputV1, route_plan: RoutePlan):
        goals = [goal for goal in route_plan.goals if goal.goal_type == "knowledge.question_answer"]
        if len(goals) != 1:
            raise KnowledgeGoalQueryBindingError()
        binding = cls(
            analysis_input_ref=ArtifactRef(
                artifact_id=analysis_input.analysis_input_id,
                revision=1,
                artifact_hash=analysis_input.analysis_input_hash,
            ),
            route_plan=route_plan,
            goal_id=goals[0].goal_id,
            question=goals[0].standalone_query,
        )
        binding.question_for(analysis_input)
        return binding

    def question_for(self, value: AnalysisInputV1) -> str:
        route = self.route_plan
        request = route.request_ref
        goal = next((item for item in route.goals if item.goal_id == self.goal_id), None)
        grant_ref = route.scope.authorized_scope_grant_ref
        if (
            self.analysis_input_ref.artifact_id != value.analysis_input_id
            or self.analysis_input_ref.revision != 1
            or self.analysis_input_ref.artifact_hash != value.analysis_input_hash
            or route.disposition != "proceed"
            or tuple(sorted(item.goal_type for item in route.goals)) != KNOWLEDGE_RECORD_GOAL_TYPES
            or value.plan_ref.route_plan_id != route.route_plan_id
            or value.plan_ref.route_plan_revision != route.revision
            or value.plan_ref.route_plan_hash != canonical_sha256(route)
            or request.request_id != value.request_ref.request_id
            or request.trace_id != value.request_ref.trace_id
            or request.query_envelope_hash != value.request_ref.query_envelope_hash
            or request.context_packet_id != value.request_ref.context_packet_id
            or request.context_packet_revision != value.request_ref.context_packet_revision
            or grant_ref is None
            or grant_ref.grant_id != value.scope_grant_ref.grant_id
            or grant_ref.grant_hash != value.scope_grant_ref.grant_hash
            or goal is None
            or goal.goal_type != "knowledge.question_answer"
            or goal.goal_id not in value.directive.goal_refs
            or self.question != goal.standalone_query
            or not self.question.strip()
        ):
            raise KnowledgeGoalQueryBindingError()
        return self.question
