from __future__ import annotations

import json
from datetime import timedelta

import pytest

from app.application.analysis.attachment_targeted_analysis import (
    AttachmentTargetedAnalysisCoordinator,
)
from app.application.analysis.analysis_handoff_service import AnalysisHandoffServiceV2
from app.application.analysis.attachment_targeted_analysis_strategy import (
    AttachmentTargetedAnalysisStrategy,
)
from app.application.analysis.attachment_semantic_entailment_verifier import (
    AttachmentSemanticEntailmentVerifier,
)
from app.application.analysis.claim_verifier_v2 import ClaimVerifierV2
from app.application.evidence.evidence_assembler import EvidenceAssembler
from app.domain.agent_run.analysis import AnalysisBudget
from app.domain.agent_run.analysis_handoff import AnalysisHandoffRequestV2
from app.domain.agent_run.analysis_strategy_ports import SemanticEntailmentVerifierPort
from app.domain.agent_run.analysis_verification import SemanticVerificationDecisionV1
from app.domain.agent_run.evidence import EvidenceRequirementSpec
from app.domain.agent_run.execution_result import (
    AttachmentRetrievedChunkFactV1,
    AttachmentTargetedRetrievalPayloadV1,
    Freshness,
    SourceProvenance,
)
from app.domain.agent_run.sufficiency import EvidenceSufficiencyJudge, SufficiencyEvaluationContext
from app.domain.evidence.decisions import default_admission_policy
from app.domain.evidence.ingestion import EvidenceAdmissionGate
from app.domain.evidence.normalizers import default_normalizer_registry
from app.domain.query_routing.analysis_directive import AnalysisDirective, AnalysisDirectiveDecision
from app.tests._evidence_ingress_fixtures import NOW, batch, ingress_context, result
from app.tests.test_analysis_contract_v1 import _bundle_ref

ATTACHMENT_A = "att_aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
ATTACHMENT_B = "att_bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb"


class _Completion:
    provider_id = "targeted-answer-test"
    provider_version = "v1"

    def __init__(self, response: dict[str, object]) -> None:
        self._response = response
        self.requests = []

    def complete(self, request) -> str:
        self.requests.append(request)
        if request.operation == "verification_reduce":
            from app.tests.test_attachment_semantic_entailment_verifier import checklist_response

            return checklist_response(json.dumps(self._response), request)
        return json.dumps(self._response)


class _SemanticVerifier:
    verifier_id = "targeted-answer-test-verifier"
    verifier_version = "v1"

    def __init__(self) -> None:
        self.timeouts: list[int | None] = []

    def verify(
        self,
        claim,
        evidence,
        *,
        timeout_ms: int | None = None,
    ) -> SemanticVerificationDecisionV1:
        assert evidence.items
        self.timeouts.append(timeout_ms)
        return SemanticVerificationDecisionV1(
            outcome="supported",
            evidence_ids=claim.evidence_ids,
            reason_code="TARGETED_ANSWER_SEMANTICALLY_SUPPORTED",
            verifier_id=self.verifier_id,
            verifier_version=self.verifier_version,
        )


def _payload() -> AttachmentTargetedRetrievalPayloadV1:
    return AttachmentTargetedRetrievalPayloadV1(
        excerpts=(
            AttachmentRetrievedChunkFactV1(
                chunk_id="att-a:chunk:8",
                segment_id="paragraph:8",
                attachment_ref=ATTACHMENT_A,
                file_name="contract.docx",
                text="第八条：违约责任由双方另行书面约定。",
                content_hash="a" * 64,
                source_content_hash="b" * 64,
                manifest_hash="c" * 64,
                manifest_schema_version="attachment-analysis-manifest.v1",
                chunk_manifest_hash="d" * 64,
                parser_name="python-docx",
                parser_version="1.1.2",
                chunker_version="attachment-structural-chunker.v1",
                chunk_target_tokens=2_000,
                token_estimate=12,
                page=8,
                heading_path=("合同条款", "违约责任"),
                source_span="paragraph:8",
                char_start=0,
                char_end=19,
                retrieval_rank=1,
                match_kind="exact_locator",
                fused_score=1.0,
                retrieval_universe_hash="e" * 64,
                index_content_hash="f" * 64,
                protected_locator_match=True,
            ),
        ),
        retrieval_universe_hash="e" * 64,
        manifest_set_hash="b" * 64,
        attachment_refs=(ATTACHMENT_A, ATTACHMENT_B),
    )


