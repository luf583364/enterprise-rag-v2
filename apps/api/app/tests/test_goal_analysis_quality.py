"""Analysis quality uses governed inputs, bounded calls and no live provider."""

import json
from pathlib import Path

import pytest
import yaml

from app.application.analysis.goal_document_analysis import analyze_goal_documents
from app.application.analysis.knowledge_semantic_analysis import (
    KnowledgeQuestionAnswerStrategy,
    KnowledgeSemanticEntailmentVerifier,
    _BoundedCompletion,
    _Failure,
    goal_analysis_call_scope,
)
from app.core.config import FeatureFlags
from app.domain.agent_run.knowledge_semantic_analysis_ports import (
    KnowledgeSemanticCompletionRequest,
)
from app.tests.test_goal_catalog_dependent_delivery import _run
from app.tests.test_knowledge_semantic_analysis import Completion, answer, knowledge_input


@pytest.fixture
def delivery_case(tmp_path, monkeypatch):
    return _run(tmp_path, monkeypatch)[3][0]


@pytest.fixture
def request_case(delivery_case):
    return delivery_case.analysis_request


def rebuild(request, *, policy="strict", dimensions=()):
    entry = request.entries[0]
    directive = entry.directive.model_copy(
        update={
            "completeness_policy": policy,
            "dimension_ids": dimensions,
        }
    )
    entry = entry.model_copy(
        update={
            "directive": directive,
            "decision": entry.decision.model_copy(update={"directive_ref": directive.to_ref()}),
        }
    )
    values = {
        name: getattr(request, name)
        for name in type(request).model_fields
        if name not in {"schema_version", "content_hash"}
    }
    return type(request).build(**{**values, "entries": (entry,)})


def respond(coverage="complete"):
    def call(request):
        payload = json.loads(request.prompt.splitlines()[1])
        if "ANSWER_COVERAGE" in request.prompt:
            return json.dumps(
                {"outcome": coverage, "claim_ids": [c["claim_id"] for c in payload["CLAIMS"]]}
            )
        if request.operation == "knowledge_answer":
            item = payload["EVIDENCE"][0]
            return json.dumps(
                {
                    "answer_kind": "direct_answer",
                    "missing_conditions": [],
                    "claims": [
                        {
                            "text": item["text"],
                            "evidence_ids": [item["evidence_id"]],
                            "risk_level": "high",
                            **({"dimension_id": dimension} if dimension else {}),
                        }
                        for dimension in payload.get("REQUESTED_DIMENSIONS", [None])[:2]
                    ],
                }
            )
        return json.dumps(
            {
                "decisions": [
                    {
                        "claim_id": c["claim_id"],
                        "outcome": "supported",
                        "relevance": "answers_question",
                        "evidence_ids": c["evidence_ids"],
                    }
                    for c in payload["CLAIMS"]
                ]
            }
        )

    return call


def analyze(request, completion, **kwargs):
    return analyze_goal_documents(
        request,
        KnowledgeQuestionAnswerStrategy(completion),
        KnowledgeSemanticEntailmentVerifier(completion),
        **kwargs,
    ).entries[request.entries[0].goal.ordinal - 1]


def test_document_synthesis_rejects_excerpt_handoff_without_model_call(request_case):
    completion = Completion()
    result = KnowledgeQuestionAnswerStrategy(completion).propose_goal(
        request_case,
        request_case.entries[0].goal.requirement_id,
        budget=request_case.budget,
        document_synthesis=True,
    )
    assert result.outcome == "unsupported"
    assert "KNOWLEDGE_DOCUMENT_SYNTHESIS_FULL_TEXT_REQUIRED" in result.reason_codes
    assert completion.requests == []


