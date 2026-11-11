from __future__ import annotations

import json
from datetime import timedelta

import pytest

from app.application.analysis.attachment_full_text_analysis import (
    AttachmentFullTextAnalysisCoordinator,
)
from app.application.analysis.attachment_semantic_analysis_strategy import (
    AttachmentSemanticAnalysisStrategy,
)
from app.application.analysis.attachment_semantic_entailment_verifier import (
    AttachmentSemanticEntailmentVerifier,
)
from app.application.analysis.claim_verifier_v2 import ClaimVerifierV2
from app.application.evidence.evidence_assembler import EvidenceAssembler
from app.domain.agent_run.analysis import AnalysisBudget
from app.domain.agent_run.analysis_candidates import (
    AnalysisBudgetUsageV1,
    AnalysisCandidateSetV1,
    AnalysisStrategyRefV1,
    CandidateClaimV1,
)
from app.domain.agent_run.analysis_handoff import AnalysisHandoffRequestV2
from app.domain.agent_run.analysis_strategy_ports import (
    AnalysisStrategyPort,
    SemanticEntailmentVerifierPort,
)
from app.domain.agent_run.analysis_verification import SemanticVerificationDecisionV1
from app.domain.agent_run.attachment_semantic_analysis_ports import (
    AttachmentSemanticCompletionRequest,
)
from app.domain.agent_run.claims import ClaimScopeV2
from app.domain.agent_run.evidence import EvidenceRequirementSpec
from app.domain.agent_run.execution_result import ArtifactRef, Freshness
from app.domain.agent_run.sufficiency import (
    EvidenceSufficiencyJudge,
    SufficiencyEvaluationContext,
)
from app.domain.evidence.decisions import default_admission_policy
from app.domain.evidence.ingestion import EvidenceAdmissionGate
from app.domain.evidence.normalizers import default_normalizer_registry
from app.domain.query_routing.analysis_directive import (
    AnalysisDirective,
    AnalysisDirectiveDecision,
)
from app.tests._evidence_ingress_fixtures import NOW, batch, ingress_context
from app.tests.test_analysis_contract_v1 import _bundle_ref
from app.tests.test_attachment_execution_evidence_contract import _payload, _result


def _request(
    *, partial: bool = False, status: str = "ok", payload=None
) -> AnalysisHandoffRequestV2:
    payload = _payload() if payload is None else payload
    if partial:
        payload = payload.model_copy(update={"total_chunks": 2, "unprocessed_chunks": 1})
    envelope = _result(payload, status=status)
    if status == "ok":
        base_provenance = envelope.provenance[0]
        envelope = envelope.model_copy(
            update={
                "provenance": (
                    base_provenance.model_copy(
                        update={
                            "source_version": payload.manifest_set_hash,
                            "snapshot_id": None,
                        }
                    ),
                    base_provenance.model_copy(
                        update={
                            "source_version": payload.excerpts[0].chunker_version,
                            "snapshot_id": None,
                        }
                    ),
                ),
                "freshness": Freshness(
                    status="not_applicable",
                    reason_code="ATTACHMENT_CONTENT_FRESHNESS_NOT_APPLICABLE",
                ),
            }
        )
    execution = batch(envelope)
    processing = EvidenceAssembler(default_normalizer_registry()).ingest(
        execution,
        ingress_context(execution),
    )
    admitted = EvidenceAdmissionGate(
        default_admission_policy(
            policy_snapshot_version=processing.runtime_ref.policy_snapshot_version
        )
    ).admit(processing, assessed_at=NOW)
    requirement = EvidenceRequirementSpec(
        requirement_id="attachment-full-text",
        evidence_kind="temporary_attachment",
        subject_refs=("att_aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",),
        minimum_distinct_items=1,
    )
    bundle = EvidenceAssembler(default_normalizer_registry()).assemble_bundle(
        admitted,
        (requirement,),
        built_at=NOW,
    )
    remaining_calls = 0 if partial or status != "ok" else 1
    decision = EvidenceSufficiencyJudge().judge(
        bundle,
        SufficiencyEvaluationContext(
            expected_bundle_ref=_bundle_ref(bundle),
            request_ref=bundle.request_ref,
            plan_ref=bundle.plan_ref,
            scope_grant_ref=bundle.scope_grant_ref,
            runtime_ref=bundle.runtime_ref,
            assessed_at=NOW + timedelta(seconds=1),
            delta_attempts_used=0,
            remaining_calls=remaining_calls,
            remaining_elapsed_ms=500 if remaining_calls else 0,
        ),
    )
    directive = AnalysisDirective(
        directive_id="analysis-directive-attachment",
        analysis_kind="document_analysis",
        resolved_query="分析已上传文件的完整内容",
        goal_refs=("goal-attachment",),
        subject_refs=requirement.subject_refs,
        requested_output_shapes=("answer",),
    )
    directive_decision = AnalysisDirectiveDecision(
        decision_id="analysis-directive-decision-attachment",
        route_plan_id=bundle.plan_ref.route_plan_id,
        route_plan_revision=bundle.plan_ref.route_plan_revision,
        outcome="ready",
        directive_ref=directive.to_ref(),
        reason_codes=("ANALYSIS_DIRECTIVE_ROUTING_READY",),
    )
    return AnalysisHandoffRequestV2.create(
        handoff_request_id="analysis-handoff-request-attachment",
        idempotency_key="attachment-analysis:req-1",
        evidence=bundle,
        sufficiency_decision=decision,
        directive_decision=directive_decision,
        directive=directive,
        budget=AnalysisBudget(
            max_claims=32,
            max_comparison_cells=1,
            max_output_tokens=8_192,
            max_duration_ms=15_000,
        ),
        limitations=decision.reason_codes if decision.outcome == "stop_with_limitations" else (),
        handoff_at=NOW + timedelta(seconds=2),
    )


