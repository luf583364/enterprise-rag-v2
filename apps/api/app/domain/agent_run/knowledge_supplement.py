"""One server-derived retrieval attempt under an existing knowledge Goal."""

from typing import Literal

from pydantic import Field, TypeAdapter, model_validator

from app.domain.agent_run.goal_continuation import GoalExecutionBatchV2
from app.domain.agent_run.goal_execution_result import GoalExecutionBatchV1
from app.domain.agent_run.knowledge_coverage_feedback import KnowledgeCoverageFeedbackV1
from app.domain.agent_run.knowledge_evidence_gap import KnowledgeEvidenceGapV1
from app.domain.query_routing.hashing import canonical_sha256
from app.domain.query_routing.query_envelope import ContractId, ContractModel, NonEmptyStr


class KnowledgeSupplementRequestV1(ContractModel):
    schema_version: Literal["knowledge-supplement-request.v1"] = "knowledge-supplement-request.v1"
    compilation_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    parent_batch: GoalExecutionBatchV1 | GoalExecutionBatchV2
    original_result_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    node_id: ContractId
    feedback: KnowledgeCoverageFeedbackV1
    gap: KnowledgeEvidenceGapV1
    query: NonEmptyStr
    content_hash: str = Field(pattern=r"^[0-9a-f]{64}$")

    @classmethod
    def from_material(cls, feedback, gap, snapshot, compilation):
        feedback = KnowledgeCoverageFeedbackV1.model_validate(feedback)
        gap = KnowledgeEvidenceGapV1.model_validate(gap)
        gap.require_current(feedback, snapshot)
        batch = TypeAdapter(GoalExecutionBatchV2 | GoalExecutionBatchV1).validate_python(
            snapshot["outcome"]["batch"]
        )
        results = [result for result in batch.results if result.goal_id == feedback.goal_id]
        status = snapshot["material"]["status"]
        if (
            len(results) != 1
            or batch.compilation_hash != compilation.content_hash
            or status["compilation_hash"] != compilation.content_hash
            or status["execution_batch_hash"] != batch.content_hash
        ):
            raise ValueError("KNOWLEDGE_SUPPLEMENT_PARENT_MISMATCH")
        goal = next(
            goal
            for goal in snapshot["planning"]["multi_goal_handoff"]["route"]["goals"]
            if goal["goal_id"] == feedback.goal_id
        )
        values = dict(
            schema_version=cls.model_fields["schema_version"].default,
            compilation_hash=compilation.content_hash,
            parent_batch=batch,
            original_result_hash=results[0].content_hash,
            node_id=results[0].node_id,
            feedback=feedback,
            gap=gap,
            query=_focused_query(goal["standalone_query"], feedback),
        )
        payload = cls.model_construct(**values).model_dump(mode="json")
        return cls(**values, content_hash=canonical_sha256(payload))

    @model_validator(mode="after")
    def _closed(self):
        if (
            self.gap.classification != "missing_in_retained_material"
            or self.gap.feedback_hash != self.feedback.content_hash
            or any(
                getattr(self.gap, name) != getattr(self.feedback, name)
                for name in (
                    "request_id",
                    "actor_id",
                    "release_id",
                    "route_hash",
                    "grant_hash",
                    "goal_id",
                    "requirement_id",
                    "subject_id",
                )
            )
            or self.content_hash
            != canonical_sha256(self.model_dump(mode="json", exclude={"content_hash"}))
        ):
            raise ValueError("KNOWLEDGE_SUPPLEMENT_INVALID")
        return self

    def require_execution(self, compilation, grant, results):
        type(self).model_validate(self.model_dump(mode="json"))
        feedback = self.feedback
        scope = next(
            (scope for scope in compilation.node_scopes if scope.node_id == self.node_id), None
        )
        result = next((result for result in results if result.node_id == self.node_id), None)
        nodes = compilation.plan.nodes if compilation.plan is not None else ()
        node = next((node for node in nodes if node.node_id == self.node_id), None)
        if (
            self.compilation_hash != compilation.content_hash
            or (
                feedback.request_id,
                feedback.actor_id,
                feedback.release_id,
                feedback.route_hash,
                feedback.grant_hash,
            )
            != (
                grant.request_id,
                grant.actor_id,
                grant.release_id,
                compilation.resolution.route_plan_hash,
                grant.grant_hash,
            )
            or compilation.resolution.route_plan_hash != feedback.route_hash
            or compilation.resolution.grant_hash != grant.grant_hash
            or self.parent_batch.compilation_hash != compilation.content_hash
            or (
                self.parent_batch.request_id,
                self.parent_batch.trace_id,
                self.parent_batch.actor_id,
                self.parent_batch.release_id,
                self.parent_batch.parent_grant_hash,
            )
            != (
                grant.request_id,
                grant.trace_id,
                grant.actor_id,
                grant.release_id,
                grant.grant_hash,
            )
            or {result.node_id: result for result in results}
            != {result.node_id: result for result in self.parent_batch.results}
            or scope is None
            or result is None
            or node is None
            or scope.goal_grant.goal_type != "knowledge.question_answer"
            or (scope.goal_id, scope.requirement_id, scope.capability_id, scope.output_type)
            != (
                feedback.goal_id,
                feedback.requirement_id,
                "knowledge_search",
                "document_excerpts.v1",
            )
            or result.status != "ok"
            or result.content_hash != self.original_result_hash
            or result.node_scope_hash != scope.content_hash
            or self.query != _focused_query(node.inputs["query"], feedback)
            or {result.node_id for result in results} != {node.node_id for node in nodes}
        ):
            raise ValueError("KNOWLEDGE_SUPPLEMENT_EXECUTION_MISMATCH")
        return self


class GoalKnowledgeSupplementBatchV1(GoalExecutionBatchV1):
    schema_version: Literal["goal-knowledge-supplement-batch.v1"] = (
        "goal-knowledge-supplement-batch.v1"
    )
    supplement: KnowledgeSupplementRequestV1

    @model_validator(mode="after")
    def _supplement_matches(self):
        action = self.supplement
        if (
            len(self.results) != 1
            or self.results[0].node_id != action.node_id
            or self.results[0].goal_id != action.feedback.goal_id
            or self.results[0].requirement_id != action.feedback.requirement_id
            or self.results[0].capability_id != "knowledge_search"
            or self.compilation_hash != action.compilation_hash
            or (self.request_id, self.actor_id, self.release_id, self.parent_grant_hash)
            != (
                action.feedback.request_id,
                action.feedback.actor_id,
                action.feedback.release_id,
                action.feedback.grant_hash,
            )
            or not action.parent_batch.used_calls
            <= self.used_calls
            <= action.parent_batch.used_calls + 1
            or self.results[0].started_at
            < max(result.completed_at for result in action.parent_batch.results)
        ):
            raise ValueError("KNOWLEDGE_SUPPLEMENT_BATCH_MISMATCH")
        return self


def _focused_query(question, feedback):
    focus = (*feedback.missing_aspects, *feedback.missing_dimension_ids)
    return question + "\n补查原问题中的具体缺项：" + "；".join(focus)
