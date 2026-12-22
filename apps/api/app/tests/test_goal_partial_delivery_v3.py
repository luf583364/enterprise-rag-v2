"""Complete requirement order survives independent knowledge partial Delivery."""

import json
from datetime import timedelta

import pytest

from app.domain.evidence.ingestion import EvidenceAdmissionGate
from app.application.evidence.evidence_assembler import EvidenceAssembler, EvidenceIngressError
from app.application.analysis.goal_analysis_handoff import build_goal_analysis_request_v3
from app.application.delivery.goal_delivery_projection import (
    build_goal_delivery_request_v3,
    project_goal_delivery,
    project_goal_delivery_answer_view,
    render_goal_delivery_text,
)
from app.application.analysis.goal_document_analysis import analyze_goal_documents
from app.application.evidence.goal_evidence_status import build_goal_evidence_status_batch
from app.application.analysis.knowledge_semantic_analysis import KnowledgeQuestionAnswerStrategy
from app.domain.agent_run.analysis import AnalysisBudget
from app.domain.agent_run.analysis_verification import SemanticVerificationDecisionV1
from app.domain.agent_run.execution_result import Freshness
from app.domain.agent_run.goal_analysis_request import GoalAnalysisRequestV3
from app.domain.agent_run.goal_analysis_result import GoalAnalysisBatchV1, GoalAnalysisBatchV2
from app.domain.agent_run.goal_delivery import GoalDeliveryRequestV1, GoalDeliveryProjectionV2
from app.domain.evidence.decisions import default_admission_policy
from app.domain.evidence.normalizers import default_normalizer_registry
from app.domain.query_routing.goal_registry import GoalDefinition, GoalRegistry
from app.domain.query_routing.query_envelope import RequestedResources
from app.tests import test_multi_goal_route_entry_v1 as route_fixture
from app.tests import test_multi_goal_runtime_handoff as runtime_fixture
from app.tests.test_authorized_knowledge_base_snapshot import NOW


