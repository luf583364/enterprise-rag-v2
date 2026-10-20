"""Explanations change presentation, never verified data or model authority."""

import asyncio
import json
from types import SimpleNamespace

import pytest

from app.application.analytics_explanation import AnalyticsExplanationService
from app.application.model_evidence_scope import current_model_evidence, model_evidence_scope
from app.application.analytics_summary_scope import current_analytics_summary
from app.application.network_policy_service import NetworkPolicyError
from app.domain.agent_run.analysis_output_v2 import AnalysisOutputEnvelopeV2
from app.domain.agent_run.analytics_explanation import (
    AnalyticsExplanationV1,
    ExplanationCandidateV1,
    ExplanationVerdictV1,
    output_narrative,
)
from app.domain.query_routing.hashing import canonical_sha256
from app.infrastructure.llm.generator import LLMGenerationError
from app.tests.test_governed_evidence_pipeline_input_v2 import _compiled, _batch, _run
from app.tests.test_governed_sales_analysis import _coordinator
from app.tests.test_governed_sales_delivery import _deliver


@pytest.fixture
def monthly(monkeypatch, request):
    if hasattr(request, "param"):
        from app.tests import test_governed_evidence_pipeline_input_v2 as fixtures

        original = fixtures._fixture

        def with_query(*args):
            values = list(original(*args))
            values[3] = values[3].model_copy(update={"resolved_query": request.param})
            return tuple(values)

        monkeypatch.setattr(fixtures, "_fixture", with_query)
    typed, plan = _compiled(monkeypatch)
    evidence = _run(typed, plan, _batch(typed, plan, month_count=12))
    coordinator, _ = _coordinator()
    output = coordinator.analyze(
        evidence.analysis_input,
        produced_at=evidence.analysis_input.handoff_at,
        monthly_summary=True,
    )
    return output, evidence.citation_catalog


class Completion:
    def __init__(self, *, supported=True, failure=None, text=None):
        self.calls = []
        self.supported, self.failure, self.text = supported, failure, text

    def complete(self, request):
        assert current_model_evidence() is not None or current_analytics_summary() is not None
        assert 0 < request.timeout_ms <= 5000
        self.calls.append(request)
        if self.failure:
            raise self.failure
        data = json.loads(request.prompt.split("\n", 1)[1])
        if request.operation.endswith("propose"):
            facts = data["facts"]
            tokens = data["number_tokens"]
            token = next(key for key, value in tokens.items() if value in facts["f0"])
            return json.dumps(
                {
                    "paragraphs": [
                        {
                            "kind": "fact",
                            "text": self.text or f"本次查询期间为 {{{{{token}}}}}。",
                            "fact_ids": ["f0"],
                        }
                    ]
                },
                ensure_ascii=False,
            )
        return json.dumps(
            {
                "candidate_hash": data["candidate_hash"],
                "supported": [self.supported],
            }
        )


def test_verified_prose_survives_delivery_without_changing_data(monthly):
    output, catalog = monthly
    port = Completion()
    enriched = asyncio.run(
        AnalyticsExplanationService(port).enrich(output)
    )
    assert len(port.calls) == 2
    assert (
        sum(call.max_output_tokens for call in port.calls)
        <= output.verified_snapshot.analysis_input.budget.max_output_tokens
    )
    assert output.verified_snapshot.analysis_input.directive.resolved_query in port.calls[0].prompt
    assert enriched.verified_snapshot == output.verified_snapshot
    assert enriched.verified_data_views == output.verified_data_views
    assert enriched.explanation.outcome == "verified"
    assert current_model_evidence() is None
    assert AnalysisOutputEnvelopeV2.model_validate_json(enriched.model_dump_json()) == enriched
    result, answer, _ = _deliver(enriched, catalog=catalog)
    summary = next(block for block in answer.blocks if block.kind == "summary")
    assert summary.body == output_narrative(enriched)
    assert summary.binding.evidence_ids
    assert summary.binding.calculation_ids
    assert result.plan.analysis_output_ref == enriched.to_ref()


