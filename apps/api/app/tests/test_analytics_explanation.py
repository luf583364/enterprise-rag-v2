"""Explanations change presentation, never verified data or model authority."""

import asyncio
import json
from types import SimpleNamespace

import pytest

from app.application.analysis.analytics_explanation import AnalyticsExplanationService
from app.application.model_access.model_evidence_scope import (
    current_model_evidence,
    model_evidence_scope,
)
from app.application.analysis.analytics_summary_scope import current_analytics_summary
from app.application.access.network_policy_service import NetworkPolicyError
from app.domain.agent_run.analysis_output_v2 import AnalysisOutputEnvelopeV2
from app.domain.agent_run.analytics_explanation import (
    AnalyticsExplanationV1,
    ExplanationCandidateV1,
    ExplanationVerdictV1,
    output_narrative,
    output_narrative_sections,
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
            update = (
                dict(request.param)
                if isinstance(request.param, dict)
                else {"resolved_query": request.param}
            )
            update.pop("adaptive_delivery", None)
            values[3] = values[3].model_copy(update=update)
            return tuple(values)

        monkeypatch.setattr(fixtures, "_fixture", with_query)
    typed, plan = _compiled(monkeypatch)
    evidence = _run(typed, plan, _batch(typed, plan, month_count=12))
    coordinator, _ = _coordinator()
    output = coordinator.analyze(
        evidence.analysis_input,
        produced_at=evidence.analysis_input.handoff_at,
        monthly_summary=True,
        adaptive_delivery=bool(
            isinstance(getattr(request, "param", None), dict)
            and request.param.get("adaptive_delivery")
        ),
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
    enriched = asyncio.run(AnalyticsExplanationService(port).enrich(output))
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
        "为什么后半年的销售发生变化",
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
    result = asyncio.run(AnalyticsExplanationService(Completion(failure=failure)).enrich(output))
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
                reply["paragraphs"].append(
                    {
                        "kind": "interpretation",
                        "text": "增长来自客户需求旺盛。",
                        "fact_ids": ["f0"],
                    }
                )
            else:
                reply.update(
                    supported=[True, False], reason_codes=["SUPPORTED", "UNGROUNDED_CAUSE"]
                )
            return json.dumps(reply, ensure_ascii=False)

    result = asyncio.run(AnalyticsExplanationService(Mixed()).enrich(output))
    assert result.explanation.outcome == "partially_verified"
    assert result.explanation.verification.candidate_hash == canonical_sha256(
        result.explanation.candidate
    )
    assert result.verified_data_views == output.verified_data_views
    delivery, answer, _ = _deliver(result, catalog=catalog)
    body = next(block.body for block in answer.blocks if block.kind == "summary")
    assert "本次查询期间" in body and "已移除" in body
    assert "客户需求旺盛" not in body
    assert "EXPLANATION_PARTIAL" in delivery.reason_codes
    sections = dict(output_narrative_sections(result))
    assert "本次查询期间" in sections["核心发现"]
    assert "客户需求旺盛" not in "".join(sections.values())
    assert "已移除" in sections["业务提醒"]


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
        asyncio.run(AnalyticsExplanationService(Completion(failure=failure)).enrich(output))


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
    from app.application.model_access.chat_model_sources import ChatModelSources
    from app.application.model_access.model_request_runtime import ModelCallSources
    from app.domain.network_policy.contracts import SourceVersionRefV1
    from threading import Lock

    output, _ = monthly
    bundle = output.verified_snapshot.analysis_input.evidence
    collector = object.__new__(ChatModelSources)
    collector.instruction_sources = None
    collector.office = False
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
        (["0", "0", "0", "1", "2", "3"], "count", ["合计"], []),
        (["-3", "-2", "-1", "1", "2", "3"], "CNY", ["合计"], ["分阶段"]),
    ],
)
def test_fallback_does_not_overstate_single_month_ties_negative_or_unknown_unit(
    values, unit, required, absent
):
    from app.domain.agent_run.monthly_delivery_narrative import monthly_delivery_narrative

    snapshot = _monthly_snapshot(values, unit)
    text = monthly_delivery_narrative(snapshot)
    assert all(word in text for word in required)
    assert all(word not in text for word in absent)
    assert "同比增长" not in text or "不代表同比增长" in text
    sections = dict(
        output_narrative_sections(
            SimpleNamespace(
                verified_snapshot=snapshot,
                explanation=None,
                findings=(),
            )
        )
    )
    if len(values) == 6:
        assert "基数为零或负数，不作增长率解读" in sections["季度对照说明"]
        assert "增加" not in sections["季度对照说明"]
    else:
        assert "季度对照说明" not in sections or "较 2025-Q" not in sections["季度对照说明"]


