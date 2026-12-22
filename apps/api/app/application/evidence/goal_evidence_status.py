"""Pure projection of sealed Goal execution and Evidence into safe statuses."""

from app.domain.agent_run.goal_product_analysis_request import GoalDocumentEvidenceViewV7
from app.domain.observability.sink import observe_result
from app.domain.observability.operation_result_projection import goal_evidence_status


from datetime import datetime

from app.application.evidence.evidence_assembler import EvidenceAssembler, EvidenceIngressError
from app.domain.agent_run.goal_continuation import GoalExecutionBatchV2
from app.domain.agent_run.goal_execution_plan import GoalExecutionPlanCompilationV1
from app.domain.agent_run.goal_execution_result import GoalExecutionBatchV1
from app.domain.agent_run.execution_result import ArtifactRef
from app.domain.db.catalog import (
    LF_ANALYTICS_EXECUTION_FAILURE_CODES,
    LF_ANALYTICS_PERIOD_OUTSIDE_SOURCE_COVERAGE,
)
from app.domain.evidence.goal_admission import GoalDocumentAdmissionResultV1
from app.domain.evidence.goal_admission_context import (
    GoalDocumentAdmissionContextV1,
    GoalDocumentAdmissionContextV2,
    GoalDocumentAdmissionContextV3,
    GoalDocumentAdmissionContextV4,
    GoalDocumentAdmissionContextV5,
    GoalDocumentAdmissionContextV6,
)
from app.domain.evidence.goal_documents import GoalDocumentProcessingV1
from app.domain.evidence.goal_evidence_status import GoalEvidenceStatusBatchV1, GoalEvidenceStatusV1
from app.domain.evidence.goal_evidence_status import (
    GoalEvidenceStatusBatchV2,
    GoalEvidenceStatusBatchV3,
)
from app.domain.agent_run.goal_selection import (
    GoalExecutionSelectionBatchV1,
    SelectionCoverageContextV1,
)
from app.domain.agent_run.goal_selection_analysis import GoalDocumentEvidenceViewV6
from app.domain.evidence.goal_selection_coverage import require_selection_coverage
from app.domain.evidence.goal_evidence_view import (
    GoalDocumentEvidenceViewV1,
    GoalDocumentEvidenceViewV2,
    GoalDocumentEvidenceViewV3,
)
from app.domain.evidence.goal_governance import (
    GoalDocumentGovernanceV1,
    GoalDocumentGovernanceV2,
    govern_goal_documents,
)
from app.domain.query_routing.hashing import canonical_sha256
from app.domain.query_routing.route_plan import RoutePlanV3, RoutePlanV6
from app.domain.query_routing.continuation_route_plan import RoutePlanV4, RoutePlanV5
from app.domain.query_routing.scope_grant import AuthorizedScopeGrantV3
from app.domain.skill_runtime.knowledge_scope import GoalKnowledgeScopeV1
from app.domain.agent_run.goal_revision_analysis_request import GoalDocumentEvidenceViewV4
from app.domain.agent_run.goal_catalog_analysis_request import GoalDocumentEvidenceViewV5
from app.domain.evidence.goal_supplement_evidence import GoalDocumentEvidenceViewV8


def goal_business_date_unknown(admission: GoalDocumentAdmissionResultV1, goal_id: str) -> bool:
    """Use only the revalidated admission decisions for this Goal."""
    decisions = [item for item in admission.decisions if item.goal_id == goal_id]
    return bool(decisions) and all(
        item.outcome == "accepted_with_limitation"
        and "DOCUMENT_BUSINESS_DATE_UNKNOWN" in item.reason_codes
        for item in decisions
    )


