"""Record ranges keep the original lookup and clarify business time once."""

import pytest

from app.tests.test_route_clarification_diagnostics import _runtime
from app.tests.test_multi_goal_slot_continuation import _reply


FIELDS = "成交方式、数量、销售单价、销售总额、采购单价、采购总额、交期"


@pytest.mark.parametrize("brand", ["T03", "Y40", "ZT7H"])
def test_grade_record_range_asks_for_time_and_keeps_all_requested_fields(brand):
    query = f"查询牌号 {brand} 的订单/销售记录，输出{FIELDS}。"
    service, model, store, _, envelope, packet = _runtime(query)
    service._goal_routing._record_range_lookup_enabled = True
    first = service.plan(packet=packet, envelope=envelope)
    assert first.status == "clarify", first.reason_codes
    assert first.clarification.missing_requirements == ("time_scope",)
    assert "订单/销售日期" in first.clarification.safe_question
    assert "RD" not in first.clarification.safe_question
    state = store.find_open(
        actor_id=envelope.actor_context.actor_id,
        session_id=envelope.conversation_context.conversation_session_id,
        now=service._clock(),
    )
    original = store.read_original_context_for_resume(state, now=service._clock()).original
    goal = original.resolved_goals.candidate.goal_candidates[0]
    assert goal.standalone_query == query
    assert goal.goal_type == "business.order.lookup"
    assert original.resolved_goals.goal_resolutions[0].record_query_type == "order_by_brand"
    assert len(model.calls) == 1


def test_time_reply_updates_only_time_without_reinterpreting_original_goal(monkeypatch):
    query = f"查询牌号 T03 的订单/销售记录，输出{FIELDS}。"
    service, model, _, _, envelope, packet = _runtime(query)
    service._goal_routing._record_range_lookup_enabled = True
    first = service.plan(packet=packet, envelope=envelope)
    captured = []
    resolve = service._goal_routing.resolve_slot_reply

    def capture(**kwargs):
        result = resolve(**kwargs)
        captured.append(result)
        return result

    monkeypatch.setattr(service._goal_routing, "resolve_slot_reply", capture)
    final = _reply(service, envelope, packet, first, request_id="request:date", text="2026年10月")
    assert final.reason_codes == ("MULTI_GOAL_EXECUTION_NOT_ENABLED",)
    prepared, restored = captured[0]
    goal = prepared.resolved.candidate.goal_candidates[0]
    local = prepared.resolved.goal_resolutions[0]
    assert goal.standalone_query.startswith(query)
    assert FIELDS in goal.standalone_query
    assert goal.goal_type == "business.order.lookup"
    assert local.record_query_type == "order_by_brand"
    assert local.time_scope.start.isoformat() == "2026-10-01"
    assert local.time_scope.end.isoformat() == "2026-10-31"
    assert local.missing_requirements == ()
    assert restored.effective_query == query
    assert len(model.calls) == 1


def test_range_flag_off_retains_rd_only_compatibility():
    service, _, _, _, envelope, packet = _runtime("查询牌号 T03 的订单记录")
    result = service.plan(packet=packet, envelope=envelope)
    assert result.clarification.missing_requirements == ("business_identifier",)
    assert "完整 RD" in result.clarification.safe_question


def test_complete_rd_does_not_require_time_when_range_flag_is_enabled():
    service, _, _, _, envelope, packet = _runtime("查询订单 RD12345678 的记录，输出交期")
    service._goal_routing._record_range_lookup_enabled = True
    result = service.plan(packet=packet, envelope=envelope)
    assert result.clarification is None
    assert result.reason_codes == ("MULTI_GOAL_EXECUTION_NOT_ENABLED",)


def test_model_standalone_cannot_drop_requested_fields():
    query = f"查询牌号 Y40 的订单记录，输出{FIELDS}。"
    service, model, store, _, envelope, packet = _runtime(query)
    service._goal_routing._record_range_lookup_enabled = True
    model.response["goal_candidates"][0]["standalone_query"] = "查询 Y40 的订单"
    first = service.plan(envelope=envelope, packet=packet)
    state = store.find_open(
        actor_id=envelope.actor_context.actor_id,
        session_id=envelope.conversation_context.conversation_session_id,
        now=service._clock(),
    )
    original = store.read_original_context_for_resume(state, now=service._clock()).original
    assert first.status == "clarify"
    assert original.resolved_goals.candidate.goal_candidates[0].standalone_query == query


