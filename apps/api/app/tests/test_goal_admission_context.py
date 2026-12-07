"""Only real request-bound Goal retrieval can carry a document admission proof."""

import hashlib
import json
from datetime import timedelta

import pytest

from app.application.evidence.evidence_assembler import EvidenceAssembler
from app.application.evidence.evidence_assembler import EvidenceIngressError
from app.application.evidence.goal_evidence_status import build_goal_evidence_status_batch
from app.application.analysis.goal_analysis_handoff import (
    build_goal_analysis_request,
    build_goal_analysis_request_v2,
    verify_goal_exact_excerpt_claim,
)
from app.application.analysis.goal_document_analysis import (
    analyze_goal_documents,
    split_goal_analysis_budget,
)
from app.application.delivery.goal_delivery_projection import (
    build_goal_delivery_request,
    build_goal_delivery_request_v2,
    project_goal_delivery,
)
from app.application.analysis.knowledge_semantic_analysis import (
    KnowledgeQuestionAnswerStrategy,
    KnowledgeSemanticEntailmentVerifier,
)
from app.domain.agent_run.analysis import AnalysisBudget
from app.domain.agent_run.analysis_candidates import CandidateClaimV1
from app.domain.agent_run.analysis_verification import SemanticVerificationDecisionV1
from app.domain.agent_run.claims import ClaimRejectionV2, ClaimScopeV2, VerifiedClaimV2
from app.domain.agent_run.goal_analysis_request import GoalAnalysisRequestV1, GoalAnalysisRequestV2
from app.domain.agent_run.goal_analysis_result import GoalAnalysisBatchV1
from app.domain.agent_run.goal_delivery import (
    GoalDeliveryProjectionV1,
    GoalDeliveryRequestV1,
)
from app.domain.agent_run.execution_result import Freshness
from app.domain.agent_run.goal_continuation import GoalContinuationRefV1, GoalExecutionBatchV2
from app.domain.agent_run.goal_execution_result import GoalExecutionBatchV1, GoalToolResultV1
from app.application.evidence.goal_document_admission_context import (
    build_goal_document_admission_context,
    require_current_goal_business_dates,
    require_current_goal_topics,
)
from app.application.execution.execution_control_context import ExecutionScopeViolation
from app.application.execution.multi_goal_execution_context import GoalToolExecutionContext
from app.domain.evidence.decisions import default_admission_policy
from app.domain.evidence.goal_admission_context import (
    GoalDocumentAdmissionContextV1,
    GoalDocumentAdmissionContextV2,
    GoalDocumentAdmissionContextV3,
    exact_document_subject_refs,
)
from app.domain.evidence.goal_admission import GoalDocumentAdmissionResultV1
from app.domain.evidence.goal_governance import GoalDocumentGovernanceV2
from app.domain.evidence.goal_evidence_view import (
    GoalDocumentEvidenceViewV1,
    GoalDocumentEvidenceViewV2,
)
from app.domain.evidence.goal_evidence_status import GoalEvidenceStatusBatchV1
from app.domain.evidence.ingestion import EvidenceAdmissionGate
from app.domain.query_routing.hashing import canonical_sha256
from app.domain.query_routing.goal_registry import GoalDefinition, GoalRegistry
from app.domain.query_routing.route_plan import GoalSubjectRefV1
from app.domain.knowledge_base.business_date_review import DocumentTopicReviewV1
from app.tests.test_authorized_knowledge_base_snapshot import NOW
from app.tests.test_multi_goal_runtime_handoff import _handoff_runtime, _multi_document_handoff
from app.domain.evidence.normalizers import default_normalizer_registry


@pytest.mark.anyio
async def test_reviewed_topics_bind_to_current_release_and_original_candidate(
    tmp_path, monkeypatch
):
    from app.tests import test_multi_goal_route_entry_v1 as route_fixture
    from app.tests import test_multi_goal_runtime_handoff as runtime_fixture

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
    handoff, runtime, _, tool = _handoff_runtime(tmp_path)
    outcome = await runtime.execute_goal_handoff(handoff, max_calls=2, max_elapsed_ms=20_000)
    original = outcome.admission_context
    first = original.items[0]
    lineage = outcome.batch.results[0].typed_payload.excerpts[0].knowledge_base_lineage
    entry = DocumentTopicReviewV1(
        document_id=lineage.document_id,
        revision_id=lineage.document_revision_id,
        content_hash=lineage.content_hash,
        topics=("聚丙烯",),
        reviewed_by="reviewer",
        reviewed_at=NOW,
    )

    class Reader:
        value = (entry, "a" * 64)

        def active_topic_review_for(self, candidate):
            return self.value if candidate.document_id == entry.document_id else None

    reader = Reader()
    proof = build_goal_document_admission_context(
        handoff=handoff,
        compilation=outcome.compilation,
        batch=outcome.batch,
        scopes=outcome.knowledge_scopes,
        receipts={item.node_id: item.membership_receipt for item in original.items},
        assessed_at=NOW + timedelta(seconds=2),
        classification="confidential",
        connector_id=tool.connector_id,
        connector_version=tool.connector_version,
        topic_review_reader=reader,
    )
    assert type(proof) is GoalDocumentAdmissionContextV3
    assert proof.topic_proofs[0].candidate_id == first.candidate_id
    goal = handoff.route.goals[0].model_copy(
        update={
            "subjects": (
                GoalSubjectRefV1(subject_id="subject-a", display_label="聚丙烯"),
                GoalSubjectRefV1(subject_id="subject-b", display_label="碳纤维"),
            ),
        }
    )
    item = proof.items[0].model_copy(update={"observed_subject_refs": ("subject-a",)})
    assert proof._document_identity_matches(item, goal, handoff.grant.goal_grants[0], lineage)
    borrowed = item.model_copy(update={"observed_subject_refs": ("subject-a", "subject-b")})
    assert not proof._document_identity_matches(
        borrowed, goal, handoff.grant.goal_grants[0], lineage
    )
    require_current_goal_topics(proof, outcome.batch, reader)
    reader.value = None
    with pytest.raises(ExecutionScopeViolation, match="GOAL_TOPIC_REVIEW_PROOF_MISMATCH"):
        require_current_goal_topics(proof, outcome.batch, reader)


@pytest.mark.anyio
async def test_reviewed_business_date_requires_current_release_at_evidence(tmp_path, monkeypatch):
    from app.tests import test_multi_goal_route_entry_v1 as route_fixture
    from app.tests import test_multi_goal_runtime_handoff as runtime_fixture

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
    handoff, runtime, _, _ = _handoff_runtime(tmp_path, document_subjects=True)
    outcome = await runtime.execute_goal_handoff(handoff, max_calls=2, max_elapsed_ms=20_000)
    original = outcome.admission_context
    reviewed = NOW.date() - timedelta(days=1)

    class Reader:
        def __init__(self, value):
            self.value = value

        def active_date_for(self, lineage):
            return self.value

    proof = build_goal_document_admission_context(
        handoff=handoff,
        compilation=outcome.compilation,
        batch=outcome.batch,
        scopes=outcome.knowledge_scopes,
        receipts={item.node_id: item.membership_receipt for item in original.items},
        assessed_at=NOW + timedelta(seconds=2),
        classification="confidential",
        connector_id="goal-knowledge-search-tool",
        connector_version="v1",
        business_date_reader=Reader(reviewed),
    )
    assert all(item.freshness.status == "known" for item in proof.items)
    require_current_goal_business_dates(proof, outcome.batch, Reader(reviewed))
    with pytest.raises(ExecutionScopeViolation, match="GOAL_BUSINESS_DATE_PROOF_MISMATCH"):
        require_current_goal_business_dates(proof, outcome.batch, Reader(None))
    first_result = outcome.batch.results[0]
    repeated_payload = first_result.typed_payload.model_copy(
        update={
            "excerpts": (first_result.typed_payload.excerpts[0],) * 2,
        }
    )
    repeated_result = first_result.model_copy(update={"typed_payload": repeated_payload})
    repeated_batch = outcome.batch.model_copy(
        update={
            "results": (repeated_result, *outcome.batch.results[1:]),
        }
    )

    class ChangingReader:
        calls = 0

        def active_date_for(self, lineage):
            self.calls += 1
            return reviewed if self.calls == 1 else None

    with pytest.raises(ExecutionScopeViolation, match="GOAL_BUSINESS_DATE_PROOF_MISMATCH"):
        require_current_goal_business_dates(proof, repeated_batch, ChangingReader())
    assembler = EvidenceAssembler(default_normalizer_registry())
    processing = assembler.ingest_goal_documents(
        outcome.batch,
        admission_context=proof,
        compilation=outcome.compilation,
        grant=handoff.grant,
        scopes=outcome.knowledge_scopes,
        assessed_at=NOW + timedelta(seconds=2),
        route=handoff.route,
    )
    admission = EvidenceAdmissionGate(
        default_admission_policy(
            policy_snapshot_version=proof.runtime_ref.policy_snapshot_version,
        )
    ).admit_goal_documents(
        processing,
        admission_context=proof,
        batch=outcome.batch,
        grant=handoff.grant,
        route=handoff.route,
        scopes=outcome.knowledge_scopes,
        assessed_at=NOW + timedelta(seconds=2),
    )
    assert all(item.outcome == "accepted" for item in admission.decisions)


