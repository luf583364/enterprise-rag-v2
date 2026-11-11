"""Immutable HTML artifacts over the original verified multi-Goal closure."""

from datetime import datetime
from typing import Annotated, Literal

from pydantic import Field, model_validator

from app.application.delivery.goal_composite_delivery_projection import (
    GoalCompositeDeliveryProjectionV1,
)
from app.domain.agent_run.delivery_v1 import CitationCatalogItemV1
from app.domain.agent_run.execution_result import BusinessRecordsPayload, DocumentCatalogPayloadV1
from app.domain.agent_run.goal_analysis_result import GoalAnalysisResultV2, has_limited_answer
from app.domain.agent_run.goal_business_analysis import GoalBusinessAnalysisEntryV1
from app.domain.agent_run.goal_catalog_analysis import GoalCatalogAnalysisEntryV2
from app.domain.agent_run.goal_continuation import GoalExecutionBatchV2
from app.domain.agent_run.goal_execution_plan import GoalExecutionPlanCompilationV1
from app.domain.agent_run.goal_execution_result import GoalExecutionBatchV1
from app.domain.evidence.citation_mapper import CitationProjection
from app.domain.query_routing.hashing import canonical_sha256
from app.domain.query_routing.query_envelope import (
    ActorContext,
    ContractId,
    ContractModel,
    RuntimeSnapshot,
)
from app.domain.skill_runtime.knowledge_scope import GoalKnowledgeScopeV1
from app.domain.reporting.goal_report_result import (
    GOAL_REPORT_MAX_BYTES as GOAL_REPORT_MAX_BYTES,
    GoalReportArtifactResultV1 as GoalReportArtifactResultV1,
    GoalReportHtmlArtifactRefV1 as GoalReportHtmlArtifactRefV1,
)

GOAL_REPORT_TEMPLATE = "goal_report_sections_v1"
GOAL_REPORT_TEMPLATE_VERSION = "1.0.0"
GOAL_REPORT_RENDERER_VERSION = "goal-report-html.v1"


class GoalReportDependencyBlocked(ValueError):
    pass


class GoalReportEvidenceRefused(ValueError):
    pass


