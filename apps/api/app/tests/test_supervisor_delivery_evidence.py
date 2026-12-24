"""Synthetic contracts for replay integrity and final user-visible chat evidence."""

from dataclasses import replace
from hashlib import sha256
import json
from types import SimpleNamespace

import pytest

from app.tests.supervisor_delivery_evidence import (
    RecordedUnderstanding,
    compare_delivery,
    read_chat_delivery,
)
from app.tests.test_supervisor_sales_http import (
    _events,
    chat_harness,
    configured,
    harness,
    proposal,
    provider,
    routed,
    sales_http,
)


def _record(query, prompt, raw):
    record = {
        "id": "turn",
        "release": "fixture",
        "query_hash": sha256(query.encode()).hexdigest(),
        "responses": [{"kind": "semantic", "raw": raw}],
    }
    calls = [
        {
            "id": "turn",
            "num": 1,
            "model": "offline",
            "kind": "semantic",
            "prompt": sha256(prompt.encode()).hexdigest(),
        }
    ]
    return record, calls


@pytest.mark.parametrize("change", ["query", "release", "model", "order", "purpose", "missing"])
def test_replay_rejects_unrelated_or_missing_response(change):
    record, calls = _record("question", "prompt", "{}")
    if change == "order":
        calls[0]["num"] = 2
    elif change == "purpose":
        calls[0]["kind"] = "repair"
    elif change == "missing":
        calls.clear()
    with pytest.raises(ValueError):
        RecordedUnderstanding(
            "other" if change == "query" else "question",
            record,
            calls,
            model="other" if change == "model" else "offline",
            release="other" if change == "release" else "fixture",
        )


@pytest.mark.parametrize("change", ["drift", "unused", "extra", "evidence"])
def test_fail_closed_even_if_a_caller_handles_a_generation_error(change):
    record, calls = _record("question", "prompt", "unchanged")
    model = RecordedUnderstanding("question", record, calls, model="offline", release="fixture")
    empty = SimpleNamespace(items=[])
    if change == "extra":
        assert model.generate("prompt", empty) == "unchanged"
    if change != "unused":
        with pytest.raises(AssertionError):
            model.generate(
                "different" if change == "drift" else "prompt",
                SimpleNamespace(items=[1]) if change == "evidence" else empty,
            )
    with pytest.raises(AssertionError):
        model.verify_consumed()


def test_replay_preserves_order_of_both_responses():
    record, calls = _record("question", "first", "initial")
    record["responses"].append({"kind": "repair", "raw": "corrected"})
    calls.append(dict(calls[0], num=2, kind="repair", prompt=sha256(b"second").hexdigest()))
    model = RecordedUnderstanding("question", record, calls, model="offline", release="fixture")
    empty = SimpleNamespace(items=[])
    assert model.generate("first", empty) == "initial"
    assert model.generate("second", empty) == "corrected"
    model.verify_consumed()


def test_capture_rechecks_compiled_scope_and_citations_in_history(sales_http, monkeypatch):
    h, body, calls, model, scripted = sales_http
    from app.domain.context.rewriter import _history_text
    from app.domain.context.temporary_attachment_scope import (
        TEMPORARY_ATTACHMENT_FULL_TEXT_GOAL,
        TEMPORARY_ATTACHMENT_TARGETED_GOAL,
    )
    from app.domain.query_routing.semantic_task_context import task_prompt

    query = body["message"]
    registry = h.container.route_plan_service._goal_routing._goal_registry
    goals = tuple(
        g.goal_type
        for g in registry.goals
        if g.goal_type
        not in {TEMPORARY_ATTACHMENT_FULL_TEXT_GOAL, TEMPORARY_ATTACHMENT_TARGETED_GOAL}
    )
    prompt = task_prompt(
        query, _history_text([]), goals, knowledge_context=True, analysis_clarification_enabled=True
    )
    task = proposal(query, "business.descriptive_analysis", output="summary")
    record, charges = _record(query, prompt, json.dumps(task, ensure_ascii=False))
    saved = RecordedUnderstanding(query, record, charges, model="offline", release="fixture")
    monkeypatch.setattr(model, "generate", saved.generate)
    response = h.client.post("/api/chat", json=body)
    saved.verify_consumed()
    original = read_chat_delivery(h, body, response)
    original.require_completed()
    assert not scripted.inputs
    assert len(original.citations) == 2 and "413 CNY" in original.text
    assert calls == [("sales_amount_total_by_month", ("2024-02-01", "2024-03-01"))]