def _two_chunk_request() -> AnalysisHandoffRequestV2:
    payload = _payload()
    first = payload.excerpts[0]
    second = first.model_copy(
        update={
            "chunk_id": "att-a:chunk:2:def",
            "segment_id": "paragraph:13",
            "text": "全文中的第二段。",
            "content_hash": "e" * 64,
            "source_span": "paragraph:13",
            "char_start": 8,
            "char_end": 16,
        }
    )
    return _request(
        payload=payload.model_copy(
            update={
                "excerpts": (first, second),
                "total_chunks": 2,
                "processed_chunks": 2,
            }
        )
    )


class _SemanticAttachmentStrategy:
    strategy_id = "semantic-attachment-test"
    strategy_version = "v1"

    def __init__(self) -> None:
        self.calls: list[str] = []

    def propose(self, analysis_input) -> AnalysisCandidateSetV1:
        self.calls.append(analysis_input.analysis_input_id)
        evidence_items = analysis_input.evidence.items
        first = evidence_items[0].candidate
        claim = CandidateClaimV1(
            claim_id="semantic-attachment-claim",
            statement_kind="fact",
            text="The approved attachment contains a governed semantic finding.",
            scope=ClaimScopeV2(
                subject_refs=first.subject_refs,
                entity_refs=first.entity_refs,
                period_start=first.temporal_scope.period_start,
                period_end=first.temporal_scope.period_end,
                data_as_of=first.freshness.data_as_of,
            ),
            evidence_ids=tuple(item.evidence_id for item in evidence_items),
            verification_mode="semantic_entailment",
        )
        return AnalysisCandidateSetV1(
            candidate_set_id="semantic-attachment-candidates",
            analysis_input_ref=ArtifactRef(
                artifact_id=analysis_input.analysis_input_id,
                revision=1,
                artifact_hash=analysis_input.analysis_input_hash,
            ),
            analysis_input_hash=analysis_input.analysis_input_hash,
            strategy_ref=AnalysisStrategyRefV1(
                strategy_id=self.strategy_id,
                strategy_version=self.strategy_version,
                strategy_kind="semantic_attachment_analysis",
                implementation_revision="test-v1",
            ),
            outcome="ready",
            claims=(claim,),
            budget_usage=AnalysisBudgetUsageV1(
                required_claims=1,
                produced_claims=1,
                required_comparison_cells=0,
                produced_comparison_cells=0,
                elapsed_ms=0,
            ),
            reason_codes=("ANALYSIS_SEMANTIC_ATTACHMENT_CANDIDATE_READY",),
        )