@pytest.mark.anyio
@pytest.mark.parametrize("first_kind", ["summary", "catalog", "unmapped"])
async def test_terminal_requirement_has_no_facts_and_independent_goal_is_delivered(
    tmp_path,
    monkeypatch,
    first_kind,
):
    registry = GoalRegistry(
        registry_version="test-v1",
        goals=(
            GoalDefinition(goal_type="business.descriptive_analysis", domain="business"),
            GoalDefinition(
                goal_type="knowledge.question_answer",
                domain="knowledge",
                allowed_evidence_kinds=("governed_document",),
                required_evidence_kinds=("governed_document",),
            ),
        ),
    )
    monkeypatch.setattr(route_fixture, "_GOAL_REGISTRY", registry)
    monkeypatch.setattr(runtime_fixture, "_GOAL_REGISTRY", registry)
    if first_kind == "unmapped":
        original_runtime = runtime_fixture._runtime

        def runtime_with_unmapped(*args, **kwargs):
            result = original_runtime(*args, **kwargs)
            result[2].response["goal_candidates"][0]["goal_type"] = "unknown.capability"
            source = result[1]._knowledge_snapshot_service._source
            source.read_authorized_release_records = lambda ids: tuple(
                record for record in source.records if record.knowledge_base.kb_id in ids
            )
            envelope = result[4].model_copy(
                update={
                    "requested_resources": RequestedResources(
                        selection_mode="scoped",
                        knowledge_base_ids=("kb-b",),
                        document_ids=("doc-b",),
                    )
                }
            )
            return (*result[:4], envelope, result[5])

        monkeypatch.setattr(runtime_fixture, "_runtime", runtime_with_unmapped)
    handoff, runtime, _, _ = runtime_fixture._handoff_runtime(
        tmp_path,
        catalog_first=first_kind == "catalog",
        summary_first=first_kind != "catalog",
    )
    outcome = await runtime.execute_goal_handoff(handoff, max_calls=2, max_elapsed_ms=20_000)
    original = outcome.admission_context
    assert original is not None
    known = type(original).build(
        **{
            **original.model_dump(exclude={"content_hash", "items"}),
            "runtime_ref": original.runtime_ref,
            "items": tuple(
                item.model_copy(
                    update={
                        "freshness": Freshness(status="known", data_as_of=NOW),
                    }
                )
                for item in original.items
            ),
        }
    )
    assembler = EvidenceAssembler(default_normalizer_registry())
    processing = assembler.ingest_goal_documents(
        outcome.batch,
        compilation=outcome.compilation,
        grant=handoff.grant,
        scopes=outcome.knowledge_scopes,
        assessed_at=NOW + timedelta(seconds=2),
        admission_context=known,
        route=handoff.route,
    )
    gate = EvidenceAdmissionGate(
        default_admission_policy(
            policy_snapshot_version=known.runtime_ref.policy_snapshot_version,
        )
    )

    def proofs(context):
        admitted = gate.admit_goal_documents(
            processing,
            admission_context=context,
            batch=outcome.batch,
            grant=handoff.grant,
            route=handoff.route,
            scopes=outcome.knowledge_scopes,
            assessed_at=NOW + timedelta(seconds=2),
        )
        governed = assembler.assemble_goal_governance(processing, admitted, context, handoff.route)
        return admitted, governed

    admission, governance = proofs(known)
    view = assembler.build_goal_document_partial_evidence_view_v3(
        processing,
        admission,
        known,
        handoff.route,
        governance,
        handoff.grant,
        outcome.batch,
        outcome.compilation,
        outcome.knowledge_scopes,
        built_at=NOW + timedelta(seconds=3),
    )
    status = build_goal_evidence_status_batch(
        handoff.route,
        outcome.compilation,
        outcome.batch,
        handoff.grant,
        assessed_at=NOW + timedelta(seconds=3),
        processing=processing,
        admission=admission,
        admission_context=known,
        governance=governance,
        view=view,
        scopes=outcome.knowledge_scopes,
    )
    assert tuple(item.outcome for item in status.entries) == ("unsupported", "ready")
    assert status.entries[0].evidence_ids == status.entries[0].citation_ids == ()
    request = build_goal_analysis_request_v3(
        handoff.route,
        handoff.grant,
        status,
        view,
        AnalysisBudget(
            max_claims=4, max_comparison_cells=1, max_output_tokens=1024, max_duration_ms=5000
        ),
        handoff_at=NOW + timedelta(seconds=4),
    )
    assert request.route_plan == handoff.route
    assert GoalAnalysisRequestV3.model_validate(request.model_dump(mode="json")) == request

    class Completion:
        provider_id = "test"
        provider_version = "no-network"

        def complete(self, _request):
            return json.dumps(
                {
                    "answer_kind": "direct_answer",
                    "missing_conditions": [],
                    "claims": [
                        {
                            "text": view.items[0].content.text,
                            "evidence_ids": [view.items[0].evidence_id],
                            "risk_level": "high",
                        }
                    ],
                }
            )

    class Verifier:
        def verify_goal_many(self, candidates, request, requirement_id, *, budget, timeout_ms):
            return (
                SemanticVerificationDecisionV1(
                    outcome="supported",
                    evidence_ids=(view.items[0].evidence_id,),
                    reason_code="KNOWLEDGE_SEMANTIC_SUPPORTED",
                    verifier_id="test",
                    verifier_version="v1",
                ),
            )

    analyzed = analyze_goal_documents(
        request, KnowledgeQuestionAnswerStrategy(Completion()), Verifier()
    )
    # Same admitted Goal chain, now publishing only complete independent results.
    from types import SimpleNamespace
    from app.application.execution.execution_progress import (
        stream_execution_progress,
        VerifiedSectionReadyV1,
        ObservedResult,
    )
    from app.application.delivery.goal_verified_section_delivery import (
        goal_verified_section_consumer,
    )

    monkeypatch.setattr(
        "app.application.delivery.goal_verified_section_delivery.datetime",
        SimpleNamespace(now=lambda _: NOW + timedelta(seconds=4)),
    )
    access_checks, sections = [], []

    async def analyze_with_sections():
        return analyze_goal_documents(
            request,
            KnowledgeQuestionAnswerStrategy(Completion()),
            Verifier(),
            section_consumer=goal_verified_section_consumer(
                request, outcome.knowledge_scopes, lambda **kw: access_checks.append(kw)
            ),
        )

    async for update in stream_execution_progress(
        analyze_with_sections, request_id=request.request_id, sections_enabled=True
    ):
        if isinstance(update, VerifiedSectionReadyV1):
            sections.append(update.pending.deliver())
        elif isinstance(update, ObservedResult):
            assert update.error is None
            assert [(item.outcome, item.verified_claims) for item in update.value.entries] == [
                (item.outcome, item.verified_claims) for item in analyzed.entries
            ]
    assert len(sections) == len(access_checks) == 1
    assert sections[0].citations[0].citation_id == view.items[0].citation.citation_id
    assert access_checks[0]["stage"] == "delivery"
    assert type(analyzed) is GoalAnalysisBatchV2
    assert [(item.ordinal, item.outcome) for item in analyzed.entries] == [
        (1, "unsupported"),
        (2, "verified"),
    ]
    assert (
        analyzed.entries[0].verified_claims == () and analyzed.entries[0].allocated_budget is None
    )
    assert analyzed.entries[0].goal_id == status.entries[0].goal_id
    delivery_request = build_goal_delivery_request_v3(
        request,
        analyzed,
        handoff.grant,
        requested_at=NOW + timedelta(seconds=5),
    )
    delivery = project_goal_delivery(delivery_request)
    assert type(delivery) is GoalDeliveryProjectionV2 and delivery.outcome == "partial"
    assert delivery.entries[0].claims == ()
    assert delivery.entries[1].claims[0].citation_ids == (view.items[0].citation.citation_id,)
    assert len(delivery.citation_catalog) == 1
    assert "能力尚未就绪" in render_goal_delivery_text(delivery)
    answer_view = project_goal_delivery_answer_view(
        delivery, locale="zh-CN", timezone="Asia/Shanghai"
    )
    assert answer_view.status == "partial"
    assert answer_view.request_id == delivery.request_id
    assert answer_view.trace_id == delivery.trace_id
    assert {item.citation_id for item in answer_view.citations} == {
        item.citation_id for item in delivery.citation_catalog
    }
    summary = next(block for block in answer_view.blocks if block.kind == "summary")
    assert summary.body == render_goal_delivery_text(delivery)
    if first_kind == "unmapped":
        assert analyzed.entries[0].goal_id is None and delivery.entries[0].goal_id is None
        assert (
            request.route_plan.unmapped_requirements[0].requirement_id
            == delivery.entries[0].requirement_id
        )
    with pytest.raises(ValueError):
        GoalAnalysisBatchV1.model_validate(analyzed.model_dump(mode="json"))
    with pytest.raises(ValueError):
        GoalDeliveryRequestV1.model_validate(delivery_request.model_dump(mode="json"))
    forged_terminal = analyzed.entries[0].model_copy(
        update={
            "evidence_ids": analyzed.entries[1].evidence_ids,
            "citation_ids": analyzed.entries[1].citation_ids,
        }
    )
    with pytest.raises(ValueError):
        build_goal_delivery_request_v3(
            request,
            analyzed.model_copy(
                update={
                    "entries": (forged_terminal, analyzed.entries[1]),
                }
            ),
            handoff.grant,
            requested_at=NOW + timedelta(seconds=5),
        )
    unknown_admission, unknown_governance = proofs(original)
    with pytest.raises(EvidenceIngressError, match="GOAL_PARTIAL_EVIDENCE_V3_SCOPE_NOT_READY"):
        assembler.build_goal_document_partial_evidence_view_v3(
            processing,
            unknown_admission,
            original,
            handoff.route,
            unknown_governance,
            handoff.grant,
            outcome.batch,
            outcome.compilation,
            outcome.knowledge_scopes,
            built_at=NOW + timedelta(seconds=3),
        )
