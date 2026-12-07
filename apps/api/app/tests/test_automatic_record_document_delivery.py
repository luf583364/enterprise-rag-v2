"""Ordinary record Goal through real Document Primary, with synthetic backends."""

import asyncio
from datetime import UTC, datetime, timedelta

import pytest

from app.application.query_routing.analysis_directive_service import AnalysisDirectiveService
from app.application.orchestration.analysis_passive_shadow import AnalysisPassiveShadow
from app.application.analysis.analysis_shadow_runner import AnalysisShadowRunner
from app.application.conversation.chat_service import _run_doc_answer
from app.application.delivery.delivery_shadow_v1 import DeliveryShadowV1
from app.application.orchestration.document_rag_primary_runtime import DocumentRagPrimaryRuntime
from app.application.evidence.evidence_assembler import EvidenceAssembler
from app.application.orchestration.execution_evidence_shadow import (
    ExecutionEvidenceShadow,
    capture_capability_result,
)
from app.application.access.knowledge_base_access_guard import (
    DefaultKnowledgeBaseAccessGuard,
    KnowledgeBaseSourceBinding,
)
from app.domain.context.resolver import resolve_context
from app.domain.evidence.normalizers import default_normalizer_registry
from app.domain.knowledge_base.errors import KnowledgeBaseRealtimeAccessDenied
from app.domain.knowledge_base.ports import KnowledgeBaseDocumentAdmissionState
from app.domain.observability.sink import NullSink
from app.domain.query.classifier import classify_query
from app.domain.query_routing.route_plan import ClarificationRequest, RejectionDecision
from app.domain.query_routing.route_plan_validator import (
    RoutePlanValidationError,
    RoutePlanValidator,
)
from app.domain.retrieval.evidence import EvidenceItem, EvidencePack, KnowledgeBaseEvidenceLineageV1
from app.schemas.chat import ChatRequest
from app.schemas.events import AnswerDeltaEvent, CitationsEvent
from app.tests import test_automatic_record_source_binding as binding
from app.tests import test_document_rag_primary_chat as primary
from app.tests import test_goal_routing_service as routing
from app.tests import test_knowledge_base_realtime_security as security

HEADERS = ("成交方式", "数量", "销售单价", "销售总额", "采购单价", "采购总额", "交期")