def _envelope(*, no_hit: bool = False):
    payload = None if no_hit else _payload()
    envelope = result(
        payload=payload,
        tool_call_id="call-attachment-targeted",
        node_id="attachment-targeted",
        capability_id="attachment_targeted_retrieval.v1",
        source_kind="temporary_attachment",
        source_id="temporary-chat-attachment-store-v1",
        requirement_id="attachment-targeted",
        evidence_kind="temporary_attachment",
        subject_refs=(ATTACHMENT_A, ATTACHMENT_B),
        status="empty" if no_hit else "ok",
        freshness=Freshness(
            status="not_applicable",
            reason_code="ATTACHMENT_CONTENT_FRESHNESS_NOT_APPLICABLE",
        ),
    )
    if no_hit:
        return envelope
    provenance = tuple(
        SourceProvenance(
            source_kind="temporary_attachment",
            source_id="temporary-chat-attachment-store-v1",
            source_version=version,
            release_id=envelope.runtime_ref.release_id,
            index_version=("f" * 64 if index else None),
            connector_id="test-contract-adapter",
            connector_version="v1",
            data_profile_id=envelope.runtime_ref.runtime_data_profile_id,
            data_profile_version=envelope.runtime_ref.runtime_data_profile_version,
            retrieved_at=NOW,
        )
        for version, index in (
            ("b" * 64, False),
            ("e" * 64, False),
            ("attachment-targeted-retrieval-policy.v1", False),
            ("temporary-chat-attachment-store-v1-v1", True),
        )
    )
    return envelope.model_copy(update={"provenance": provenance})


def _request(*, no_hit: bool = False) -> AnalysisHandoffRequestV2:
    envelope = _envelope(no_hit=no_hit)
    execution = batch(envelope)
    assembler = EvidenceAssembler(default_normalizer_registry())
    processing = assembler.ingest(execution, ingress_context(execution))
    admitted = EvidenceAdmissionGate(
        default_admission_policy(
            policy_snapshot_version=processing.runtime_ref.policy_snapshot_version
        )
    ).admit(processing, assessed_at=NOW)
    requirement = EvidenceRequirementSpec(
        requirement_id="attachment-targeted",
        evidence_kind="temporary_attachment",
        subject_refs=(ATTACHMENT_A, ATTACHMENT_B),
        minimum_distinct_items=1,
    )
    evidence = assembler.assemble_bundle(admitted, (requirement,), built_at=NOW)
    decision = EvidenceSufficiencyJudge().judge(
        evidence,
        SufficiencyEvaluationContext(
            expected_bundle_ref=_bundle_ref(evidence),
            request_ref=evidence.request_ref,
            plan_ref=evidence.plan_ref,
            scope_grant_ref=evidence.scope_grant_ref,
            runtime_ref=evidence.runtime_ref,
            assessed_at=NOW + timedelta(seconds=1),
            delta_attempts_used=0,
            remaining_calls=0,
            remaining_elapsed_ms=0,
        ),
    )
    directive = AnalysisDirective(
        directive_id="analysis-directive-attachment-targeted",
        analysis_kind="grounded_answer",
        resolved_query="第八条如何规定？",
        goal_refs=("goal-targeted-instance",),
        subject_refs=(ATTACHMENT_A, ATTACHMENT_B),
        requested_output_shapes=("answer",),
    )
    directive_decision = AnalysisDirectiveDecision(
        decision_id="analysis-directive-decision-attachment-targeted",
        route_plan_id=evidence.plan_ref.route_plan_id,
        route_plan_revision=evidence.plan_ref.route_plan_revision,
        outcome="ready",
        directive_ref=directive.to_ref(),
        reason_codes=("ANALYSIS_DIRECTIVE_ROUTING_READY",),
    )
    return AnalysisHandoffRequestV2.create(
        handoff_request_id="analysis-handoff-request-attachment-targeted",
        idempotency_key="attachment-targeted-analysis:req-1",
        evidence=evidence,
        sufficiency_decision=decision,
        directive_decision=directive_decision,
        directive=directive,
        budget=AnalysisBudget(
            max_claims=8,
            max_comparison_cells=1,
            max_output_tokens=8_192,
            max_duration_ms=15_000,
        ),
        limitations=decision.reason_codes if decision.outcome == "stop_with_limitations" else (),
        handoff_at=NOW + timedelta(seconds=2),
    )


