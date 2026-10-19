"""Explicit catalog-selection proof for dependent document answers; no new orchestration."""

from typing import Literal

from pydantic import Field, model_validator

from app.domain.agent_run.goal_analysis_request import GoalAnalysisRequestV3
from app.domain.agent_run.goal_delivery import GoalDeliveryRequestV2
from app.domain.evidence.goal_catalog import GoalCatalogEvidenceBatchV2
from app.domain.evidence.goal_evidence_view import GoalDocumentEvidenceViewV3
from app.domain.query_routing.hashing import canonical_sha256
from app.domain.query_routing.query_envelope import ContractId
from app.domain.query_routing.route_plan import RoutePlanV3


class GoalDocumentEvidenceViewV5(GoalDocumentEvidenceViewV3):
    schema_version: Literal["goal-document-evidence-view.v5"] = "goal-document-evidence-view.v5"
    catalog_evidence: GoalCatalogEvidenceBatchV2
    catalog_dependencies: dict[ContractId, tuple[ContractId, ...]] = Field(
        min_length=1, max_length=32
    )

    @classmethod
    def build(cls, **values: object) -> "GoalDocumentEvidenceViewV5":
        payload = {"schema_version": "goal-document-evidence-view.v5", **values}
        normalized = cls.model_construct(**payload).model_dump(mode="json")
        return cls(**payload, content_hash=canonical_sha256(normalized))

    @model_validator(mode="after")
    def _catalog_selection_is_exact(self):
        catalog = self.catalog_evidence
        if (catalog.request_id, catalog.actor_id, catalog.route_hash, catalog.grant_hash) != (
            self.request_id,
            self.actor_id,
            self.route_hash,
            self.grant_hash,
        ) or not set(self.catalog_dependencies) <= set(self.eligible_goal_ids):
            raise ValueError("GOAL_CATALOG_DEPENDENCY_PROOF_MISMATCH")
        entries = {entry.goal_id: entry for entry in catalog.entries}
        if len(entries) != len(catalog.entries):
            raise ValueError("GOAL_CATALOG_DEPENDENCY_PROOF_MISMATCH")
        for consumer, dependencies in self.catalog_dependencies.items():
            if not dependencies or len(set(dependencies)) != len(dependencies):
                raise ValueError("GOAL_CATALOG_DEPENDENCY_PROOF_MISMATCH")
            selected = {}
            for parent in dependencies:
                entry = entries.get(parent)
                if entry is None or entry.outcome != "ready" or not entry.documents:
                    raise ValueError("GOAL_CATALOG_DEPENDENCY_NOT_READY")
                for document in entry.documents:
                    identity = document.identity
                    key = (
                        identity.kb_id,
                        identity.release_id,
                        identity.document_id,
                        identity.revision_id,
                        identity.content_hash,
                    )
                    if identity.kb_id in selected and selected[identity.kb_id] != key:
                        raise ValueError("GOAL_CATALOG_DEPENDENCY_CARDINALITY_UNSUPPORTED")
                    selected[identity.kb_id] = key
            for item in self.items:
                if item.goal_id != consumer:
                    continue
                lineage = item.content.knowledge_base_lineage
                if lineage is None or (
                    lineage.kb_id,
                    lineage.kb_release_id,
                    lineage.document_id,
                    lineage.document_revision_id,
                    lineage.content_hash,
                ) != selected.get(lineage.kb_id):
                    raise ValueError("GOAL_CATALOG_DEPENDENCY_DOCUMENT_MISMATCH")
        return self

    def require_route(self, route: RoutePlanV3) -> None:
        goals = {goal.goal_id: goal for goal in route.goals}
        expected = {
            goal.goal_id: goal.depends_on_goal_ids
            for goal in route.goals
            if goal.goal_id in self.eligible_goal_ids and goal.depends_on_goal_ids
        }
        if canonical_sha256(route) != self.route_hash or expected != self.catalog_dependencies:
            raise ValueError("GOAL_CATALOG_DEPENDENCY_ROUTE_MISMATCH")
        catalog = {entry.goal_id: entry for entry in self.catalog_evidence.entries}
        for consumer, parents in expected.items():
            goal = goals[consumer]
            if goal.goal_type != "knowledge.question_answer" or goal.output_intent != "answer":
                raise ValueError("GOAL_CATALOG_DEPENDENCY_CONSUMER_UNSUPPORTED")
            for parent in parents:
                upstream = goals.get(parent)
                proof = catalog[parent]
                if (
                    upstream is None
                    or upstream.goal_type != "knowledge.question_answer"
                    or upstream.output_intent != "document_catalog"
                    or upstream.depends_on_goal_ids
                    or (proof.ordinal, proof.requirement_id)
                    != (upstream.ordinal, upstream.requirement_id)
                ):
                    raise ValueError("GOAL_CATALOG_DEPENDENCY_PARENT_UNSUPPORTED")


class GoalAnalysisRequestV5(GoalAnalysisRequestV3):
    schema_version: Literal["goal-analysis-request.v5"] = "goal-analysis-request.v5"
    evidence_view: GoalDocumentEvidenceViewV5

    @classmethod
    def build(cls, **values: object) -> "GoalAnalysisRequestV5":
        payload = {"schema_version": "goal-analysis-request.v5", **values}
        normalized = cls.model_construct(**payload).model_dump(mode="json")
        return cls(**payload, content_hash=canonical_sha256(normalized))

    @model_validator(mode="after")
    def _dependency_proof_is_current(self):
        self.evidence_view.require_route(self.route_plan)
        if self.evidence_view.catalog_evidence.batch_hash != self.status_batch.execution_batch_hash:
            raise ValueError("GOAL_CATALOG_DEPENDENCY_BATCH_MISMATCH")
        return self


class GoalDeliveryRequestV4(GoalDeliveryRequestV2):
    """Carry the validated Analysis handoff so catalog prerequisites remain verifiable."""

    schema_version: Literal["goal-delivery-request.v4"] = "goal-delivery-request.v4"
    analysis_request: GoalAnalysisRequestV5

    @classmethod
    def build(cls, **values: object) -> "GoalDeliveryRequestV4":
        payload = {"schema_version": "goal-delivery-request.v4", **values}
        normalized = cls.model_construct(**payload).model_dump(mode="json")
        return cls(**payload, content_hash=canonical_sha256(normalized))

    @model_validator(mode="after")
    def _catalog_analysis_is_bound(self):
        source = self.analysis_request
        goals = {goal.goal_id: goal for goal in source.route_plan.goals}
        if (
            self.analysis_batch.analysis_request_hash != source.content_hash
            or (
                self.request_id,
                self.trace_id,
                self.actor_id,
                self.release_id,
                self.route_hash,
                self.grant_ref.grant_hash,
            )
            != (
                source.request_id,
                source.trace_id,
                source.actor_id,
                source.release_id,
                source.route_hash,
                source.grant_hash,
            )
            or source.handoff_at > self.requested_at
            or tuple(
                (entry.goal_id, entry.requirement_id, entry.depends_on_goal_ids)
                for entry in self.analysis_batch.entries
            )
            != tuple(
                (
                    entry.goal_id,
                    entry.requirement_id,
                    goals[entry.goal_id].depends_on_goal_ids if entry.goal_id in goals else (),
                )
                for entry in source.status_batch.entries
            )
        ):
            raise ValueError("GOAL_CATALOG_DELIVERY_ANALYSIS_MISMATCH")
        return self