@observe_result("evidence.goal_status", goal_evidence_status)
def build_goal_evidence_status_batch(
    route: RoutePlanV3,
    compilation: GoalExecutionPlanCompilationV1,
    batch: GoalExecutionBatchV1 | GoalExecutionBatchV2 | GoalExecutionSelectionBatchV1,
    grant: AuthorizedScopeGrantV3,
    *,
    assessed_at: datetime,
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
    view: GoalDocumentEvidenceViewV1
    | GoalDocumentEvidenceViewV2
    | GoalDocumentEvidenceViewV3
    | GoalDocumentEvidenceViewV4
    | GoalDocumentEvidenceViewV5
    | GoalDocumentEvidenceViewV6
    | None = None,
    scopes: tuple[GoalKnowledgeScopeV1, ...] = (),
    selection_context: SelectionCoverageContextV1 | None = None,
) -> GoalEvidenceStatusBatchV1 | GoalEvidenceStatusBatchV2:
    """Never turn tool success into fact readiness without governed Evidence."""
    if type(route) not in {RoutePlanV3, RoutePlanV4, RoutePlanV5, RoutePlanV6}:
        raise EvidenceIngressError("GOAL_STATUS_ROUTE_VERSION_UNSUPPORTED")
    route = type(route).model_validate(route.model_dump(mode="json"))
    compilation = GoalExecutionPlanCompilationV1.model_validate(compilation.model_dump(mode="json"))
    if type(batch) not in {
        GoalExecutionBatchV1,
        GoalExecutionBatchV2,
        GoalExecutionSelectionBatchV1,
    }:
        raise EvidenceIngressError("GOAL_STATUS_BATCH_VERSION_UNSUPPORTED")
    batch = type(batch).model_validate(batch.model_dump(mode="json"))
    grant = AuthorizedScopeGrantV3.model_validate(grant.model_dump(mode="json"))
    if type(batch) is GoalExecutionSelectionBatchV1:
        require_selection_coverage(
            route,
            grant,
            selection_context,
            compilation=compilation,
            batch=batch,
            assessed_at=assessed_at,
        )
    elif selection_context is not None:
        raise EvidenceIngressError("GOAL_SELECTION_UNEXPECTED_COVERAGE")
    selected = set(selection_context.selected_goal_ids) if selection_context is not None else None
    expiry = min(filter(None, (grant.expires_at, grant.authorization_revalidate_at)))
    resolution = compilation.resolution
    route_hash = canonical_sha256(route)
    if grant.scope_outcome != "full" or batch.disposition == "denied":
        raise EvidenceIngressError("GOAL_STATUS_PERMISSION_DENIED")
    if (
        assessed_at.tzinfo is None
        or assessed_at.utcoffset() is None
        or not grant.issued_at <= assessed_at < expiry
        or route.scope.authorized_scope_grant_ref != grant.to_route_ref_v3()
        or (route.request_ref.request_id, route.request_ref.trace_id)
        != (grant.request_id, grant.trace_id)
        or (
            resolution.request_id,
            resolution.trace_id,
            resolution.actor_id,
            resolution.release_id,
            resolution.grant_id,
            resolution.grant_hash,
            resolution.route_plan_hash,
        )
        != (
            grant.request_id,
            grant.trace_id,
            grant.actor_id,
            grant.release_id,
            grant.grant_id,
            grant.grant_hash,
            route_hash,
        )
        or (
            batch.compilation_hash,
            batch.request_id,
            batch.trace_id,
            batch.actor_id,
            batch.release_id,
            batch.parent_grant_hash,
        )
        != (
            compilation.content_hash,
            grant.request_id,
            grant.trace_id,
            grant.actor_id,
            grant.release_id,
            grant.grant_hash,
        )
        or tuple((item.goal_id, item.requirement_id, item.ordinal) for item in route.goals)
        != tuple(
            (item.goal_id, item.requirement_id, item.ordinal) for item in compilation.decisions
        )
        or route.unmapped_requirements != resolution.unmapped_requirements
        or compilation.plan is None
        or {item.node_id for item in batch.results}
        != {
            item.node_id
            for item in compilation.decisions
            if item.node_id is not None and (selected is None or item.goal_id in selected)
        }
    ):
        raise EvidenceIngressError("GOAL_STATUS_LINEAGE_MISMATCH")
    evidence_parts = (processing, admission, admission_context, governance)
    if any(part is not None for part in evidence_parts):
        if any(part is None for part in evidence_parts):
            raise EvidenceIngressError("GOAL_STATUS_EVIDENCE_PROOF_INCOMPLETE")
        if type(batch) is GoalExecutionBatchV2:
            if type(admission_context) is not GoalDocumentAdmissionContextV4:
                raise EvidenceIngressError("GOAL_STATUS_CONTINUATION_PROOF_REQUIRED")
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
        expected = govern_goal_documents(processing, admission, admission_context, route)
        if type(governance) is not type(expected) or governance != expected:
            raise EvidenceIngressError("GOAL_STATUS_GOVERNANCE_MISMATCH")
    if view is not None:
        full_text_view = view.schema_version == "goal-document-evidence-view.v4"
        if governance is None and not full_text_view:
            raise EvidenceIngressError("GOAL_STATUS_EVIDENCE_PROOF_INCOMPLETE")
        if full_text_view:
            if type(view) is not GoalDocumentEvidenceViewV4:
                raise EvidenceIngressError("GOAL_STATUS_VIEW_VERSION_UNSUPPORTED")
            view = GoalDocumentEvidenceViewV4.model_validate(view.model_dump(mode="json"))
            expected_view = EvidenceAssembler.build_goal_document_evidence_view_v4(
                route,
                compilation,
                batch,
                grant,
                view.full_text_evidence,
                built_at=view.built_at,
                processing=processing,
                admission=admission,
                admission_context=admission_context,
                governance=governance,
                scopes=scopes,
            )
        elif type(view) is GoalDocumentEvidenceViewV5:
            view = GoalDocumentEvidenceViewV5.model_validate(view.model_dump(mode="json"))
            expected_view = EvidenceAssembler.build_goal_document_evidence_view_v5(
                processing,
                admission,
                admission_context,
                route,
                governance,
                grant,
                batch,
                compilation,
                scopes,
                view.catalog_evidence,
                built_at=view.built_at,
            )
        elif type(view) is GoalDocumentEvidenceViewV7:
            view = GoalDocumentEvidenceViewV7.model_validate(view.model_dump(mode="json"))
            expected_view = EvidenceAssembler.build_goal_document_evidence_view_v7(
                processing,
                admission,
                admission_context,
                route,
                governance,
                grant,
                batch,
                compilation,
                scopes,
                view.product_evidence,
                built_at=view.built_at,
                result_relations=tuple(view.relations.values()),
            )
        elif type(view) is GoalDocumentEvidenceViewV6:
            if selection_context is None or view.selection_context != selection_context:
                raise EvidenceIngressError("GOAL_SELECTION_VIEW_CONTEXT_MISMATCH")
            view = GoalDocumentEvidenceViewV6.model_validate(view.model_dump(mode="json"))
            preliminary = build_goal_evidence_status_batch(
                route,
                compilation,
                batch,
                grant,
                assessed_at=view.built_at,
                processing=processing,
                admission=admission,
                admission_context=admission_context,
                governance=governance,
                scopes=scopes,
                selection_context=selection_context,
            )
            eligible = tuple(
                item.goal_id for item in preliminary.entries if item.outcome == "covered_not_ready"
            )
            expected_view = EvidenceAssembler._build_goal_document_evidence_view(
                processing,
                admission,
                admission_context,
                route,
                governance,
                grant,
                built_at=view.built_at,
                eligible_goal_ids=eligible,
                view_type=GoalDocumentEvidenceViewV6,
                selection_context=selection_context,
            )
        elif type(view) is GoalDocumentEvidenceViewV3:
            view = GoalDocumentEvidenceViewV3.model_validate(view.model_dump(mode="json"))
            expected_view = EvidenceAssembler.build_goal_document_partial_evidence_view_v3(
                processing,
                admission,
                admission_context,
                route,
                governance,
                grant,
                batch,
                compilation,
                scopes,
                built_at=view.built_at,
            )
        elif type(view) is GoalDocumentEvidenceViewV2:
            view = GoalDocumentEvidenceViewV2.model_validate(view.model_dump(mode="json"))
            if (
                type(batch) is not GoalExecutionBatchV1
                or type(admission_context) is not GoalDocumentAdmissionContextV1
                or type(governance) is not GoalDocumentGovernanceV1
            ):
                raise EvidenceIngressError("GOAL_STATUS_PARTIAL_VIEW_VERSION_UNSUPPORTED")
            expected_view = EvidenceAssembler.build_goal_document_partial_evidence_view(
                processing,
                admission,
                admission_context,
                route,
                governance,
                grant,
                batch,
                scopes,
                eligible_goal_ids=view.eligible_goal_ids,
                built_at=view.built_at,
            )
        elif type(view) is GoalDocumentEvidenceViewV1:
            view = GoalDocumentEvidenceViewV1.model_validate(view.model_dump(mode="json"))
            expected_view = EvidenceAssembler.build_goal_document_evidence_view(
                processing,
                admission,
                admission_context,
                route,
                governance,
                grant,
                built_at=view.built_at,
            )
        else:
            raise EvidenceIngressError("GOAL_STATUS_VIEW_VERSION_UNSUPPORTED")
        if view != expected_view or view.built_at > assessed_at:
            raise EvidenceIngressError("GOAL_STATUS_VIEW_MISMATCH")
    view_by_goal: dict[str, list] = {}
    for item in view.items if view is not None else ():
        view_by_goal.setdefault(item.goal_id, []).append(item)
    results = {item.node_id: item for item in batch.results}
    entries = []
    for goal, decision in zip(route.goals, compilation.decisions):
        if selected is not None and goal.goal_id not in selected:
            continue
        result = results.get(decision.node_id) if decision.node_id is not None else None
        if decision.disposition == "scheduled" and result is None:
            raise EvidenceIngressError("GOAL_STATUS_RESULT_MISSING")
        if result is not None and (result.goal_id, result.requirement_id) != (
            goal.goal_id,
            goal.requirement_id,
        ):
            raise EvidenceIngressError("GOAL_STATUS_RESULT_IDENTITY_MISMATCH")
        outcome, reason = _status_for_goal(
            goal, decision.disposition, result, governance, view_by_goal.get(goal.goal_id, ())
        )
        if decision.reason_code:
            reason = decision.reason_code
        if (
            reason == "GOAL_EVIDENCE_INSUFFICIENT"
            and admission is not None
            and goal_business_date_unknown(admission, goal.goal_id)
        ):
            reason = "DOCUMENT_BUSINESS_DATE_UNKNOWN"
        if view is not None and view.schema_version == "goal-document-evidence-view.v4":
            full_entry = next(
                (item for item in view.full_text_evidence.entries if item.goal_id == goal.goal_id),
                None,
            )
            if full_entry is not None:
                outcome = "insufficient" if full_entry.outcome == "refused" else full_entry.outcome
                reason = full_entry.reason_codes[0]
        cited = view_by_goal.get(goal.goal_id, ()) if outcome == "ready" else ()
        entries.append(
            GoalEvidenceStatusV1(
                ordinal=goal.ordinal,
                goal_id=goal.goal_id,
                requirement_id=goal.requirement_id,
                execution_disposition=decision.disposition,
                outcome=outcome,
                reason_code=reason,
                period_coverage=(
                    result.period_coverage
                    if result is not None
                    and outcome == "failed"
                    and reason == LF_ANALYTICS_PERIOD_OUTSIDE_SOURCE_COVERAGE
                    else None
                ),
                result_hash=result.content_hash if result is not None else None,
                evidence_ids=tuple(item.evidence_id for item in cited),
                citation_ids=tuple(item.citation.citation_id for item in cited),
            )
        )
    for item in route.unmapped_requirements:
        if selected is not None:
            continue
        entries.append(
            GoalEvidenceStatusV1(
                ordinal=item.ordinal,
                requirement_id=item.requirement_id,
                execution_disposition="unmapped",
                outcome="unsupported",
                reason_code=item.safe_reason_code,
            )
        )
    by_goal = {item.goal_id: item for item in entries if item.goal_id is not None}
    for index, (goal, decision) in enumerate(zip(route.goals, compilation.decisions)):
        if selected is not None and goal.goal_id not in selected:
            continue
        if (
            decision.disposition == "delivery_only"
            and goal.depends_on_goal_ids
            and any(
                dependency not in by_goal or by_goal[dependency].outcome != "ready"
                for dependency in goal.depends_on_goal_ids
            )
        ):
            entry_index = next(
                position for position, entry in enumerate(entries) if entry.goal_id == goal.goal_id
            )
            entries[entry_index] = GoalEvidenceStatusV1(
                ordinal=goal.ordinal,
                goal_id=goal.goal_id,
                requirement_id=goal.requirement_id,
                execution_disposition="delivery_only",
                outcome="blocked",
                reason_code="GOAL_DEPENDENCY_BLOCKED",
            )
    entries.sort(key=lambda item: item.ordinal)
    outcomes = {item.outcome for item in entries}
    overall = (
        "refused"
        if "insufficient" in outcomes
        else ("ready" if outcomes == {"ready"} else "not_ready")
    )
    batch_type = (
        GoalEvidenceStatusBatchV2 if selection_context is not None else GoalEvidenceStatusBatchV1
    )
    return batch_type.build(
        request_id=grant.request_id,
        trace_id=grant.trace_id,
        actor_id=grant.actor_id,
        release_id=grant.release_id,
        route_hash=route_hash,
        grant_hash=grant.grant_hash,
        compilation_hash=compilation.content_hash,
        execution_batch_hash=batch.content_hash,
        governance_hash=governance.content_hash if governance is not None else None,
        evidence_view_hash=view.content_hash if view is not None else None,
        outcome=overall,
        entries=tuple(entries),
        **({"selection_context": selection_context} if selection_context is not None else {}),
    )