@pytest.mark.parametrize(
    "enabled,coverage,policy,expected,calls",
    [
        (False, "incomplete", "strict", "verified", 2),
        (True, "complete", "strict", "verified", 3),
        (True, "incomplete", "strict", "failed", 3),
        (True, "incomplete", "allow_limited", "verified", 3),
        (True, "conflicting", "allow_limited", "refused", 3),
        (True, "clarification", "strict", "failed", 3),
    ],
)
def test_verified_facts_are_not_automatically_a_complete_answer(
    request_case,
    enabled,
    coverage,
    policy,
    expected,
    calls,
):
    completion = Completion(*[respond(coverage)] * 3)
    result = analyze(rebuild(request_case, policy=policy), completion, quality_v1=enabled)
    assert result.outcome == expected, result.reason_codes
    assert len(completion.requests) == calls
    if enabled and coverage == "incomplete":
        assert "KNOWLEDGE_ANSWER_INCOMPLETE" in result.reason_codes
        assert bool(result.verified_claims) is (policy == "allow_limited")
        if policy == "allow_limited":
            assert "KNOWLEDGE_ANSWER_INCOMPLETE" in result.limitation_codes
    if expected in {"refused", "failed"}:
        assert not result.verified_claims


def test_required_dimensions_cannot_be_declared_complete_by_model(request_case):
    completion = Completion(*[respond()] * 3)
    result = analyze(
        rebuild(request_case, dimensions=("price", "quantity", "period")),
        completion,
        quality_v1=True,
    )
    assert result.outcome == "failed"
    assert "KNOWLEDGE_ANSWER_INCOMPLETE" in result.reason_codes
    assert len(completion.requests) == 2


def test_missing_dimension_feedback_keeps_original_request_and_existing_evidence(request_case):
    feedback = []
    request = rebuild(request_case, dimensions=("price", "quantity", "period"))
    completion = Completion(respond(), respond())
    result = analyze(request, completion, quality_v1=True, coverage_consumer=feedback.append)
    assert result.outcome == "failed" and len(completion.requests) == 2
    assert len(feedback) == 1
    gap = feedback[0]
    assert gap.kind == "answer_coverage"
    assert gap.missing_dimension_ids == ("period",) and not gap.missing_aspects
    assert gap.analysis_request_hash == request.content_hash
    assert gap.directive_ref == request.entries[0].directive.to_ref()
    assert gap.require_request(request) == gap
    assert set(gap.evidence_ids) <= {item.evidence_id for item in request.evidence_view.items}
    with pytest.raises(ValueError, match="BINDING_CHANGED"):
        gap.require_request(rebuild(request_case, dimensions=("other",)))
    with pytest.raises(ValueError, match="FEEDBACK_INVALID"):
        gap.model_copy(update={"grant_hash": "0" * 64}).require_request(request)


@pytest.mark.parametrize("invalid", [None, "invented", "duplicate", "complete", "whitespace"])
def test_semantic_coverage_feedback_only_quotes_original_question(request_case, invalid):
    feedback = []
    request = rebuild(request_case)
    aspect = request.entries[0].directive.resolved_query
    assert len(aspect) <= 128

    def coverage(call):
        payload = json.loads(call.prompt.splitlines()[-1])
        assert "does not prove missing evidence" in call.prompt
        return json.dumps(
            {
                "outcome": "complete" if invalid == "complete" else "incomplete",
                "claim_ids": [item["claim_id"] for item in payload["CLAIMS"]],
                "missing_aspects": (
                    ["this-is-not-an-original-user-requirement"]
                    if invalid == "invented"
                    else [aspect, aspect]
                    if invalid == "duplicate"
                    else [" " + aspect]
                    if invalid == "whitespace"
                    else [aspect]
                ),
            }
        )

    completion = Completion(respond(), respond(), coverage)
    result = analyze(request, completion, quality_v1=True, coverage_consumer=feedback.append)
    assert len(completion.requests) == 3
    if invalid is None:
        assert result.outcome == "failed" and "KNOWLEDGE_ANSWER_INCOMPLETE" in result.reason_codes
        assert len(feedback) == 1 and feedback[0].missing_aspects == (aspect,)
        assert not feedback[0].missing_dimension_ids
    else:
        assert (
            result.outcome == "failed"
            and "KNOWLEDGE_ANSWER_COVERAGE_INVALID" in result.reason_codes
        )
        assert not feedback and not result.verified_claims


