"""Original verifier receipts and newly issued authority meet only at Evidence V4."""

import json
from dataclasses import replace
from datetime import timedelta
from types import SimpleNamespace

import pytest

from app.application.access.authorized_scope_service import AuthorizedScopeService
from app.application.evidence.evidence_assembler import EvidenceAssembler, EvidenceIngressError
from app.application.analysis.goal_analysis_handoff import build_goal_analysis_request_v3
from app.application.delivery.goal_delivery_projection import (
    build_goal_delivery_request_v3,
    project_goal_delivery,
)
from app.application.evidence.goal_document_admission_context import (
    build_goal_document_admission_context,
    require_current_goal_business_dates,
    require_current_goal_topics,
)
from app.application.analysis.goal_document_analysis import analyze_goal_documents
from app.application.evidence.goal_evidence_status import build_goal_evidence_status_batch
from app.application.execution.multi_goal_execution_context import GoalToolExecutionContext
from app.application.query_routing.multi_goal_route_plan_validator import (
    MultiGoalRoutePlanValidator,
)
from app.application.query_routing.route_plan_service import RoutePlanService
from app.application.analysis.knowledge_semantic_analysis import (
    KnowledgeQuestionAnswerStrategy,
    KnowledgeSemanticEntailmentVerifier,
)
from app.domain.agent_run.analysis import AnalysisBudget
from app.domain.agent_run.goal_continuation import (
    GoalContinuationCheckpointV1,
    GoalContinuationCheckpointV2,
)
from app.domain.agent_run.goal_continuation import CompletedGoalRecordV1
from app.domain.evidence.decisions import default_admission_policy
from app.domain.evidence.goal_admission_context import (
    GoalDocumentAdmissionContextV1,
    GoalDocumentAdmissionContextV4,
)
from app.domain.evidence.ingestion import EvidenceAdmissionGate
from app.domain.knowledge_base.business_date_review import DocumentTopicReviewV1
from app.domain.evidence.normalizers import default_normalizer_registry
from app.domain.query_routing.route_plan_validator import RoutePlanValidator
from app.domain.query_routing.hashing import canonical_sha256
from app.tests.test_authorized_knowledge_base_snapshot import NOW
from app.tests.test_goal_continuation_membership_v2 import _case
from app.tests.test_multi_goal_document_authorization import _registry_for_documents
from app.tests import test_multi_goal_runtime_handoff as runtime_fixture