@pytest.mark.anyio
@pytest.mark.parametrize("undated_content", [False, True])
async def test_multi_document_candidate_proof_binds_each_excerpt_to_one_subject(
    tmp_path, monkeypatch, undated_content
):
    from app.tests import test_multi_goal_route_plan_composition as composition_fixture
    from app.tests import test_multi_goal_runtime_handoff as runtime_fixture
    from app.tests import test_multi_goal_route_entry_v1 as route_fixture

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
    monkeypatch.setattr(composition_fixture, "_GOAL_REGISTRY", registry)
    monkeypatch.setattr(runtime_fixture, "_GOAL_REGISTRY", registry)
    monkeypatch.setattr(route_fixture, "_GOAL_REGISTRY", registry)
    handoff = _multi_document_handoff()
    _, runtime, retrieval, tool = _handoff_runtime(tmp_path)
    compilation = runtime._goal_compiler.compile(
        route=handoff.route,
        grant=handoff.grant,
        envelope=handoff.envelope,
        packet=handoff.packet,
        resolved=handoff.resolved,
        goal_ids=handoff.goal_ids,
        document_decision=handoff.document_decision,
        max_calls=2,
        max_elapsed_ms=20_000,
    )
    context = GoalToolExecutionContext(compilation, handoff.route, handoff.grant)
    bound = await tool.bind_request(context, handoff)
    batch = await runtime._executor.execute_goals(context, bound_tools=(bound.tool,))
    receipts = {
        result.node_id: bound.membership_receipt_for(result)
        for result in batch.results
        if result.status == "ok"
    }
    proof = build_goal_document_admission_context(
        handoff=handoff,
        compilation=compilation,
        batch=batch,
        scopes=bound.knowledge_scopes,
        receipts=receipts,
        assessed_at=NOW + timedelta(seconds=2),
        classification="confidential",
        connector_id=tool.connector_id,
        connector_version=tool.connector_version,
    )
    assert isinstance(proof, GoalDocumentAdmissionContextV2)
    assert {item.observed_subject_refs for item in proof.items} == {
        ("subject-1",),
        ("subject-2",),
    }
    assert {item.exact_document_binding.document_id for item in proof.items} == {
        "doc-a",
        "doc-b",
    }
    assembler = EvidenceAssembler(default_normalizer_registry())
    processing = assembler.ingest_goal_documents(
        batch,
        compilation=compilation,
        grant=handoff.grant,
        scopes=bound.knowledge_scopes,
        assessed_at=NOW + timedelta(seconds=2),
        admission_context=proof,
        route=handoff.route,
    )
    assert len(processing.candidates) == len(proof.items) == 2
    assert len(retrieval.calls) == 2
    admitted = EvidenceAdmissionGate(
        default_admission_policy(
            policy_snapshot_version=proof.runtime_ref.policy_snapshot_version,
        )
    ).admit_goal_documents(
        processing,
        admission_context=proof,
        batch=batch,
        grant=handoff.grant,
        route=handoff.route,
        scopes=bound.knowledge_scopes,
        assessed_at=NOW + timedelta(seconds=2),
    )
    assert len(admitted.admitted_candidate_ids) == 2
    assert all(item.outcome == "accepted_with_limitation" for item in admitted.decisions)
    governed = assembler.assemble_goal_governance(processing, admitted, proof, handoff.route)
    assert isinstance(governed, GoalDocumentGovernanceV2)
    assert {item.subject_id: item.coverage.status for item in governed.subject_coverage} == {
        "subject-1": "limited",
        "subject-2": "limited",
    }
    assert governed.sufficiency == "refused"
    limited_status = build_goal_evidence_status_batch(
        handoff.route,
        compilation,
        batch,
        handoff.grant,
        assessed_at=NOW + timedelta(seconds=3),
        processing=processing,
        admission=admitted,
        admission_context=proof,
        governance=governed,
        scopes=bound.knowledge_scopes,
    )
    assert limited_status.outcome == "refused"
    assert [(item.outcome, item.reason_code) for item in limited_status.entries] == [
        ("insufficient", "DOCUMENT_BUSINESS_DATE_UNKNOWN"),
    ]
    assert limited_status.entries[0].citation_ids == ()
    with pytest.raises(EvidenceIngressError, match="GOAL_STATUS_LINEAGE_MISMATCH"):
        build_goal_evidence_status_batch(
            handoff.route,
            compilation,
            batch,
            handoff.grant,
            assessed_at=handoff.grant.expires_at,
        )
    continued = GoalExecutionBatchV2.build(
        **{
            **batch.model_dump(exclude={"schema_version", "disposition", "content_hash"}),
            "results": batch.results,
            "continuation_refs": (
                GoalContinuationRefV1(
                    checkpoint_id="checkpoint-test",
                    checkpoint_hash="a" * 64,
                    goal_id=batch.results[0].goal_id,
                    original_request_id="old-request",
                    original_result_hash="b" * 64,
                    original_grant_hash="c" * 64,
                    current_result_hash=batch.results[0].content_hash,
                    outcome="reused",
                ),
            ),
        }
    )
    with pytest.raises(EvidenceIngressError, match="GOAL_STATUS_CONTINUATION_PROOF_REQUIRED"):
        build_goal_evidence_status_batch(
            handoff.route,
            compilation,
            continued,
            handoff.grant,
            assessed_at=NOW + timedelta(seconds=3),
            processing=processing,
            admission=admitted,
            admission_context=proof,
            governance=governed,
            scopes=bound.knowledge_scopes,
        )
    with pytest.raises(EvidenceIngressError, match="GOAL_EVIDENCE_INSUFFICIENT"):
        assembler.build_goal_document_evidence_view(
            processing,
            admitted,
            proof,
            handoff.route,
            governed,
            handoff.grant,
            built_at=NOW + timedelta(seconds=3),
        )

    # These two records exercise only the pure governance partition. The real
    # admission gate above must keep unknown business freshness limited.
    rejected_second = GoalDocumentAdmissionResultV1.build(
        processing_hash=admitted.processing_hash,
        context_hash=admitted.context_hash,
        route_hash=admitted.route_hash,
        decisions=(
            admitted.decisions[0],
            admitted.decisions[1].model_copy(
                update={
                    "outcome": "rejected",
                    "reason_codes": ("TEST_REJECTED",),
                }
            ),
        ),
        admitted_candidate_ids=(admitted.decisions[0].candidate_id,),
    )
    missing = assembler.assemble_goal_governance(
        processing,
        rejected_second,
        proof,
        handoff.route,
    )
    assert {item.subject_id: item.coverage.status for item in missing.subject_coverage} == {
        "subject-1": "limited",
        "subject-2": "missing",
    }
    assert missing.sufficiency == "refused"
    synthetic_accepted = GoalDocumentAdmissionResultV1.build(
        processing_hash=admitted.processing_hash,
        context_hash=admitted.context_hash,
        route_hash=admitted.route_hash,
        decisions=tuple(
            item.model_copy(
                update={
                    "outcome": "accepted",
                    "reason_codes": ("TEST_ACCEPTED",),
                }
            )
            for item in admitted.decisions
        ),
        admitted_candidate_ids=admitted.admitted_candidate_ids,
    )
    complete = assembler.assemble_goal_governance(
        processing,
        synthetic_accepted,
        proof,
        handoff.route,
    )
    assert all(item.coverage.status == "covered" for item in complete.subject_coverage)
    assert complete.sufficiency == "sufficient"
    with pytest.raises(EvidenceIngressError, match="GOAL_EVIDENCE_ADMISSION_INCONSISTENT"):
        assembler.build_goal_document_evidence_view(
            processing,
            synthetic_accepted,
            proof,
            handoff.route,
            complete,
            handoff.grant,
            built_at=NOW + timedelta(seconds=3),
        )
    # A synthetic *source timestamp* still passes through the real admission gate.
    # It is a contract fixture, not a claim that production sources expose this date.
    known_proof = GoalDocumentAdmissionContextV2.build(
        **{
            **proof.model_dump(exclude={"content_hash", "items"}),
            "runtime_ref": proof.runtime_ref,
            "subject_bindings": proof.subject_bindings,
            "items": tuple(
                item.model_copy(
                    update={
                        "freshness": (
                            Freshness(
                                status="unknown", reason_code="DOCUMENT_CONTENT_DATE_UNREVIEWED"
                            )
                            if undated_content
                            else Freshness(status="known", data_as_of=NOW)
                        ),
                    }
                )
                for item in proof.items
            ),
        }
    )
    known_admission = EvidenceAdmissionGate(
        default_admission_policy(
            policy_snapshot_version=known_proof.runtime_ref.policy_snapshot_version,
        )
    ).admit_goal_documents(
        processing,
        admission_context=known_proof,
        batch=batch,
        grant=handoff.grant,
        route=handoff.route,
        scopes=bound.knowledge_scopes,
        assessed_at=NOW + timedelta(seconds=2),
    )
    assert all(
        item.outcome == ("accepted_with_limitation" if undated_content else "accepted")
        for item in known_admission.decisions
    )
    if undated_content:
        from app.domain.evidence.goal_admission import admits_undated_document_content

        decision, proof_item = known_admission.decisions[0], known_proof.items[0]
        assert admits_undated_document_content(decision, proof_item)
        assert not admits_undated_document_content(
            decision.model_copy(
                update={
                    "reason_codes": (*decision.reason_codes, "CANDIDATE_LIMITATIONS_PRESENT"),
                }
            ),
            proof_item,
        )
        assert not admits_undated_document_content(
            decision.model_copy(
                update={
                    "outcome": "rejected",
                }
            ),
            proof_item,
        )
    known_governance = assembler.assemble_goal_governance(
        processing,
        known_admission,
        known_proof,
        handoff.route,
    )
    assert known_governance.sufficiency == "sufficient"
    view = assembler.build_goal_document_evidence_view(
        processing,
        known_admission,
        known_proof,
        handoff.route,
        known_governance,
        handoff.grant,
        built_at=NOW + timedelta(seconds=3),
    )
    assert isinstance(view, GoalDocumentEvidenceViewV1)
    assert {item.content.file_id for item in view.items} == {"doc-a", "doc-b"}
    assert {item.subject_refs for item in view.items} == {("subject-1",), ("subject-2",)}
    assert {item.citation.evidence_id for item in view.items} == set(
        known_governance.retained_evidence_ids
    )
    assert len({item.citation.citation_id for item in view.items}) == 2
    assert GoalDocumentEvidenceViewV1.model_validate(view.model_dump(mode="json")) == view
    status = build_goal_evidence_status_batch(
        handoff.route,
        compilation,
        batch,
        handoff.grant,
        assessed_at=NOW + timedelta(seconds=3),
        processing=processing,
        admission=known_admission,
        admission_context=known_proof,
        governance=known_governance,
        view=view,
        scopes=bound.knowledge_scopes,
    )
    assert status.outcome == "ready"
    assert status.entries[0].evidence_ids == tuple(item.evidence_id for item in view.items)
    assert status.entries[0].citation_ids == tuple(item.citation.citation_id for item in view.items)
    assert GoalEvidenceStatusBatchV1.model_validate(status.model_dump(mode="json")) == status
    analysis_request = build_goal_analysis_request(
        handoff.route,
        handoff.grant,
        status,
        view,
        AnalysisBudget(
            max_claims=8, max_comparison_cells=1, max_output_tokens=1024, max_duration_ms=5000
        ),
        handoff_at=NOW + timedelta(seconds=4),
    )
    assert analysis_request.schema_version == "goal-analysis-request.v1"
    assert (
        GoalAnalysisRequestV1.model_validate(analysis_request.model_dump(mode="json"))
        == analysis_request
    )
    assert (
        analysis_request.entries[0].directive.resolved_query
        == handoff.route.goals[0].standalone_query
    )
    assert analysis_request.entries[0].directive.goal_refs == (handoff.route.goals[0].goal_id,)
    first = view.items[0]
    exact_claim = CandidateClaimV1(
        claim_id="goal-exact-claim",
        statement_kind="fact",
        text=first.content.text,
        scope=ClaimScopeV2(
            subject_refs=first.subject_refs,
            entity_refs=first.entity_refs,
            period_start=first.temporal_scope.period_start,
            period_end=first.temporal_scope.period_end,
            data_as_of=first.freshness.data_as_of,
        ),
        evidence_ids=(first.evidence_id,),
        verification_mode="exact_excerpt",
    )
    verified = verify_goal_exact_excerpt_claim(
        analysis_request,
        first.requirement_id,
        exact_claim,
    )
    assert isinstance(verified, VerifiedClaimV2)
    assert verified.evidence_refs[0].evidence_hash == first.evidence_hash
    missing = verify_goal_exact_excerpt_claim(
        analysis_request,
        first.requirement_id,
        exact_claim.model_copy(update={"evidence_ids": ("foreign-evidence",)}),
    )
    assert isinstance(missing, ClaimRejectionV2)
    assert missing.reason_code == "ANALYSIS_EVIDENCE_REFERENCE_MISSING"
    wrong_scope = verify_goal_exact_excerpt_claim(
        analysis_request,
        first.requirement_id,
        exact_claim.model_copy(
            update={
                "scope": exact_claim.scope.model_copy(update={"subject_refs": ("other-subject",)}),
            }
        ),
    )
    assert isinstance(wrong_scope, ClaimRejectionV2)
    assert wrong_scope.reason_code == "ANALYSIS_EXCERPT_OR_SCOPE_NOT_BACKED"

    class _Completion:
        provider_id = "test"
        provider_version = "no-network"

        def __init__(self):
            self.outputs = [
                json.dumps(
                    {
                        "answer_kind": "direct_answer",
                        "missing_conditions": [],
                        "claims": [
                            {
                                "text": first.content.text,
                                "evidence_ids": [first.evidence_id],
                                "risk_level": "high",
                            }
                        ],
                    },
                    ensure_ascii=False,
                )
            ]
            self.requests = []

        def complete(self, request):
            self.requests.append(request)
            return self.outputs.pop(0)

    completion = _Completion()
    candidates = KnowledgeQuestionAnswerStrategy(completion).propose_goal(
        analysis_request,
        first.requirement_id,
        budget=analysis_request.budget,
    )
    assert candidates.outcome == "ready"
    assert candidates.claims[0].verification_mode == "semantic_entailment"
    completion.outputs.append(
        json.dumps(
            {
                "decisions": [
                    {
                        "claim_id": candidates.claims[0].claim_id,
                        "outcome": "supported",
                        "relevance": "answers_question",
                        "evidence_ids": [first.evidence_id],
                    }
                ]
            },
            ensure_ascii=False,
        )
    )
    decisions = KnowledgeSemanticEntailmentVerifier(completion).verify_goal_many(
        candidates,
        analysis_request,
        first.requirement_id,
        budget=analysis_request.budget,
    )
    assert decisions[0].outcome == "supported"
    assert [item.operation for item in completion.requests] == [
        "knowledge_answer",
        "knowledge_verify",
    ]
    assert analysis_request.entries[0].directive.resolved_query in completion.requests[0].prompt
    rejected_binding = KnowledgeSemanticEntailmentVerifier(completion).verify_goal_many(
        candidates.model_copy(update={"analysis_input_hash": "0" * 64}),
        analysis_request,
        first.requirement_id,
        budget=analysis_request.budget,
    )
    assert rejected_binding[0].reason_code == "KNOWLEDGE_SEMANTIC_QUERY_CONTEXT_UNBOUND"
    foreign_completion = _Completion()
    foreign_completion.outputs[0] = json.dumps(
        {
            "answer_kind": "direct_answer",
            "missing_conditions": [],
            "claims": [
                {
                    "text": first.content.text,
                    "evidence_ids": ["foreign-evidence"],
                    "risk_level": "high",
                }
            ],
        },
        ensure_ascii=False,
    )
    foreign = KnowledgeQuestionAnswerStrategy(foreign_completion).propose_goal(
        analysis_request,
        first.requirement_id,
        budget=analysis_request.budget,
    )
    assert foreign.outcome == "unsupported"
    assert foreign.reason_codes == ("KNOWLEDGE_SEMANTIC_EVIDENCE_OUT_OF_SCOPE",)
    with pytest.raises(ValueError, match="KNOWLEDGE_SEMANTIC_BUDGET_SCOPE_MISMATCH"):
        KnowledgeQuestionAnswerStrategy(_Completion()).propose_goal(
            analysis_request,
            first.requirement_id,
            budget=analysis_request.budget.model_copy(
                update={
                    "max_claims": analysis_request.budget.max_claims + 1,
                }
            ),
        )
    batch_completion = _Completion()
    batch_completion.outputs.append(
        json.dumps(
            {
                "decisions": [
                    {
                        "claim_id": candidates.claims[0].claim_id,
                        "outcome": "supported",
                        "relevance": "answers_question",
                        "evidence_ids": [first.evidence_id],
                    }
                ]
            },
            ensure_ascii=False,
        )
    )
    analysis_batch = analyze_goal_documents(
        analysis_request,
        KnowledgeQuestionAnswerStrategy(batch_completion),
        KnowledgeSemanticEntailmentVerifier(batch_completion),
    )
    assert analysis_batch.outcome == ("partial" if undated_content else "verified")
    assert analysis_batch.entries[0].verified_claims[0].evidence_refs[0].evidence_id == (
        first.evidence_id
    )
    assert (
        GoalAnalysisBatchV1.model_validate(analysis_batch.model_dump(mode="json")) == analysis_batch
    )
    delivery_request = build_goal_delivery_request(
        analysis_request,
        analysis_batch,
        handoff.grant,
        requested_at=NOW + timedelta(seconds=5),
    )
    delivery_projection = project_goal_delivery(delivery_request)
    assert delivery_projection.outcome == ("partial" if undated_content else "ready")
    from app.application.delivery.goal_delivery_projection import render_goal_delivery_text

    assert ("业务日期未审核" in render_goal_delivery_text(delivery_projection)) == undated_content
    assert (
        "DOCUMENT_CONTENT_DATE_UNREVIEWED" in analysis_batch.entries[0].limitation_codes
    ) == undated_content
    assert delivery_projection.entries[0].claims[0].text == (
        analysis_batch.entries[0].verified_claims[0].text
    )
    assert delivery_projection.entries[0].claims[0].citation_ids == (
        delivery_request.citation_catalog[0].citation_id,
    )
    assert (
        GoalDeliveryRequestV1.model_validate(delivery_request.model_dump(mode="json"))
        == delivery_request
    )
    assert (
        GoalDeliveryProjectionV1.model_validate(delivery_projection.model_dump(mode="json"))
        == delivery_projection
    )
    base_result = analysis_batch.entries[0]
    base_claim = base_result.verified_claims[0]
    first_failed = type(base_result).model_validate(
        {
            **base_result.model_dump(mode="json"),
            "outcome": "failed",
            "verified_claims": [],
            "rejected_claims": [],
            "limitation_codes": [],
            "reason_codes": ["GOAL_ANALYSIS_FAILED"],
        }
    )
    second_evidence_id = f"{base_result.evidence_ids[0]}-dependency"
    second_citation_id = f"{base_result.citation_ids[0]}-dependency"
    second_requirement_id = f"{base_result.requirement_id}-dependency"
    second_claim = type(base_claim).model_validate(
        {
            **base_claim.model_dump(mode="json"),
            "claim_id": f"{base_claim.claim_id}-dependency",
            "evidence_refs": [
                {
                    **base_claim.evidence_refs[0].model_dump(mode="json"),
                    "evidence_id": second_evidence_id,
                    "requirement_id": second_requirement_id,
                }
            ],
        }
    )
    second_result = type(base_result).model_validate(
        {
            **base_result.model_dump(mode="json"),
            "ordinal": 2,
            "goal_id": f"{base_result.goal_id}-dependency",
            "requirement_id": second_requirement_id,
            "standalone_query": f"{base_result.standalone_query} dependency",
            "depends_on_goal_ids": [base_result.goal_id],
            "verified_claims": [second_claim],
            "evidence_ids": [second_evidence_id],
            "citation_ids": [second_citation_id],
        }
    )
    doubled_budget = analysis_batch.budget_ceiling.model_copy(
        update={
            "max_claims": analysis_batch.budget_ceiling.max_claims * 2,
            "max_comparison_cells": analysis_batch.budget_ceiling.max_comparison_cells * 2,
            "max_output_tokens": analysis_batch.budget_ceiling.max_output_tokens * 2,
            "max_duration_ms": analysis_batch.budget_ceiling.max_duration_ms * 2,
        }
    )
    dependency_batch = GoalAnalysisBatchV1.build(
        request_id=analysis_batch.request_id,
        trace_id=analysis_batch.trace_id,
        actor_id=analysis_batch.actor_id,
        release_id=analysis_batch.release_id,
        route_hash=analysis_batch.route_hash,
        grant_hash=analysis_batch.grant_hash,
        analysis_request_hash=analysis_batch.analysis_request_hash,
        handoff_at=analysis_batch.handoff_at,
        budget_ceiling=doubled_budget,
        outcome="partial",
        entries=(first_failed, second_result),
        elapsed_ms=1,
    )
    second_citation = type(delivery_request.citation_catalog[0]).model_validate(
        {
            **delivery_request.citation_catalog[0].model_dump(mode="json"),
            "evidence_id": second_evidence_id,
            "citation_id": second_citation_id,
        }
    )
    dependency_request = GoalDeliveryRequestV1.build(
        request_id=delivery_request.request_id,
        trace_id=delivery_request.trace_id,
        actor_id=delivery_request.actor_id,
        release_id=delivery_request.release_id,
        route_hash=delivery_request.route_hash,
        grant_ref=delivery_request.grant_ref,
        analysis_batch=dependency_batch,
        citation_catalog=(*delivery_request.citation_catalog, second_citation),
        requested_at=delivery_request.requested_at,
    )
    dependency_projection = project_goal_delivery(dependency_request)
    assert dependency_projection.outcome == "failed"
    assert tuple(item.outcome for item in dependency_projection.entries) == (
        "failed",
        "blocked",
    )
    assert dependency_projection.citation_catalog == ()
    refused_batch = GoalAnalysisBatchV1.build(
        request_id=analysis_batch.request_id,
        trace_id=analysis_batch.trace_id,
        actor_id=analysis_batch.actor_id,
        release_id=analysis_batch.release_id,
        route_hash=analysis_batch.route_hash,
        grant_hash=analysis_batch.grant_hash,
        analysis_request_hash=analysis_batch.analysis_request_hash,
        handoff_at=analysis_batch.handoff_at,
        budget_ceiling=doubled_budget,
        outcome="refused",
        entries=(
            first_failed.model_copy(
                update={
                    "outcome": "refused",
                    "reason_codes": ("GOAL_ANALYSIS_REFUSED",),
                }
            ),
            second_result.model_copy(update={"depends_on_goal_ids": ()}),
        ),
        elapsed_ms=1,
    )
    refused_projection = project_goal_delivery(
        GoalDeliveryRequestV1.build(
            request_id=delivery_request.request_id,
            trace_id=delivery_request.trace_id,
            actor_id=delivery_request.actor_id,
            release_id=delivery_request.release_id,
            route_hash=delivery_request.route_hash,
            grant_ref=delivery_request.grant_ref,
            analysis_batch=refused_batch,
            citation_catalog=(*delivery_request.citation_catalog, second_citation),
            requested_at=delivery_request.requested_at,
        )
    )
    assert refused_projection.outcome == "refused"
    assert tuple(item.outcome for item in refused_projection.entries) == (
        "refused",
        "withheld",
    )
    assert refused_projection.citation_catalog == ()
    exact_candidates = candidates.model_copy(
        update={
            "claims": (
                candidates.claims[0].model_copy(
                    update={
                        "verification_mode": "exact_excerpt",
                    }
                ),
            ),
        }
    )

    class _ExactStrategy:
        def propose_goal(self, request, requirement_id, *, budget):
            return exact_candidates

    exact_completion = _Completion()
    exact_batch = analyze_goal_documents(
        analysis_request,
        _ExactStrategy(),
        KnowledgeSemanticEntailmentVerifier(exact_completion),
    )
    assert exact_batch.entries[0].verified_claims[0].verification_reason_code == (
        "ANALYSIS_EXACT_EXCERPT_VERIFIED"
    )
    assert exact_completion.requests == []
    with pytest.raises(ValueError, match="GOAL_ANALYSIS_HANDOFF_NOT_READY"):
        build_goal_analysis_request(
            handoff.route,
            handoff.grant,
            limited_status,
            view,
            analysis_request.budget,
            handoff_at=NOW + timedelta(seconds=4),
        )
    with pytest.raises(ValueError, match="Goal Analysis request lineage mismatch"):
        type(analysis_request).model_validate(
            analysis_request.model_copy(
                update={
                    "grant_hash": "0" * 64,
                }
            ).model_dump(mode="json")
        )
    swapped = status.entries[0].model_copy(
        update={
            "evidence_ids": tuple(reversed(status.entries[0].evidence_ids)),
        }
    )
    wrong_status = GoalEvidenceStatusBatchV1.build(
        **{
            **status.model_dump(exclude={"schema_version", "content_hash", "entries"}),
            "entries": (swapped,),
        }
    )
    with pytest.raises(ValueError, match="Goal Analysis Evidence scope mismatch"):
        build_goal_analysis_request(
            handoff.route,
            handoff.grant,
            wrong_status,
            view,
            analysis_request.budget,
            handoff_at=NOW + timedelta(seconds=4),
        )
    with pytest.raises(ValueError, match="GOAL_ANALYSIS_HANDOFF_NOT_READY"):
        build_goal_analysis_request(
            handoff.route,
            handoff.grant,
            status,
            view,
            analysis_request.budget,
            handoff_at=handoff.grant.expires_at,
        )
    with pytest.raises(EvidenceIngressError, match="GOAL_EVIDENCE_GOVERNANCE_MISMATCH"):
        assembler.build_goal_document_evidence_view(
            processing,
            known_admission,
            known_proof,
            handoff.route,
            known_governance.model_copy(update={"retained_evidence_ids": ()}),
            handoff.grant,
            built_at=NOW + timedelta(seconds=3),
        )
    with pytest.raises(ValueError, match="Goal Evidence view is not closed"):
        GoalDocumentEvidenceViewV1.model_validate(
            view.model_copy(update={"release_id": "wrong-release"}).model_dump(mode="json")
        )
    bad_citation = view.items[0].model_copy(
        update={
            "citation": view.items[0].citation.model_copy(update={"file_id": "other-document"}),
        }
    )
    with pytest.raises(ValueError, match="Goal Evidence document citation or source mismatch"):
        GoalDocumentEvidenceViewV1.model_validate(
            view.model_copy(
                update={
                    "items": (bad_citation, *view.items[1:]),
                }
            ).model_dump(mode="json")
        )
    with pytest.raises(EvidenceIngressError, match="GOAL_EVIDENCE_VIEW_AUTHORIZATION_INVALID"):
        assembler.build_goal_document_evidence_view(
            processing,
            known_admission,
            known_proof,
            handoff.route,
            known_governance,
            handoff.grant,
            built_at=handoff.grant.expires_at,
        )
    changed = proof.items[0].model_copy(
        update={
            "observed_subject_refs": ("subject-2",),
        }
    )
    forged = GoalDocumentAdmissionContextV2.build(
        **{
            **proof.model_dump(exclude={"content_hash", "items"}),
            "runtime_ref": proof.runtime_ref,
            "subject_bindings": proof.subject_bindings,
            "items": (changed, *proof.items[1:]),
        }
    )
    with pytest.raises(ValueError, match="GOAL_ADMISSION_CONTEXT_PROOF_MISMATCH"):
        assembler.ingest_goal_documents(
            batch,
            compilation=compilation,
            grant=handoff.grant,
            scopes=bound.knowledge_scopes,
            assessed_at=NOW + timedelta(seconds=2),
            admission_context=forged,
            route=handoff.route,
        )