def test_targeted_analysis_closes_requested_universe_but_claims_only_actual_hit_subset() -> None:
    request = _request()

    outcome = AttachmentTargetedAnalysisCoordinator().analyze(
        request,
        produced_at=NOW + timedelta(seconds=3),
    )

    assert outcome.outcome == "verified"
    assert outcome.artifact is not None
    assert outcome.analysis_output is outcome.artifact.analysis_output
    assert outcome.artifact.requested_attachment_refs == (ATTACHMENT_A, ATTACHMENT_B)
    assert outcome.artifact.hit_attachment_refs == (ATTACHMENT_A,)
    assert outcome.artifact.retrieval_universe_hash == "e" * 64
    snapshot = outcome.artifact.snapshot_result.snapshot
    assert snapshot is not None
    assert len(snapshot.verified_claims) == 1
    claim = snapshot.verified_claims[0]
    assert claim.scope.subject_refs == (ATTACHMENT_A,)
    assert claim.evidence_refs
    assert tuple(item.evidence_id for item in snapshot.evidence_refs) == (
        claim.evidence_refs[0].evidence_id,
    )
    assert outcome.analysis_output.outcome == "deliverable_with_limitations"


def test_targeted_semantic_answer_is_strictly_bound_to_selected_evidence() -> None:
    request = _request()
    evidence_id = request.evidence.items[0].evidence_id
    completion = _Completion(
        {
            "claims": [
                {
                    "text": "第八条约定违约责任由双方另行书面约定。",
                    "evidence_ids": [evidence_id],
                }
            ]
        }
    )
    semantic_verifier = _SemanticVerifier()
    coordinator = AttachmentTargetedAnalysisCoordinator(
        strategy=AttachmentTargetedAnalysisStrategy(completion),
        verifier=ClaimVerifierV2(semantic_verifier=semantic_verifier),
    )

    outcome = coordinator.analyze(request, produced_at=NOW + timedelta(seconds=3))

    assert isinstance(semantic_verifier, SemanticEntailmentVerifierPort)
    assert outcome.outcome == "verified"
    assert completion.requests[0].operation == "targeted_answer"
    snapshot = outcome.artifact.snapshot_result.snapshot if outcome.artifact is not None else None
    assert snapshot is not None
    assert snapshot.verified_claims[0].text == "第八条约定违约责任由双方另行书面约定。"
    assert tuple(ref.evidence_id for ref in snapshot.verified_claims[0].evidence_refs) == (
        evidence_id,
    )


@pytest.mark.parametrize("supported", (True, False))
def test_targeted_answer_uses_real_attachment_verifier_and_preserves_refusal_reason(
    supported,
) -> None:
    request = _request()
    evidence_id = request.evidence.items[0].evidence_id
    answer = _Completion(
        {"claims": [{"text": "双方另行书面约定违约责任。", "evidence_ids": [evidence_id]}]}
    )
    check = _Completion(
        {"outcome": "supported" if supported else "unsupported", "evidence_scope": "supplied_group"}
    )
    outcome = AttachmentTargetedAnalysisCoordinator(
        strategy=AttachmentTargetedAnalysisStrategy(answer),
        verifier=ClaimVerifierV2(semantic_verifier=AttachmentSemanticEntailmentVerifier(check)),
    ).analyze(request, produced_at=NOW + timedelta(seconds=3))

    assert len(check.requests) == 1
    assert check.requests[0].operation == "verification_reduce"
    if supported:
        assert outcome.outcome == "verified"
        snapshot = outcome.artifact.snapshot_result.snapshot
        assert snapshot.verified_claims[0].scope.subject_refs == (ATTACHMENT_A,)
        assert snapshot.verified_claims[0].evidence_refs[0].evidence_id == evidence_id
    else:
        assert outcome.outcome == "refused"
        assert outcome.artifact is None
        assert "ATTACHMENT_SEMANTIC_NOT_ENTAILED" in outcome.reason_codes