class GoalReportArtifactRequestV1(ContractModel):
    schema_version: Literal["goal-report-artifact-request.v1"] = "goal-report-artifact-request.v1"
    composite: GoalCompositeDeliveryProjectionV1
    report_goal_id: ContractId
    actor_context: ActorContext
    runtime_snapshot: RuntimeSnapshot
    compilation: GoalExecutionPlanCompilationV1
    execution_batch: GoalExecutionBatchV1 | GoalExecutionBatchV2
    knowledge_scopes: tuple[GoalKnowledgeScopeV1, ...] = ()
    requested_at: datetime
    content_hash: str = Field(pattern=r"^[0-9a-f]{64}$")

    @classmethod
    def build(cls, **values):
        payload = {"schema_version": cls.model_fields["schema_version"].default, **values}
        normalized = cls.model_construct(**payload).model_dump(mode="json")
        return cls(**payload, content_hash=canonical_sha256(normalized))

    @model_validator(mode="after")
    def _closed(self):
        composite = GoalCompositeDeliveryProjectionV1.model_validate(
            self.composite.model_dump(mode="json")
        )
        grant, status = composite.grant, composite.status
        reports = [
            goal
            for goal in composite.route_plan.goals
            if goal.goal_type == "delivery.report_request" and goal.goal_id == self.report_goal_id
        ]
        compilation, batch = self.compilation, self.execution_batch
        if (
            len(reports) != 1
            or reports[0].goal_id != self.report_goal_id
            or reports[0].output_intent != "report"
            or not reports[0].depends_on_goal_ids
            or (
                self.actor_context.actor_id,
                self.actor_context.role,
                self.actor_context.authorization_revision,
            )
            != (grant.actor_id, grant.role, grant.authorization_revision)
            or (
                self.runtime_snapshot.release_id,
                self.runtime_snapshot.data_profile_version,
                self.runtime_snapshot.source_binding_version,
                self.runtime_snapshot.capability_registry_version,
            )
            != (
                grant.release_id,
                grant.data_profile_version,
                grant.source_binding_version,
                grant.capability_registry_version,
            )
            or self.requested_at.tzinfo is None
            or self.requested_at.utcoffset() is None
            or not composite.projected_at
            <= self.requested_at
            < min(
                filter(
                    None,
                    (
                        grant.expires_at,
                        grant.authorization_revalidate_at,
                    ),
                )
            )
            or (
                compilation.content_hash,
                batch.content_hash,
                batch.compilation_hash,
                batch.request_id,
                batch.trace_id,
                batch.actor_id,
                batch.release_id,
                batch.parent_grant_hash,
            )
            != (
                status.compilation_hash,
                status.execution_batch_hash,
                compilation.content_hash,
                grant.request_id,
                grant.trace_id,
                grant.actor_id,
                grant.release_id,
                grant.grant_hash,
            )
            or tuple(
                (goal.goal_id, goal.requirement_id, goal.ordinal)
                for goal in composite.route_plan.goals
            )
            != tuple(
                (part.goal_id, part.requirement_id, part.ordinal) for part in compilation.decisions
            )
            or compilation.plan is None
            or {part.node_id for part in batch.results}
            != {node.node_id for node in compilation.plan.nodes}
            or self.content_hash
            != canonical_sha256(self.model_dump(mode="json", exclude={"content_hash"}))
        ):
            raise ValueError("GOAL_REPORT_INPUT_LINEAGE_MISMATCH")
        goals = {goal.goal_id: goal for goal in composite.route_plan.goals}
        selected = set(reports[0].depends_on_goal_ids)
        scheduled = {
            part.goal_id for part in compilation.decisions if part.disposition == "scheduled"
        }
        knowledge = {
            gid
            for gid in selected & scheduled
            if goals[gid].goal_type == "knowledge.question_answer"
        }
        if (
            len(self.knowledge_scopes) != len(knowledge)
            or {scope.node_scope.goal_id for scope in self.knowledge_scopes} != knowledge
        ):
            raise ValueError("GOAL_REPORT_KNOWLEDGE_SCOPE_SET_MISMATCH")
        original_nodes = {scope.node_id: scope for scope in compilation.node_scopes}
        results = {result.node_id: result for result in batch.results}
        by_status = {part.goal_id: part for part in status.entries if part.goal_id is not None}
        for scope in self.knowledge_scopes:
            node = scope.node_scope
            result = results.get(node.node_id)
            if (
                scope.grant != grant
                or original_nodes.get(node.node_id) != node
                or node.route_plan_hash != status.route_hash
                or node.resolution_hash != compilation.resolution.content_hash
                or result is None
                or result.goal_id != node.goal_id
                or result.node_scope_hash != node.content_hash
                or by_status[node.goal_id].result_hash != result.content_hash
            ):
                raise ValueError("GOAL_REPORT_KNOWLEDGE_SCOPE_BINDING_MISMATCH")
        by_goal_result = {result.goal_id: result for result in batch.results}
        by_goal_node = {node.goal_id: node for node in compilation.node_scopes}
        for goal_id in selected:
            goal = goals[goal_id]
            result = by_goal_result.get(goal_id)
            node = by_goal_node.get(goal_id)
            if result is not None and (
                node is None
                or result.node_id != node.node_id
                or result.node_scope_hash != node.content_hash
                or result.requirement_id != goal.requirement_id
                or by_status[goal_id].result_hash != result.content_hash
            ):
                raise ValueError("GOAL_REPORT_RESULT_BINDING_MISMATCH")
            if goal.goal_type == "business.order.lookup" and composite.business is not None:
                entry = next(
                    (
                        entry
                        for entry in composite.business.analysis.entries
                        if entry.goal_id == goal_id
                    ),
                    None,
                )
                if entry is not None and (
                    result is None
                    or result.status != "ok"
                    or not isinstance(result.typed_payload, BusinessRecordsPayload)
                    or result.typed_payload != entry.payload
                    or entry.outcome != ("ready" if result.typed_payload.records else "empty")
                ):
                    raise ValueError("GOAL_REPORT_ORDER_SOURCE_MISMATCH")
            if goal.output_intent == "document_catalog" and composite.catalog is not None:
                entry = next(
                    (
                        entry
                        for entry in composite.catalog.analysis.entries
                        if entry.goal_id == goal_id
                    ),
                    None,
                )
                if entry is not None and entry.outcome in {"ready", "empty"}:
                    if (
                        result is None
                        or result.status != "ok"
                        or not isinstance(result.typed_payload, DocumentCatalogPayloadV1)
                    ):
                        raise ValueError("GOAL_REPORT_CATALOG_SOURCE_MISMATCH")
                    subjects = {part.subject_id: part.display_label for part in goal.subjects}
                    expected = []
                    for item in result.typed_payload.items:
                        subject_ids = tuple(
                            sorted(
                                sid
                                for sid, label in subjects.items()
                                if label in item.reviewed_topics
                            )
                        )
                        if subjects and not subject_ids:
                            continue
                        identity = item.identity
                        expected.append(
                            (
                                identity.kb_id,
                                identity.release_id,
                                identity.revision_id,
                                identity.display_name,
                                subject_ids,
                            )
                        )
                    if tuple(expected) != tuple(
                        (
                            doc.kb_id,
                            doc.release_id,
                            doc.revision_id,
                            doc.display_name,
                            doc.subject_ids,
                        )
                        for doc in entry.documents
                    ):
                        raise ValueError("GOAL_REPORT_CATALOG_SOURCE_MISMATCH")
        return self