def build_goal_supplement_evidence_status_batch(
    parent_status: GoalEvidenceStatusBatchV1,
    view: GoalDocumentEvidenceViewV8,
) -> GoalEvidenceStatusBatchV3:
    """Reproject the original status onto one cumulative Evidence revision."""
    parent_status = type(parent_status).model_validate(parent_status.model_dump(mode="json"))
    view = GoalDocumentEvidenceViewV8.model_validate(view.model_dump(mode="json"))
    parent_revision = (
        parent_status.revision if isinstance(parent_status, GoalEvidenceStatusBatchV3) else 1
    )
    if (
        parent_status.evidence_view_hash != view.parent_ref.artifact_hash
        or (
            parent_status.request_id,
            parent_status.trace_id,
            parent_status.actor_id,
            parent_status.release_id,
            parent_status.route_hash,
            parent_status.grant_hash,
        )
        != (
            view.request_id,
            view.trace_id,
            view.actor_id,
            view.release_id,
            view.route_hash,
            view.grant_hash,
        )
        or view.revision != parent_revision + 1
        or view.parent_ref.revision != parent_revision
        or view.eligible_goal_ids
        != tuple(entry.goal_id for entry in parent_status.entries if entry.goal_id is not None)
        or any(entry.outcome != "ready" for entry in parent_status.entries)
    ):
        raise EvidenceIngressError("GOAL_SUPPLEMENT_STATUS_PARENT_MISMATCH")
    view_by_goal = {goal_id: [] for goal_id in view.eligible_goal_ids}
    for item in view.items:
        if item.goal_id not in view_by_goal:
            raise EvidenceIngressError("GOAL_SUPPLEMENT_STATUS_SCOPE_MISMATCH")
        view_by_goal[item.goal_id].append(item)
    entries = []
    for entry in parent_status.entries:
        items = view_by_goal.get(entry.goal_id, [])
        if not items or any(item.requirement_id != entry.requirement_id for item in items):
            raise EvidenceIngressError("GOAL_SUPPLEMENT_STATUS_SCOPE_MISMATCH")
        entries.append(
            entry.model_copy(
                update={
                    "evidence_ids": tuple(item.evidence_id for item in items),
                    "citation_ids": tuple(item.citation.citation_id for item in items),
                }
            )
        )
    if view.revision != parent_revision + 1:
        raise EvidenceIngressError("GOAL_SUPPLEMENT_STATUS_REVISION_MISMATCH")
    return GoalEvidenceStatusBatchV3.build(
        request_id=parent_status.request_id,
        trace_id=parent_status.trace_id,
        actor_id=parent_status.actor_id,
        release_id=parent_status.release_id,
        route_hash=parent_status.route_hash,
        grant_hash=parent_status.grant_hash,
        compilation_hash=parent_status.compilation_hash,
        execution_batch_hash=parent_status.execution_batch_hash,
        governance_hash=view.governance_hash,
        evidence_view_hash=view.content_hash,
        outcome=parent_status.outcome,
        entries=tuple(entries),
        revision=view.revision,
        parent_ref=ArtifactRef(
            artifact_id="goal-evidence-status-batch",
            revision=parent_revision,
            artifact_hash=parent_status.content_hash,
        ),
        parent_view_ref=view.parent_ref,
        supplement_attempt_ref=view.attempt_ref,
    )