@pytest.mark.parametrize(
    "monthly",
    [
        "看一下全年的情况",
        "只需要销售总额",
        "请解读年度月度走势，说明哪些月份值得关注",
        pytest.param(
            "为什么后半年的销售发生变化",
            marks=pytest.mark.xfail(
                strict=True,
                reason="Existing LF comparison predicate treats any 变化 as exactly two months; see monthly explanation ADR.",
            ),
        ),
    ],
    indirect=True,
)
def test_question_is_preserved_for_both_proposal_and_verification(monthly):
    output, _ = monthly
    port = Completion()
    question = output.verified_snapshot.analysis_input.directive.resolved_query
    asyncio.run(AnalyticsExplanationService(port).enrich(output))
    assert all(question in request.prompt for request in port.calls)


@pytest.mark.parametrize(
    "failure,reason",
    [
        (TimeoutError(), "EXPLANATION_TIMEOUT"),
        (LLMGenerationError("MODEL_PROVIDER_TIMEOUT"), "EXPLANATION_TIMEOUT"),
        (LLMGenerationError("provider unavailable"), "EXPLANATION_UNAVAILABLE"),
        (NetworkPolicyError("egress_source_denied"), "EXPLANATION_EGRESS_DENIED"),
        (NetworkPolicyError("purpose_model_unavailable"), "EXPLANATION_UNAVAILABLE"),
    ],
)
def test_explicit_degradation_retains_accurate_data(monthly, failure, reason):
    output, catalog = monthly
    result = asyncio.run(
        AnalyticsExplanationService(Completion(failure=failure)).enrich(output)
    )
    assert result.explanation.reason_code == reason
    assert result.explanation.candidate is None
    assert result.verified_data_views == output.verified_data_views
    delivery, answer, _ = _deliver(result, catalog=catalog)
    assert delivery.outcome == "planned_degraded"
    assert reason in delivery.reason_codes
    assert any("摘要" in getattr(block, "body", "") for block in answer.blocks)


def test_semantically_rejected_cause_is_never_delivered(monthly):
    output, _ = monthly
    port = Completion(supported=False, text="销售增长是市场需求旺盛造成的。")
    result = asyncio.run(AnalyticsExplanationService(port).enrich(output))
    assert len(port.calls) == 2
    assert result.explanation.reason_code == "EXPLANATION_UNVERIFIED"
    assert "需求旺盛" not in output_narrative(result)


def test_mixed_verdict_preserves_verified_paragraph_and_removes_unsupported_cause(monthly):
    output, catalog = monthly

    class Mixed(Completion):
        def complete(self, request):
            reply = json.loads(super().complete(request))
            if request.operation.endswith("propose"):
                reply["paragraphs"].append({
                    "kind": "interpretation", "text": "增长来自客户需求旺盛。", "fact_ids": ["f0"],
                })
            else:
                reply.update(supported=[True, False], reason_codes=["SUPPORTED", "UNGROUNDED_CAUSE"])
            return json.dumps(reply, ensure_ascii=False)

    result = asyncio.run(AnalyticsExplanationService(Mixed()).enrich(output))
    assert result.explanation.outcome == "partially_verified"
    assert result.explanation.verification.candidate_hash == canonical_sha256(result.explanation.candidate)
    assert result.verified_data_views == output.verified_data_views
    delivery, answer, _ = _deliver(result, catalog=catalog)
    body = next(block.body for block in answer.blocks if block.kind == "summary")
    assert "本次查询期间" in body and "已移除" in body
    assert "客户需求旺盛" not in body
    assert "EXPLANATION_PARTIAL" in delivery.reason_codes


@pytest.mark.parametrize("text", ["总额为 999999 元", "这是 {{n9999}}。", "<script>执行</script>"])
def test_invalid_numbers_and_markup_stop_before_semantic_call(monthly, text):
    output, _ = monthly
    port = Completion(text=text)
    result = asyncio.run(AnalyticsExplanationService(port).enrich(output))
    assert len(port.calls) == 1
    assert result.explanation.reason_code == "EXPLANATION_UNVERIFIED"