def test_goal_analysis_budget_is_disjoint_and_fails_before_partial_reservation():
    ceiling = AnalysisBudget(
        max_claims=8,
        max_comparison_cells=9,
        max_output_tokens=1024,
        max_duration_ms=5000,
    )
    slices = split_goal_analysis_budget(ceiling, 3)
    assert sum(item.max_claims for item in slices) == ceiling.max_claims
    assert sum(item.max_output_tokens for item in slices) == ceiling.max_output_tokens
    assert sum(item.max_duration_ms for item in slices) == ceiling.max_duration_ms
    with pytest.raises(ValueError, match="GOAL_ANALYSIS_REQUEST_BUDGET_INSUFFICIENT"):
        split_goal_analysis_budget(
            ceiling.model_copy(update={"max_output_tokens": 512}),
            3,
        )


@pytest.mark.anyio
async def test_independent_partial_failure_only_publishes_covered_goal(tmp_path, monkeypatch):
    from app.tests import test_multi_goal_route_entry_v1 as route_fixture
    from app.tests import test_multi_goal_runtime_handoff as runtime_fixture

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
    handoff, runtime, _, tool = _handoff_runtime(tmp_path)
    outcome = await runtime.execute_goal_handoff(handoff, max_calls=2, max_elapsed_ms=20_000)
    original = outcome.admission_context
    assert type(original) is GoalDocumentAdmissionContextV1
    first, second = outcome.batch.results
    failed = GoalToolResultV1.build(
        **{
            **first.model_dump(exclude={"schema_version", "content_hash"}),
            "status": "failed",
            "typed_payload": None,
            "source_versions": {},
            "error_code": "SIMULATED_TOOL_FAILURE",
        }
    )
    batch = GoalExecutionBatchV1.build(
        **{
            **outcome.batch.model_dump(
                exclude={"schema_version", "content_hash", "disposition", "results"}
            ),
            "results": (failed, second),
        }
    )
    proof = build_goal_document_admission_context(
        handoff=handoff,
        compilation=outcome.compilation,
        batch=batch,
        scopes=outcome.knowledge_scopes,
        receipts={second.node_id: original.items[1].membership_receipt},
        assessed_at=NOW + timedelta(seconds=2),
        classification="confidential",
        connector_id=tool.connector_id,
        connector_version=tool.connector_version,
    )
    assert type(proof) is GoalDocumentAdmissionContextV1
    known_proof = GoalDocumentAdmissionContextV1.build(
        **{
            **proof.model_dump(exclude={"content_hash", "items"}),
            "runtime_ref": proof.runtime_ref,
            "items": tuple(
                item.model_copy(
                    update={
                        "freshness": Freshness(status="known", data_as_of=NOW),
                    }
                )
                for item in proof.items
            ),
        }
    )
    assembler = EvidenceAssembler(default_normalizer_registry())
    processing = assembler.ingest_goal_documents(
        batch,
        compilation=outcome.compilation,
        grant=handoff.grant,
        scopes=outcome.knowledge_scopes,
        assessed_at=NOW + timedelta(seconds=2),
        admission_context=known_proof,
        route=handoff.route,
    )
    admission = EvidenceAdmissionGate(
        default_admission_policy(
            policy_snapshot_version=known_proof.runtime_ref.policy_snapshot_version,
        )
    ).admit_goal_documents(
        processing,
        admission_context=known_proof,
        batch=batch,
        grant=handoff.grant,
        route=handoff.route,
        scopes=outcome.knowledge_scopes,
        assessed_at=NOW + timedelta(seconds=2),
    )
    governance = assembler.assemble_goal_governance(
        processing,
        admission,
        known_proof,
        handoff.route,
    )
    eligible = (second.goal_id,)
    assert governance.sufficiency == "refused"
    assert {item.requirement_id: item.status for item in governance.requirement_coverage} == {
        first.requirement_id: "missing",
        second.requirement_id: "covered",
    }
    with pytest.raises(EvidenceIngressError, match="GOAL_EVIDENCE_INSUFFICIENT"):
        assembler.build_goal_document_evidence_view(
            processing,
            admission,
            known_proof,
            handoff.route,
            governance,
            handoff.grant,
            built_at=NOW + timedelta(seconds=3),
        )
    view = assembler.build_goal_document_partial_evidence_view(
        processing,
        admission,
        known_proof,
        handoff.route,
        governance,
        handoff.grant,
        batch,
        outcome.knowledge_scopes,
        eligible_goal_ids=eligible,
        built_at=NOW + timedelta(seconds=3),
    )
    assert type(view) is GoalDocumentEvidenceViewV2
    assert view.eligible_goal_ids == eligible
    assert {item.goal_id for item in view.items} == set(eligible)
    assert GoalDocumentEvidenceViewV2.model_validate(view.model_dump(mode="json")) == view
    with pytest.raises(ValueError):
        GoalDocumentEvidenceViewV1.model_validate(view.model_dump(mode="json"))
    status = build_goal_evidence_status_batch(
        handoff.route,
        outcome.compilation,
        batch,
        handoff.grant,
        assessed_at=NOW + timedelta(seconds=3),
        processing=processing,
        admission=admission,
        admission_context=known_proof,
        governance=governance,
        view=view,
        scopes=outcome.knowledge_scopes,
    )
    assert status.outcome == "not_ready"
    assert [(item.outcome, item.citation_ids) for item in status.entries] == [
        ("failed", ()),
        ("ready", (view.items[0].citation.citation_id,)),
    ]
    budget = AnalysisBudget(
        max_claims=8, max_comparison_cells=1, max_output_tokens=1024, max_duration_ms=5000
    )
    with pytest.raises(ValueError):
        build_goal_analysis_request(
            handoff.route,
            handoff.grant,
            status,
            view,
            budget,
            handoff_at=NOW + timedelta(seconds=4),
        )
    request = build_goal_analysis_request_v2(
        handoff.route,
        handoff.grant,
        status,
        view,
        budget,
        handoff_at=NOW + timedelta(seconds=4),
    )
    assert GoalAnalysisRequestV2.model_validate(request.model_dump(mode="json")) == request
    assert tuple(item.goal.goal_id for item in request.ready_entries) == eligible
    assert tuple(item.goal_id for item in request.terminal_goals) == (first.goal_id,)
    assert (
        request.ready_entries[0].directive.resolved_query == handoff.route.goals[1].standalone_query
    )

    class _Completion:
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
                },
                ensure_ascii=False,
            )

    candidates = KnowledgeQuestionAnswerStrategy(_Completion()).propose_goal(
        request,
        second.requirement_id,
        budget=budget,
    )
    assert candidates.outcome == "ready"

    class _Strategy:
        calls = []

        def propose_goal(self, request, requirement_id, *, budget):
            self.calls.append(requirement_id)
            return candidates

    class _Verifier:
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

    strategy = _Strategy()
    analyzed = analyze_goal_documents(request, strategy, _Verifier())
    assert strategy.calls == [second.requirement_id]
    assert analyzed.outcome == "partial"
    assert [
        (item.outcome, item.allocated_budget is None, item.evidence_ids)
        for item in analyzed.entries
    ] == [
        ("failed", True, ()),
        ("verified", False, status.entries[1].evidence_ids),
    ]
    assert analyzed.entries[0].verified_claims == ()
    assert (
        analyzed.entries[1].verified_claims[0].evidence_refs[0].evidence_id
        == view.items[0].evidence_id
    )
    assert analyzed.analysis_request_hash == request.content_hash
    delivery_request = build_goal_delivery_request_v2(
        request,
        analyzed,
        handoff.grant,
        requested_at=NOW + timedelta(seconds=5),
    )
    delivery = project_goal_delivery(delivery_request)
    assert delivery.outcome == "partial"
    assert [item.outcome for item in delivery.entries] == ["failed", "ready"]
    assert delivery.entries[0].claims == ()
    assert len(delivery.citation_catalog) == 1
    assert delivery.entries[1].claims[0].citation_ids == (view.items[0].citation.citation_id,)
    with pytest.raises(ValueError):
        build_goal_delivery_request(
            request,
            analyzed,
            handoff.grant,
            requested_at=NOW + timedelta(seconds=5),
        )
    with pytest.raises(ValueError):
        GoalAnalysisRequestV2.model_validate(
            request.model_copy(
                update={
                    "terminal_goals": (handoff.route.goals[1],),
                }
            ).model_dump(mode="json")
        )
    with pytest.raises(EvidenceIngressError, match="GOAL_PARTIAL_EVIDENCE_SCOPE_NOT_READY"):
        assembler.build_goal_document_partial_evidence_view(
            processing,
            admission,
            known_proof,
            handoff.route,
            governance,
            handoff.grant,
            batch,
            outcome.knowledge_scopes,
            eligible_goal_ids=(first.goal_id,),
            built_at=NOW + timedelta(seconds=3),
        )
    unknown_admission = EvidenceAdmissionGate(
        default_admission_policy(
            policy_snapshot_version=proof.runtime_ref.policy_snapshot_version,
        )
    ).admit_goal_documents(
        processing,
        admission_context=proof,
        batch=batch,
        grant=handoff.grant,
        route=handoff.route,
        scopes=outcome.knowledge_scopes,
        assessed_at=NOW + timedelta(seconds=2),
    )
    unknown_governance = assembler.assemble_goal_governance(
        processing,
        unknown_admission,
        proof,
        handoff.route,
    )
    with pytest.raises(EvidenceIngressError, match="GOAL_PARTIAL_EVIDENCE_SCOPE_NOT_READY"):
        assembler.build_goal_document_partial_evidence_view(
            processing,
            unknown_admission,
            proof,
            handoff.route,
            unknown_governance,
            handoff.grant,
            batch,
            outcome.knowledge_scopes,
            eligible_goal_ids=eligible,
            built_at=NOW + timedelta(seconds=3),
        )