@pytest.mark.parametrize("fault", [None, "revoked", "lineage"])
def test_ordinary_record_reaches_verified_table_citations_and_sse(monkeypatch, fault):
    now = datetime.now(UTC)
    monkeypatch.setattr(routing, "NOW", now)
    envelope, _registry, routed, resolved = binding._planned()
    grant, plan = routed.grant, routed.plan
    assert resolved.target == "document"
    assert envelope.requested_resources.knowledge_base_ids == ()
    assert plan.goals[0].goal_type == "business.order.lookup"
    original_grant_hash = grant.grant_hash
    kb_id = grant.knowledge_base_ids[0]
    source = KnowledgeBaseSourceBinding(source_id="kb_default", kb_id=kb_id)
    events = []
    current = security._authorization(
        grant_id=grant.grant_id,
        actor_id=grant.actor_id,
        role=grant.role,
        workspace=grant.workspace,
        authorized_goal_types=("business.order.lookup", "knowledge.question_answer"),
        authorized_capability_ids=grant.authorized_capability_ids,
        knowledge_base_ids=(kb_id,),
        document_ids=(),
        source_knowledge_base_bindings=(source,),
        row_policy_refs=grant.row_policy_refs,
        field_policy_refs=grant.field_policy_refs,
        source_binding_version=grant.source_binding_version,
        auth_session_id=envelope.actor_context.auth_session_id,
        identity_version=envelope.actor_context.identity_version,
        actor_active=fault != "revoked",
    )

    class Documents:
        def inspect_document_admission_state(self, requested_kb, document_id):
            assert (requested_kb, document_id) == (kb_id, "synthetic-orders")
            return KnowledgeBaseDocumentAdmissionState(
                kb_id=kb_id,
                document_id=document_id,
                kb_status="active",
                migration_state="release_v1",
                kb_emergency_disabled=False,
                document_status="active",
                document_emergency_disabled=False,
            )

    class Guard(DefaultKnowledgeBaseAccessGuard):
        def require_access(self, **kwargs):
            events.append("guard:" + kwargs["stage"])
            return super().require_access(**kwargs)

    guard = Guard(
        authorization_reader=security._AuthorizationReader(current),
        document_state_reader=Documents(),
        require_identity_session=True,
    )
    items = []
    for row in range(1, 20):
        values = ("FOB", str(row), "2", str(row * 2), "1", str(row), "2026-10-01")
        items.append(
            EvidenceItem(
                text="headers: "
                + " / ".join(HEADERS)
                + "\nrow: "
                + "; ".join(f"{h}={v}" for h, v in zip(HEADERS, values, strict=True)),
                score=0.95,
                source_type="chunk",
                kb_id=kb_id,
                file_id="synthetic-orders",
                file_name="synthetic-orders.xlsx",
                table_id="orders:Sheet1",
                row_id=f"row-{row}",
                index_version="document-index-1",
                knowledge_base_lineage=KnowledgeBaseEvidenceLineageV1(
                    source_kind="chunk",
                    kb_id=kb_id,
                    kb_release_id="release-kb-1",
                    content_version_id="content-1",
                    document_index_version_id="document-index-1",
                    document_id="synthetic-orders",
                    document_revision_id="revision-1",
                    chunk_id=f"chunk-{row}",
                    content_hash="a" * 64,
                ),
            )
        )
    pack = EvidencePack(
        query=binding.QUERY,
        index_version="document-index-1",
        items=items,
        vector_hits=19,
        searched_resource_ids=[kb_id],
        hit_resource_ids=[kb_id],
    )
    expected_lineages = {item.knowledge_base_lineage.model_dump_json() for item in items}

    class Membership:
        def require_membership(self, lineages):
            from app.application.evidence.knowledge_base_evidence_membership import (
                KnowledgeBaseEvidenceMembershipDenied,
            )

            events.append("membership")
            if fault == "lineage":
                raise KnowledgeBaseEvidenceMembershipDenied(
                    "KNOWLEDGE_BASE_EVIDENCE_MEMBERSHIP_INVALID"
                )
            assert {lineage.model_dump_json() for lineage in lineages} == expected_lineages

    store = primary._PrivateCatalogStore(events)
    runtime = DocumentRagPrimaryRuntime(
        AnalysisPassiveShadow(
            execution_evidence_shadow=ExecutionEvidenceShadow(
                evidence_assembler=EvidenceAssembler(default_normalizer_registry()),
                allowed_capability_ids=("knowledge_search",),
                source_ids_by_capability={"knowledge_search": "kb_default"},
                runtime_data_profile_id="validation_snapshot",
                knowledge_base_access_guard=guard,
                require_knowledge_base_access_guard=True,
                knowledge_base_evidence_membership_verifier=Membership(),
                require_knowledge_base_evidence_membership=True,
            ),
            runner=AnalysisShadowRunner(
                delivery_shadow=DeliveryShadowV1(
                    observability_sink=NullSink(),
                    require_knowledge_base_lineage=True,
                )
            ),
            knowledge_base_access_guard=guard,
            require_knowledge_base_access_guard=True,
            server_citation_catalog_store=store,
        )
    )
    directive = AnalysisDirectiveService().build(plan)
    outcomes = []

    def consume(pack, duration_ms):
        result = runtime.run(
            capture_capability_result(
                "knowledge_search", pack, duration_ms=duration_ms, completed_at=datetime.now(UTC)
            ),
            envelope=envelope,
            route_plan=plan,
            grant=grant,
            context_packet=routing._packet(binding.QUERY),
            analysis_directive=directive.directive,
            analysis_directive_decision=directive.decision,
            knowledge_base_source_bindings=(source,),
            auth_session_id=envelope.actor_context.auth_session_id,
            identity_version=envelope.actor_context.identity_version,
        )
        outcomes.append(result)
        return result

    async def run():
        return [
            event
            async for event in _run_doc_answer(
                resolve_context(binding.QUERY, []),
                ChatRequest(message=binding.QUERY, kb_id=kb_id),
                answer_service=primary._GovernedAnswerService(pack, events),
                query_class=classify_query(binding.QUERY),
                document_primary_consumer=consume,
            )
        ]

    if fault:
        with pytest.raises((KnowledgeBaseRealtimeAccessDenied, ValueError)):
            asyncio.run(run())
        assert not store.persisted and not outcomes
        return
    emitted = asyncio.run(run())
    assert len(outcomes) == 1
    view = outcomes[0].view_model
    table = next(block for block in view.blocks if block.kind == "data_table")
    assert len(table.rows) == 19
    assert tuple(column.label for column in table.columns) == HEADERS
    assert len(view.citations) == 19
    citation_ids = {citation.citation_id for citation in view.citations}
    assert all(
        set(cell.citation_ids) <= citation_ids and cell.citation_ids
        for row in table.rows
        for cell in row.cells
    )
    assert events.index("guard:evidence_ingress") < events.index("membership")
    assert events.index("guard:delivery") < events.index("catalog:put")
    assert len(store.persisted) == 1
    assert any(
        isinstance(event, AnswerDeltaEvent) and "销售总额" in event.content for event in emitted
    )
    assert sum(len(event.items) for event in emitted if isinstance(event, CitationsEvent)) == 19
    assert grant.grant_hash == original_grant_hash