@pytest.mark.parametrize(
    "failure",
    [
        NetworkPolicyError("source_not_readable"),
        NetworkPolicyError("network_context_changed"),
        asyncio.CancelledError(),
        ValueError("evidence integrity failure"),
    ],
)
def test_access_revocation_and_cancellation_propagate(monthly, failure):
    output, _ = monthly
    with pytest.raises(type(failure)):
        asyncio.run(
            AnalyticsExplanationService(Completion(failure=failure)).enrich(output)
        )


def test_legacy_hash_unchanged_and_new_snapshot_binding_required(monthly):
    output, _ = monthly
    payload = output.model_dump(mode="json", exclude={"content_hash", "schema_version"})
    assert "explanation" not in payload
    assert canonical_sha256(payload) == output.content_hash
    explanation = AnalyticsExplanationV1(
        snapshot_hash="a" * 64, outcome="degraded", reason_code="EXPLANATION_TIMEOUT"
    )
    with pytest.raises(ValueError, match="snapshot mismatch"):
        AnalysisOutputEnvelopeV2.create(**{**payload, "explanation": explanation})


def test_verdict_rejects_coerced_bool_and_candidate_tampering():
    with pytest.raises(ValueError):
        ExplanationVerdictV1(candidate_hash="a" * 64, supported=["true"])
    candidate = ExplanationCandidateV1(
        paragraphs=[{"kind": "fact", "text": "示例", "fact_ids": ["f0"]}]
    )
    with pytest.raises(ValueError):
        AnalyticsExplanationV1(
            snapshot_hash="a" * 64,
            outcome="verified",
            candidate=candidate,
            verification=ExplanationVerdictV1(candidate_hash="b" * 64, supported=[True]),
            reason_code="EXPLANATION_VERIFIED",
        )


def test_numeric_token_must_belong_to_referenced_fact_not_substring():
    candidate = ExplanationCandidateV1(
        paragraphs=[
            {
                "kind": "fact",
                "text": "合计 {{n1}} 元。",
                "fact_ids": ["f0"],
            }
        ]
    )
    with pytest.raises(ValueError, match="outside paragraph evidence"):
        candidate.render({"f0": "合计 120 元。", "f1": "新增 20 元。"})


def test_data_evidence_scope_preserves_v2_source_identity(monthly):
    from app.application.chat_model_sources import ChatModelSources
    from app.application.model_request_runtime import ModelCallSources
    from app.domain.network_policy.contracts import SourceVersionRefV1
    from threading import Lock

    output, _ = monthly
    bundle = output.verified_snapshot.analysis_input.evidence
    collector = object.__new__(ChatModelSources)
    collector.context = SimpleNamespace(
        request_id=bundle.request_ref.request_id,
        actor_id=bundle.request_ref.actor_id,
        release_id=bundle.runtime_lineage_ref.release_id,
        authorization_revision=bundle.scope_grant_ref.authorization_revision,
    )
    collector._query_envelope_hash = bundle.request_ref.query_envelope_hash
    collector._lock = Lock()
    collector.require_owned = lambda: None
    collector.base = collector.observed = ModelCallSources(
        input_sources=(
            SourceVersionRefV1(
                kind="conversation_turn", source_id="question", version="v1", content_hash="a" * 64
            ),
        )
    )
    with model_evidence_scope(bundle):
        selected = collector.for_model("answer", None)
        assert sum(item.kind == "database_record" for item in selected.input_sources) == len(
            bundle.items
        )
        collector._query_envelope_hash = "f" * 64
        with pytest.raises(NetworkPolicyError, match="network_context_changed"):
            collector.for_model("answer", None)