async def _continued_case(tmp_path, monkeypatch, *, known=True, failed=False, topics=False):
    old, runtime, access, previous, old_context, _, _, checkpoint = await _case(
        tmp_path, monkeypatch
    )
    original_bytes = checkpoint.model_dump_json()
    if failed:
        checkpoint = GoalContinuationCheckpointV2.build(
            **{
                **checkpoint.model_dump(exclude={"content_hash", "records"}),
                "records": checkpoint.records[:1],
            }
        )
    current_time = NOW + timedelta(seconds=2)
    envelope = old.envelope.model_copy(
        update={
            "request_context": old.envelope.request_context.model_copy(
                update={
                    "request_id": "current-request",
                    "trace_id": "current-request",
                }
            )
        }
    )
    packet = old.packet.model_copy(
        update={
            "envelope": old.packet.envelope.model_copy(
                update={
                    "request_id": "current-request",
                }
            )
        }
    )
    singleton = runtime._executor._goal_tools["knowledge_search"]
    singleton._clock = singleton._tool._clock = singleton._snapshots._clock = lambda: current_time
    decision = AuthorizedScopeService(_registry_for_documents()).authorize_goal_document_instances(
        envelope=envelope,
        packet=packet,
        resolved=old.resolved,
        goal_ids=old.goal_ids,
        goal_registry=runtime_fixture._GOAL_REGISTRY,
        grant_id="grant:current",
        issued_at=current_time,
        snapshot_service=singleton._snapshots,
        document_available=lambda _kb, _doc: True,
    )
    route = RoutePlanService(
        goal_routing=None,
        validator=RoutePlanValidator(runtime_fixture._GOAL_REGISTRY),
        clarification=None,
        pending_enabled=False,
        clock=lambda: current_time,
    )._build_v3_candidate(
        envelope=envelope,
        packet=packet,
        resolved=old.resolved,
        grant=decision.grant,
        goal_ids=old.goal_ids,
        goal_registry=runtime_fixture._GOAL_REGISTRY,
    )
    # Routing is the adjacent fake for stable continuation chain identity here;
    # the current Grant is freshly issued by the actual authorization service.
    route = type(route).model_validate(
        route.model_dump() | {"route_plan_id": old.route.route_plan_id}
    )
    route = MultiGoalRoutePlanValidator(runtime_fixture._GOAL_REGISTRY).validate_v3(
        route,
        envelope=envelope,
        packet=packet,
        resolved=old.resolved,
        grant=decision.grant,
        goal_ids=old.goal_ids,
        document_decision=decision,
    )
    handoff = replace(
        old,
        route=route,
        grant=decision.grant,
        envelope=envelope,
        packet=packet,
        document_decision=decision,
    )
    runtime._goal_compiler._resolver._clock = runtime._executor._clock = runtime._clock = lambda: (
        current_time
    )
    compilation = runtime._goal_compiler.compile(
        route=route,
        grant=decision.grant,
        envelope=envelope,
        packet=packet,
        resolved=old.resolved,
        goal_ids=old.goal_ids,
        document_decision=decision,
        max_calls=2,
        max_elapsed_ms=20_000,
    )
    current = GoalToolExecutionContext(compilation, route, decision.grant)
    bound = await singleton.bind_request(current, handoff)
    if failed:

        def fail(*_args, **_kwargs):
            raise RuntimeError("synthetic independent retrieval failure")

        access.retrieve_raw = fail
    batch = await runtime._executor.execute_goals(
        current,
        continuation=checkpoint,
        bound_tools=(bound.tool,),
        original_request_id=old_context.request_id,
        conversation_session_id="session-1",
        current_source_versions=bound.source_versions,
    )
    refs = {ref.goal_id for ref in batch.continuation_refs}
    receipts = {
        result.node_id: bound.membership_receipt_for(result)
        for result in batch.results
        if result.status == "ok" and result.goal_id not in refs
    }
    reader = SimpleNamespace(active_date_for=lambda _lineage: NOW.date() if known else None)
    reader.active_topic_review_for = lambda lineage: (
        DocumentTopicReviewV1(
            document_id=lineage.document_id,
            revision_id=lineage.document_revision_id,
            content_hash=lineage.content_hash,
            topics=("聚丙烯",),
            reviewed_by="reviewer",
            reviewed_at=NOW,
        ),
        "a" * 64,
    )
    context = build_goal_document_admission_context(
        handoff=handoff,
        compilation=compilation,
        batch=batch,
        scopes=bound.knowledge_scopes,
        receipts=receipts,
        original_checkpoint=checkpoint,
        assessed_at=current_time,
        classification=bound.document_classification,
        connector_id=bound.document_connector_id,
        connector_version=bound.document_connector_version,
        business_date_reader=reader,
        topic_review_reader=reader if topics else None,
    )
    assert previous.admission_context is not None
    if not failed:
        assert checkpoint.model_dump_json() == original_bytes
    return handoff, current, batch, context, bound.knowledge_scopes, checkpoint, reader, access


def _proofs(handoff, current, batch, context, scopes, checkpoint):
    assembler = EvidenceAssembler(default_normalizer_registry())
    assessed_at = NOW + timedelta(seconds=3)
    processing = assembler.ingest_goal_documents(
        batch,
        compilation=current.compilation,
        grant=handoff.grant,
        scopes=scopes,
        assessed_at=assessed_at,
        continuation_checkpoint=checkpoint,
        continuation_context=current,
        original_request_id=checkpoint.original_request_id,
        conversation_session_id="session-1",
        admission_context=context,
        route=handoff.route,
    )
    admission = EvidenceAdmissionGate(
        default_admission_policy(
            policy_snapshot_version=context.runtime_ref.policy_snapshot_version,
        )
    ).admit_goal_documents(
        processing,
        admission_context=context,
        batch=batch,
        grant=handoff.grant,
        route=handoff.route,
        scopes=scopes,
        assessed_at=assessed_at,
    )
    governance = assembler.assemble_goal_governance(processing, admission, context, handoff.route)
    return assembler, processing, admission, governance


