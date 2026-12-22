from __future__ import annotations

import asyncio
import hashlib
from copy import deepcopy
from datetime import date
from types import SimpleNamespace

import pytest

from app.application.orchestration.artifact_resolver import RequestScopedArtifactResolver
from app.application.conversation.chat_service import _sales_logistics_primary_interlock_required
from app.application.query_routing.goal_routing_service import _single_lf_sales_v2_candidate
from app.application.orchestration.governed_analytics_chat_primary import (
    GovernedAnalyticsChatPrimary,
)
from app.application.orchestration.governed_sales_artifact_codecs import (
    governed_analytics_artifact_codecs,
)
from app.application.query_routing.route_plan_service import RoutePlanService
from app.domain.agent_run.understanding import UnderstandingCandidateV2
from app.domain.query_routing.query_envelope import RequestedResources
from app.domain.query_routing.route_plan_validator import RoutePlanValidator
from app.tests.test_goal_routing_service import (
    NOW,
    _Model,
    _envelope,
    _packet,
    _registries,
    _service,
)
from app.tests.test_governed_analytics_execution_v2 import _fixture

QUERY = "统计2024年1月销售总额"


def _candidate(query=QUERY):
    return {
        "schema_version": "understanding-candidate.v2",
        "workspace_candidate": "business",
        "task_candidate": "descriptive_analysis",
        "intent_families": ["descriptive_analysis"],
        "goal_candidates": [
            {
                "candidate_id": "sales",
                "ordinal": 1,
                "goal_type": "business.descriptive_analysis",
                "objective": "Approved monthly sales metric",
                "standalone_query": query,
                "requirement_span": {
                    "start": 0,
                    "end": len(query),
                    "text_sha256": hashlib.sha256(query.encode()).hexdigest(),
                },
                "output_intent": "answer",
                "confidence": 0.98,
            }
        ],
        "deliverable_spec": {"response_mode": "answer_only"},
        "confidence": 0.98,
    }


def _routing(payload=None, *, enabled=True, guard=None, logistics=False):
    service = _service(_Model(payload or _candidate()), understanding_version="v2")
    service._multi_goal_route_entry_enabled = True
    service.attach_data_query_rule_guard(
        guard or (lambda *args: None),
        enable_single_lf_projection=enabled,
        enable_logistics_projection=logistics,
    )
    return service


@pytest.mark.parametrize(
    "query,metric",
    [
        ("统计2024年1月物流运单数", "shipment_count"),
        ("统计2024年1月实际出库量", "delivery_quantity_total"),
    ],
)
def test_logistics_v2_projection_uses_logistics_scope_and_the_same_rule_guard(query, metric):
    from app.domain.db.catalog import LF_LOGISTICS_SOURCE_ID

    checked = []
    routing = _routing(
        _candidate(query), logistics=True, guard=lambda envelope, rules: checked.append(rules)
    )
    result = routing.route(packet=_packet(query), envelope=_envelope(query))
    assert result.status == "proceed"
    assert result.grant.authorized_source_ids == (LF_LOGISTICS_SOURCE_ID,)
    assert checked == [(metric,)]
    assert "LF_SINGLE_GOAL_V2_VERIFIED" in result.reason_codes


@pytest.mark.parametrize(
    "query,metric",
    [
        ("查询2025年每个月的销售订单数，逐月列出结果。", "sales_order_count"),
        ("查询2025年每个月的实际出库配送吨数，并说明单位。", "delivery_quantity_total"),
    ],
)
def test_monthly_list_keeps_the_approved_metric_path_and_authorization(query, metric):
    payload = _candidate(query)
    payload["goal_candidates"][0]["output_intent"] = "list"
    checked = []
    routing = _routing(payload, logistics=True, guard=lambda envelope, rules: checked.append(rules))
    result = routing.route(packet=_packet(query), envelope=_envelope(query))
    assert result.status == "proceed"
    assert "LF_SINGLE_GOAL_V2_VERIFIED" in result.reason_codes
    assert checked == [(metric,)]