def _monthly_snapshot(values, unit, *, comparison=None):
    from datetime import date
    from decimal import Decimal
    from app.domain.analytics.monthly_summary import calendar_half_statistics, monthly_statistics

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
    statistics = monthly_statistics(points, unit=unit)
    if comparison == "calendar_halves":
        statistics += calendar_half_statistics(points, unit=unit)
    calculations += [
        SimpleNamespace(
            formula_id=item.formula_id,
            calculation_kind="registered_formula",
            result_decimal=item.value,
            unit=item.unit,
        )
        for item in statistics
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
    return SimpleNamespace(
        calculations=calculations,
        analysis_input=SimpleNamespace(
            evidence=SimpleNamespace(items=items),
            directive=SimpleNamespace(period_comparison=comparison),
        ),
    )


@pytest.mark.parametrize("base", ["0", "-2", "4"])
def test_half_year_lead_uses_verified_amount_year_and_available_change(base):
    snapshot = _monthly_snapshot([base] * 6 + ["2"] * 6, "CNY", comparison="calendar_halves")
    output = SimpleNamespace(
        verified_snapshot=snapshot,
        explanation=None,
        findings=(),
    )
    ((title, text),) = output_narrative_sections(output, concise=True, comparison_lead=True)
    assert title == "2025年销售额 · 上下半年对比"
    assert "下半年合计 12.00 元" in text
    assert "不代表同比" in text
    if base == "4":
        assert "-50.00%" in text
    else:
        assert "%" not in text and "不提供增长率" in text
    assert output_narrative_sections(output, concise=True)[0][0] == "一句话结论"


def test_no_chart_promise_when_delivery_row_budget_omits_chart(monthly):
    output, catalog = monthly
    _, answer, _ = _deliver(output, catalog=catalog, max_inline_rows=1)
    assert not any(block.kind in {"chart", "data_table"} for block in answer.blocks)
    summary = next(block for block in answer.blocks if block.kind == "summary")
    assert "折线" not in summary.body and "下方明细" not in summary.body


def test_owner_stop_interrupts_analysis_wait_without_persisting_candidate(monthly, monkeypatch):
    from app.application.orchestration import governed_analytics_five_layer_nodes_v4 as nodes
    from app.application.orchestration.current_five_layer_runtime import (
        FiveLayerCancellationRequested,
    )
    from app.domain.agent_run.budget import ExecutionCancellation

    output, _ = monthly
    source = output.verified_snapshot.analysis_input
    monkeypatch.setattr(nodes, "_resolve", lambda *_: source)
    state = SimpleNamespace(
        lifecycle="analyzing",
        updated_at=source.handoff_at,
        analysis_input_ref=None,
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
            monthly_summary_enabled=True,
            explanation_service=Pending(),
        )
        task = asyncio.create_task(node.run(state, None, cancellation=cancellation))
        await asyncio.wait_for(started.wait(), 1)
        cancellation.cancel("USER_CANCELLED")
        with pytest.raises(FiveLayerCancellationRequested):
            await asyncio.wait_for(task, 1)

    asyncio.run(scenario())


@pytest.mark.parametrize(
    "query,shapes",
    [
        ("2025年销售总额是多少？", ("answer",)),
        ("2025年销售额情况怎么样？", ("answer", "table", "chart")),
        ("分析物流运单数的月度趋势", ("answer", "table", "chart")),
        ("统计2025年销售额，给我表格", ("answer", "table")),
        ("分析2025年销售额，但不要图表", ("answer", "table")),
        ("分析全年销售额，只要一句话", ("answer",)),
        ("查询2025年每个月的实际应付金额，并说明金额单位及数据局限。", ("answer", "table")),
        ("查询2025年每个月的实际出库运单数量。", ("answer", "table")),
        ("请逐月列出销售订单数", ("answer", "table")),
        ("给出2025年各月配送吨数，不要图", ("answer", "table")),
    ],
)
def test_chat_presentation_intent_selects_existing_shapes(query, shapes):
    from app.domain.query_routing.lf_metric_intent import lf_chat_output_shapes

    assert lf_chat_output_shapes(query) == shapes


@pytest.mark.parametrize(
    "monthly",
    [
        {"requested_output_shapes": ("answer",)},
        {"requested_output_shapes": ("answer", "table")},
        {"requested_output_shapes": ("answer", "chart")},
        {"requested_output_shapes": ("answer", "table", "chart")},
    ],
    indirect=True,
)
def test_chat_composition_selects_verified_content_and_disabled_mode_restores_old_output(monthly):
    from app.application.delivery.governed_sales_delivery import GovernedSalesDeliveryCoordinator
    from app.tests.test_governed_sales_delivery import _request

    output, catalog = monthly
    before = output.model_dump_json()
    request = _request(output).model_copy(update={"surface": "chat"})

    def deliver(enabled):
        return GovernedSalesDeliveryCoordinator(compose_chat=enabled).deliver(
            output,
            delivery_request=request,
            citation_catalog=catalog,
            analysis_directive=output.verified_snapshot.analysis_input.directive,
            frozen_at=output.produced_at,
        )

    result, answer, report = deliver(True)
    assert answer is not None and report is not None and result.plan is not None
    summaries = [block for block in answer.blocks if block.kind == "summary"]
    assert summaries[0].headline == "一句话结论"
    assert all(block.binding.calculation_ids and block.binding.evidence_ids for block in summaries)
    shapes = output.verified_snapshot.analysis_input.directive.requested_output_shapes
    assert any(block.kind == "chart" for block in answer.blocks) == ("chart" in shapes)
    assert any(block.kind == "data_table" for block in answer.blocks) == (
        "table" in shapes or "chart" in shapes
    )
    if shapes == ("answer",):
        assert len(summaries) == 1 and "月均" not in summaries[0].body
        assert len(next(block for block in answer.blocks if block.kind == "metric_grid").items) == 1
    else:
        assert any(block.headline == "核心发现" for block in summaries)
        table = next(block for block in answer.blocks if block.kind == "data_table")
        assert table.visibility == ("details" if "chart" in shapes else "primary")
        assert "不能判断变化的业务原因" in "".join(block.body for block in summaries)
    _, old, _ = deliver(False)
    assert next(block.body for block in old.blocks if block.kind == "summary") == output_narrative(
        output
    )
    assert any(block.kind == "chart" for block in old.blocks)
    assert output.model_dump_json() == before
    assert answer.citations == old.citations

    from app.domain.agent_run.answer_view_model_v2 import AnswerViewModelV2

    forged = list(answer.blocks)
    forged[0] = summaries[0].model_copy(update={"body": "销售增长来自客户需求旺盛。"})
    with pytest.raises(ValueError):
        AnswerViewModelV2.create_from_plan(
            view_model_id="forged-composition",
            delivery_plan=result.plan,
            content_inventory=result.plan.content_inventory,
            analysis_output=output,
            verified_snapshot=output.verified_snapshot,
            citation_catalog=catalog,
            status=answer.status,
            blocks=tuple(forged),
            reason_codes=answer.reason_codes,
            created_at=output.produced_at,
        )


def test_chat_composition_default_is_off_and_runtime_flag_is_required():
    from app.core.config import FeatureFlags

    assert FeatureFlags().analysis_delivery_composition_v1 is False
    with pytest.raises(ValueError, match="requires monthly summary"):
        FeatureFlags(analysis_delivery_composition_v1=True)


@pytest.mark.parametrize(
    "monthly",
    [
        {"requested_output_shapes": ("answer", "table", "chart"), "adaptive_delivery": True},
    ],
    indirect=True,
)
def test_adaptive_overview_selects_four_primary_metrics_and_folds_the_rest(monthly, tmp_path):
    from app.application.delivery.governed_sales_delivery import GovernedSalesDeliveryCoordinator
    from app.tests.test_governed_sales_delivery import _request

    output, catalog = monthly
    _, answer, _ = GovernedSalesDeliveryCoordinator(compose_chat=True).deliver(
        output,
        delivery_request=_request(output).model_copy(update={"surface": "chat"}),
        citation_catalog=catalog,
        analysis_directive=output.verified_snapshot.analysis_input.directive,
        frozen_at=output.produced_at,
    )
    grids = [block for block in answer.blocks if block.kind == "metric_grid"]
    assert len(grids[0].items) == 4
    assert all(block.visibility == "details" for block in grids[1:])
    assert sum(block.kind == "chart" for block in answer.blocks) == 1
    assert sum(block.kind == "data_table" for block in answer.blocks) == 1
    assert len({item.calculation_id for block in grids for item in block.items}) == len(
        output.verified_snapshot.calculations
    )
    assert next(block for block in answer.blocks if block.kind == "key_findings").binding.claim_ids
    enriched = asyncio.run(AnalyticsExplanationService(Completion()).enrich(output))
    assert enriched.verified_snapshot == output.verified_snapshot
    assert any(
        item.verification_reason_code == "ANALYSIS_GOVERNED_EXPLANATION_VERIFIED"
        for item in enriched.findings
    )
    assert enriched.explanation.snapshot_hash == output.verified_snapshot_hash
    from app.tests import test_historical_analysis_artifacts as history
    from app.domain.reporting.historical_analysis import (
        HistoricalAnalysisArtifactV1,
        FrozenHistoricalAnalysisScopeV1,
    )

    enriched_result, _, _ = GovernedSalesDeliveryCoordinator(compose_chat=True).deliver(
        enriched,
        delivery_request=_request(enriched).model_copy(update={"surface": "chat"}),
        citation_catalog=catalog,
        analysis_directive=enriched.verified_snapshot.analysis_input.directive,
        frozen_at=enriched.produced_at,
    )
    artifact = HistoricalAnalysisArtifactV1.create(
        organization_id="org-1",
        owner_actor_id=enriched.request_ref.actor_id,
        analysis_output=enriched,
        citation_catalog=catalog,
        delivery_plan=enriched_result.plan,
        frozen_scope=FrozenHistoricalAnalysisScopeV1.from_output(
            enriched, primary_department_id="dept-sales"
        ),
        stored_at=enriched.produced_at,
    )
    report = history._generate_ad_hoc_report(artifact, tmp_path).report_snapshot
    assert {item.text for item in enriched.findings if item.statement_kind == "inference"} <= {
        item.body for item in report.presentation_snapshot.narratives
    }


@pytest.mark.parametrize(
    "monthly",
    [
        {
            "requested_output_shapes": ("answer", "table", "chart"),
            "adaptive_delivery": True,
            "resolved_query": "比较2024年上半年和下半年的销售订单数",
            "period_comparison": "calendar_halves",
            "time_scope": "2024-01-01/2024-12-31",
        }
    ],
    indirect=True,
)
def test_calendar_half_analysis_findings_and_report_reuse_the_same_output(monthly, tmp_path):
    from app.application.delivery.governed_sales_delivery import GovernedSalesDeliveryCoordinator
    from app.domain.reporting.historical_analysis import (
        HistoricalAnalysisArtifactV1,
        FrozenHistoricalAnalysisScopeV1,
    )
    from app.tests.test_governed_sales_delivery import _request
    from app.tests import test_historical_analysis_artifacts as history

    output, catalog = monthly
    before = output.model_dump_json()
    result, answer, _ = GovernedSalesDeliveryCoordinator(compose_chat=True).deliver(
        output,
        delivery_request=_request(output).model_copy(update={"surface": "chat"}),
        citation_catalog=catalog,
        analysis_directive=output.verified_snapshot.analysis_input.directive,
        frozen_at=output.produced_at,
    )
    primary = next(block for block in answer.blocks if block.label == "delivery.metrics.primary")
    assert {item.metric_id: item.value for item in primary.items} == {
        "calendar_half.baseline": 21,
        "calendar_half.current": 57,
        "calendar_half.difference": 36,
        "calendar_half.rate": __import__("decimal").Decimal("171.4286"),
    }
    findings = next(block for block in answer.blocks if block.kind == "key_findings")
    assert tuple(item.claim_id for item in findings.items) == tuple(
        item.claim_id for item in output.findings
    )
    artifact = HistoricalAnalysisArtifactV1.create(
        organization_id="org-1",
        owner_actor_id=output.request_ref.actor_id,
        analysis_output=output,
        citation_catalog=catalog,
        delivery_plan=result.plan,
        frozen_scope=FrozenHistoricalAnalysisScopeV1.from_output(
            output, primary_department_id="dept-sales"
        ),
        stored_at=output.produced_at,
    )
    generated = history._generate_ad_hoc_report(artifact, tmp_path)
    assert generated.report_snapshot.reporting_period.primary_window.start_at.year == 2024
    assert generated.report_snapshot.reporting_period.granularity == "month"
    assert {item.body for item in generated.report_snapshot.presentation_snapshot.narratives} == {
        item.text for item in output.findings
    }
    assert generated.answer_view.blocks == answer.blocks
    from app.application.delivery.delivery_incremental_stream_v1 import delivery_chunks

    chunks = list(delivery_chunks(answer))
    assert [item.sequence for item in chunks] == list(range(1, len(chunks) + 1))
    assert any(
        item.payload.operation == "block" and item.payload.block.kind == "key_findings"
        for item in chunks
    )
    assert output.model_dump_json() == before
    payload = output.model_dump(exclude={"schema_version", "content_hash"})
    payload["findings"] = (
        output.findings[0].model_copy(update={"text": "由客户需求下降导致"}),
        *output.findings[1:],
    )
    with pytest.raises(ValueError, match="findings"):
        AnalysisOutputEnvelopeV2.create(**payload)