def test_coverage_feedback_does_not_reclassify_rejected_claims_as_missing_evidence(request_case):
    feedback = []

    def reject(call):
        payload = json.loads(respond()(call))
        for decision in payload["decisions"]:
            decision.update(outcome="unsupported", evidence_ids=[])
        return json.dumps(payload)

    completion = Completion(respond(), reject)
    result = analyze(
        rebuild(request_case, dimensions=("price", "quantity", "period")),
        completion,
        quality_v1=True,
        coverage_consumer=feedback.append,
    )
    assert result.outcome == "refused" and not feedback
    assert len(completion.requests) == 2


@pytest.mark.parametrize(
    "assessment",
    [
        "supported",
        "missing_in_retained_material",
        "unknown",
        "foreign",
        "unchecked",
        "unfounded_support",
        "complete",
    ],
)
def test_retained_evidence_assessment_is_scoped_and_separate_from_answer_coverage(
    request_case,
    assessment,
    caplog,
):
    request = rebuild(request_case)
    coverage_feedback, evidence_feedback = [], []

    def coverage(call):
        payload = json.loads(call.prompt.splitlines()[-1])
        evidence_ids = [item["evidence_id"] for item in payload["RETAINED_EVIDENCE"]]
        assert evidence_ids == [f"E{i + 1}" for i in range(len(evidence_ids))]
        assert 512 < call.max_output_tokens <= min(2048, request.budget.max_output_tokens)
        assert "not proof about the entire" in call.prompt
        return json.dumps(
            {
                "outcome": "complete" if assessment == "complete" else "incomplete",
                "claim_ids": [item["claim_id"] for item in payload["CLAIMS"]],
                "missing_aspects": [request.entries[0].directive.resolved_query],
                "evidence_assessment": {
                    "assessment": assessment
                    if assessment
                    in {
                        "supported",
                        "missing_in_retained_material",
                        "unknown",
                    }
                    else "unknown",
                    "checked_evidence_ids": (
                        ["foreign"]
                        if assessment == "foreign"
                        else []
                        if assessment == "unchecked"
                        else evidence_ids
                    ),
                    "supporting_evidence_ids": (
                        evidence_ids[:1] if assessment in {"supported", "unfounded_support"} else []
                    ),
                },
            }
        )

    completion = Completion(respond(), respond(), coverage)
    result = analyze(
        request,
        completion,
        quality_v1=True,
        coverage_consumer=coverage_feedback.append,
        evidence_gap_consumer=lambda feedback, gap: evidence_feedback.append((feedback, gap)),
    )
    assert result.outcome == "failed" and len(completion.requests) == 3
    if assessment in {"supported", "missing_in_retained_material", "unknown"}:
        assert len(coverage_feedback) == len(evidence_feedback) == 1
        feedback, gap = evidence_feedback[0]
        assert feedback == coverage_feedback[0] and gap.assessment == assessment
        assert set(gap.checked_evidence_ids) == {
            item.evidence_id
            for item in request.evidence_view.items
            if item.requirement_id == feedback.requirement_id
        }
        assert "KNOWLEDGE_ANSWER_INCOMPLETE" in result.reason_codes
    else:
        assert not coverage_feedback and not evidence_feedback
        assert "KNOWLEDGE_ANSWER_COVERAGE_INVALID" in result.reason_codes
        expected = {"foreign": "assessment_references", "unchecked": "assessment_scope"}
        assert "reason=" + expected.get(assessment, "response_schema") in caplog.text
        assert "checked_evidence_ids" not in caplog.text