def test_range_prompt_rules_follow_the_same_runtime_switch():
    from app.domain.context.rewriter import build_understanding_prompt

    query = "查询牌号 Y40 的订单记录，输出数量。"
    off = build_understanding_prompt(query, [], contract_version="v2")
    on = build_understanding_prompt(query, [], contract_version="v2", record_range_lookup_v1=True)
    assert "不能把字段清单拆成多个查询或分析目标" in on
    assert "不能把字段清单拆成多个查询或分析目标" not in off
    assert "列表、明细、表格是呈现方式" in on
    assert "独立分析或报告仍按原需求保留analysis/report" in on
    assert "区分输出层级" not in off


def test_record_time_reply_does_not_borrow_or_replace_a_sibling_period(monkeypatch):
    from app.tests.test_multi_goal_scope_issuance import _query_context

    candidate, envelope, packet = _query_context(
        (
            ("查询牌号 Y40 的订单记录，输出数量", "business.order.lookup"),
            ("查询2025年牌号 ZT7H 的订单记录，输出交期", "business.order.lookup"),
        )
    )
    service, model, _, _, _, _ = _runtime(packet.effective_query)
    service._goal_routing._record_range_lookup_enabled = True
    model.response = candidate.model_dump(mode="json")
    captured = []
    resolve = service._goal_routing.resolve_slot_reply

    def capture(**kwargs):
        result = resolve(**kwargs)
        captured.append(result)
        return result

    monkeypatch.setattr(service._goal_routing, "resolve_slot_reply", capture)
    first = service.plan(envelope=envelope, packet=packet)
    assert first.status == "clarify"
    assert first.clarification.safe_question.startswith("第 1 项")
    final = _reply(service, envelope, packet, first, request_id="request:time", text="2026年10月")
    assert final.reason_codes == ("MULTI_GOAL_EXECUTION_NOT_ENABLED",)
    local = captured[0][0].resolved.goal_resolutions
    assert [g.time_scope.start.year for g in local] == [2026, 2025]
    assert len(model.calls) == 1


def test_incomplete_month_requires_a_complete_period_and_cannot_expand_to_whole_year():
    service, model, _, _, envelope, packet = _runtime("查询10月牌号 Y40 的订单记录，输出数量。")
    service._goal_routing._record_range_lookup_enabled = True
    first = service.plan(envelope=envelope, packet=packet)
    assert first.status == "clarify", first.reason_codes
    assert first.clarification.missing_requirements == ("time_scope",)
    second = _reply(service, envelope, packet, first, request_id="request:year", text="2026年")
    assert second.status == "clarify", second.reason_codes
    final = _reply(service, envelope, packet, second, request_id="request:month", text="2026年10月")
    assert final.reason_codes == ("MULTI_GOAL_EXECUTION_NOT_ENABLED",)
    assert len(model.calls) == 1