def test_assistant_introduction_is_delivered_and_saved_without_answer_generation(sales_http):
    h, body, calls, model, scripted = sales_http
    query = "你是谁？"
    body.update(message=query, workspace_mode="auto")
    model.tasks = iter([proposal(query, "conversation.social_reply")])
    response = h.client.post("/api/chat", json=body)
    result = read_chat_delivery(h, body, response)
    result.require_completed()
    assert result.text.startswith("我是东华能源的专属智能助手。")
    assert all(word in result.text for word in ("知识库", "订单", "销售", "文件", "权限"))
    assert len(model.calls) == 1 and not calls and not scripted.inputs
    assert not result.citations and not result.view_citations
    assert _events(h.client.post("/api/chat", json=body).text) == _events(response.text)
    assert len(model.calls) == 1


@pytest.mark.parametrize("metric", ["合同毛利", "客户转化率"])
def test_unapproved_measure_explains_capability_without_substitution(sales_http, metric):
    h, body, calls, model, scripted = sales_http
    query = f"请汇总2024年2月的{metric}。"
    body.update(message=query, workspace_mode="auto")
    task = proposal(query, "business.descriptive_analysis", output="summary")
    start = query.index(metric)
    task["requirements"][0]["constraints"] = [
        dict(
            kind="metric",
            value_candidate="unpublished_metric_id",
            span=dict(start=start, end=start + len(metric)),
        )
    ]
    model.tasks = iter([task])
    checked = []
    h.container.route_plan_service._goal_routing.attach_data_query_rule_guard(
        lambda _envelope, metrics: checked.append(metrics),
        enable_single_lf_projection=True,
        goal_analytics_available=True,
    )
    response = h.client.post("/api/chat", json=body)
    result = read_chat_delivery(h, body, response)
    (route,) = [e for e in _events(response.text) if e["type"] == "route"]
    assert not scripted.inputs and "unpublished_metric_id" not in result.text
    result.require_unapproved_metric_explanation(route=route, rule_checks=checked, queries=calls)
    # Even a complete refusal must fail if the response adds an unsupported business claim.
    for extra in ("无匹配记录。", "合计为零。", "当前账号无权查询。"):
        with pytest.raises(AssertionError):
            replace(result, text=result.text + extra).require_unapproved_metric_explanation(
                route=route, rule_checks=checked, queries=calls
            )
    with pytest.raises(AssertionError):
        result.require_unapproved_metric_explanation(
            route=route, rule_checks=checked, queries=["unexpected fallback"]
        )


@pytest.mark.parametrize("query", ["2024年2月经营情况如何？", "请汇总2024年2月合同毛利。"])
def test_unspecified_measure_asks_for_a_metric_without_rejecting_it(sales_http, query):
    h, body, calls, model, scripted = sales_http
    body.update(message=query, workspace_mode="auto")
    model.tasks = iter([proposal(query, "business.descriptive_analysis", output="summary")])
    response = h.client.post("/api/chat", json=body)
    result = read_chat_delivery(h, body, response)
    result.require_completed()
    assert "指标" in result.text and "不支持" not in result.text
    assert "未匹配到" in result.text and "未查询数据" in result.text
    assert "查询规则" in result.text and "无数据" not in result.text
    (route,) = [e for e in _events(response.text) if e["type"] == "route"]
    assert route.get("clarification") and "ROUTE_PLAN_CLARIFY" in route["flags"]["reason_codes"]
    assert "LF_ANALYTICS_METRIC_NOT_APPROVED" not in route["flags"]["reason_codes"]
    assert not any(term in result.text for term in ("无权", "权限", "没有数据", "无匹配记录"))
    assert not calls and not result.citations and not scripted.inputs


def test_authorized_month_without_rows_does_not_report_unsupported_measure(sales_http):
    h, body, calls, model, scripted = sales_http
    query = "2024年4月销售额"
    body.update(message=query, workspace_mode="auto")
    model.tasks = iter([proposal(query, "business.descriptive_analysis", output="summary")])
    response = h.client.post("/api/chat", json=body)
    result = read_chat_delivery(h, body, response)
    assert calls == [("sales_amount_total_by_month", ("2024-04-01", "2024-05-01"))]
    assert "不支持" not in result.text and "未查询" not in result.text
    # An empty list fails monthly row validation. It is not a nullable month.
    assert result.errors == ("GOVERNED_ANALYTICS_RESULT_REJECTED",)
    assert result.run_status == result.history_status == "failed"
    assert "未通过校验" in result.text and "0 CNY" not in result.text
    assert not any(term in result.text for term in ("无数据", "无匹配记录", "权限"))
    assert not result.citations and not scripted.inputs