class _SemanticAttachmentVerifier:
    verifier_id = "semantic-attachment-test-verifier"
    verifier_version = "v1"

    def __init__(self, *, supported: bool) -> None:
        self._supported = supported
        self.calls: list[str] = []

    def verify(
        self,
        claim,
        evidence,
        *,
        timeout_ms: int | None = None,
    ) -> SemanticVerificationDecisionV1:
        assert timeout_ms is None or timeout_ms > 0
        self.calls.append(claim.claim_id)
        assert evidence.items
        return SemanticVerificationDecisionV1(
            outcome="supported" if self._supported else "unsupported",
            evidence_ids=(claim.evidence_ids[-1],) if self._supported else (),
            reason_code=(
                "SEMANTIC_ATTACHMENT_SUPPORTED"
                if self._supported
                else "SEMANTIC_ATTACHMENT_UNSUPPORTED"
            ),
            verifier_id=self.verifier_id,
            verifier_version=self.verifier_version,
        )


class _QueueCompletion:
    provider_id = "attachment-semantic-integration-fake"
    provider_version = "v1"

    def __init__(self, *responses: str | Exception) -> None:
        self.responses = list(responses)
        self.requests: list[AttachmentSemanticCompletionRequest] = []

    def complete(self, request: AttachmentSemanticCompletionRequest) -> str:
        self.requests.append(request)
        response = self.responses.pop(0)
        if isinstance(response, Exception):
            raise response
        if request.operation == "verification_reduce":
            from app.tests.test_attachment_semantic_entailment_verifier import checklist_response

            return checklist_response(response, request)
        return response


def _covered_response(data):
    """A scripted complete receipt for these synthetic fixtures, not a quality judge."""
    quotes = []
    for candidate in data["candidates"]:
        content = candidate["content"]
        text = (
            (content.get("body") or content.get("rows", [[""]])[0][0])
            if isinstance(content, dict)
            else content
        )
        quotes.append({"claim_id": candidate["id"], "text": text})
    comparisons = [
        {
            "aspect": aspect,
            "outcome": "matched" if aspect == "operation" else "not_applicable",
            "answer_quotes": quotes if aspect == "operation" else [],
            "reason": "fixture",
        }
        for aspect in ("object", "operation", "time", "output", "condition")
    ]
    return json.dumps(
        {
            "units": [
                {
                    "id": unit["id"],
                    "completion": "answered",
                    "information_state": "determinate",
                    "claims": [c["id"] for c in data["candidates"]],
                    "comparisons": comparisons,
                }
                for unit in data["request_units"]
            ]
        }
    )


class _CoverageQueueCompletion(_QueueCompletion):
    """Complete synthetic summary fixture; coverage does not consume truth recipes."""

    def complete(self, request):
        if "VERIFICATION_DATA_START\n" in request.prompt:
            data = json.loads(
                request.prompt.split("VERIFICATION_DATA_START\n", 1)[1].split(
                    "\nVERIFICATION_DATA_END", 1
                )[0]
            )
            if data.get("task") == "request_coverage":
                self.requests.append(request)
                assert data["request_units"] and data["candidates"]
                assert all(item["content"] for item in data["candidates"])
                return _covered_response(data)
        return super().complete(request)


def test_attachment_analysis_reuses_standard_verified_analysis_chain() -> None:
    request = _request()
    coordinator = AttachmentFullTextAnalysisCoordinator()

    result = coordinator.analyze(
        request,
        produced_at=NOW + timedelta(seconds=3),
    )
    replay = coordinator.analyze(
        request,
        produced_at=NOW + timedelta(seconds=3),
    )

    assert result.outcome == "verified"
    assert result.artifact is not None
    assert replay.artifact == result.artifact
    assert replay.artifact.content_hash == result.artifact.content_hash
    assert result.analysis_output is not None
    assert result.artifact.analysis_output == result.analysis_output
    assert result.artifact.attachment_refs == ("att_aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",)
    assert result.artifact.snapshot_result.snapshot is not None
    claims = result.artifact.snapshot_result.snapshot.verified_claims
    assert len(claims) == 1
    assert claims[0].verification_reason_code == "ANALYSIS_EXACT_EXCERPT_VERIFIED"
    assert "evidence" not in type(result.artifact).model_fields
    assert "citations" not in type(result.artifact).model_fields