@pytest.mark.parametrize(
    "grade,month_reply,month",
    [
        ("T03", "7月份", 7),
        ("Y40", "6月份", 6),
        ("ZT7H", "十二月", 12),
    ],
)
def test_month_reply_asks_for_year_and_resumes_the_same_record_goal(
    grade, month_reply, month, monkeypatch
):
    query = f"查询牌号 {grade} 的销售记录，输出{FIELDS}。"
    service, model, store, _, envelope, packet = _runtime(query)
    service._goal_routing._record_range_lookup_enabled = True
    first = service.plan(envelope=envelope, packet=packet)
    second = _reply(service, envelope, packet, first, request_id="request:month", text=month_reply)
    assert second.status == "clarify", second.reason_codes
    assert "还需要确认年份" in second.clarification.safe_question
    assert second.clarification.missing_requirements == ("time_scope",)
    state = store.find_open(
        actor_id=envelope.actor_context.actor_id,
        session_id=envelope.conversation_context.conversation_session_id,
        now=service._clock(),
    )
    saved = store.read_original_context_for_resume(state, now=service._clock())
    local = saved.current.resolved_goals.goal_resolutions[0]
    assert local.time_scope is None
    assert local.record_query_type == "order_by_brand"
    assert saved.original.resolved_goals.candidate.goal_candidates[0].standalone_query == query
    assert saved.current.resolved_goals.candidate.goal_candidates[0].standalone_query.endswith(
        month_reply
    )
    captured = []
    resolve = service._goal_routing.resolve_slot_reply

    def capture(**kwargs):
        result = resolve(**kwargs)
        captured.append(result[0].resolved)
        return result

    monkeypatch.setattr(service._goal_routing, "resolve_slot_reply", capture)
    final = _reply(service, envelope, packet, second, request_id="request:year", text="2025年")
    assert final.reason_codes == ("MULTI_GOAL_EXECUTION_NOT_ENABLED",)
    local = captured[0].goal_resolutions[0]
    assert local.time_scope.period_type == "month"
    assert (local.time_scope.start.year, local.time_scope.start.month) == (2025, month)
    assert local.missing_requirements == ()
    assert FIELDS in captured[0].candidate.goal_candidates[0].standalone_query
    assert len(model.calls) == 1


@pytest.mark.parametrize("last_reply,expected_month", [("2025年", 6), ("2025年8月", 8)])
def test_corrected_month_replaces_the_prior_partial_without_changing_attempt_budget(
    last_reply, expected_month, monkeypatch
):
    service, model, store, _, envelope, packet = _runtime("查询牌号 Y40 的订单记录，输出数量。")
    service._goal_routing._record_range_lookup_enabled = True
    service._clarification._max_attempts = 4
    current = service.plan(envelope=envelope, packet=packet)
    for index, reply in enumerate(("7月份", "6月份")):
        current = _reply(
            service, envelope, packet, current, request_id=f"request:month:{index}", text=reply
        )
        assert current.status == "clarify"
        assert current.clarification.max_attempts == 4
    state = store.find_open(
        actor_id=envelope.actor_context.actor_id,
        session_id=envelope.conversation_context.conversation_session_id,
        now=service._clock(),
    )
    saved = store.read_original_context_for_resume(state, now=service._clock())
    query = saved.current.resolved_goals.candidate.goal_candidates[0].standalone_query
    assert query.endswith("6月份") and "7月份" not in query
    captured = []
    resolve = service._goal_routing.resolve_slot_reply

    def capture(**kwargs):
        result = resolve(**kwargs)
        captured.append(result[0].resolved.goal_resolutions[0].time_scope)
        return result

    monkeypatch.setattr(service._goal_routing, "resolve_slot_reply", capture)
    final = _reply(
        service, envelope, packet, current, request_id="request:complete", text=last_reply
    )
    assert final.reason_codes == ("MULTI_GOAL_EXECUTION_NOT_ENABLED",)
    assert (captured[0].start.year, captured[0].start.month, captured[0].period_type) == (
        2025,
        expected_month,
        "month",
    )
    assert len(model.calls) == 1


def test_partial_month_cannot_expand_to_a_year_via_a_relative_year_reply():
    service, _, _, _, envelope, packet = _runtime("查询牌号 Y40 的销售记录，输出数量。")
    service._goal_routing._record_range_lookup_enabled = True
    service._goal_routing._relative_time_enabled = True
    first = service.plan(envelope=envelope, packet=packet)
    second = _reply(service, envelope, packet, first, request_id="request:month", text="7月份")
    third = _reply(service, envelope, packet, second, request_id="request:relative", text="去年")
    assert third.status == "clarify", third.reason_codes
    assert third.clarification.missing_requirements == ("time_scope",)
    assert third.clarification.max_attempts == 3