@pytest.mark.parametrize("value", [None, "0.00"])
def test_complete_period_distinguishes_no_observations_from_a_verified_zero(value):
    from app.application.analysis.period_analytics import analyze_period
    from app.domain.analytics.period_dataset import PeriodBucket, PeriodDataset, PeriodObservation
    from app.tests.test_period_data_snapshots import selection

    query = selection("period_sales_amount")
    rows = () if value is None else (PeriodObservation(value=value),)
    bucket = PeriodBucket(start=query.period_start, rows=rows)
    data = PeriodDataset(unit="CNY", buckets=(bucket,)).normalized(query)
    result = analyze_period(query, data)
    if value is None:
        assert result.summary == ("当日在当前授权范围内无匹配记录。",)
    else:
        assert "销售额合计 0 元" in result.summary[0]
        assert not any("无匹配记录" in line for line in result.summary)


@pytest.mark.parametrize("scope", ["sales_amount_total", "sales_order_count"])
def test_capture_rule_denial_separately_from_success(sales_http, scope):
    h, body, calls, model, scripted = sales_http
    query = "查询2024年3月" + ("销售额" if scope == "sales_amount_total" else "销售订单数")
    body.update(message=query, workspace_mode="auto")
    checks = []

    def deny(envelope, metrics):
        assert envelope.actor_context.actor_id == h.actor.actor_id
        checks.append(metrics)
        raise PermissionError("synthetic denial")

    routing = h.container.route_plan_service._goal_routing
    routing.attach_data_query_rule_guard(
        deny, enable_single_lf_projection=True, goal_analytics_available=True
    )
    model.tasks = iter([proposal(query, "business.descriptive_analysis", output="summary")])
    response = h.client.post("/api/chat", json=body)
    result = read_chat_delivery(h, body, response)
    (route,) = [e for e in _events(response.text) if e["type"] == "route"]
    assert "DATA_QUERY_RULE_FORBIDDEN" in route["flags"]["reason_codes"]
    assert "LF_ANALYTICS_METRIC_NOT_APPROVED" not in route["flags"]["reason_codes"]
    assert route["flags"]["execution_skipped"] and route["flags"]["retrieval_skipped"]
    assert checks == [(scope,)] and not calls and not scripted.inputs
    assert "权限" in result.text and not any(ch.isdigit() for ch in result.text)
    assert not any(term in result.text for term in ("无数据", "无匹配记录", "不支持", "未匹配到"))
    assert not result.citations
    assert result.errors == ("AGENT_DELIVERY_NOT_COMPLETED",)
    assert result.run_status == result.history_status == "failed"
    with pytest.raises(AssertionError):
        result.require_completed()


@pytest.mark.parametrize(
    "fault",
    [
        "no_text",
        "identity",
        "history",
        "citations",
        "terminal",
        "error",
        "privacy",
        "failed",
        "no_assistant",
        "history_failed",
        "stale_ref",
        "altered_source",
        "missing_view",
        "stale_view",
    ],
)
def test_route_or_partial_receipt_is_not_success(fault):
    events = [
        dict(type="start", request_id="r", session_id="s"),
        dict(type="route", reason="PROCEED"),
        dict(type="answer_delta", content="value"),
        dict(type="citations", items=[dict(citation_id="source")]),
        dict(type="done", request_id="r"),
    ]
    assistant = dict(
        role="assistant",
        session_id="s",
        request_id="r",
        content="value",
        citations=[dict(citation_id="source")],
        delivery_status="complete",
    )
    history = [dict(role="user", content="query", session_id="s"), assistant]
    if fault == "no_text":
        events.pop(2)
    elif fault == "identity":
        assistant["request_id"] = "another"
    elif fault == "history":
        assistant["content"] = "another"
    elif fault == "citations":
        assistant["citations"] = []
    elif fault == "terminal":
        events.pop()
    elif fault == "error":
        events.insert(-1, dict(type="error", code="DELIVERY_FAILED"))
    elif fault == "no_assistant":
        history.pop()
    elif fault == "history_failed":
        assistant["delivery_status"] = "failed"
    elif fault == "altered_source":
        assistant["citations"][0]["file_id"] = "other"
    elif fault in ("missing_view", "stale_view"):
        view = dict(request_id="r", citations=[dict(citation_id="file")])
        events.insert(-1, dict(type="answer_view", view_model=view))
        if fault == "stale_view":
            assistant["structured_result"] = dict(answer_view_model=dict(view, citations=[]))
    elif fault == "stale_ref":
        assistant["content"] = "订单明细需按当前权限重新查询。"
    with pytest.raises(AssertionError):
        compare_delivery(
            events,
            history,
            session_id="s",
            question="query",
            run_status="failed" if fault == "failed" else "completed",
            order_detail=fault in ("privacy", "stale_ref"),
        ).require_completed()