def test_coverage_length_failure_is_not_provider_outage(request_case):
    completion = Completion(respond(), respond(), RuntimeError("MODEL_OUTPUT_TRUNCATED"))
    result = analyze(request_case, completion, quality_v1=True)
    assert len(completion.requests) == 3
    assert result.outcome == "failed" and not result.verified_claims
    assert "KNOWLEDGE_SEMANTIC_OUTPUT_BUDGET_EXCEEDED" in result.reason_codes
    assert "KNOWLEDGE_SEMANTIC_PROVIDER_UNAVAILABLE" not in result.reason_codes


def test_coverage_checks_facts_without_requiring_delivery_citation_markup(request_case):
    def coverage(request):
        assert "server-side evidence-reference validation" in request.prompt
        assert "their absence from CLAIMS text is not a missing factual aspect" in request.prompt
        return respond()(request)

    completion = Completion(respond(), respond(), coverage)
    result = analyze(request_case, completion, quality_v1=True)
    assert result.outcome == "verified" and result.verified_claims


@pytest.mark.parametrize("output", ["not-json", '{"outcome":"complete","claim_ids":["foreign"]}'])
def test_invalid_coverage_is_operational_failure_without_facts(request_case, output):
    completion = Completion(respond(), respond(), output)
    result = analyze(request_case, completion, quality_v1=True)
    assert result.outcome == "failed"
    assert not result.verified_claims
    assert len(completion.requests) == 3


@pytest.mark.parametrize(
    "outputs,expected,calls",
    [
        (("not-json", respond(), respond(), respond()), "verified", 4),
        (("not-json", "still not-json"), "failed", 2),
        ((TimeoutError("private provider error"),), "failed", 1),
    ],
)
def test_only_one_format_repair_inside_original_scope(request_case, outputs, expected, calls):
    completion = Completion(*outputs)
    result = analyze(request_case, completion, quality_v1=True)
    assert result.outcome == expected, result.reason_codes
    assert len(completion.requests) == calls
    if calls >= 2 and outputs[0] == "not-json":
        assert completion.requests[1].prompt.startswith(completion.requests[0].prompt)
        assert completion.requests[1].timeout_ms <= completion.requests[0].timeout_ms
        assert completion.requests[1].max_output_tokens <= completion.requests[0].max_output_tokens


def test_foreign_evidence_is_not_repaired(request_case):
    def foreign(request):
        value = json.loads(respond()(request))
        value["claims"][0]["evidence_ids"] = ["foreign-evidence"]
        return json.dumps(value)

    completion = Completion(foreign)
    result = analyze(request_case, completion, quality_v1=True)
    assert result.outcome == "refused"
    assert result.reason_codes == ("KNOWLEDGE_SEMANTIC_EVIDENCE_OUT_OF_SCOPE",)
    assert len(completion.requests) == 1


def test_cancel_after_generation_prevents_verification(request_case):
    class Cancelled(BaseException):
        pass

    stopped = False

    def generate(request):
        nonlocal stopped
        stopped = True
        return respond()(request)

    def check_active():
        if stopped:
            raise Cancelled()

    completion = Completion(generate)
    with pytest.raises(Cancelled):
        analyze(request_case, completion, quality_v1=True, check_active=check_active)
    assert len(completion.requests) == 1
    # No singleton state survives cancellation into the next request.
    next_completion = Completion(respond(), respond(), respond())
    assert analyze(request_case, next_completion, quality_v1=True).outcome == "verified"


def test_shared_deadline_prevents_followup_and_restores_context():
    value = knowledge_input()
    now = [0]
    completion = Completion("bad json", answer(value))
    bounded = _BoundedCompletion(completion, monotonic_clock_ns=lambda: now[0])
    call = KnowledgeSemanticCompletionRequest("knowledge_answer", "test", 100, 1000)
    with goal_analysis_call_scope(value.budget, clock=lambda: now[0], check_active=lambda: None):
        bounded.call(call, "r")
        now[0] = value.budget.max_duration_ms * 1_000_000
        with pytest.raises(_Failure, match="DURATION_BUDGET"):
            bounded.call(call, "r")
    assert len(completion.requests) == 1


