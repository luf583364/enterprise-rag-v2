"""Contract-only Evidence ingress; no executor, tool or data-provider dependency."""

from __future__ import annotations

from datetime import datetime
from app.domain.agent_run.goal_product_analysis_request import GoalDocumentEvidenceViewV7
from app.domain.evidence.goal_business_records import GoalBusinessEvidenceBatchV1
from app.domain.observability.sink import observe_stage, observe_result
from app.domain.observability.operation_result_projection import goal_evidence

from pydantic import ValidationError

from app.domain.agent_run.evidence import (
    EvidenceRequirementSpec,
    GovernedEvidenceBundle,
)
from app.domain.agent_run.execution_result import ArtifactRef, ExecutionResultBatch
from app.domain.entity_registry.relations import ResultRelationV1, select_result_relation
from app.domain.evidence.conflicts import detect_evidence_conflicts
from app.domain.evidence.coverage import calculate_requirement_coverage
from app.domain.evidence.decisions import EvidenceAdmissionResult
from app.domain.evidence.deduplication import deduplicate_evidence
from app.domain.evidence.normalizers import EvidenceNormalizerRegistry
from app.domain.evidence.ports import EvidenceIngressContext, EvidenceProcessingResult
from app.domain.evidence.goal_documents import _normalize_goal_documents
from app.domain.agent_run.knowledge_supplement import GoalKnowledgeSupplementBatchV1
from app.domain.evidence.goal_documents import GoalDocumentProcessingV1
from app.domain.evidence.goal_admission_context import (
    GoalDocumentAdmissionContextV1,
    GoalDocumentAdmissionContextV2,
    GoalDocumentAdmissionContextV3,
    GoalDocumentAdmissionContextV4,
    GoalDocumentAdmissionContextV5,
    GoalDocumentAdmissionContextV6,
)
from app.domain.evidence.goal_admission import (
    GoalDocumentAdmissionResultV1,
    admits_undated_document_content,
)
from app.domain.evidence.goal_governance import (
    GoalDocumentGovernanceV1,
    GoalDocumentGovernanceV2,
    govern_goal_documents,
)
from app.domain.evidence.goal_evidence_view import (
    GoalDocumentEvidenceViewV1,
    GoalDocumentEvidenceViewV2,
    GoalDocumentEvidenceViewV3,
    GoalEvidenceDocumentItemV1,
)
from app.application.evidence.evidence_citation_catalog_v1 import document_citation_item
from app.domain.query_routing.route_plan import RoutePlanV3
from app.domain.agent_run.goal_execution_plan import GoalExecutionPlanCompilationV1
from app.domain.agent_run.goal_execution_result import GoalExecutionBatchV1
from app.domain.agent_run.goal_selection import SelectionCoverageContextV1, GoalExecutionSelectionBatchV1
from app.domain.agent_run.goal_continuation import (
    GoalContinuationCheckpointV1,
    GoalExecutionBatchV2,
)
from app.domain.query_routing.scope_grant import AuthorizedScopeGrantV3
from app.domain.skill_runtime.knowledge_scope import GoalKnowledgeScopeV1
from app.application.execution.multi_goal_execution_context import GoalToolExecutionContext
from app.application.conversation.goal_continuation_service import verify_continuation_receipts
from app.domain.query_routing.hashing import canonical_sha256
from app.domain.agent_run.goal_revision_analysis_request import GoalDocumentEvidenceViewV4
from app.domain.agent_run.goal_catalog_analysis_request import GoalDocumentEvidenceViewV5
from app.domain.evidence.goal_catalog import GoalCatalogEvidenceBatchV2
from app.domain.evidence.goal_revision_full_text import GoalRevisionFullTextEvidenceBatchV1
from app.domain.evidence.goal_supplement_evidence import (
    GoalDocumentEvidenceViewV8,
    GoalKnowledgeSupplementAttemptRefV1,
    GoalSupplementParentView,
)


class EvidenceIngressError(ValueError):
    """Safe Evidence boundary failure suitable for refusal/audit mapping."""

    def __init__(self, code: str) -> None:
        self.code = code
        super().__init__(code)