class GoalReportKnowledgeSectionV1(ContractModel):
    kind: Literal["knowledge_facts"] = "knowledge_facts"
    entry: GoalAnalysisResultV2
    source_date_state: Literal["unknown"] = "unknown"


class GoalReportCatalogSectionV1(ContractModel):
    kind: Literal["document_metadata"] = "document_metadata"
    entry: GoalCatalogAnalysisEntryV2
    source_date_state: Literal["unknown"] = "unknown"


class GoalReportOrderSectionV1(ContractModel):
    kind: Literal["order_records"] = "order_records"
    entry: GoalBusinessAnalysisEntryV1
    source_date_state: Literal["unknown"] = "unknown"


GoalReportSectionV1 = Annotated[
    GoalReportKnowledgeSectionV1 | GoalReportCatalogSectionV1 | GoalReportOrderSectionV1,
    Field(discriminator="kind"),
]


def _parts(request: GoalReportArtifactRequestV1):
    composite = request.composite
    if composite.outcome == "refused":
        raise GoalReportEvidenceRefused("GOAL_REPORT_EVIDENCE_REFUSED")
    report = next(
        goal for goal in composite.route_plan.goals if goal.goal_id == request.report_goal_id
    )
    status = next(part for part in composite.status.entries if part.goal_id == report.goal_id)
    if not composite.report_enabled or status.execution_disposition != "delivery_only":
        raise GoalReportDependencyBlocked("GOAL_REPORT_DEPENDENCIES_NOT_READY")
    providers = {}
    if composite.knowledge_request:
        providers.update(
            {
                entry.goal_id: GoalReportKnowledgeSectionV1(entry=entry)
                for entry in composite.knowledge_request.analysis_batch.entries
                if entry.outcome == "verified" and not has_limited_answer((entry,))
            }
        )
    if composite.catalog:
        providers.update(
            {
                entry.goal_id: GoalReportCatalogSectionV1(entry=entry)
                for entry in composite.catalog.analysis.entries
                if entry.outcome in {"ready", "empty"}
            }
        )
    if composite.business:
        providers.update(
            {
                entry.goal_id: GoalReportOrderSectionV1(entry=entry)
                for entry in composite.business.analysis.entries
                if entry.outcome in {"ready", "empty"} and not entry.has_known_gaps
            }
        )
    if not set(report.depends_on_goal_ids) <= set(providers):
        raise GoalReportDependencyBlocked("GOAL_REPORT_DEPENDENCIES_NOT_READY")
    sections = tuple(
        sorted(
            (providers[gid] for gid in report.depends_on_goal_ids),
            key=lambda part: part.entry.ordinal,
        )
    )
    used = set()
    for section in sections:
        used.update(
            section.entry.citation_ids
            if section.kind == "knowledge_facts"
            else (item.citation_id for item in section.entry.citations)
            if section.kind == "order_records"
            else ()
        )
    citations = tuple(
        citation for citation in composite.citation_catalog if citation.citation_id in used
    )
    if {item.citation_id for item in citations} != used:
        raise GoalReportEvidenceRefused("GOAL_REPORT_CITATION_CLOSURE_MISMATCH")
    return report.depends_on_goal_ids, sections, citations