@pytest.mark.parametrize("tamper", ("claim_source", "retrieval_universe", "foreign_evidence"))
def test_targeted_semantic_verifier_rejects_scope_drift_before_completion(tamper) -> None:
    analysis_input = AnalysisHandoffServiceV2().prepare(_request()).analysis_input
    assert analysis_input is not None
    evidence_id = analysis_input.evidence.items[0].evidence_id
    candidate = (
        AttachmentTargetedAnalysisStrategy(
            _Completion(
                {"claims": [{"text": "双方另行书面约定违约责任。", "evidence_ids": [evidence_id]}]}
            )
        )
        .propose(analysis_input)
        .claims[0]
    )
    evidence = analysis_input.evidence
    if tamper == "claim_source":
        candidate = candidate.model_copy(
            update={"scope": candidate.scope.model_copy(update={"subject_refs": (ATTACHMENT_B,)})}
        )
    elif tamper == "retrieval_universe":
        item = evidence.items[0]
        evidence = evidence.model_copy(
            update={
                "items": (
                    item.model_copy(
                        update={
                            "candidate": item.candidate.model_copy(
                                update={"subject_refs": (ATTACHMENT_A,)}
                            )
                        }
                    ),
                )
            }
        )
    else:
        candidate = candidate.model_copy(update={"evidence_ids": ("evidence-outside-bundle",)})
    completion = _Completion({"outcome": "supported", "evidence_ids": [evidence_id]})
    verdict = AttachmentSemanticEntailmentVerifier(completion).verify(candidate, evidence)
    assert verdict.outcome == "unsupported"
    assert verdict.reason_code == "ATTACHMENT_SEMANTIC_VERIFICATION_SCOPE_MISMATCH"
    assert not completion.requests


def test_targeted_analysis_uses_one_request_wide_deadline_for_semantic_verification() -> None:
    request = _request()
    evidence_id = request.evidence.items[0].evidence_id
    completion = _Completion(
        {
            "claims": [
                {
                    "text": "Deadline-bound answer.",
                    "evidence_ids": [evidence_id],
                }
            ]
        }
    )
    semantic_verifier = _SemanticVerifier()
    coordinator = AttachmentTargetedAnalysisCoordinator(
        strategy=AttachmentTargetedAnalysisStrategy(completion),
        verifier=ClaimVerifierV2(
            semantic_verifier=semantic_verifier,
            monotonic_clock_ns=lambda: 8_250_000_000,
        ),
        monotonic_clock_ns=lambda: 7_000_000_000,
    )

    outcome = coordinator.analyze(request, produced_at=NOW + timedelta(seconds=3))

    assert outcome.outcome == "verified"
    assert semantic_verifier.timeouts == [13_750]


@pytest.mark.parametrize("binding", ["directive", "plan"])
def test_targeted_handoff_rejects_changed_directive_or_foreign_plan(binding: str) -> None:
    request = _request()
    values = request.model_dump(exclude={"schema_version", "content_hash"})
    if binding == "directive":
        values["directive"] = request.directive.model_copy(update={"goal_refs": ("goal-foreign",)})
        expected = "Routing Directive ref"
    else:
        values["directive_decision"] = request.directive_decision.model_copy(
            update={"route_plan_id": "route-foreign"}
        )
        expected = "Evidence RoutePlan"
    with pytest.raises(ValueError, match=expected):
        AnalysisHandoffRequestV2.create(**values)


def test_targeted_no_hit_is_a_refusal_not_a_negative_document_fact() -> None:
    request = _request(no_hit=True)

    outcome = AttachmentTargetedAnalysisCoordinator().analyze(
        request,
        produced_at=NOW + timedelta(seconds=3),
    )

    assert request.evidence.items == ()
    assert outcome.outcome == "refused"
    assert outcome.artifact is None
    assert outcome.analysis_output is not None
    assert outcome.analysis_output.outcome == "refused"
    assert outcome.reason_codes == ("ATTACHMENT_TARGETED_RETRIEVAL_NO_HIT",)
    assert "不存在" not in " ".join(outcome.reason_codes)


@pytest.mark.parametrize(
    "update",
    (
        {"analysis_kind": "document_analysis"},
        {"goal_refs": ()},
        {"goal_refs": ("goal-targeted-instance", "goal-foreign")},
    ),
)
def test_targeted_analysis_rejects_wrong_kind_or_non_singleton_goal(
    update: dict[str, object],
) -> None:
    request = _request()
    directive = request.directive.model_copy(update=update)
    changed = AnalysisHandoffRequestV2.create(
        **request.model_dump(
            exclude={"schema_version", "content_hash", "directive_decision", "directive"}
        ),
        directive_decision=request.directive_decision.model_copy(
            update={"directive_ref": directive.to_ref()}
        ),
        directive=directive,
    )

    with pytest.raises(ValueError, match="targeted grounded-answer Goal"):
        AttachmentTargetedAnalysisCoordinator().analyze(
            changed,
            produced_at=NOW + timedelta(seconds=3),
        )