@pytest.mark.anyio
async def test_continuation_topic_ownership_is_re_read_from_current_release(tmp_path, monkeypatch):
    handoff, current, batch, context, scopes, checkpoint, reader, _ = await _continued_case(
        tmp_path,
        monkeypatch,
        topics=True,
    )
    assert len(context.topic_proofs) == len(context.items) == 2
    require_current_goal_topics(context, batch, reader)
    _, _, admission, governance = _proofs(handoff, current, batch, context, scopes, checkpoint)
    assert all(item.outcome == "accepted" for item in admission.decisions)
    assert governance.sufficiency == "sufficient"
    reader.active_topic_review_for = lambda _lineage: None
    with pytest.raises(PermissionError, match="GOAL_TOPIC_REVIEW_PROOF_MISMATCH"):
        require_current_goal_topics(context, batch, reader)


@pytest.mark.anyio
@pytest.mark.parametrize("failed", [False, True])
async def test_genuine_original_receipt_current_grant_and_partial_delivery(
    tmp_path, monkeypatch, failed
):
    handoff, current, batch, context, scopes, checkpoint, reader, access = await _continued_case(
        tmp_path,
        monkeypatch,
        failed=failed,
    )
    assert type(context) is GoalDocumentAdmissionContextV4 and batch.used_calls == (
        1 if failed else 0
    )
    assert len(access.calls) == 2
    assert context.items[0].membership_receipt == checkpoint.records[0].membership_receipt
    assert context.items[0].provenance.retrieved_at < current.grant.issued_at
    assert all(item.policy_proof.grant_hash == current.grant.grant_hash for item in context.items)
    assert GoalDocumentAdmissionContextV4.model_validate(context.model_dump(mode="json")) == context
    with pytest.raises(ValueError):
        GoalDocumentAdmissionContextV1.model_validate(context.model_dump(mode="json"))
    require_current_goal_business_dates(context, batch, reader)
    reader.active_date_for = lambda _lineage: None
    with pytest.raises(PermissionError, match="GOAL_BUSINESS_DATE_PROOF_MISMATCH"):
        require_current_goal_business_dates(context, batch, reader)
    assembler, processing, admission, governance = _proofs(
        handoff, current, batch, context, scopes, checkpoint
    )
    if not failed:
        assert governance.sufficiency == "sufficient"
        view = assembler.build_goal_document_evidence_view(
            processing,
            admission,
            context,
            handoff.route,
            governance,
            handoff.grant,
            built_at=NOW + timedelta(seconds=3),
        )
        assert len(view.items) == 2
        return
    view = assembler.build_goal_document_partial_evidence_view_v3(
        processing,
        admission,
        context,
        handoff.route,
        governance,
        handoff.grant,
        batch,
        current.compilation,
        scopes,
        built_at=NOW + timedelta(seconds=3),
    )
    status = build_goal_evidence_status_batch(
        handoff.route,
        current.compilation,
        batch,
        handoff.grant,
        assessed_at=NOW + timedelta(seconds=3),
        processing=processing,
        admission=admission,
        admission_context=context,
        governance=governance,
        view=view,
        scopes=scopes,
    )
    request = build_goal_analysis_request_v3(
        handoff.route,
        handoff.grant,
        status,
        view,
        AnalysisBudget(
            max_claims=8, max_comparison_cells=8, max_output_tokens=1024, max_duration_ms=10_000
        ),
        handoff_at=NOW + timedelta(seconds=3),
    )

    class Completion:
        provider_id = "test"
        provider_version = "no-network"

        def complete(self, request):
            payload = json.loads(request.prompt.rsplit("\n", 1)[-1])
            if request.operation == "knowledge_answer":
                return json.dumps(
                    {
                        "answer_kind": "direct_answer",
                        "missing_conditions": [],
                        "claims": [
                            {
                                "text": "governed excerpt",
                                "evidence_ids": [item["evidence_id"]],
                                "risk_level": "high",
                            }
                            for item in payload["EVIDENCE"]
                        ],
                    }
                )
            return json.dumps(
                {
                    "decisions": [
                        {
                            "claim_id": claim["claim_id"],
                            "outcome": "supported",
                            "relevance": "answers_question",
                            "evidence_ids": claim["evidence_ids"],
                        }
                        for claim in payload["CLAIMS"]
                    ]
                }
            )

    completion = Completion()
    analyzed = analyze_goal_documents(
        request,
        KnowledgeQuestionAnswerStrategy(completion),
        KnowledgeSemanticEntailmentVerifier(completion),
    )
    delivery = project_goal_delivery(
        build_goal_delivery_request_v3(
            request, analyzed, handoff.grant, requested_at=NOW + timedelta(seconds=3)
        )
    )
    assert delivery.outcome == "partial" and len(delivery.citation_catalog) == 1
    assert delivery.entries[0].claims and not delivery.entries[1].claims