def test_injected_semantic_strategy_runs_closed_chain_with_approved_evidence_subset() -> None:
    request = _two_chunk_request()
    strategy = _SemanticAttachmentStrategy()
    semantic_verifier = _SemanticAttachmentVerifier(supported=True)
    coordinator = AttachmentFullTextAnalysisCoordinator(
        strategy=strategy,
        verifier=ClaimVerifierV2(semantic_verifier=semantic_verifier),
    )

    result = coordinator.analyze(
        request,
        produced_at=NOW + timedelta(seconds=3),
    )

    assert isinstance(strategy, AnalysisStrategyPort)
    assert isinstance(semantic_verifier, SemanticEntailmentVerifierPort)
    assert len(strategy.calls) == 1
    assert semantic_verifier.calls == ["semantic-attachment-claim"]
    assert len(request.evidence.items) == 2
    assert result.outcome == "verified"
    assert result.artifact is not None
    assert result.analysis_output is result.artifact.analysis_output
    snapshot = result.artifact.snapshot_result.snapshot
    assert snapshot is not None
    assert len(snapshot.verified_claims) == 1
    assert snapshot.verified_claims[0].verification_reason_code == ("SEMANTIC_ATTACHMENT_SUPPORTED")
    approved_ids = tuple(
        reference.evidence_id for reference in snapshot.verified_claims[0].evidence_refs
    )
    assert approved_ids == (request.evidence.items[-1].evidence_id,)
    assert tuple(reference.evidence_id for reference in snapshot.evidence_refs) == approved_ids
    assert {reference.evidence_id for reference in snapshot.evidence_refs} < {
        item.evidence_id for item in request.evidence.items
    }
    assert snapshot.evidence_bundle_ref == ArtifactRef(
        artifact_id=request.evidence.bundle_id,
        revision=request.evidence.revision,
        artifact_hash=request.evidence.bundle_hash,
    )


def test_injected_semantic_verifier_failure_closes_without_artifact() -> None:
    request = _two_chunk_request()
    strategy = _SemanticAttachmentStrategy()
    semantic_verifier = _SemanticAttachmentVerifier(supported=False)

    result = AttachmentFullTextAnalysisCoordinator(
        strategy=strategy,
        verifier=ClaimVerifierV2(semantic_verifier=semantic_verifier),
    ).analyze(
        request,
        produced_at=NOW + timedelta(seconds=3),
    )

    assert len(strategy.calls) == 1
    assert semantic_verifier.calls == ["semantic-attachment-claim"]
    assert result.outcome == "refused"
    assert result.artifact is None
    assert result.analysis_output is not None
    assert result.analysis_output.outcome == "refused"
    assert result.reason_codes == (
        "ANALYSIS_SEMANTIC_ATTACHMENT_CANDIDATE_READY",
        "SEMANTIC_ATTACHMENT_UNSUPPORTED",
        "ANALYSIS_VERIFICATION_REFUSED",
    )


def test_attachment_analysis_preserves_transient_provider_reason_for_safe_retry_diagnosis() -> None:
    request = _two_chunk_request()
    result = AttachmentFullTextAnalysisCoordinator(
        strategy=AttachmentSemanticAnalysisStrategy(
            _QueueCompletion(RuntimeError("temporary provider failure"))
        ),
        verifier=ClaimVerifierV2(),
    ).analyze(
        request,
        produced_at=NOW + timedelta(seconds=3),
    )

    assert result.outcome == "refused"
    assert result.artifact is None
    assert result.reason_codes == ("ATTACHMENT_SEMANTIC_PROPOSAL_PROVIDER_UNAVAILABLE",)


def test_attachment_analysis_preserves_provider_timeout_reason() -> None:
    request = _two_chunk_request()
    result = AttachmentFullTextAnalysisCoordinator(
        strategy=AttachmentSemanticAnalysisStrategy(
            _QueueCompletion(RuntimeError("MODEL_PROVIDER_TIMEOUT"))
        ),
        verifier=ClaimVerifierV2(),
    ).analyze(
        request,
        produced_at=NOW + timedelta(seconds=3),
    )

    assert result.outcome == "refused"
    assert result.artifact is None
    assert result.reason_codes == ("ATTACHMENT_SEMANTIC_PROPOSAL_TIMEOUT",)