@pytest.mark.parametrize(
    "goal_type,query,other",
    [
        (
            "business.order.lookup",
            "查询牌号 Y40 的订单记录，输出数量",
            "查询2024年6月牌号 ZT7H 的订单记录，输出交期",
        ),
        ("business.descriptive_analysis", "分析东丽销售额", "分析其他公司2024年6月销售额"),
    ],
)
def test_partial_month_does_not_inherit_a_sibling_goals_year(goal_type, query, other, monkeypatch):
    from app.tests.test_multi_goal_scope_issuance import _query_context

    candidate, envelope, packet = _query_context(
        (
            (query, goal_type),
            (other, goal_type),
        )
    )
    service, model, store, _, _, _ = _runtime(packet.effective_query)
    service._goal_routing._record_range_lookup_enabled = True
    model.response = candidate.model_dump(mode="json")
    first = service.plan(envelope=envelope, packet=packet)
    second = _reply(service, envelope, packet, first, request_id="request:month", text="7月份")
    assert second.status == "clarify"
    assert "还需要确认年份" in second.clarification.safe_question
    state = store.find_open(
        actor_id=envelope.actor_context.actor_id,
        session_id=envelope.conversation_context.conversation_session_id,
        now=service._clock(),
    )
    saved = store.read_original_context_for_resume(state, now=service._clock())
    local = saved.current.resolved_goals.goal_resolutions
    assert local[0].time_scope is None
    assert (local[1].time_scope.start.year, local[1].time_scope.start.month) == (2024, 6)
    assert saved.current.resolved_goals.candidate.goal_candidates[0].standalone_query.endswith(
        "7月份"
    )
    captured = []
    resolve = service._goal_routing.resolve_slot_reply

    def capture(**kwargs):
        result = resolve(**kwargs)
        captured.append(result[0].resolved)
        return result

    monkeypatch.setattr(service._goal_routing, "resolve_slot_reply", capture)
    final = _reply(service, envelope, packet, second, request_id="request:year", text="2025年")
    assert final.reason_codes == ("MULTI_GOAL_EXECUTION_NOT_ENABLED",)
    resolved = captured[0]
    assert [
        (g.time_scope.start.year, g.time_scope.start.month, g.time_scope.period_type)
        for g in resolved.goal_resolutions
    ] == [(2025, 7, "month"), (2024, 6, "month")]
    assert [g.goal_type for g in resolved.candidate.goal_candidates] == [goal_type, goal_type]
    assert resolved.candidate.goal_candidates[0].standalone_query.startswith(query)
    assert resolved.goal_resolutions[1] == local[1]
    assert len(model.calls) == 1


@pytest.mark.parametrize(
    "changed", ["token", "identity_version", "configuration_version", "authority"]
)
def test_slot_preflight_keeps_invalid_continuations_closed(changed, monkeypatch):
    from app.domain.query_routing.pending_state import PendingRouteResume

    service, model, _, _, envelope, packet = _runtime("查询牌号 Y40 的销售记录，输出数量。")
    service._goal_routing._record_range_lookup_enabled = True
    first = service.plan(envelope=envelope, packet=packet)
    resume = PendingRouteResume(
        pending_route_state_id=first.clarification.pending_route_state_ref,
        resume_token=first.clarification.resume_token,
    )
    current = envelope.model_copy(
        update={
            "request_context": envelope.request_context.model_copy(
                update={"request_id": "request:bad", "trace_id": "request:bad"}
            ),
            "query_input": envelope.query_input.model_copy(update={"raw_query": "7月份"}),
        }
    )
    if changed == "token":
        resume = resume.model_copy(update={"resume_token": "invalid-token"})
    elif changed == "identity_version":
        current = current.model_copy(
            update={
                "actor_context": current.actor_context.model_copy(
                    update={"identity_version": "changed-version"}
                )
            }
        )
    elif changed == "configuration_version":
        current = current.model_copy(
            update={
                "runtime_snapshot": current.runtime_snapshot.model_copy(
                    update={"configuration_version": "changed-version"}
                )
            }
        )
    else:
        from app.application.access.authorized_scope_service import (
            MultiGoalAuthorizationUnavailable,
        )

        def unavailable(*args):
            raise MultiGoalAuthorizationUnavailable("KNOWLEDGE_BASE_ELIGIBILITY_EMPTY")

        monkeypatch.setattr(service._goal_routing, "continuation_authorization", unavailable)
    override = service.prepare_subject_reply(
        envelope=current, continuation=resume, query_rewriter=None
    )
    assert override.history_scope == "none"
    assert override.action == "clarify"
    rejected = service.plan(
        envelope=current,
        packet=packet.model_copy(update={"query_plan": override}),
        continuation=resume,
    )
    assert rejected.status == "failed"
    assert len(model.calls) == 1