def _status_for_goal(goal, disposition, result, governance, cited):
    if disposition == "needs_clarification":
        return "needs_clarification", "GOAL_NEEDS_CLARIFICATION"
    if disposition == "blocked":
        return "blocked", "GOAL_DEPENDENCY_BLOCKED"
    if disposition != "scheduled":
        from app.domain.db.slots import extract_slots

        if (
            goal.goal_type == "business.order.lookup"
            and extract_slots(goal.standalone_query).is_record_range
            and not any(
                req.evidence_kind == "governed_document" for req in goal.evidence_requirements
            )
        ):
            return "unsupported", "RECORD_DATABASE_RANGE_UNAVAILABLE"
        return "unsupported", "GOAL_EVIDENCE_ADAPTER_UNAVAILABLE"
    if result.status == "blocked":
        if result.error_code == "DEPENDENCY_INPUT_EMPTY":
            return "blocked", "GOAL_DEPENDENCY_INPUT_EMPTY"
        return "blocked", "GOAL_DEPENDENCY_BLOCKED"
    if result.status == "denied":
        return "failed", result.error_code or "GOAL_EXECUTION_PERMISSION_DENIED"
    if result.status in {"failed", "timeout", "cancelled"}:
        if (
            result.capability_id == "descriptive_analytics"
            and result.error_code in LF_ANALYTICS_EXECUTION_FAILURE_CODES
        ):
            return "failed", result.error_code
        if result.status == "failed" and result.error_code in {
            "PRODUCT_SELECTION_REQUIRED",
            "PRODUCT_BINDING_MISSING",
            "PRODUCT_BINDING_AMBIGUOUS",
            "PRODUCT_BINDING_NOT_ENABLED",
            "RELATION_KEY_MISSING",
            "RELATION_KEY_LIMIT",
            "RELATION_CARDINALITY_VIOLATION",
            "RELATION_SOURCE_IDENTITY_CONFLICT",
            "RELATION_TARGET_IDENTITY_CONFLICT",
            "CAPABILITY_GRAIN_UNAVAILABLE",
        }:
            return "failed", result.error_code
        from app.domain.db.lf_order_detail import PROTECTED_DETAIL_RULES

        if result.capability_id in PROTECTED_DETAIL_RULES and result.status == "failed":
            if result.error_code in {
                "LF_DETAIL_RESULT_LIMIT",
                "LF_DETAIL_ORDER_SET_LIMIT",
                "LF_DETAIL_QUALITY_UNVERIFIED",
            }:
                return "failed", result.error_code
            return "failed", "LF_DETAIL_READ_FAILED"
        from app.domain.retrieval.errors import RetrievalOperationalError
        from app.domain.agent_run.knowledge_revision_full_text import (
            KNOWLEDGE_FULLTEXT_CAPABILITY,
            KNOWLEDGE_FULLTEXT_SOURCE_FAILURES,
        )

        if (
            result.status == "failed"
            and result.capability_id == KNOWLEDGE_FULLTEXT_CAPABILITY
            and result.error_code in KNOWLEDGE_FULLTEXT_SOURCE_FAILURES
        ):
            return "failed", result.error_code

        if (
            result.error_code in RetrievalOperationalError.CODES
            or result.error_code == "TOOL_TIMEOUT"
        ):
            return "failed", result.error_code
        if (
            goal.goal_type == "business.order.lookup"
            and result.error_code
            and result.error_code.startswith(("RECORD_", "ORDER_RANGE_"))
        ):
            return "failed", result.error_code
        return "failed", f"GOAL_EXECUTION_{result.status.upper()}"
    if goal.output_intent == "document_catalog":
        return "unsupported", "GOAL_DOCUMENT_CATALOG_SEPARATE_EVIDENCE_REQUIRED"
    document_goal = any(
        req.evidence_kind == "governed_document" and req.required
        for req in goal.evidence_requirements
    )
    if not document_goal:
        return "unsupported", "GOAL_EVIDENCE_ADAPTER_UNAVAILABLE"
    if result.status == "empty":
        return "insufficient", "GOAL_EVIDENCE_EMPTY"
    if governance is None:
        return "not_ready", "GOAL_EVIDENCE_GOVERNANCE_UNAVAILABLE"
    if goal.requirement_id in governance.unresolved_requirement_ids:
        coverage = (
            *(
                item
                for item in governance.requirement_coverage
                if item.requirement_id == goal.requirement_id
            ),
            *(
                entry.coverage
                for entry in getattr(governance, "subject_coverage", ())
                if entry.goal_id == goal.goal_id
            ),
        )
        if any(item.status == "missing" and item.mismatched_item_ids for item in coverage):
            return "insufficient", "GOAL_EVIDENCE_SUBJECT_UNVERIFIED"
        return "insufficient", "GOAL_EVIDENCE_INSUFFICIENT"
    if cited:
        return "ready", "GOAL_EVIDENCE_READY"
    return "covered_not_ready", "GOAL_EVIDENCE_VIEW_UNAVAILABLE"