@pytest.mark.anyio
async def test_goal_document_proof_is_sealed_and_checked_at_evidence_ingress(tmp_path, monkeypatch):
    from app.tests import test_multi_goal_route_entry_v1 as route_fixture
    from app.tests import test_multi_goal_runtime_handoff as runtime_fixture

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
    handoff, runtime, _, _ = _handoff_runtime(tmp_path)
    outcome = await runtime.execute_goal_handoff(handoff, max_calls=2, max_elapsed_ms=20_000)
    proof = outcome.admission_context
    assert proof is not None and len(proof.items) == 2
    assert {item.goal_id for item in proof.items} == {
        item.goal_id for item in outcome.batch.results
    }
    assert all(item.freshness.status == "unknown" for item in proof.items)
    assert all(not item.observed_subject_refs for item in proof.items)
    assert all(item.exact_document_binding is not None for item in proof.items)
    assert all(
        item.exact_document_binding.document_id == item.provenance.document_id
        for item in proof.items
    )
    assert all(
        item.policy_proof.authorized_source_ids
        == next(
            scope.node_scope.goal_grant.authorized_source_ids
            for scope in outcome.knowledge_scopes
            if scope.node_scope.node_id == item.node_id
        )
        for item in proof.items
    )
    assert "governed excerpt" not in proof.model_dump_json()

    assembler = EvidenceAssembler(default_normalizer_registry())
    kwargs = dict(
        compilation=outcome.compilation,
        grant=handoff.grant,
        scopes=outcome.knowledge_scopes,
        assessed_at=NOW + timedelta(seconds=2),
        route=handoff.route,
    )
    processing = assembler.ingest_goal_documents(outcome.batch, admission_context=proof, **kwargs)
    assert len(processing.candidates) == 2
    gate = EvidenceAdmissionGate(
        default_admission_policy(
            policy_snapshot_version=proof.runtime_ref.policy_snapshot_version,
        )
    )
    admitted = gate.admit_goal_documents(
        processing,
        admission_context=proof,
        batch=outcome.batch,
        grant=handoff.grant,
        route=handoff.route,
        scopes=outcome.knowledge_scopes,
        assessed_at=NOW + timedelta(seconds=2),
    )
    assert admitted.admitted_candidate_ids == tuple(
        item.candidate_id for item in processing.candidates
    )
    assert all(item.outcome == "accepted_with_limitation" for item in admitted.decisions)
    assert all("FRESHNESS_UNKNOWN_NOT_COVERED" in item.reason_codes for item in admitted.decisions)
    assert len({item.goal_id for item in admitted.decisions}) == 2
    governed = assembler.assemble_goal_governance(processing, admitted, proof, handoff.route)
    assert len(governed.admitted_evidence) == len(governed.retained_evidence_ids) == 2
    assert governed.duplicate_groups == () and governed.conflicts == ()
    assert governed.sufficiency == "refused"
    assert len(governed.unresolved_requirement_ids) == 2
    assert all(item.status != "covered" for item in governed.requirement_coverage)
    by_requirement = {item.requirement_id: item for item in governed.requirement_coverage}
    for goal in handoff.route.goals:
        if goal.subjects:
            assert by_requirement[goal.requirement_id].matching_item_ids == ()
    with pytest.raises(ValueError, match="GOAL_GOVERNANCE_INPUT_MISMATCH"):
        forged_admission = type(admitted).build(
            **{
                **admitted.model_dump(exclude={"content_hash", "context_hash"}),
                "decisions": admitted.decisions,
                "context_hash": "0" * 64,
            }
        )
        assembler.assemble_goal_governance(processing, forged_admission, proof, handoff.route)
    with pytest.raises(ValueError, match="GOAL_GOVERNANCE_INPUT_MISMATCH"):
        wrong_route = handoff.route.model_copy(
            update={
                "request_ref": handoff.route.request_ref.model_copy(
                    update={
                        "request_id": "other-request",
                        "trace_id": "other-request",
                    }
                ),
            }
        )
        assembler.assemble_goal_governance(processing, admitted, proof, wrong_route)
    with pytest.raises(ValueError, match="GOAL_ADMISSION_ROUTE_PROOF_MISMATCH"):
        assembler.ingest_goal_documents(
            outcome.batch, admission_context=proof, **{**kwargs, "route": wrong_route}
        )
    with pytest.raises(ValueError, match="GOAL_GOVERNANCE_INPUT_MISMATCH"):
        changed_goal = handoff.route.goals[0].model_copy(update={"objective": "altered objective"})
        changed_route = handoff.route.model_copy(
            update={
                "goals": (changed_goal, *handoff.route.goals[1:]),
            }
        )
        assembler.assemble_goal_governance(processing, admitted, proof, changed_route)
    mismatch = EvidenceAdmissionGate(
        default_admission_policy(policy_snapshot_version="other-policy")
    )
    rejected = mismatch.admit_goal_documents(
        processing,
        admission_context=proof,
        batch=outcome.batch,
        grant=handoff.grant,
        route=handoff.route,
        scopes=outcome.knowledge_scopes,
        assessed_at=NOW + timedelta(seconds=2),
    )
    assert rejected.admitted_candidate_ids == ()
    assert all(
        "EVIDENCE_POLICY_SNAPSHOT_MISMATCH" in item.reason_codes for item in rejected.decisions
    )
    rejected_governance = assembler.assemble_goal_governance(
        processing, rejected, proof, handoff.route
    )
    assert rejected_governance.admitted_evidence == ()
    assert rejected_governance.retained_evidence_ids == ()
    assert rejected_governance.sufficiency == "refused"
    assert all(item.status != "covered" for item in rejected_governance.requirement_coverage)
    with pytest.raises(ValueError, match="GOAL_ADMISSION_AUTHORIZATION_EXPIRED"):
        gate.admit_goal_documents(
            processing,
            admission_context=proof,
            batch=outcome.batch,
            grant=handoff.grant,
            route=handoff.route,
            scopes=outcome.knowledge_scopes,
            assessed_at=handoff.grant.expires_at,
        )
    with pytest.raises(ValueError, match="Goal admission context hash mismatch"):
        assembler.ingest_goal_documents(
            outcome.batch,
            admission_context=proof.model_copy(
                update={
                    "content_hash": "0" * 64,
                }
            ),
            **kwargs,
        )
    with pytest.raises(ValueError, match="GOAL_ADMISSION_CONTEXT_PROOF_MISMATCH"):
        wrong = proof.items[0].model_copy(
            update={
                "policy_proof": proof.items[0].policy_proof.model_copy(
                    update={
                        "authorized_source_ids": ("another-source",),
                    }
                ),
            }
        )
        assembler.ingest_goal_documents(
            outcome.batch,
            admission_context=type(proof).build(
                **{
                    **proof.model_dump(exclude={"content_hash", "items"}),
                    "runtime_ref": proof.runtime_ref,
                    "items": (wrong, *proof.items[1:]),
                }
            ),
            **kwargs,
        )
    with pytest.raises(ValueError, match="GOAL_ADMISSION_CONTEXT_PROOF_MISMATCH"):
        first = proof.items[0]
        forged = first.model_copy(
            update={
                "membership_receipt": first.membership_receipt.model_copy(
                    update={
                        "lineages_hash": "0" * 64,
                    }
                ),
            }
        )
        assembler.ingest_goal_documents(
            outcome.batch,
            admission_context=type(proof).build(
                **{
                    **proof.model_dump(exclude={"content_hash", "items"}),
                    "runtime_ref": proof.runtime_ref,
                    "items": (forged, *proof.items[1:]),
                }
            ),
            **kwargs,
        )
    with pytest.raises(ValueError, match="GOAL_ADMISSION_CONTEXT_PROOF_MISMATCH"):
        first = proof.items[0]
        forged = first.model_copy(
            update={
                "exact_document_binding": first.exact_document_binding.model_copy(
                    update={
                        "revision_id": "other-revision",
                    }
                ),
            }
        )
        assembler.ingest_goal_documents(
            outcome.batch,
            admission_context=type(proof).build(
                **{
                    **proof.model_dump(exclude={"content_hash", "items"}),
                    "runtime_ref": proof.runtime_ref,
                    "items": (forged, *proof.items[1:]),
                }
            ),
            **kwargs,
        )