def test_shared_tokens_and_call_count_bound_all_model_operations():
    value = knowledge_input()
    completion = Completion(*["ok"] * 5)
    bounded = _BoundedCompletion(completion)
    call = KnowledgeSemanticCompletionRequest("knowledge_verify", "test", 1000, 1000)
    with goal_analysis_call_scope(
        value.budget.model_copy(update={"max_output_tokens": 50}),
        clock=lambda: 0,
        check_active=lambda: None,
    ):
        for _ in range(4):
            bounded.call(call, "r")
        with pytest.raises(_Failure, match="BUDGET_EXCEEDED"):
            bounded.call(call, "r")
    assert completion.requests[0].max_output_tokens == 50
    assert completion.requests[1].max_output_tokens < 50
    assert len(completion.requests) == 4


@pytest.mark.parametrize(
    "flag",
    ["goal_analysis_quality_v1", "goal_document_synthesis_v1", "kb_document_binary_full_text_v1"],
)
def test_quality_flag_default_and_rollout_mirrors(monkeypatch, flag):
    from app.tests._configuration_surface_fixtures import configuration_surface_path

    env_name = "FF_V2_" + flag.upper()
    monkeypatch.delenv(env_name, raising=False)
    assert getattr(FeatureFlags(_env_file=None), flag) is False
    with pytest.raises(ValueError, match="requires"):
        FeatureFlags(_env_file=None, **{flag: True})
    root = Path(__file__).resolve().parents[4]
    for filename, enabled in ((".env", True), (".env.example", False)):
        lines = configuration_surface_path(root, filename).read_text(encoding="utf-8").splitlines()
        index = lines.index(env_name + "=" + str(enabled).lower())
        assert "关闭" in lines[index - 1] and "依赖" in lines[index - 1]
    for filename, enabled in (
        ("application.local.yaml", True),
        ("application.example.yaml", False),
    ):
        flags = yaml.safe_load(
            configuration_surface_path(root, "apps/api/config/" + filename).read_text(
                encoding="utf-8"
            )
        )["feature_flags"]
        assert flags[flag] is enabled


def test_limited_answer_reaches_delivery_with_original_citations(delivery_case):
    from types import SimpleNamespace

    from app.application.delivery.goal_delivery_projection import (
        project_goal_delivery,
        render_goal_delivery_text,
    )

    request = rebuild(delivery_case.analysis_request, policy="allow_limited")
    completion = Completion(*[respond("incomplete")] * 3)
    batch = analyze_goal_documents(
        request,
        KnowledgeQuestionAnswerStrategy(completion),
        KnowledgeSemanticEntailmentVerifier(completion),
        quality_v1=True,
    )
    values = {
        name: getattr(delivery_case, name)
        for name in type(delivery_case).model_fields
        if name not in {"schema_version", "content_hash"}
    }
    delivery = type(delivery_case).build(
        **{
            **values,
            "analysis_request": request,
            "analysis_batch": batch,
        }
    )
    projection = project_goal_delivery(delivery)
    assert projection.outcome == "partial"
    assert "部分回答" in render_goal_delivery_text(projection)
    assert projection.citation_catalog == project_goal_delivery(delivery_case).citation_catalog

    # Verified facts with an incomplete answer cannot satisfy a full report dependency.
    from app.domain.reporting.goal_report_artifact import GoalReportDependencyBlocked, _parts

    source = next(entry for entry in batch.entries if entry.outcome == "verified")
    report = SimpleNamespace(goal_id="report", depends_on_goal_ids=(source.goal_id,))
    composite = SimpleNamespace(
        outcome="partial",
        report_enabled=True,
        route_plan=SimpleNamespace(goals=(report,)),
        status=SimpleNamespace(
            entries=(SimpleNamespace(goal_id="report", execution_disposition="delivery_only"),)
        ),
        knowledge_request=SimpleNamespace(analysis_batch=batch),
        catalog=None,
        business=None,
        citation_catalog=projection.citation_catalog,
    )
    with pytest.raises(GoalReportDependencyBlocked):
        _parts(SimpleNamespace(composite=composite, report_goal_id="report"))


