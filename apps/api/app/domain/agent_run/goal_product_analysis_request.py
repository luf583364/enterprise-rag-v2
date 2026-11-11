"""Governed sales-grade proof for dependent product knowledge answers."""

from typing import Literal
from pydantic import Field, model_validator
from app.domain.agent_run.goal_analysis_request import GoalAnalysisRequestV3
from app.domain.agent_run.goal_catalog_analysis_request import GoalDeliveryRequestV4
from app.domain.evidence.goal_business_records import (
    GoalBusinessEvidenceBatchV1,
    GoalBusinessEvidenceBatchV2,
)
from app.domain.evidence.goal_evidence_view import GoalDocumentEvidenceViewV3
from app.domain.entity_registry.relations import ResultRelationV1, relation_inputs
from app.domain.query_routing.hashing import canonical_sha256
from app.domain.query_routing.query_envelope import ContractId


class GoalDocumentEvidenceViewV7(GoalDocumentEvidenceViewV3):
    schema_version: Literal["goal-document-evidence-view.v7"] = "goal-document-evidence-view.v7"
    product_evidence: GoalBusinessEvidenceBatchV2 | GoalBusinessEvidenceBatchV1
    product_dependencies: dict[ContractId, tuple[ContractId, ...]] = Field(
        min_length=1, max_length=32
    )
    relations: dict[ContractId, ResultRelationV1] = Field(min_length=1, max_length=32)

    @classmethod
    def build(cls, **values):
        payload = {"schema_version": cls.model_fields["schema_version"].default, **values}
        normalized = cls.model_construct(**payload).model_dump(mode="json")
        return cls(**payload, content_hash=canonical_sha256(normalized))

    @model_validator(mode="after")
    def _product_proof(self):
        proof = self.product_evidence
        if (
            (
                proof.request_id,
                proof.trace_id,
                proof.actor_id,
                proof.release_id,
                proof.route_hash,
                proof.grant_hash,
            )
            != (
                self.request_id,
                self.trace_id,
                self.actor_id,
                self.release_id,
                self.route_hash,
                self.grant_hash,
            )
            or proof.assessed_at > self.built_at
            or not set(self.product_dependencies) <= set(self.eligible_goal_ids)
        ):
            raise ValueError("GOAL_PRODUCT_DEPENDENCY_PROOF_MISMATCH")
        entries = {e.goal_id: e for e in proof.entries}
        if set(self.relations) != set(self.product_dependencies):
            raise ValueError("GOAL_PRODUCT_RELATION_PROOF_MISSING")
        for consumer, parents in self.product_dependencies.items():
            if len(parents) != 1:
                raise ValueError("GOAL_PRODUCT_DEPENDENCY_CARDINALITY_UNSUPPORTED")
            entry = entries.get(parents[0])
            relation = self.relations[consumer]
            if (
                entry is None
                or entry.query_id != relation.source_capability
                or entry.outcome != "ready"
                or relation.target_capability != "knowledge_search"
                or len(relation_inputs(relation, entry.payload)) != 1
            ):
                raise ValueError("GOAL_PRODUCT_DEPENDENCY_NOT_READY")
        return self

    def require_route(self, route):
        goals = {g.goal_id: g for g in route.goals}
        expected = {
            g.goal_id: g.depends_on_goal_ids
            for g in route.goals
            if g.goal_id in self.eligible_goal_ids and g.depends_on_goal_ids
        }
        if canonical_sha256(route) != self.route_hash or expected != self.product_dependencies:
            raise ValueError("GOAL_PRODUCT_DEPENDENCY_ROUTE_MISMATCH")
        entries = {e.goal_id: e for e in self.product_evidence.entries}
        for consumer, (parent,) in expected.items():
            goal, upstream, proof = goals[consumer], goals[parent], entries[parent]
            if (
                goal.goal_type != "knowledge.question_answer"
                or goal.output_intent != "answer"
                or upstream.domain != "business"
                or (proof.ordinal, proof.requirement_id)
                != (upstream.ordinal, upstream.requirement_id)
            ):
                raise ValueError("GOAL_PRODUCT_DEPENDENCY_PARENT_UNSUPPORTED")


class GoalAnalysisRequestV7(GoalAnalysisRequestV3):
    schema_version: Literal["goal-analysis-request.v7"] = "goal-analysis-request.v7"
    evidence_view: GoalDocumentEvidenceViewV7

    @classmethod
    def build(cls, **values):
        payload = {"schema_version": cls.model_fields["schema_version"].default, **values}
        normalized = cls.model_construct(**payload).model_dump(mode="json")
        return cls(**payload, content_hash=canonical_sha256(normalized))

    @model_validator(mode="after")
    def _dependency_current(self):
        self.evidence_view.require_route(self.route_plan)
        if self.evidence_view.product_evidence.batch_hash != self.status_batch.execution_batch_hash:
            raise ValueError("GOAL_PRODUCT_DEPENDENCY_BATCH_MISMATCH")
        return self


class GoalDeliveryRequestV6(GoalDeliveryRequestV4):
    schema_version: Literal["goal-delivery-request.v6"] = "goal-delivery-request.v6"
    analysis_request: GoalAnalysisRequestV7

    @classmethod
    def build(cls, **values):
        payload = {"schema_version": cls.model_fields["schema_version"].default, **values}
        normalized = cls.model_construct(**payload).model_dump(mode="json")
        return cls(**payload, content_hash=canonical_sha256(normalized))