@pytest.mark.anyio
async def test_unknown_current_business_date_refuses_original_verified_chunks(
    tmp_path, monkeypatch
):
    handoff, current, batch, context, scopes, checkpoint, _, _ = await _continued_case(
        tmp_path, monkeypatch, known=False
    )
    assert all(
        item.freshness.reason_code == "DOCUMENT_BUSINESS_DATE_UNKNOWN" for item in context.items
    )
    assembler, processing, admission, governance = _proofs(
        handoff, current, batch, context, scopes, checkpoint
    )
    assert governance.sufficiency == "refused" and all(
        item.outcome != "accepted" for item in admission.decisions
    )
    with pytest.raises(EvidenceIngressError, match="GOAL_EVIDENCE_INSUFFICIENT"):
        assembler.build_goal_document_evidence_view(
            processing,
            admission,
            context,
            handoff.route,
            governance,
            handoff.grant,
            built_at=NOW + timedelta(seconds=3),
        )


@pytest.mark.anyio
@pytest.mark.parametrize("fault", ["receipt", "payload", "scope", "expiry", "legacy"])
async def test_v4_rejects_missing_forged_changed_or_expired_original_authority(
    tmp_path, monkeypatch, fault
):
    handoff, current, batch, context, scopes, checkpoint, _, _ = await _continued_case(
        tmp_path, monkeypatch
    )
    if fault == "legacy":
        legacy = GoalContinuationCheckpointV1.build(
            **{
                **checkpoint.model_dump(exclude={"schema_version", "content_hash", "records"}),
                "records": tuple(
                    CompletedGoalRecordV1.model_validate(
                        record.model_dump(exclude={"membership_receipt"})
                    )
                    for record in checkpoint.records
                ),
            }
        )
        with pytest.raises(PermissionError, match="ORIGINAL_MEMBERSHIP_UNAVAILABLE"):
            build_goal_document_admission_context(
                handoff=handoff,
                compilation=current.compilation,
                batch=batch,
                scopes=scopes,
                receipts={},
                original_checkpoint=legacy,
                assessed_at=NOW + timedelta(seconds=2),
                classification="confidential",
                connector_id="test",
                connector_version="v1",
            )
        return
    if fault == "expiry":
        with pytest.raises(ValueError, match="ORIGINAL_AUTHORITY_MISMATCH"):
            context.require_current_original_proof(
                batch=batch,
                grant=handoff.grant,
                route=handoff.route,
                scopes=scopes,
                assessed_at=checkpoint.expires_at,
            )
        return
    if fault == "scope":
        changed = type(current.grant).model_validate(
            current.grant.model_dump()
            | {
                "authorization_revision": current.grant.authorization_revision + 1,
            }
        )
        with pytest.raises(ValueError, match="ORIGINAL_AUTHORITY_MISMATCH"):
            context.require_current_original_proof(
                batch=batch,
                grant=changed,
                route=handoff.route,
                scopes=scopes,
                assessed_at=NOW + timedelta(seconds=3),
            )
        return
    values = context.model_dump(mode="json")
    if fault == "receipt":
        values["items"][0]["membership_receipt"]["lineages_hash"] = "f" * 64
    else:
        values["original_checkpoint"]["records"][0]["result"]["typed_payload"]["excerpts"][0][
            "text"
        ] = "forged text"
    values.pop("content_hash")
    values["content_hash"] = canonical_sha256(values)
    with pytest.raises(ValueError):
        GoalDocumentAdmissionContextV4.model_validate(values)