@pytest.mark.parametrize("enabled", [False, True])
@pytest.mark.parametrize("disposition", ["proceed", "clarify", "reject"])
def test_record_evidence_kind_follows_original_grant_for_all_dispositions(enabled, disposition):
    _envelope, _registry, result, _resolution = binding._planned(enabled=enabled)
    plan, grant = result.plan, result.grant
    registry, _ = routing._registries()
    validator = RoutePlanValidator(registry)
    if disposition == "clarify":
        plan = plan.model_copy(
            update={
                "disposition": "clarify",
                "clarification": ClarificationRequest(
                    clarification_id="clarify-1",
                    pending_route_state_ref="pending-1",
                    missing_requirements=("business_identifier",),
                    safe_question="请提供业务标识",
                    attempt=1,
                    max_attempts=2,
                    expires_at=routing.NOW + timedelta(minutes=1),
                    resume_token="opaque-token",
                ),
                "policy_summary": plan.policy_summary.model_copy(
                    update={"missing_requirements": ("business_identifier",)}
                ),
            }
        )
    if disposition == "reject":
        plan = plan.model_copy(
            update={
                "disposition": "reject",
                "rejection": RejectionDecision(
                    rejection_code="SCOPE_NOT_AVAILABLE",
                    safe_message_key="scope.denied",
                    retryable=False,
                    audit_ref="audit-1",
                    internal_reason_ref="reason-1",
                ),
            }
        )
    expected = "governed_document" if enabled else "business_record"
    assert plan.goals[0].evidence_requirements[0].evidence_kind == expected
    assert validator.validate(plan, grant=grant) == plan
    requirement = (
        plan.goals[0]
        .evidence_requirements[0]
        .model_copy(update={"evidence_kind": "business_record" if enabled else "governed_document"})
    )
    bad = plan.model_copy(
        update={
            "goals": (plan.goals[0].model_copy(update={"evidence_requirements": (requirement,)}),)
        }
    )
    with pytest.raises(RoutePlanValidationError):
        validator.validate(bad, grant=grant)
    if enabled or disposition == "proceed":
        with pytest.raises(RoutePlanValidationError):
            validator.validate(plan)