@pytest.mark.parametrize(
    "record_kind", ["销售记录", "销售明细", "销售流水", "成交记录", "成交明细"]
)
def test_record_synonyms_require_time_without_the_word_order(record_kind):
    query = f"查询牌号 Y40 的{record_kind}，输出数量、交期。"
    service, model, _, _, envelope, packet = _runtime(query)
    service._goal_routing._record_range_lookup_enabled = True
    first = service.plan(envelope=envelope, packet=packet)
    assert first.status == "clarify", first.reason_codes
    assert first.clarification.missing_requirements == ("time_scope",)
    final = _reply(service, envelope, packet, first, request_id="request:date", text="2026年10月")
    assert final.reason_codes == ("MULTI_GOAL_EXECUTION_NOT_ENABLED",)
    assert len(model.calls) == 1


def test_real_model_format_failures_have_payload_free_diagnostics():
    from app.domain.observability.sink import observation_scope
    from app.tests.test_route_plan_cutover import _CaptureSink

    service, model, _, _, envelope, packet = _runtime("查询牌号 Y40 的销售记录")
    service._goal_routing._record_range_lookup_enabled = True
    model.generate = lambda *_args, **_kwargs: '```json\n{"private-body":"secret"}\n```'
    sink = _CaptureSink()
    with observation_scope(sink, envelope.request_context.request_id, "release:test"):
        result = service.plan(envelope=envelope, packet=packet)
    assert "MULTI_GOAL_CANDIDATE_INVALID" in result.reason_codes
    span = next(s for s in sink.spans if s.name == "routing.candidate_validation")
    assert span.attributes["response_shape"] == "code_fence"
    assert span.attributes["error_type"] == "JSONDecodeError"
    assert "secret" not in str(span.model_dump())


@pytest.mark.parametrize("flag,corrected", [(True, True), (True, False), (False, True)])
@pytest.mark.parametrize(
    "field,value,expected",
    [
        (
            "slot_type",
            "brand_number",
            "'business_identifier', 'time_scope', 'entity', 'comparison_basis' or 'metric'",
        ),
        ("desired_output", "list", "'answer', 'analysis' or 'report'"),
        ("desired_output", "table", "'answer', 'analysis' or 'report'"),
        (
            "response_mode",
            "table",
            "'answer_only', 'inline_analysis', 'report_only' or 'analysis_and_report'",
        ),
    ],
)
def test_candidate_schema_repair_is_bounded_and_validated(flag, corrected, field, value, expected):
    import json
    from app.domain.context.rewriter import LlmSemanticUnderstander
    from app.domain.retrieval.evidence import EvidencePack

    query = "查询牌号 Y40 的销售明细，输出数量。"
    service, model, _, _, envelope, packet = _runtime(query)
    service._goal_routing._record_range_lookup_enabled = flag
    valid = json.dumps(model.response, ensure_ascii=False)
    invalid = json.loads(valid)
    if field == "slot_type":
        invalid["goal_candidates"][0]["slot_candidates"] = [{"slot_type": value, "value": "Y40"}]
    elif field == "response_mode":
        invalid["deliverable_spec"][field] = value
    else:
        invalid[field] = value
    invalid = json.dumps(invalid, ensure_ascii=False)

    class Generator:
        def __init__(self):
            self.calls = []

        def generate(self, prompt, evidence):
            assert isinstance(evidence, EvidencePack)
            self.calls.append(prompt)
            if len(self.calls) > 1:
                assert f"{field}:literal_error; expected={expected}" in prompt
            return valid if corrected and len(self.calls) > 1 else invalid

    generator = Generator()
    service._goal_routing._understanding._understander = LlmSemanticUnderstander(
        generator, contract_version="v2", record_range_lookup_v1=flag
    )
    result = service.plan(envelope=envelope, packet=packet)
    assert len(generator.calls) == (2 if flag else 1)
    if flag and corrected:
        assert result.status == "clarify"
        assert result.clarification.missing_requirements == ("time_scope",)
    else:
        assert "MULTI_GOAL_CANDIDATE_INVALID" in result.reason_codes