class GoalReportSnapshotV1(ContractModel):
    schema_version: Literal["goal-report-snapshot.v1"] = "goal-report-snapshot.v1"
    report_snapshot_id: ContractId
    revision: Literal[1] = 1
    input: GoalReportArtifactRequestV1
    source_goal_ids: tuple[ContractId, ...] = Field(min_length=1, max_length=32)
    sections: tuple[GoalReportSectionV1, ...] = Field(min_length=1, max_length=32)
    citation_catalog: tuple[CitationCatalogItemV1 | CitationProjection, ...] = Field(
        max_length=2048
    )
    data_as_of: Literal[None] = None
    frozen_at: datetime
    template_id: Literal["goal_report_sections_v1"] = GOAL_REPORT_TEMPLATE
    template_version: Literal["1.0.0"] = GOAL_REPORT_TEMPLATE_VERSION
    content_hash: str = Field(pattern=r"^[0-9a-f]{64}$")

    @classmethod
    def freeze(cls, request: GoalReportArtifactRequestV1, *, frozen_at: datetime):
        request = GoalReportArtifactRequestV1.model_validate(request.model_dump(mode="json"))
        source_ids, sections, citations = _parts(request)
        payload = {
            "schema_version": cls.model_fields["schema_version"].default,
            "report_snapshot_id": "goal-report-"
            + canonical_sha256(
                (
                    request.composite.grant.actor_id,
                    request.content_hash,
                    GOAL_REPORT_TEMPLATE_VERSION,
                    GOAL_REPORT_RENDERER_VERSION,
                )
            )[:32],
            "input": request,
            "source_goal_ids": source_ids,
            "sections": sections,
            "citation_catalog": citations,
            "frozen_at": frozen_at,
        }
        normalized = cls.model_construct(**payload).model_dump(mode="json")
        return cls(**payload, content_hash=canonical_sha256(normalized))

    @model_validator(mode="after")
    def _sealed(self):
        ids, sections, citations = _parts(self.input)
        grant = self.input.composite.grant
        if (
            (self.source_goal_ids, self.sections, self.citation_catalog)
            != (ids, sections, citations)
            or tuple(type(item) for item in self.citation_catalog)
            != tuple(type(item) for item in citations)
            or self.frozen_at.tzinfo is None
            or self.frozen_at.utcoffset() is None
            or not self.input.requested_at
            <= self.frozen_at
            < min(
                filter(
                    None,
                    (
                        grant.expires_at,
                        grant.authorization_revalidate_at,
                    ),
                )
            )
            or self.report_snapshot_id
            != "goal-report-"
            + canonical_sha256(
                (
                    grant.actor_id,
                    self.input.content_hash,
                    GOAL_REPORT_TEMPLATE_VERSION,
                    GOAL_REPORT_RENDERER_VERSION,
                )
            )[:32]
            or self.content_hash
            != canonical_sha256(self.model_dump(mode="json", exclude={"content_hash"}))
        ):
            raise ValueError("GOAL_REPORT_SNAPSHOT_NOT_CLOSED")
        return self