@pytest.mark.parametrize(
    "values,unit,required,absent",
    [
        (["2.0000"], "count", ["2 单"], ["月均", "至", "2.0000"]),
        (["0", "0"], "count", ["数值相同"], ["减少", "增加"]),
        (["1", "2", "2", "1"], "CNY", ["并列最高", "最早月份"], []),
        (["-2", "-1"], "CNY", ["合计"], ["分阶段", "增加", "减少"]),
        (["1", "2"], None, ["币种未确认"], ["元"]),
    ],
)
def test_fallback_does_not_overstate_single_month_ties_negative_or_unknown_unit(
    values, unit, required, absent
):
    from datetime import date
    from decimal import Decimal
    from app.domain.analytics.monthly_summary import monthly_statistics
    from app.domain.agent_run.monthly_delivery_narrative import monthly_delivery_narrative

    points = tuple((date(2025, index + 1, 1), Decimal(value)) for index, value in enumerate(values))
    ids = tuple(f"e{index}" for index in range(len(points)))
    metric = "sales_order_count" if unit == "count" else "sales_amount_total"
    calculations = [
        SimpleNamespace(
            formula_id=metric,
            calculation_kind="period_sum",
            input_evidence_ids=ids,
            result_decimal=sum(value for _, value in points),
            unit=unit,
        )
    ]
    calculations += [
        SimpleNamespace(
            formula_id=item.formula_id,
            calculation_kind="registered_formula",
            result_decimal=item.value,
            unit=item.unit,
        )
        for item in monthly_statistics(points, unit=unit)
    ]
    items = [
        SimpleNamespace(
            evidence_id=eid,
            candidate=SimpleNamespace(
                content=SimpleNamespace(
                    observation=SimpleNamespace(period_start=month, value_decimal=value),
                )
            ),
        )
        for eid, (month, value) in zip(ids, points)
    ]
    snapshot = SimpleNamespace(
        calculations=calculations,
        analysis_input=SimpleNamespace(evidence=SimpleNamespace(items=items)),
    )
    text = monthly_delivery_narrative(snapshot)
    assert all(word in text for word in required)
    assert all(word not in text for word in absent)
    assert "同比增长" not in text or "不代表同比增长" in text


def test_no_chart_promise_when_delivery_row_budget_omits_chart(monthly):
    output, catalog = monthly
    _, answer, _ = _deliver(output, catalog=catalog, max_inline_rows=1)
    assert not any(block.kind in {"chart", "data_table"} for block in answer.blocks)
    summary = next(block for block in answer.blocks if block.kind == "summary")
    assert "折线" not in summary.body and "下方明细" not in summary.body


def test_owner_stop_interrupts_analysis_wait_without_persisting_candidate(monthly, monkeypatch):
    from app.application import governed_analytics_five_layer_nodes_v4 as nodes
    from app.application.current_five_layer_runtime import FiveLayerCancellationRequested
    from app.domain.agent_run.budget import ExecutionCancellation

    output, _ = monthly
    source = output.verified_snapshot.analysis_input
    monkeypatch.setattr(nodes, "_resolve", lambda *_: source)
    state = SimpleNamespace(
        lifecycle="analyzing", updated_at=source.handoff_at, analysis_input_ref=None,
        query_envelope_ref=SimpleNamespace(artifact_schema_version="query-envelope.v3"),
    )

    async def scenario():
        started = asyncio.Event()

        class Pending:
            async def enrich(self, output):
                started.set()
                await asyncio.Future()

        cancellation = ExecutionCancellation()
        node = nodes.GovernedAnalyticsAnalysisNodeV4(
            coordinator=SimpleNamespace(analyze=lambda *args, **kwargs: output),
            monthly_summary_enabled=True, explanation_service=Pending(),
        )
        task = asyncio.create_task(node.run(state, None, cancellation=cancellation))
        await asyncio.wait_for(started.wait(), 1)
        cancellation.cancel("USER_CANCELLED")
        with pytest.raises(FiveLayerCancellationRequested):
            await asyncio.wait_for(task, 1)

    asyncio.run(scenario())