@pytest.mark.parametrize(
    "reason,expected",
    [
        ("KNOWLEDGE_ANSWER_INCOMPLETE", "partial"),
        ("KNOWLEDGE_ANSWER_REQUIRES_CLARIFICATION", "partial"),
        ("KNOWLEDGE_SEMANTIC_PROVIDER_UNAVAILABLE", "failed"),
    ],
)
def test_fact_delivery_preserves_independent_answer_only_for_plain_missing_content(
    delivery_case,
    reason,
    expected,
):
    from app.application.delivery.goal_delivery_projection import project_goal_delivery
    from app.domain.agent_run.goal_analysis_result import GoalAnalysisBatchV3, GoalAnalysisResultV3
    from app.domain.agent_run.goal_delivery import GoalDeliveryRequestV3

    original = delivery_case.analysis_batch
    verified = next(e for e in original.entries if e.outcome == "verified")
    success = GoalAnalysisResultV3.model_validate(
        {
            **verified.model_dump(),
            "ordinal": 1,
            "goal_id": "independent",
            "requirement_id": "independent-requirement",
            "depends_on_goal_ids": (),
        }
    )
    missing = GoalAnalysisResultV3(
        ordinal=2,
        goal_id="missing",
        requirement_id="missing-requirement",
        standalone_query="Another independent question",
        output_intent="answer",
        outcome="failed",
        reason_codes=("GOAL_ANALYSIS_FAILED", reason),
        elapsed_ms=0,
    )
    values = {
        name: getattr(original, name)
        for name in type(original).model_fields
        if name not in {"schema_version", "content_hash", "entries", "outcome"}
    }
    batch = GoalAnalysisBatchV3.build(**values, entries=(success, missing), outcome=expected)
    projection = project_goal_delivery(
        GoalDeliveryRequestV3.build(
            request_id=delivery_case.request_id,
            trace_id=delivery_case.trace_id,
            actor_id=delivery_case.actor_id,
            release_id=delivery_case.release_id,
            route_hash=delivery_case.route_hash,
            grant_ref=delivery_case.grant_ref,
            analysis_batch=batch,
            citation_catalog=delivery_case.citation_catalog,
            requested_at=delivery_case.requested_at,
        )
    )
    assert projection.outcome == expected
    assert bool(projection.entries[0].claims) is (expected == "partial")
    assert not projection.entries[1].claims


@pytest.mark.parametrize(
    "query", ["Introduce this company", "What advantages does its product have?"]
)
def test_quality_flag_is_wired_through_chat(tmp_path, monkeypatch, query):
    import app.application.conversation.chat_service as chat
    from types import SimpleNamespace
    from app.tests.test_goal_feedback_knowledge_runtime import _setup, _chat
    from app.tests.test_route_plan_cutover import _answer_text

    handoff, runtime, _ = _setup(tmp_path, monkeypatch, query, "Company makes reliable products.")
    settings = chat.get_settings()
    monkeypatch.setattr(
        chat,
        "get_settings",
        lambda: SimpleNamespace(
            flags=settings.flags.model_copy(update={"goal_analysis_quality_v1": True}),
        ),
    )
    completion = Completion(respond(), respond(), respond("incomplete"))
    events = _chat(handoff, runtime, completion)
    assert len(completion.requests) == 3
    assert "尚未覆盖" in _answer_text(events)
    assert "Company makes reliable products." not in _answer_text(events)