@pytest.mark.parametrize("time_shape", ["none", "slots", "per_goal"])
def test_v2_natural_language_single_metric_uses_real_route_plan_and_shared_lf_primary(
    monkeypatch, time_shape
):
    monkeypatch.setattr(
        "app.application.conversation.chat_service.get_settings",
        lambda: SimpleNamespace(flags=SimpleNamespace(sales_logistics_analytics_v1=True)),
    )
    _, closure, *_ = _fixture(monkeypatch, "sales_amount_total_by_month")
    checks = []
    understood = []
    monkeypatch.setattr(
        "app.application.query_routing.goal_routing_service._record_candidate",
        lambda lineage, candidate: understood.append(candidate),
    )
    payload = _candidate()
    if time_shape != "none":
        payload["time_expression"] = "2024\u5e741\u6708"
        goal = payload["goal_candidates"][0]
        goal["time_expression"] = "2024\u5e741\u6708"
        if time_shape == "slots":
            goal["slot_candidates"] = [{"slot_type": "time_scope", "value": "2024\u5e741\u6708"}]
        else:
            goal["per_goal_constraints"] = [
                {"kind": "time", "value_candidate": "2024\u5e741\u6708"}
            ]
    routing = _routing(payload, guard=lambda envelope, rules: checks.append(rules))
    planner = RoutePlanService(
        goal_routing=routing,
        validator=RoutePlanValidator(_registries()[0]),
        clarification=None,
        pending_enabled=False,
        clock=lambda: NOW,
        multi_goal_route_entry_enabled=True,
        multi_goal_execution_enabled=True,
    )
    packet, envelope = _packet(QUERY), _envelope(QUERY)
    planned = planner.plan(packet=packet, envelope=envelope)
    assert planned.multi_goal_handoff is None
    assert planned.plan.disposition == "proceed"
    assert "LF_SINGLE_GOAL_V2_VERIFIED" in planned.reason_codes
    assert _sales_logistics_primary_interlock_required(planned)
    assert checks == [("sales_amount_total",)]
    assert len(understood) == 1
    assert isinstance(understood[0], UnderstandingCandidateV2)
    assert len(routing._understanding._understander.calls) == 1
    observed = []

    class RuntimeReached(Exception):
        pass

    class Runtime:
        async def run_v4(self, state, options, *, control):
            observed.append(state)
            assert state.lifecycle == "route_ready"
            assert state.request_ref.request_id == envelope.request_context.request_id
            assert state.request_ref.trace_id == envelope.request_context.trace_id
            raise RuntimeReached

        def release_v4(self, *args, **kwargs):
            pass

    primary = GovernedAnalyticsChatPrimary(
        runtime=Runtime(),
        artifacts=RequestScopedArtifactResolver(
            governed_analytics_artifact_codecs(), clock=lambda: NOW
        ),
        closure_provider=SimpleNamespace(resolve=lambda **kwargs: closure),
        query_access_guard=lambda envelope, rules: checks.append(rules),
        clock=lambda: NOW,
    )
    with pytest.raises(RuntimeReached):
        asyncio.run(
            primary.run(
                query_envelope=envelope,
                context_packet=packet,
                route_plan=planned.plan,
                grant=planned.grant,
            )
        )
    assert len(observed) == 1
    assert checks == [("sales_amount_total",), ("sales_amount_total",)]


@pytest.mark.parametrize("enabled", [False, True])
def test_projection_switch_and_denied_rules_are_checked_before_execution(enabled):
    def deny(*args):
        raise PermissionError("not allowed")

    result = _routing(enabled=enabled, guard=deny).route(
        packet=_packet(QUERY), envelope=_envelope(QUERY)
    )
    if enabled:
        assert result.status == "reject" and result.handling_action is None
        assert result.reason_codes == ("DATA_QUERY_RULE_FORBIDDEN",)
    else:
        assert hasattr(result, "goal_ids")  # Original V2 multi-goal path remains intact.


@pytest.mark.parametrize(
    "resources",
    [
        RequestedResources(knowledge_base_ids=("kb_default",)),
        RequestedResources(document_ids=("doc-1",)),
        RequestedResources(attachment_refs=("att_" + "a" * 32,)),
    ],
)
def test_explicit_resource_selection_never_becomes_native_lf(resources):
    service = _routing()
    result = service.route(
        packet=_packet(QUERY), envelope=_envelope(QUERY, requested_resources=resources)
    )
    assert "LF_SINGLE_GOAL_V2_VERIFIED" not in getattr(result, "reason_codes", ())


@pytest.mark.parametrize(
    "query",
    ["RD3601803140042的销售额是多少", "查询RD3601803140042的销售总额", "统计2024年1月物流运单数"],
)
def test_non_sales_or_protected_business_slots_are_not_projected(query):
    assert (
        _single_lf_sales_v2_candidate(
            UnderstandingCandidateV2.model_validate(_candidate(query)),
            query,
            reference_date=NOW.date(),
        )
        is None
    )


@pytest.mark.parametrize(
    "change",
    [
        {"subject_mentions": [{"subject_id": "s1", "label": "restricted customer"}]},
        {"per_goal_constraints": [{"kind": "time", "value_candidate": "2025"}]},
        {"slot_candidates": [{"slot_type": "entity", "value": "restricted customer"}]},
        {"output_intent": "report"},
        {"requirement_span": {"start": 1, "end": len(QUERY)}},
    ],
)
def test_v2_only_conditions_cannot_be_silently_dropped(change):
    payload = _candidate()
    payload["goal_candidates"][0].update(change)
    assert (
        _single_lf_sales_v2_candidate(
            UnderstandingCandidateV2.model_validate(payload), QUERY, reference_date=NOW.date()
        )
        is None
    )


def test_multiple_goals_and_taxonomy_conflict_are_not_projected():
    payload = _candidate()
    second = deepcopy(payload["goal_candidates"][0])
    second.update(candidate_id="second", ordinal=2)
    payload["goal_candidates"].append(second)
    assert (
        _single_lf_sales_v2_candidate(
            UnderstandingCandidateV2.model_validate(payload), QUERY, reference_date=NOW.date()
        )
        is None
    )

    payload = _candidate()
    payload["intent_families"].append("enterprise_knowledge")
    assert (
        _single_lf_sales_v2_candidate(
            UnderstandingCandidateV2.model_validate(payload), QUERY, reference_date=NOW.date()
        )
        is None
    )