def test_only_exact_selected_document_title_can_be_observed(tmp_path):
    handoff, _, _, _ = _handoff_runtime(tmp_path)
    selected = handoff.document_decision.document_bindings[0]
    goal = next(item for item in handoff.route.goals if item.goal_id == selected.goal_id)
    title = "差旅制度.pdf"
    assert hashlib.sha256(title.encode("utf-8")).hexdigest() == selected.binding.matched_name_sha256
    with_subjects = goal.model_copy(
        update={
            "subjects": (
                GoalSubjectRefV1(subject_id="document-subject", display_label=title),
                GoalSubjectRefV1(subject_id="company-subject", display_label="东华能源"),
            )
        }
    )
    assert exact_document_subject_refs(with_subjects, selected.binding) == ("document-subject",)
    assert exact_document_subject_refs(with_subjects, None) == ()
    duplicate_title = with_subjects.model_copy(
        update={
            "subjects": (
                *with_subjects.subjects,
                GoalSubjectRefV1(subject_id="second-document-subject", display_label=title),
            )
        }
    )
    assert exact_document_subject_refs(duplicate_title, selected.binding) == ()


@pytest.mark.anyio
async def test_exact_selected_document_subject_reaches_limited_coverage(tmp_path, monkeypatch):
    from app.tests import test_multi_goal_route_entry_v1 as route_fixture
    from app.tests import test_multi_goal_runtime_handoff as runtime_fixture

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
    handoff, runtime, _, _ = _handoff_runtime(tmp_path, document_subjects=True)
    outcome = await runtime.execute_goal_handoff(handoff, max_calls=2, max_elapsed_ms=20_000)
    proof = outcome.admission_context
    assert proof is not None
    selected = next(item for item in proof.items if item.provenance.document_id == "doc-a")
    assert selected.observed_subject_refs == ("selected-document",)
    assert selected.freshness.status == "unknown"
    assembler = EvidenceAssembler(default_normalizer_registry())
    processing = assembler.ingest_goal_documents(
        outcome.batch,
        admission_context=proof,
        compilation=outcome.compilation,
        grant=handoff.grant,
        scopes=outcome.knowledge_scopes,
        assessed_at=NOW + timedelta(seconds=2),
        route=handoff.route,
    )
    admission = EvidenceAdmissionGate(
        default_admission_policy(
            policy_snapshot_version=proof.runtime_ref.policy_snapshot_version,
        )
    ).admit_goal_documents(
        processing,
        admission_context=proof,
        batch=outcome.batch,
        grant=handoff.grant,
        route=handoff.route,
        scopes=outcome.knowledge_scopes,
        assessed_at=NOW + timedelta(seconds=2),
    )
    governed = assembler.assemble_goal_governance(processing, admission, proof, handoff.route)
    coverage = next(
        item
        for item in governed.requirement_coverage
        if item.requirement_id == selected.requirement_id
    )
    assert len(coverage.matching_item_ids) == 1
    assert coverage.status == "limited"
    assert governed.sufficiency == "refused"