def test_real_semantic_components_preserve_full_bundle_closure() -> None:
    request = _two_chunk_request()
    first_id, second_id = (item.evidence_id for item in request.evidence.items)
    map_claims = {
        "claims": [
            {"role": "finding", "text": "Alpha is approved.", "evidence_ids": [first_id]},
            {"role": "finding", "text": "Beta is deferred.", "evidence_ids": [second_id]},
            {
                "role": "overview",
                "text": "The attachment records two decisions.",
                "evidence_ids": [first_id, second_id],
            },
        ]
    }
    proposal_completion = _QueueCompletion(json.dumps(map_claims))
    verification_completion = _CoverageQueueCompletion(
        json.dumps({"outcome": "supported", "evidence_scope": "supplied_group"}),
        json.dumps({"outcome": "supported", "evidence_scope": "supplied_group"}),
        json.dumps({"outcome": "supported", "evidence_scope": "supplied_group"}),
    )

    result = AttachmentFullTextAnalysisCoordinator(
        strategy=AttachmentSemanticAnalysisStrategy(proposal_completion),
        verifier=ClaimVerifierV2(
            semantic_verifier=AttachmentSemanticEntailmentVerifier(
                verification_completion, max_output_tokens=4096
            )
        ),
    ).analyze(request, produced_at=NOW + timedelta(seconds=3))

    assert result.outcome == "verified"
    assert result.artifact is not None
    snapshot = result.artifact.snapshot_result.snapshot
    assert snapshot is not None
    exact_claims = tuple(
        claim
        for claim in snapshot.verified_claims
        if claim.verification_reason_code == "ANALYSIS_EXACT_EXCERPT_VERIFIED"
    )
    semantic_claims = tuple(
        claim
        for claim in snapshot.verified_claims
        if claim.verification_reason_code == "ATTACHMENT_SEMANTIC_ENTAILMENT_VERIFIED"
    )
    assert len(exact_claims) == 2
    assert len(semantic_claims) == 3
    assert sum(claim.statement_kind == "inference" for claim in semantic_claims) == 1
    assert {reference.evidence_id for reference in snapshot.evidence_refs} == {
        first_id,
        second_id,
    }
    assert [item.operation for item in proposal_completion.requests] == ["proposal_map"]
    assert [item.operation for item in verification_completion.requests] == [
        "verification_reduce",  # Separately metered whole-request coverage.
        "verification_reduce",
        "verification_reduce",
        "verification_reduce",
    ]


def test_partial_attachment_manifest_stays_explicitly_limited() -> None:
    request = _request(partial=True)

    result = AttachmentFullTextAnalysisCoordinator().analyze(
        request,
        produced_at=NOW + timedelta(seconds=3),
    )

    assert request.sufficiency_decision.outcome == "stop_with_limitations"
    assert result.outcome == "verified"
    assert result.artifact is not None
    assert result.artifact.analysis_output.outcome == "deliverable_with_limitations"
    snapshot = result.artifact.snapshot_result.snapshot
    assert snapshot is not None
    assert "ATTACHMENT_CHUNKS_UNPROCESSED" in snapshot.limitations


def test_attachment_analysis_rejects_non_attachment_directive() -> None:
    request = _request()
    directive = request.directive.model_copy(update={"analysis_kind": "grounded_answer"})
    changed = AnalysisHandoffRequestV2.create(
        **request.model_dump(
            exclude={
                "schema_version",
                "content_hash",
                "directive_decision",
                "directive",
            }
        ),
        directive_decision=request.directive_decision.model_copy(
            update={"directive_ref": directive.to_ref()}
        ),
        directive=directive,
    )

    with pytest.raises(ValueError, match="document_analysis"):
        AttachmentFullTextAnalysisCoordinator().analyze(
            changed,
            produced_at=NOW + timedelta(seconds=3),
        )


@pytest.mark.parametrize("status", ["failed", "timeout"])
def test_failed_attachment_execution_never_fabricates_verified_output(status: str) -> None:
    request = _request(status=status)

    result = AttachmentFullTextAnalysisCoordinator().analyze(
        request,
        produced_at=NOW + timedelta(seconds=3),
    )

    assert request.evidence.items == ()
    assert request.sufficiency_decision.outcome == "stop_with_limitations"
    assert result.outcome == "refused"
    assert result.artifact is None
    assert result.analysis_output is not None
    assert result.analysis_output.outcome == "refused"