@pytest.mark.parametrize("shape", ["top", "goal", "slot", "constraint"])
def test_model_time_cannot_replace_deterministic_query_period(shape):
    payload = _candidate()
    goal = payload["goal_candidates"][0]
    if shape == "top":
        payload["time_expression"] = "2025年1月"
    elif shape == "goal":
        goal["time_expression"] = "2025年1月"
    elif shape == "slot":
        goal["slot_candidates"] = [{"slot_type": "time_scope", "value": "2025年1月"}]
    else:
        goal["per_goal_constraints"] = [{"kind": "time", "value_candidate": "2025年1月"}]
    assert (
        _single_lf_sales_v2_candidate(
            UnderstandingCandidateV2.model_validate(payload), QUERY, reference_date=NOW.date()
        )
        is None
    )


def test_server_owned_rewrite_uses_effective_query_without_second_memory_read():
    raw = "那一月的销售额呢"
    packet = _packet(raw, effective_query=QUERY)
    result = _routing().route(packet=packet, envelope=_envelope(raw))
    assert result.status == "proceed"
    assert "LF_SINGLE_GOAL_V2_VERIFIED" in result.reason_codes


@pytest.mark.parametrize("model_year,projects", [(2024, False), (2025, True)])
def test_relative_time_uses_request_year_instead_of_source_cutoff(model_year, projects):
    query = "统计去年销售总额"
    payload = _candidate(query)
    payload["time_expression"] = f"{model_year}年"
    payload["goal_candidates"][0]["per_goal_constraints"] = [
        {"kind": "time", "value_candidate": f"{model_year}年"}
    ]
    service = _routing(payload)
    service._source_reference_date = date(2025, 12, 31)
    service._relative_time_enabled = True
    envelope = _envelope(query)  # received_at is in 2026.
    assert envelope.request_context.received_at.year == 2026
    result = service.route(packet=_packet(query), envelope=envelope)
    assert ("LF_SINGLE_GOAL_V2_VERIFIED" in getattr(result, "reason_codes", ())) is projects
    if projects:
        assert result.resolved.time_range.start == date(2025, 1, 1)
        assert result.resolved.time_range.end == date(2025, 12, 31)


@pytest.mark.parametrize(
    "suffix,expected",
    [
        ("", ("sales_order_count", "sales_amount_total", "sales_actual_payable_total")),
        (
            "，包含实际应付",
            ("sales_order_count", "sales_amount_total", "sales_actual_payable_total"),
        ),
    ],
)
def test_h4_fixed_monthly_report_preserves_query_and_metrics(suffix, expected):
    from app.application.data_services.lf_analytics_request import select_lf_metric_request
    from app.application.query_routing.goal_routing_service import _fixed_sales_monthly_candidate

    query = "生成2025年6月销售月报" + suffix

    goals = _fixed_sales_monthly_candidate(query).goal_candidates
    *metrics, report = goals
    assert report.goal_type == "delivery.report_request" and len(metrics) == 3
    assert all(goal.standalone_query == query for goal in metrics)
    selections = [select_lf_metric_request(goal.slot_candidates[0].value) for goal in metrics]
    assert tuple(item.metric_id if item else None for item in selections) == expected


@pytest.mark.parametrize(
    "wording,projects", [("销售额", True), ("营收", False), ("卖了多少钱", False)]
)
def test_h5_model_objective_alone_cannot_bind_sales_metric(wording, projects):
    from app.application.data_services.lf_analytics_request import select_lf_analytics_request

    query = f"2025年6月{wording}？"
    payload = _candidate(query)
    payload["goal_candidates"][0]["objective"] = "计算销售额 sales_amount_total"
    candidate = UnderstandingCandidateV2.model_validate(payload)
    projected = _single_lf_sales_v2_candidate(
        candidate, query, reference_date=NOW.date(), require_complete_slots=True
    )
    assert (projected is not None) is projects
    selection = select_lf_analytics_request(candidate.goal_candidates[0].standalone_query)
    assert (selection.metric_id if selection else None) == (
        "sales_amount_total" if projects else None
    )


@pytest.mark.parametrize("governed", [False, True])
def test_h4_actual_report_entry_with_explicit_metric(governed):
    from app.application.data_services.lf_analytics_request import (
        select_lf_fixed_sales_monthly_report,
    )

    query = "生成2025年6月销售月报，包含实际应付"
    result = _service(
        _Model(RuntimeError("isolated report fallback")),
        governed_standard_reports_v1_enabled=governed,
    ).route(packet=_packet(query), envelope=_envelope(query))
    assert result.status == "proceed", result.reason_codes
    *metrics, delivery = result.goals
    assert delivery.goal_type == "delivery.report_request"
    assert len(metrics) == 3 and all(goal.standalone_query == query for goal in metrics)
    selection = select_lf_fixed_sales_monthly_report(query)
    assert selection.metric_ids == (
        "sales_order_count",
        "sales_amount_total",
        "sales_actual_payable_total",
    )