@pytest.mark.anyio
async def test_eight_and_ten_goal_governance_keeps_requirements_isolated(tmp_path, monkeypatch):
    """Synthetic fan-out of a real admitted proof; no extra tool or business claim."""
    from app.tests import test_multi_goal_route_entry_v1 as route_fixture
    from app.tests import test_multi_goal_runtime_handoff as runtime_fixture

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
    handoff, runtime, _, _ = _handoff_runtime(tmp_path)
    outcome = await runtime.execute_goal_handoff(handoff, max_calls=2, max_elapsed_ms=20_000)
    proof = outcome.admission_context
    assert proof is not None
    assembler = EvidenceAssembler(default_normalizer_registry())
    processing = assembler.ingest_goal_documents(
        outcome.batch,
        admission_context=proof,
        compilation=outcome.compilation,
        grant=handoff.grant,
        scopes=outcome.knowledge_scopes,
        assessed_at=NOW + timedelta(seconds=2),
        route=handoff.route,
    )
    gate = EvidenceAdmissionGate(
        default_admission_policy(
            policy_snapshot_version=proof.runtime_ref.policy_snapshot_version,
        )
    )
    admitted = gate.admit_goal_documents(
        processing,
        admission_context=proof,
        batch=outcome.batch,
        grant=handoff.grant,
        route=handoff.route,
        scopes=outcome.knowledge_scopes,
        assessed_at=NOW + timedelta(seconds=2),
    )
    base_goal, base_candidate = handoff.route.goals[0], processing.candidates[0]
    base_proof, base_decision = proof.items[0], admitted.decisions[0]
    for count in (8, 10):
        goals, candidates, proofs, decisions, node_ids = [], [], [], [], []
        for ordinal in range(1, count + 1):
            goal_id, requirement_id = f"goal-{ordinal}", f"requirement-{ordinal}"
            node_id, candidate_id = f"node-{ordinal}", f"candidate-{ordinal}"
            requirements = tuple(
                item.model_copy(update={"requirement_id": requirement_id})
                for item in base_goal.evidence_requirements
            )
            goals.append(
                base_goal.model_copy(
                    update={
                        "goal_id": goal_id,
                        "requirement_id": requirement_id,
                        "ordinal": ordinal,
                        "depends_on_goal_ids": (),
                        "evidence_requirements": requirements,
                    }
                )
            )
            candidate = base_candidate.model_copy(
                update={
                    "candidate_id": candidate_id,
                    "goal_id": goal_id,
                    "requirement_id": requirement_id,
                    "node_id": node_id,
                }
            )
            item = base_proof.model_copy(
                update={
                    "candidate_id": candidate_id,
                    "goal_id": goal_id,
                    "requirement_id": requirement_id,
                    "node_id": node_id,
                    "requirement_binding": base_proof.requirement_binding.model_copy(
                        update={
                            "requirement_id": requirement_id,
                        }
                    ),
                }
            )
            decision = base_decision.model_copy(
                update={
                    "candidate_id": candidate_id,
                    "goal_id": goal_id,
                    "requirement_id": requirement_id,
                    "node_id": node_id,
                    "candidate_hash": canonical_sha256(
                        {
                            "candidate": candidate.model_dump(mode="json"),
                            "proof": item.model_dump(mode="json"),
                        }
                    ),
                    "provenance_assessment": base_decision.provenance_assessment.model_copy(
                        update={
                            "candidate_id": candidate_id,
                        }
                    ),
                    "freshness_assessment": base_decision.freshness_assessment.model_copy(
                        update={
                            "candidate_id": candidate_id,
                        }
                    ),
                    "outcome": "rejected" if ordinal == count else base_decision.outcome,
                }
            )
            candidates.append(candidate)
            proofs.append(item)
            decisions.append(decision)
            node_ids.append(node_id)
        route = type(handoff.route).model_validate(
            handoff.route.model_copy(
                update={
                    "goals": tuple(goals),
                    "unmapped_requirements": (),
                }
            ).model_dump(mode="json")
        )
        fanout = type(processing).model_validate(
            processing.model_copy(
                update={
                    "candidates": tuple(candidates),
                    "normalized_node_ids": tuple(node_ids),
                    "empty_node_ids": (),
                    "non_candidate_node_ids": (),
                }
            ).model_dump(mode="json")
        )
        context = type(proof).build(
            **{
                **proof.model_dump(exclude={"content_hash", "items", "runtime_ref"}),
                "runtime_ref": proof.runtime_ref,
                "items": tuple(proofs),
            }
        )
        result = type(admitted).build(
            processing_hash=fanout.result_hash,
            context_hash=context.content_hash,
            route_hash=canonical_sha256(route),
            decisions=tuple(decisions),
            admitted_candidate_ids=tuple(
                item.candidate_id for item in decisions if item.outcome != "rejected"
            ),
        )
        governed = assembler.assemble_goal_governance(fanout, result, context, route)
        assert len(governed.requirement_coverage) == count
        assert len(governed.admitted_evidence) == len(governed.retained_evidence_ids) == count - 1
        assert len({item.goal_id for item in governed.admitted_evidence}) == count - 1
        assert governed.duplicate_groups == () and governed.conflicts == ()
        assert governed.sufficiency == "refused"
        assert len(governed.unresolved_requirement_ids) == count
        assert governed.requirement_coverage[-1].requirement_id == f"requirement-{count}"
        assert governed.requirement_coverage[-1].matching_item_ids == ()
        assert all(item.status != "covered" for item in governed.requirement_coverage)