class EvidenceAssembler:
    """Normalize a sealed Execution batch into not-yet-admitted candidates.

    The historical ``assemble(plan, PlanExecutionResult, ...)`` entry point was
    deliberately removed: it imported application executor DTOs, branched on
    tool names and parsed arbitrary dictionaries. EE-06 accepts only the
    framework-neutral ExecutionResultBatch v1 contract.
    """

    def __init__(self, normalizers: EvidenceNormalizerRegistry) -> None:
        self._normalizers = normalizers

    @staticmethod
    @observe_stage("chat.goal_evidence_ingestion")
    def ingest_goal_documents(
        batch: GoalExecutionBatchV1 | GoalExecutionBatchV2 | GoalExecutionSelectionBatchV1 | GoalKnowledgeSupplementBatchV1,
        *,
        compilation: GoalExecutionPlanCompilationV1,
        grant: AuthorizedScopeGrantV3,
        scopes: tuple[GoalKnowledgeScopeV1, ...],
        assessed_at: datetime,
        continuation_checkpoint: GoalContinuationCheckpointV1 | None = None,
        continuation_context: GoalToolExecutionContext | None = None,
        original_request_id: str = "",
        conversation_session_id: str = "",
        admission_context: GoalDocumentAdmissionContextV1
        | GoalDocumentAdmissionContextV2
        | GoalDocumentAdmissionContextV3
        | GoalDocumentAdmissionContextV4
        | GoalDocumentAdmissionContextV5
        | GoalDocumentAdmissionContextV6
        | None = None,
        route: RoutePlanV3 | None = None,
        selection_context: SelectionCoverageContextV1 | None = None,
    ) -> GoalDocumentProcessingV1:
        """Goal-only ingress; never read a checkpoint or call an execution tool here."""
        if type(batch) is GoalExecutionBatchV2:
            if continuation_checkpoint is None or continuation_context is None:
                raise EvidenceIngressError("GOAL_EVIDENCE_CONTINUATION_PROOF_REQUIRED")
            if (
                continuation_context.compilation != compilation
                or continuation_context.grant != grant
            ):
                raise EvidenceIngressError("GOAL_EVIDENCE_CONTINUATION_CONTEXT_MISMATCH")
            # Revalidate even a frozen context: nested model_copy can bypass model validators.
            context = GoalToolExecutionContext(compilation, continuation_context.route, grant)
            versions = {
                s.node_scope.goal_id: {
                    f"kb:{r.kb_id}": r.ref_hash for r in s.snapshot.knowledge_bases
                }
                for s in scopes
            }
            # This entry knows only authoritative knowledge snapshots, never trust result versions.
            if any(r.goal_id not in versions for r in batch.continuation_refs):
                raise EvidenceIngressError("GOAL_EVIDENCE_CONTINUATION_SOURCE_UNSUPPORTED")
            verify_continuation_receipts(
                batch,
                continuation_checkpoint,
                context,
                original_request_id=original_request_id,
                conversation_session_id=conversation_session_id,
                current_source_versions=versions,
                now=assessed_at,
            )
        elif continuation_checkpoint is not None or continuation_context is not None:
            raise EvidenceIngressError("GOAL_EVIDENCE_UNEXPECTED_CONTINUATION_PROOF")
        processing = _normalize_goal_documents(
            batch, compilation=compilation, grant=grant, scopes=scopes, assessed_at=assessed_at,
            selection_context=selection_context,
        )
        if admission_context is not None:
            if route is None:
                raise EvidenceIngressError("GOAL_ADMISSION_ROUTE_REQUIRED")
            if type(admission_context) is GoalDocumentAdmissionContextV4:
                if admission_context.original_checkpoint != continuation_checkpoint:
                    raise EvidenceIngressError("GOAL_ADMISSION_ORIGINAL_CHECKPOINT_MISMATCH")
                admission_context.require_current_original_proof(
                    batch=batch,
                    grant=grant,
                    route=route,
                    scopes=scopes,
                    assessed_at=assessed_at,
                )
            admission_context.require_processing(
                processing,
                batch=batch,
                grant=grant,
                route=route,
                scopes=scopes,
            )
        return processing

    @staticmethod
    @observe_result("chat.goal_evidence_governance", goal_evidence)
    def assemble_goal_governance(
        processing: GoalDocumentProcessingV1,
        admission: GoalDocumentAdmissionResultV1,
        admission_context: GoalDocumentAdmissionContextV1
        | GoalDocumentAdmissionContextV2
        | GoalDocumentAdmissionContextV3
        | GoalDocumentAdmissionContextV4
        | GoalDocumentAdmissionContextV5
        | GoalDocumentAdmissionContextV6,
        route: RoutePlanV3,
    ) -> GoalDocumentGovernanceV1 | GoalDocumentGovernanceV2:
        """Goal-only Evidence governance; old Bundle assembly stays untouched."""
        return govern_goal_documents(processing, admission, admission_context, route)

    @staticmethod
    def build_goal_document_evidence_view(
        processing: GoalDocumentProcessingV1,
        admission: GoalDocumentAdmissionResultV1,
        admission_context: GoalDocumentAdmissionContextV1
        | GoalDocumentAdmissionContextV2
        | GoalDocumentAdmissionContextV3
        | GoalDocumentAdmissionContextV4
        | GoalDocumentAdmissionContextV5
        | GoalDocumentAdmissionContextV6,
        route: RoutePlanV3,
        governance: GoalDocumentGovernanceV1 | GoalDocumentGovernanceV2,
        grant: AuthorizedScopeGrantV3,
        *,
        built_at: datetime,
    ) -> GoalDocumentEvidenceViewV1:
        """Publish only fully governed Goal documents to a future Analysis handoff."""
        if governance.sufficiency != "sufficient":
            raise EvidenceIngressError("GOAL_EVIDENCE_INSUFFICIENT")
        return EvidenceAssembler._build_goal_document_evidence_view(
            processing,
            admission,
            admission_context,
            route,
            governance,
            grant,
            built_at=built_at,
            eligible_goal_ids=None,
        )

    @staticmethod
    def merge_goal_document_supplement_view(
        parent_view: GoalSupplementParentView,
        supplement_view: GoalDocumentEvidenceViewV1
        | GoalDocumentEvidenceViewV2
        | GoalDocumentEvidenceViewV3,
        supplement_batch: GoalKnowledgeSupplementBatchV1,
        *,
        built_at: datetime,
    ) -> GoalDocumentEvidenceViewV8:
        """Merge two already-governed views without rebuilding the parent batch.

        The parent view remains immutable. Only the supplement's admitted items
        enter the new revision, and the attempt is bound to its own batch/result.
        """
        parent = type(parent_view).model_validate(parent_view.model_dump(mode="json"))
        supplement = type(supplement_view).model_validate(
            supplement_view.model_dump(mode="json")
        )
        batch = GoalKnowledgeSupplementBatchV1.model_validate(
            supplement_batch.model_dump(mode="json")
        )
        if (
            built_at.tzinfo is None
            or built_at.utcoffset() is None
            or built_at < parent.built_at
            or built_at < supplement.built_at
            or (
                parent.request_id,
                parent.trace_id,
                parent.actor_id,
                parent.release_id,
                parent.route_hash,
                parent.grant_hash,
            )
            != (
                supplement.request_id,
                supplement.trace_id,
                supplement.actor_id,
                supplement.release_id,
                supplement.route_hash,
                supplement.grant_hash,
            )
        ):
            raise EvidenceIngressError("GOAL_SUPPLEMENT_EVIDENCE_CONTEXT_MISMATCH")
        attempt = GoalKnowledgeSupplementAttemptRefV1.from_batch(batch)
        if (
            any(item.goal_id != attempt.goal_id for item in supplement.items)
            or any(
                item.requirement_id != batch.supplement.feedback.requirement_id
                or item.candidate_id
                != (
                    "goal-candidate-"
                    + canonical_sha256(
                        (
                            batch.content_hash,
                            attempt.result_hash,
                            item.content.model_dump(mode="json"),
                        )
                    )
                )
                for item in supplement.items
            )
        ):
            raise EvidenceIngressError("GOAL_SUPPLEMENT_EVIDENCE_ATTEMPT_MISMATCH")
        parent_by_id = {item.evidence_id: item for item in parent.items}
        merged_by_id = dict(parent_by_id)
        attempt_ids = []
        for item in supplement.items:
            existing = merged_by_id.get(item.evidence_id)
            if existing is not None:
                if existing != item:
                    raise EvidenceIngressError(
                        "GOAL_SUPPLEMENT_EVIDENCE_ID_CONTENT_MISMATCH"
                    )
                continue
            merged_by_id[item.evidence_id] = item
            attempt_ids.append(item.evidence_id)
        if not attempt_ids:
            raise EvidenceIngressError("GOAL_SUPPLEMENT_EVIDENCE_NO_INCREMENT")
        parent_citation_ids = {item.citation.citation_id for item in parent.items}
        if parent_citation_ids & {
            item.citation.citation_id
            for item in merged_by_id.values()
            if item.evidence_id in attempt_ids
        }:
            raise EvidenceIngressError("GOAL_SUPPLEMENT_CITATION_ID_REUSED")
        revision = parent.revision + 1 if isinstance(parent, GoalDocumentEvidenceViewV8) else 2
        eligible = tuple(
            dict.fromkeys(
                item.goal_id
                for item in sorted(
                    merged_by_id.values(),
                    key=lambda item: (item.ordinal, item.evidence_id),
                )
            )
        )
        return GoalDocumentEvidenceViewV8.build(
            request_id=parent.request_id,
            trace_id=parent.trace_id,
            actor_id=parent.actor_id,
            release_id=parent.release_id,
            route_hash=parent.route_hash,
            grant_hash=parent.grant_hash,
            context_hash=supplement.context_hash,
            governance_hash=canonical_sha256(
                (parent.governance_hash, supplement.governance_hash)
            ),
            items=tuple(
                sorted(merged_by_id.values(), key=lambda item: (item.ordinal, item.evidence_id))
            ),
            built_at=built_at,
            eligible_goal_ids=eligible,
            revision=revision,
            parent_ref=ArtifactRef(
                artifact_id="goal-document-evidence-view",
                revision=revision - 1,
                artifact_hash=parent.content_hash,
            ),
            attempt_ref=attempt,
            parent_evidence_ids=tuple(item.evidence_id for item in parent.items),
            attempt_evidence_ids=tuple(attempt_ids),
        )

    @staticmethod
    def build_goal_document_partial_evidence_view(
        processing: GoalDocumentProcessingV1,
        admission: GoalDocumentAdmissionResultV1,
        admission_context: GoalDocumentAdmissionContextV1,
        route: RoutePlanV3,
        governance: GoalDocumentGovernanceV1,
        grant: AuthorizedScopeGrantV3,
        batch: GoalExecutionBatchV1,
        scopes: tuple[GoalKnowledgeScopeV1, ...],
        *,
        eligible_goal_ids: tuple[str, ...],
        built_at: datetime,
    ) -> GoalDocumentEvidenceViewV2:
        """Publish only independent, fully covered V1 Goals after ordinary failures."""
        if (
            type(admission_context) is not GoalDocumentAdmissionContextV1
            or type(batch) is not GoalExecutionBatchV1
        ):
            raise EvidenceIngressError("GOAL_PARTIAL_EVIDENCE_VERSION_UNSUPPORTED")
        batch = GoalExecutionBatchV1.model_validate(batch.model_dump(mode="json"))
        admission_context.require_processing(
            processing,
            batch=batch,
            grant=grant,
            route=route,
            scopes=scopes,
        )
        goals = route.goals
        results = {item.goal_id: item for item in batch.results}
        ordered_ready = tuple(
            goal.goal_id
            for goal in goals
            if goal.goal_id in results and results[goal.goal_id].status == "ok"
        )
        if (
            route.unmapped_requirements
            or len(results) != len(goals)
            or any(
                goal.goal_type != "knowledge.question_answer" or goal.depends_on_goal_ids
                for goal in goals
            )
            or any(
                results.get(goal.goal_id) is None
                or results[goal.goal_id].requirement_id != goal.requirement_id
                or results[goal.goal_id].status not in {"ok", "failed", "timeout", "cancelled"}
                for goal in goals
            )
            or batch.disposition != "partial"
            or not ordered_ready
            or len(ordered_ready) == len(goals)
            or eligible_goal_ids != ordered_ready
            or any(
                goal.requirement_id in governance.unresolved_requirement_ids
                for goal in goals
                if goal.goal_id in ordered_ready
            )
            or any(ref.goal_id not in ordered_ready for ref in governance.admitted_evidence)
        ):
            raise EvidenceIngressError("GOAL_PARTIAL_EVIDENCE_SCOPE_NOT_READY")
        return EvidenceAssembler._build_goal_document_evidence_view(
            processing,
            admission,
            admission_context,
            route,
            governance,
            grant,
            built_at=built_at,
            eligible_goal_ids=eligible_goal_ids,
        )

    @staticmethod
    def build_goal_document_partial_evidence_view_v3(
        processing: GoalDocumentProcessingV1,
        admission: GoalDocumentAdmissionResultV1,
        admission_context: GoalDocumentAdmissionContextV1
        | GoalDocumentAdmissionContextV2
        | GoalDocumentAdmissionContextV3
        | GoalDocumentAdmissionContextV4
        | GoalDocumentAdmissionContextV5
        | GoalDocumentAdmissionContextV6,
        route: RoutePlanV3,
        governance: GoalDocumentGovernanceV1 | GoalDocumentGovernanceV2,
        grant: AuthorizedScopeGrantV3,
        batch: GoalExecutionBatchV1 | GoalExecutionBatchV2,
        compilation: GoalExecutionPlanCompilationV1,
        scopes: tuple[GoalKnowledgeScopeV1, ...],
        *,
        built_at: datetime,
    ) -> GoalDocumentEvidenceViewV3:
        """Publish covered independent knowledge Goals and keep every other status closed."""
        from app.application.evidence.goal_evidence_status import build_goal_evidence_status_batch

        status = build_goal_evidence_status_batch(
            route,
            compilation,
            batch,
            grant,
            assessed_at=built_at,
            processing=processing,
            admission=admission,
            admission_context=admission_context,
            governance=governance,
            scopes=scopes,
        )
        allowed = {"covered_not_ready", "failed", "unsupported", "blocked"}
        eligible = tuple(
            item.goal_id for item in status.entries if item.outcome == "covered_not_ready"
        )
        by_goal = {goal.goal_id: goal for goal in route.goals}
        if (
            type(batch) not in {GoalExecutionBatchV1, GoalExecutionBatchV2}
            or type(batch) is GoalExecutionBatchV2
            and type(admission_context) is not GoalDocumentAdmissionContextV4
            or not eligible
            or len(eligible) == len(status.entries)
            or any(item.outcome not in allowed for item in status.entries)
            or any(
                by_goal[goal_id].goal_type != "knowledge.question_answer"
                or by_goal[goal_id].depends_on_goal_ids
                for goal_id in eligible
            )
        ):
            raise EvidenceIngressError("GOAL_PARTIAL_EVIDENCE_V3_SCOPE_NOT_READY")
        return EvidenceAssembler._build_goal_document_evidence_view(
            processing,
            admission,
            admission_context,
            route,
            governance,
            grant,
            built_at=built_at,
            eligible_goal_ids=eligible,
            view_type=GoalDocumentEvidenceViewV3,
        )

    @staticmethod
    def build_goal_document_evidence_view_v5(
        processing: GoalDocumentProcessingV1,
        admission: GoalDocumentAdmissionResultV1,
        admission_context: GoalDocumentAdmissionContextV1
        | GoalDocumentAdmissionContextV2
        | GoalDocumentAdmissionContextV3
        | GoalDocumentAdmissionContextV4
        | GoalDocumentAdmissionContextV5
        | GoalDocumentAdmissionContextV6,
        route: RoutePlanV3,
        governance: GoalDocumentGovernanceV1 | GoalDocumentGovernanceV2,
        grant: AuthorizedScopeGrantV3,
        batch: GoalExecutionBatchV1,
        compilation: GoalExecutionPlanCompilationV1,
        scopes: tuple[GoalKnowledgeScopeV1, ...],
        catalog_evidence: GoalCatalogEvidenceBatchV2,
        *,
        built_at: datetime,
    ) -> GoalDocumentEvidenceViewV5:
        from app.application.evidence.goal_evidence_status import build_goal_evidence_status_batch

        catalog = GoalCatalogEvidenceBatchV2.model_validate(
            catalog_evidence.model_dump(mode="json")
        )
        status = build_goal_evidence_status_batch(
            route,
            compilation,
            batch,
            grant,
            assessed_at=built_at,
            processing=processing,
            admission=admission,
            admission_context=admission_context,
            governance=governance,
            scopes=scopes,
        )
        eligible = tuple(
            item.goal_id for item in status.entries if item.outcome == "covered_not_ready"
        )
        if (
            type(batch) is not GoalExecutionBatchV1
            or catalog.batch_hash != batch.content_hash
            or not eligible
            or any(
                item.outcome not in {"covered_not_ready", "failed", "unsupported", "blocked"}
                for item in status.entries
            )
            or any(
                goal.goal_type != "knowledge.question_answer"
                for goal in route.goals
                if goal.goal_id in eligible
            )
        ):
            raise EvidenceIngressError("GOAL_CATALOG_DEPENDENCY_SCOPE_NOT_READY")
        base = EvidenceAssembler._build_goal_document_evidence_view(
            processing,
            admission,
            admission_context,
            route,
            governance,
            grant,
            built_at=built_at,
            eligible_goal_ids=eligible,
            view_type=GoalDocumentEvidenceViewV3,
        )
        view = GoalDocumentEvidenceViewV5.build(
            **{
                name: getattr(base, name)
                for name in type(base).model_fields
                if name not in {"schema_version", "content_hash"}
            },
            catalog_evidence=catalog,
            catalog_dependencies={
                goal.goal_id: goal.depends_on_goal_ids
                for goal in route.goals
                if goal.goal_id in eligible and goal.depends_on_goal_ids
            },
        )
        view.require_route(route)
        return view

    @staticmethod
    def build_goal_document_evidence_view_v7(
        processing: GoalDocumentProcessingV1,
        admission: GoalDocumentAdmissionResultV1,
        admission_context: GoalDocumentAdmissionContextV1
        | GoalDocumentAdmissionContextV2
        | GoalDocumentAdmissionContextV3
        | GoalDocumentAdmissionContextV4
        | GoalDocumentAdmissionContextV5
        | GoalDocumentAdmissionContextV6,
        route: RoutePlanV3,
        governance: GoalDocumentGovernanceV1 | GoalDocumentGovernanceV2,
        grant: AuthorizedScopeGrantV3,
        batch: GoalExecutionBatchV1,
        compilation: GoalExecutionPlanCompilationV1,
        scopes: tuple[GoalKnowledgeScopeV1, ...],
        product_evidence: GoalBusinessEvidenceBatchV1,
        *,
        built_at: datetime,
        result_relations: tuple[ResultRelationV1, ...],
    ) -> GoalDocumentEvidenceViewV7:
        from app.application.evidence.goal_evidence_status import build_goal_evidence_status_batch

        catalog = type(product_evidence).model_validate(
            product_evidence.model_dump(mode="json")
        )
        status = build_goal_evidence_status_batch(
            route,
            compilation,
            batch,
            grant,
            assessed_at=built_at,
            processing=processing,
            admission=admission,
            admission_context=admission_context,
            governance=governance,
            scopes=scopes,
        )
        eligible = tuple(
            item.goal_id for item in status.entries if item.outcome == "covered_not_ready"
        )
        if (
            type(batch) is not GoalExecutionBatchV1
            or catalog.batch_hash != batch.content_hash
            or not eligible
            or any(
                item.outcome not in {"covered_not_ready", "failed", "unsupported", "blocked"}
                for item in status.entries
            )
            or any(
                goal.goal_type != "knowledge.question_answer"
                for goal in route.goals
                if goal.goal_id in eligible
            )
        ):
            raise EvidenceIngressError("GOAL_CATALOG_DEPENDENCY_SCOPE_NOT_READY")
        base = EvidenceAssembler._build_goal_document_evidence_view(
            processing,
            admission,
            admission_context,
            route,
            governance,
            grant,
            built_at=built_at,
            eligible_goal_ids=eligible,
            view_type=GoalDocumentEvidenceViewV3,
        )
        by_goal = {scope.goal_id: scope.node_id for scope in compilation.node_scopes}
        nodes = {node.node_id: node for node in compilation.plan.nodes}
        relations = {}
        for goal in route.goals:
            if goal.goal_id not in eligible or not goal.depends_on_goal_ids:
                continue
            if len(goal.depends_on_goal_ids) != 1:
                raise EvidenceIngressError("GOAL_PRODUCT_DEPENDENCY_CARDINALITY_UNSUPPORTED")
            parent = nodes[by_goal[goal.depends_on_goal_ids[0]]]
            consumer = nodes[by_goal[goal.goal_id]]
            relation = select_result_relation(result_relations, parent.capability_id, consumer.capability_id)
            if consumer.inputs.get(f"relation:{parent.node_id}") != relation.content_hash:
                raise EvidenceIngressError("RELATION_VERSION_CHANGED")
            relations[goal.goal_id] = relation
        view = GoalDocumentEvidenceViewV7.build(
            **{
                name: getattr(base, name)
                for name in type(base).model_fields
                if name not in {"schema_version", "content_hash"}
            },
            product_evidence=catalog,
            relations=relations,
            product_dependencies={
                goal.goal_id: goal.depends_on_goal_ids
                for goal in route.goals
                if goal.goal_id in eligible and goal.depends_on_goal_ids
            },
        )
        view.require_route(route)
        return view

    @staticmethod
    def build_goal_document_evidence_view_v4(
        route: RoutePlanV3,
        compilation: GoalExecutionPlanCompilationV1,
        batch: GoalExecutionBatchV1 | GoalExecutionBatchV2,
        grant: AuthorizedScopeGrantV3,
        full_text_evidence: GoalRevisionFullTextEvidenceBatchV1,
        *,
        built_at: datetime,
        processing: GoalDocumentProcessingV1 | None = None,
        admission: GoalDocumentAdmissionResultV1 | None = None,
        admission_context: GoalDocumentAdmissionContextV1
        | GoalDocumentAdmissionContextV2
        | GoalDocumentAdmissionContextV3
        | GoalDocumentAdmissionContextV4
        | GoalDocumentAdmissionContextV5
        | GoalDocumentAdmissionContextV6
        | None = None,
        governance: GoalDocumentGovernanceV1 | GoalDocumentGovernanceV2 | None = None,
        scopes: tuple[GoalKnowledgeScopeV1, ...] = (),
    ) -> GoalDocumentEvidenceViewV4:
        """Combine separately verified full revisions and indexed excerpts, without casting lineage."""
        from app.application.evidence.goal_evidence_status import build_goal_evidence_status_batch
        from app.domain.agent_run.knowledge_revision_full_text import KNOWLEDGE_FULLTEXT_CAPABILITY

        full = GoalRevisionFullTextEvidenceBatchV1.model_validate(
            full_text_evidence.model_dump(mode="json")
        )
        status = build_goal_evidence_status_batch(
            route,
            compilation,
            batch,
            grant,
            assessed_at=built_at,
            processing=processing,
            admission=admission,
            admission_context=admission_context,
            governance=governance,
            scopes=scopes,
        )
        if (
            full.request_id,
            full.trace_id,
            full.actor_id,
            full.release_id,
            full.route_hash,
            full.grant_hash,
            full.compilation_hash,
            full.batch_hash,
        ) != (
            grant.request_id,
            grant.trace_id,
            grant.actor_id,
            grant.release_id,
            canonical_sha256(route),
            grant.grant_hash,
            compilation.content_hash,
            batch.content_hash,
        ) or full.assessed_at > built_at:
            raise EvidenceIngressError("GOAL_FULL_TEXT_EVIDENCE_IDENTITY_MISMATCH")
        expected_goals = {
            result.goal_id
            for result in batch.results
            if result.capability_id == KNOWLEDGE_FULLTEXT_CAPABILITY
        }
        if {entry.goal_id for entry in full.entries} != expected_goals:
            raise EvidenceIngressError("GOAL_FULL_TEXT_EVIDENCE_GOAL_SET_MISMATCH")
        result_by_goal = {result.goal_id: result for result in batch.results}
        scope_by_node = {scope.node_id: scope for scope in compilation.node_scopes}
        for item in full.items:
            result = result_by_goal[item.goal_id]
            proof = item.policy_proof
            instance = scope_by_node[result.node_id].goal_grant
            receipt = item.revision_blob_proof.read_receipt
            if (
                (receipt.node_id, receipt.result_hash) != (result.node_id, result.content_hash)
                or (proof.grant_id, proof.grant_version, proof.grant_hash)
                != (grant.grant_id, grant.grant_version, grant.grant_hash)
                or (
                    proof.authorized_source_ids,
                    proof.authorized_entity_refs,
                    proof.row_policy_refs,
                    proof.field_policy_refs,
                )
                != (
                    instance.authorized_source_ids,
                    instance.authorized_entity_ids,
                    instance.row_policy_refs,
                    instance.field_policy_refs,
                )
                or item.revision_blob_proof.identity.kb_id not in instance.knowledge_base_ids
                or item.revision_blob_proof.identity.document_id not in instance.document_ids
            ):
                raise EvidenceIngressError("GOAL_FULL_TEXT_EVIDENCE_NODE_PROOF_MISMATCH")
        full_entries = {entry.goal_id: entry for entry in full.entries}
        by_goal = {goal.goal_id: goal for goal in route.goals}
        chunk_ids = []
        for item in status.entries:
            source = full_entries.get(item.goal_id)
            if source is not None:
                if (source.ordinal, source.requirement_id) != (
                    item.ordinal,
                    item.requirement_id,
                ) or source.outcome == "refused":
                    raise EvidenceIngressError("GOAL_EVIDENCE_INSUFFICIENT")
                if source.outcome == "ready" and by_goal[item.goal_id].depends_on_goal_ids:
                    raise EvidenceIngressError("GOAL_FULL_TEXT_DEPENDENT_FACTS_UNSUPPORTED")
                continue
            if item.outcome == "covered_not_ready":
                if by_goal[item.goal_id].depends_on_goal_ids:
                    raise EvidenceIngressError("GOAL_PARTIAL_EVIDENCE_V3_SCOPE_NOT_READY")
                chunk_ids.append(item.goal_id)
            elif item.outcome not in {"failed", "unsupported", "blocked"}:
                raise EvidenceIngressError("GOAL_EVIDENCE_INSUFFICIENT")
        chunk_view = None
        if chunk_ids:
            chunk_view = EvidenceAssembler._build_goal_document_evidence_view(
                processing,
                admission,
                admission_context,
                route,
                governance,
                grant,
                built_at=built_at,
                eligible_goal_ids=tuple(chunk_ids),
                view_type=GoalDocumentEvidenceViewV3,
            )
        items = tuple(
            sorted(
                (*full.items, *(chunk_view.items if chunk_view is not None else ())),
                key=lambda item: (item.ordinal, item.evidence_id),
            )
        )
        return GoalDocumentEvidenceViewV4.build(
            request_id=grant.request_id,
            trace_id=grant.trace_id,
            actor_id=grant.actor_id,
            release_id=grant.release_id,
            route_hash=canonical_sha256(route),
            grant_hash=grant.grant_hash,
            context_hash=chunk_view.context_hash if chunk_view is not None else None,
            governance_hash=chunk_view.governance_hash if chunk_view is not None else None,
            items=items,
            full_text_evidence=full,
            chunk_view=chunk_view,
            eligible_goal_ids=tuple(dict.fromkeys(item.goal_id for item in items)),
            built_at=built_at,
        )

    @staticmethod
    def _build_goal_document_evidence_view(
        processing: GoalDocumentProcessingV1,
        admission: GoalDocumentAdmissionResultV1,
        admission_context: GoalDocumentAdmissionContextV1
        | GoalDocumentAdmissionContextV2
        | GoalDocumentAdmissionContextV3
        | GoalDocumentAdmissionContextV4
        | GoalDocumentAdmissionContextV5
        | GoalDocumentAdmissionContextV6,
        route: RoutePlanV3,
        governance: GoalDocumentGovernanceV1 | GoalDocumentGovernanceV2,
        grant: AuthorizedScopeGrantV3,
        *,
        built_at: datetime,
        eligible_goal_ids: tuple[str, ...] | None,
        view_type=None,
        selection_context: SelectionCoverageContextV1 | None = None,
    ) -> GoalDocumentEvidenceViewV1 | GoalDocumentEvidenceViewV2:
        if type(admission_context) is GoalDocumentAdmissionContextV4:
            admission_context = GoalDocumentAdmissionContextV4.model_validate(
                admission_context.model_dump(mode="json")
            )
            if (
                built_at.tzinfo is None
                or built_at.utcoffset() is None
                or not admission_context.proof_assessed_at
                <= built_at
                < admission_context.original_checkpoint.expires_at
            ):
                raise EvidenceIngressError("GOAL_EVIDENCE_VIEW_ORIGINAL_PROOF_EXPIRED")
        expected = govern_goal_documents(processing, admission, admission_context, route)
        if type(governance) is not type(expected) or governance != expected:
            raise EvidenceIngressError("GOAL_EVIDENCE_GOVERNANCE_MISMATCH")
        grant = AuthorizedScopeGrantV3.model_validate(grant.model_dump(mode="json"))
        expiry = min(filter(None, (grant.expires_at, grant.authorization_revalidate_at)))
        if (
            grant.scope_outcome != "full"
            or route.scope.authorized_scope_grant_ref != grant.to_route_ref_v3()
            or grant.grant_hash != admission_context.grant_hash
            or (grant.request_id, grant.trace_id, grant.actor_id, grant.release_id)
            != (
                admission_context.request_id,
                admission_context.trace_id,
                admission_context.actor_id,
                admission_context.runtime_ref.release_id,
            )
            or built_at.tzinfo is None
            or built_at.utcoffset() is None
            or not grant.issued_at <= built_at < expiry
            or any(decision.assessed_at > built_at for decision in admission.decisions)
        ):
            raise EvidenceIngressError("GOAL_EVIDENCE_VIEW_AUTHORIZATION_INVALID")
        candidates = {item.candidate_id: item for item in processing.candidates}
        proofs = {item.candidate_id: item for item in admission_context.items}
        decisions = {item.candidate_id: item for item in admission.decisions}
        goals = {item.goal_id: item for item in route.goals}
        retained = set(governance.retained_evidence_ids)
        items = []
        for ref in governance.admitted_evidence:
            if (
                ref.evidence_id not in retained
                or eligible_goal_ids is not None
                and ref.goal_id not in eligible_goal_ids
            ):
                continue
            candidate, proof, decision = (
                candidates[ref.candidate_id],
                proofs[ref.candidate_id],
                decisions[ref.candidate_id],
            )
            if decision.outcome == "accepted" and (
                decision.provenance_assessment.status != "verified"
                or decision.freshness_assessment.admission_effect != "accept"
                or proof.freshness.status == "unknown"
            ):
                raise EvidenceIngressError("GOAL_EVIDENCE_ADMISSION_INCONSISTENT")
            if decision.outcome != "accepted" and not admits_undated_document_content(
                decision, proof
            ):
                continue  # Only the approved content-date limitation can reach Analysis.
            evidence_hash = canonical_sha256(
                {
                    "candidate": candidate.model_dump(mode="json"),
                    "proof": proof.model_dump(mode="json"),
                    "decision": decision.model_dump(mode="json"),
                }
            )
            citation = document_citation_item(
                evidence_id=ref.evidence_id,
                evidence_hash=evidence_hash,
                content=candidate.content,
                provenance=(proof.provenance,),
                require_lineage=True,
            )
            items.append(
                GoalEvidenceDocumentItemV1(
                    ordinal=goals[ref.goal_id].ordinal,
                    goal_id=ref.goal_id,
                    requirement_id=ref.requirement_id,
                    evidence_id=ref.evidence_id,
                    candidate_id=ref.candidate_id,
                    subject_refs=proof.observed_subject_refs,
                    entity_refs=tuple(
                        sorted(
                            subject.resolved_entity_ref
                            for subject in goals[ref.goal_id].subjects
                            if subject.subject_id in proof.observed_subject_refs
                            and subject.resolved_entity_ref is not None
                        )
                    ),
                    content=candidate.content,
                    provenance=proof.provenance,
                    freshness=proof.freshness,
                    temporal_scope=proof.temporal_scope,
                    citation=citation,
                )
            )
        if not items:
            raise EvidenceIngressError("GOAL_EVIDENCE_VIEW_EMPTY")
        view_type = view_type or (
            GoalDocumentEvidenceViewV2
            if eligible_goal_ids is not None
            else GoalDocumentEvidenceViewV1
        )
        return view_type.build(
            request_id=grant.request_id,
            trace_id=grant.trace_id,
            actor_id=grant.actor_id,
            release_id=grant.release_id,
            route_hash=canonical_sha256(route),
            grant_hash=grant.grant_hash,
            context_hash=admission_context.content_hash,
            governance_hash=governance.content_hash,
            items=tuple(sorted(items, key=lambda item: (item.ordinal, item.evidence_id))),
            built_at=built_at,
            **({"eligible_goal_ids": eligible_goal_ids} if eligible_goal_ids is not None else {}),
            **({"selection_context": selection_context} if selection_context is not None else {}),
        )

    def ingest(
        self,
        batch: ExecutionResultBatch,
        context: EvidenceIngressContext,
    ) -> EvidenceProcessingResult:
        validated = self._validate_batch(batch)
        self._assert_context(validated, context)

        candidates = []
        normalized: list[str] = []
        empty: list[str] = []
        non_candidate: list[str] = []
        for envelope in validated.results:
            if envelope.status == "ok":
                candidates.extend(self._normalizers.normalize(envelope, validated))
                normalized.append(envelope.tool_call_id)
            elif envelope.status == "empty":
                empty.append(envelope.tool_call_id)
            else:
                non_candidate.append(envelope.tool_call_id)

        return EvidenceProcessingResult(
            batch_ref=ArtifactRef(
                artifact_id=validated.batch_id,
                revision=validated.revision,
                artifact_hash=validated.batch_hash,
            ),
            request_ref=validated.request_ref,
            plan_ref=validated.plan_ref,
            scope_grant_ref=validated.scope_grant_ref,
            runtime_ref=validated.runtime_ref,
            candidates=tuple(candidates),
            normalized_tool_call_ids=tuple(normalized),
            empty_tool_call_ids=tuple(empty),
            non_candidate_tool_call_ids=tuple(non_candidate),
        )

    def assemble_bundle(
        self,
        admission: EvidenceAdmissionResult,
        requirements: tuple[EvidenceRequirementSpec, ...],
        *,
        built_at: datetime,
        previous_bundle: GovernedEvidenceBundle | None = None,
    ) -> GovernedEvidenceBundle:
        """Build one immutable, cumulative Bundle revision.

        EE-09 carries forward only the parent's already-governed items, appends
        the current admission, and recomputes dedup/conflict/coverage.  It never
        mutates the parent or reaches back into an executor/provider payload.
        """

        validated = self._validate_admission(admission)
        previous = self._validate_previous(previous_bundle)
        bundle_id = self._bundle_id(validated)
        if previous is not None:
            self._assert_previous_compatible(
                previous,
                validated,
                requirements,
                bundle_id,
            )

        source_items = self._merge_revision_items(previous, validated)
        deduplication = deduplicate_evidence(
            source_items,
            preferred_evidence_ids=(
                tuple(item.evidence_id for item in previous.items) if previous is not None else ()
            ),
        )
        conflict_result = detect_evidence_conflicts(deduplication.retained_items)
        coverage_result = calculate_requirement_coverage(
            requirements,
            deduplication.retained_items,
            conflict_result.conflicts,
        )
        revision = 1 if previous is None else previous.revision + 1
        parent_ref = (
            None
            if previous is None
            else ArtifactRef(
                artifact_id=previous.bundle_id,
                revision=previous.revision,
                artifact_hash=previous.bundle_hash,
            )
        )
        try:
            return GovernedEvidenceBundle(
                bundle_id=bundle_id,
                revision=revision,
                parent_bundle_ref=parent_ref,
                admission_result_hash=validated.result_hash,
                admission_result_hashes=self._append_unique(
                    (previous.admission_result_hashes if previous is not None else ()),
                    (validated.result_hash,),
                ),
                batch_ref=validated.batch_ref,
                execution_batch_refs=self._append_unique(
                    previous.execution_batch_refs if previous is not None else (),
                    (validated.batch_ref,),
                ),
                request_ref=validated.request_ref,
                plan_ref=validated.plan_ref,
                scope_grant_ref=validated.scope_grant_ref,
                runtime_ref=validated.runtime_ref,
                requirements=requirements,
                items=deduplication.retained_items,
                duplicate_groups=self._merge_duplicate_groups(
                    previous,
                    deduplication.duplicate_groups,
                ),
                conflicts=conflict_result.conflicts,
                requirement_coverage=coverage_result.coverage,
                empty_tool_call_ids=self._append_unique(
                    previous.empty_tool_call_ids if previous is not None else (),
                    validated.empty_tool_call_ids,
                ),
                non_candidate_tool_call_ids=self._append_unique(
                    (previous.non_candidate_tool_call_ids if previous is not None else ()),
                    validated.non_candidate_tool_call_ids,
                ),
                built_at=built_at,
            )
        except ValidationError as exc:
            raise EvidenceIngressError("MALFORMED_EVIDENCE_BUNDLE_INPUT") from exc

    @staticmethod
    def _validate_batch(batch: ExecutionResultBatch) -> ExecutionResultBatch:
        try:
            return ExecutionResultBatch.model_validate(batch.model_dump())
        except ValidationError as exc:
            raise EvidenceIngressError("MALFORMED_EXECUTION_BATCH") from exc

    @staticmethod
    def _validate_admission(
        admission: EvidenceAdmissionResult,
    ) -> EvidenceAdmissionResult:
        try:
            return EvidenceAdmissionResult.model_validate(admission.model_dump())
        except ValidationError as exc:
            raise EvidenceIngressError("MALFORMED_EVIDENCE_ADMISSION_RESULT") from exc

    @staticmethod
    def _validate_previous(
        previous: GovernedEvidenceBundle | None,
    ) -> GovernedEvidenceBundle | None:
        if previous is None:
            return None
        try:
            return GovernedEvidenceBundle.model_validate(previous.model_dump())
        except ValidationError as exc:
            raise EvidenceIngressError("MALFORMED_PREVIOUS_EVIDENCE_BUNDLE") from exc

    @staticmethod
    def _bundle_id(admission: EvidenceAdmissionResult) -> str:
        fingerprint = canonical_sha256(
            {
                "request_id": admission.request_ref.request_id,
                "agent_run_id": admission.request_ref.agent_run_id,
                "route_plan_id": admission.plan_ref.route_plan_id,
                "execution_plan_id": admission.plan_ref.execution_plan_id,
            }
        )
        return f"evidence-bundle-{fingerprint[:24]}"

    @staticmethod
    def _assert_previous_compatible(
        previous: GovernedEvidenceBundle,
        admission: EvidenceAdmissionResult,
        requirements: tuple[EvidenceRequirementSpec, ...],
        bundle_id: str,
    ) -> None:
        if previous.bundle_id != bundle_id:
            raise EvidenceIngressError("EVIDENCE_BUNDLE_LINEAGE_MISMATCH")
        if (
            previous.request_ref != admission.request_ref
            or previous.plan_ref.route_plan_id != admission.plan_ref.route_plan_id
            or previous.plan_ref.route_plan_revision != admission.plan_ref.route_plan_revision
            or previous.plan_ref.route_plan_hash != admission.plan_ref.route_plan_hash
            or previous.plan_ref.execution_plan_id != admission.plan_ref.execution_plan_id
            or admission.plan_ref.execution_plan_revision
            not in {
                previous.plan_ref.execution_plan_revision,
                previous.plan_ref.execution_plan_revision + 1,
            }
            or (
                admission.plan_ref.execution_plan_revision
                == previous.plan_ref.execution_plan_revision
                and admission.plan_ref.execution_plan_hash != previous.plan_ref.execution_plan_hash
            )
            or previous.scope_grant_ref != admission.scope_grant_ref
            or previous.runtime_ref != admission.runtime_ref
            or previous.requirements != requirements
        ):
            raise EvidenceIngressError("EVIDENCE_BUNDLE_CONTEXT_MISMATCH")

    @staticmethod
    def _merge_revision_items(
        previous: GovernedEvidenceBundle | None,
        admission: EvidenceAdmissionResult,
    ):
        by_id = {
            item.evidence_id: item for item in (previous.items if previous is not None else ())
        }
        for item in admission.items:
            existing = by_id.get(item.evidence_id)
            if existing is not None and existing.evidence_hash != item.evidence_hash:
                raise EvidenceIngressError("EVIDENCE_ID_REUSED_WITH_DIFFERENT_CONTENT")
            by_id[item.evidence_id] = item
        return tuple(by_id[item_id] for item_id in sorted(by_id))

    @staticmethod
    def _append_unique(existing: tuple, additions: tuple) -> tuple:
        return tuple(dict.fromkeys((*existing, *additions)))

    @staticmethod
    def _merge_duplicate_groups(previous, current):
        by_id = {
            item.group_id: item
            for item in (previous.duplicate_groups if previous is not None else ())
        }
        for item in current:
            by_id[item.group_id] = item
        return tuple(by_id[item_id] for item_id in sorted(by_id))

    @staticmethod
    def _assert_context(
        batch: ExecutionResultBatch,
        context: EvidenceIngressContext,
    ) -> None:
        checks = (
            (batch.request_ref == context.request_ref, "EVIDENCE_REQUEST_REF_MISMATCH"),
            (batch.plan_ref == context.plan_ref, "EVIDENCE_PLAN_REF_MISMATCH"),
            (
                batch.scope_grant_ref == context.scope_grant_ref,
                "EVIDENCE_SCOPE_GRANT_MISMATCH",
            ),
            (batch.runtime_ref == context.runtime_ref, "EVIDENCE_RUNTIME_REF_MISMATCH"),
            (batch.batch_id == context.expected_batch_id, "EVIDENCE_BATCH_ID_MISMATCH"),
            (
                batch.revision == context.expected_batch_revision,
                "EVIDENCE_BATCH_REVISION_MISMATCH",
            ),
            (
                batch.batch_hash == context.expected_batch_hash,
                "EVIDENCE_BATCH_HASH_MISMATCH",
            ),
        )
        for matches, code in checks:
            if not matches:
                raise EvidenceIngressError(code)
