"""Shared semantic planning and pending actions using the real QR composition."""

import json
from datetime import UTC, date, datetime

import pytest

from app.domain.agent_run.understanding import SemanticUnderstanding, MultiGoalUnderstandingError
from app.domain.context.rewriter import LlmSemanticUnderstander
from app.domain.query_routing.semantic_task_context import (
    PendingReplyDecisionV1,
    adapt_task_candidate,
    semantic_catalog,
)
from app.tests.test_route_clarification_diagnostics import _runtime
from app.tests.test_multi_goal_slot_continuation import _reply


def requested_scope():
    return dict(execution="requested", period="intact", population="whole")


def proposal(query, goal="business.order.lookup", *, output=None, reason=None):
    if output is None:
        output = "answer" if goal == "conversation.social_reply" else "list"
    item = dict(goal_type=goal, span=dict(start=0, end=len(query)), output_intent=output)
    if goal in {"business.descriptive_analysis", "business.comparison"}:
        item["analysis_scope"] = requested_scope()
    if reason:
        item["unmapped_reason"] = reason
    return dict(
        schema_version="semantic-task-candidate.v1",
        requirements=[item],
        desired_output="answer",
        deliverable_spec={"response_mode": "answer_only"},
        confidence=0.95,
    )


class Generator:
    def __init__(self, tasks, replies=()):
        self.tasks, self.replies = iter(tasks), iter(replies)
        self.calls = []
        self.sales_review = requested_scope() | {"operation": "single_period"}

    def generate(self, prompt, evidence):
        self.calls.append(prompt)
        if prompt.startswith("独立核对本轮销售分析请求"):
            if isinstance(self.sales_review, Exception):
                raise self.sales_review
            if isinstance(self.sales_review, str):
                return self.sales_review
            return json.dumps(self.sales_review)
        value = next(self.replies if "pending-reply-decision.v1" in prompt else self.tasks)
        return value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)


@pytest.mark.parametrize(
    ("question", "expected"),
    [
        ("请简要介绍青栖设备集团。", ["主要业务与产品", "业务布局"]),
        ("青栖设备集团哪年上市？", []),
        ("只介绍一下青栖设备集团的主营业务。", []),
    ],
)
def test_overview_plan_is_bound_to_a_whole_subject_question(question, expected):
    item = proposal(question, "knowledge.question_answer", output="answer")
    item["requirements"][0].update(
        subjects=[{"subject_id": "s1", "label": "青栖设备集团"}],
        overview_points=["主要业务与产品", "业务布局"],
    )
    (goal,) = adapt_task_candidate(
        json.dumps(item), question, ("knowledge.question_answer",)
    ).goal_candidates
    assert goal.model_dump(mode="json").get("overview_points", []) == expected
    if not expected:
        assert "overview_points" not in goal.model_dump()


@pytest.mark.parametrize("source", ["维护规程", "北区机床维护规程", "《检修交接记录.pdf》"])
def test_source_requirement_preserves_original_scope(source):
    query = f"只按{source}，复位前须检查什么？"
    candidate = proposal(query, "knowledge.question_answer", output="answer")
    named = source != "维护规程"
    if named:
        label = source.strip("《》")
        start = query.index(label)
        candidate["requirements"][0]["subjects"] = [
            {
                "subject_id": "s1",
                "label": label,
                "span": {"start": start, "end": start + len(label)},
            }
        ]
    model = Generator([candidate])
    raw = LlmSemanticUnderstander(model, contract_version="v2").generate(
        query,
        [],
        semantic_goals=("knowledge.question_answer",),
    )
    (goal,) = json.loads(raw)["goal_candidates"]
    assert goal["standalone_query"] == query
    assert [s["label"] for s in goal["subject_mentions"]] == (
        [source.strip("《》")] if named else []
    )
    assert "来源类别" in model.calls[0]


def test_generic_source_is_quoted_in_full_request_and_objective():
    query = "只按报销规范，跨市出差的住宿费怎样报销？"
    candidate = proposal(query, "knowledge.question_answer", output="answer")
    candidate["requirements"][0].update(
        document_answer_purpose="document_content",
        source_category="报销规范",
    )
    (goal,) = adapt_task_candidate(
        json.dumps(candidate), query, ("knowledge.question_answer",)
    ).goal_candidates
    assert goal.standalone_query == goal.objective == query
    assert not goal.subject_mentions


@pytest.mark.parametrize(
    "query,updates",
    [
        ("只按报销规范，住宿费怎样报销？", {"source_category": "开支标准"}),
        ("只按报销规范，住宿费怎样报销？", {"objective": "住宿费怎样报销？"}),
        ("按《报销规范》，住宿费怎样报销？", {}),
        ("按报销规范，现行上限是多少？", {"document_answer_purpose": "business_validity"}),
        (
            "按报销规范，北方公司怎么报销？",
            {"subjects": [{"subject_id": "a", "label": "北方公司"}]},
        ),
        (
            "按报销规范，去年标准是多少？",
            {"constraints": [{"kind": "time", "value_candidate": "去年"}]},
        ),
    ],
)
def test_category_cannot_erase_source_or_coexist_with_identity_constraints(query, updates):
    candidate = proposal(query, "knowledge.question_answer", output="answer")
    item = candidate["requirements"][0]
    item.update(document_answer_purpose="document_content", source_category="报销规范")
    item.update(updates)
    with pytest.raises(ValueError, match="source_category"):
        adapt_task_candidate(json.dumps(candidate), query, ("knowledge.question_answer",))


def test_named_source_cannot_be_downgraded_to_a_category():
    query = "请按《季度维修记录.pdf》说明设备状态。"
    missing_subject = proposal(query, "knowledge.question_answer", output="answer")
    with pytest.raises(MultiGoalUnderstandingError) as error:
        adapt_task_candidate(json.dumps(missing_subject), query, ("knowledge.question_answer",))
    assert error.value.code == "NAMED_DOCUMENT_IDENTITY_REQUIRED"


def test_overlapping_requirements_receive_the_existing_bounded_semantic_repair():
    query = "查看第一个事项，查看第二个事项"
    base = proposal(query, "knowledge.question_answer")
    invalid = {
        **base,
        "requirements": [
            {**base["requirements"][0], "span": {"start": 0, "end": 10}},
            {**base["requirements"][0], "span": {"start": 8, "end": len(query)}},
        ],
    }
    model = Generator([invalid, base])
    understanding = LlmSemanticUnderstander(model, contract_version="v2")
    raw = understanding.generate(query, [], semantic_goals=("knowledge.question_answer",))
    assert len(json.loads(raw)["goal_candidates"]) == 1
    assert len(model.calls) == 2 and "AMBIGUOUS_REQUIREMENT_SPANS" in model.calls[-1]


def test_comparison_is_an_intent_not_a_display_component():
    query = "请总结附件并比较两种条件。"
    valid = proposal(query, "knowledge.question_answer", output="comparison")
    valid["deliverable_spec"] = {
        "response_mode": "answer_only",
        "inline_components": ["summary", "table_preview"],
    }
    invalid = {
        **valid,
        "deliverable_spec": {**valid["deliverable_spec"], "inline_components": ["comparison"]},
    }
    model = Generator([invalid, valid])
    raw = LlmSemanticUnderstander(model, contract_version="v2").generate(
        query, [], semantic_goals=("knowledge.question_answer",)
    )
    assert len(model.calls) == 2
    parsed = json.loads(raw)
    assert parsed["deliverable_spec"]["inline_components"] == ["summary", "table_preview"]
    assert "table_preview" in model.calls[0] and f"[0,{len(query)})" in model.calls[0]


@pytest.mark.parametrize(
    ("query", "subject", "selected_document"),
    [
        ("介绍一下质检报告", "质检报告", None),
        ("介绍一下这份资料", "这份资料", None),
        ("介绍一下《差旅制度.pdf》", "差旅制度.pdf", None),
        ("概述《秋日见闻》", "秋日见闻", None),
        ("通读这篇文章后说说青栖集团的储能业务", "青栖集团", None),
        ("根据采购合同的规定说明青栖集团的付款义务", "青栖集团", None),
        ("介绍一下青栖设备集团", "青栖设备集团", "doc-selected"),
        ("介绍青栖设备集团并说明主营业务", "青栖设备集团并说明主营业务", None),
    ],
)
def test_topic_introduction_correction_keeps_document_and_composite_intent(
    query,
    subject,
    selected_document,
):
    from app.domain.query_routing.query_envelope import RequestedResources

    task = proposal(query, "knowledge.question_answer", output="summary")
    start = query.index(subject)
    task["requirements"][0].update(
        document_answer_purpose="document_content",
        subjects=[
            {
                "subject_id": "subject",
                "label": subject,
                "needs_identity_confirmation": False,
                "span": {"start": start, "end": start + len(subject)},
            }
        ],
    )
    service, _, _, _, envelope, packet = runtime(query, tasks=[task])
    envelope = envelope.model_copy(
        update={
            "workspace_preference": "auto",
            "delivery_preference": envelope.delivery_preference.model_copy(
                update={"mode": "answer"}
            ),
        }
    )
    if selected_document:
        envelope = envelope.model_copy(
            update={
                "requested_resources": RequestedResources(
                    selection_mode="scoped",
                    knowledge_base_ids=("kb-a",),
                    document_ids=(selected_document,),
                )
            }
        )
    result = service._goal_routing.route(envelope=envelope, packet=packet)
    assert result.resolved.candidate.goal_candidates[0].output_intent == "summary"


def test_topic_introduction_preserves_company_and_business_line_as_retrieval_subjects():
    query = "介绍一下东华能源的碳纤维产业"
    task = proposal(query, "knowledge.question_answer", output="summary")
    task["requirements"][0].update(
        document_answer_purpose="document_content",
        subjects=[
            {"subject_id": str(i), "label": label, "needs_identity_confirmation": False}
            for i, label in enumerate(("东华能源", "碳纤维产业"), 1)
        ],
    )
    service, _, _, _, envelope, packet = runtime(query, tasks=[task])
    envelope = envelope.model_copy(
        update={
            "workspace_preference": "auto",
            "delivery_preference": envelope.delivery_preference.model_copy(
                update={"mode": "answer"}
            ),
        }
    )
    result = service._goal_routing.route(envelope=envelope, packet=packet)
    (goal,) = result.resolved.candidate.goal_candidates
    assert goal.output_intent == "answer"
    assert [subject.label for subject in goal.subject_mentions] == ["东华能源", "碳纤维产业"]


@pytest.mark.parametrize("first_kind", ["uncertain", "unavailable", "cancelled"])
def test_explicit_knowledge_reconsiders_failed_classification_once(first_kind):
    query = "材料检验记录中，工位 TB-819 在 2026-05-18 的实测余量是多少？"
    confirmed = proposal(query, "knowledge.question_answer", output="answer")
    if first_kind == "uncertain":
        first = {**confirmed, "confidence": 0.4}
    else:
        first = proposal(
            query,
            None,
            reason={
                "unavailable": "CAPABILITY_NOT_AVAILABLE",
                "cancelled": "CANCELLED_BY_USER",
            }[first_kind],
        )
    service, model, _, _, envelope, packet = runtime(query, tasks=[first, confirmed])
    envelope = envelope.model_copy(update={"workspace_preference": "knowledge"})
    result = service._goal_routing.route(envelope=envelope, packet=packet)
    if first_kind == "cancelled":
        assert len(model.calls) == 1
        assert not result.resolved.candidate.goal_candidates
        return
    assert len(model.calls) == 2
    (goal,) = result.resolved.candidate.goal_candidates
    (local,) = result.resolved.goal_resolutions
    assert goal.standalone_query == query
    assert local.time_scope.start == local.time_scope.end == date(2026, 5, 18)
    assert not local.missing_requirements


@pytest.mark.parametrize("wrong_goal", [None, "business.order.lookup", "conversation.social_reply"])
def test_knowledge_reconsideration_does_not_substitute_an_unrelated_goal(wrong_goal):
    query = "执行未登记的维护操作"
    first = proposal(query, None, reason="CAPABILITY_NOT_AVAILABLE")
    second = proposal(
        query, wrong_goal, reason="CAPABILITY_NOT_AVAILABLE" if wrong_goal is None else None
    )
    service, model, _, _, envelope, packet = runtime(query, tasks=[first, second])
    result = service._goal_routing.route(
        envelope=envelope.model_copy(update={"workspace_preference": "knowledge"}), packet=packet
    )
    assert len(model.calls) == 2
    assert not result.resolved.candidate.goal_candidates
    assert (
        result.resolved.candidate.unmapped_requirements[0].safe_reason_code
        == "CAPABILITY_NOT_AVAILABLE"
    )


@pytest.mark.parametrize(
    ("query", "value", "requires_time"),
    [
        ("北站灌装线一小时可以灌装多少瓶？", "一小时", False),
        ("北站灌装线一天里可以灌装多少瓶？", "一天里", False),
        ("北站灌装线过去一天灌装了多少瓶？", "一天", True),
        ("北站灌装线第三季度灌装了多少瓶？", "第三季度", True),
    ],
)
def test_knowledge_measurement_unit_does_not_become_calendar_slot(query, value, requires_time):
    task = proposal(query, "knowledge.question_answer", output="answer")
    start = query.index(value)
    task["requirements"][0].update(
        document_answer_purpose="document_content",
        constraints=[
            {
                "kind": "time",
                "value_candidate": value,
                "span": {"start": start, "end": start + len(value)},
            },
        ],
    )
    service, _, _, _, envelope, packet = runtime(query, tasks=[task])
    result = service._goal_routing.route(envelope=envelope, packet=packet)
    (goal,) = result.resolved.candidate.goal_candidates
    (local,) = result.resolved.goal_resolutions
    assert goal.standalone_query == query
    assert bool(local.missing_requirements or local.time_scope) == requires_time


@pytest.mark.parametrize(
    ("query", "purpose", "terms", "year"),
    [
        ("按制度，员工累计工作正好12年可休几天？", "document_content", (), None),
        (
            "按制度，累计工作6年、当年事假累计正好3个月符合要求吗？",
            "business_validity",
            ("累计工作6年", "当年事假累计正好3个月"),
            None,
        ),
        ("按制度，工龄满15年可休几天？", "document_content", ("15年",), None),
        (
            "按文件，员工累计工作正好12年，年休假是多少天？病假累计多久不享受当年年休假？",
            "document_content",
            ("12年", "当年"),
            None,
        ),
        (
            "按文件，员工累计工作正好12年，年休假是多少天？病假累计多久不享受当年年休假？",
            "document_content",
            ("年休假是多少天", "病假累计多久"),
            None,
        ),
        (
            "按2021年规定，员工工龄满9年，病假累计多久不能享受当年年休假？",
            "document_content",
            ("2021年", "当年"),
            2021,
        ),
        ("根据2023年规定，员工累计工作12年有多少假？", "business_validity", ("2023年",), 2023),
        ("查阅《年度物料汇总2021》中的项目名称。", "document_content", (), None),
        ("查阅《年度物料汇总2021》中的2022年产量。", "document_content", ("2022年",), 2022),
        (
            "《20210308项目概况》能证明2025年实际运营情况吗？",
            "business_validity",
            ("2025年",),
            2025,
        ),
        ("制度中已有12年工龄的员工能休几天？", "document_content", ("12年",), None),
        ("工作年限达到12年，查2026年标准。", "document_content", ("12年", "2026年"), 2026),
        ("按规定，司龄为15年可获假期吗？", "document_content", ("司龄为15年",), None),
        ("员工连续工作了 12 年，带薪假有多少？", "document_content", ("12 年",), None),
        ("按制度，2022年工龄达到 12 年可休几天？", "business_validity", ("2022年",), 2022),
        ("《预算汇总2020》中2024年收入是多少？", "document_content", ("2024年",), 2024),
        ("文件说工龄15至20年能休几天？", "document_content", ("15至20年",), None),
        ("员工在职12年3个月，年假按哪档算？", "document_content", ("12年3个月",), None),
    ],
)
def test_document_duration_and_title_do_not_select_a_business_period(query, purpose, terms, year):
    task = proposal(query, "knowledge.question_answer", output="answer")
    item = task["requirements"][0]
    item.update(
        document_answer_purpose=purpose,
        constraints=[
            {
                "kind": "time",
                "value_candidate": term,
                "span": {"start": query.index(term), "end": query.index(term) + len(term)},
            }
            for term in terms
        ],
    )
    if "《" in query:
        start, end = query.index("《"), query.index("》") + 1
        if query.startswith("《") and purpose == "document_content":
            start, end = start + 1, end - 1  # The subject may exclude the quotation marks.
        item["subjects"] = [
            {
                "subject_id": "source",
                "label": query[start:end],
                "span": {"start": start, "end": end},
                "needs_identity_confirmation": False,
            }
        ]
    service, _, _, _, envelope, packet = runtime(query, tasks=[task])
    result = service._goal_routing.route(envelope=envelope, packet=packet)
    (goal,) = result.resolved.candidate.goal_candidates
    (local,) = result.resolved.goal_resolutions
    assert goal.document_answer_purpose == purpose and goal.standalone_query == query
    assert not local.missing_requirements
    assert (local.time_scope.start.year if local.time_scope else None) == year


@pytest.mark.parametrize(
    ("value", "offset", "requires_time"),
    [
        ("12年", None, False),
        ("累计工作正好12年", 1, False),
        ("员工累计工作正好12年", 0, False),
        ("正常年休假是多少天", 0, False),
        ("当年", None, False),
        ("病假累计多久", -1, False),
        ("近12年", None, True),
        ("之前半年", None, True),
    ],
)
def test_only_unique_literal_leave_durations_survive_missing_or_shifted_model_spans(
    value, offset, requires_time
):
    query = "按文件，员工累计工作正好12年，正常年休假是多少天？这一档病假累计多久不享受当年年休假？"
    task = proposal(query, "knowledge.question_answer", output="answer")
    condition = {"kind": "time", "value_candidate": value}
    if offset is not None:
        start = query.index(value) + offset
        condition["span"] = {"start": start, "end": start + len(value)}
    task["requirements"][0].update(
        document_answer_purpose="document_content", constraints=[condition]
    )
    service, _, _, _, envelope, packet = runtime(query, tasks=[task])
    result = service._goal_routing.route(envelope=envelope, packet=packet)
    (local,) = result.resolved.goal_resolutions
    assert local.missing_requirements == (("time_range",) if requires_time else ())
    assert local.time_scope is None


def test_leave_duration_can_exclude_role_from_source_span_without_erasing_calendar_request():
    for prefix, expected_year in (("按原文", None), ("按2021年原文", 2021)):
        query = prefix + "，职工连续工作正好11年，病假累计多久不能享受当年年假？"
        task = proposal(query, "knowledge.question_answer", output="answer")
        role = "职工连续工作正好11年"
        task["requirements"][0].update(
            document_answer_purpose="document_content",
            constraints=[
                {
                    "kind": "time",
                    "value_candidate": role[2:],
                    "span": {"start": query.index(role), "end": query.index(role) + len(role)},
                },
                {
                    "kind": "time",
                    "value_candidate": "当年",
                    "span": {"start": query.index("当年"), "end": query.index("当年") + 2},
                },
            ],
        )
        service, _, _, _, envelope, packet = runtime(query, tasks=[task])
        result = service._goal_routing.route(envelope=envelope, packet=packet)
        (local,) = result.resolved.goal_resolutions
        assert not local.missing_requirements
        assert (local.time_scope.start.year if local.time_scope else None) == expected_year


def decision(action="supplement", **kwargs):
    if action in {"supplement", "correct", "accept_proposal", "select_metric", "drop_comparison"}:
        kwargs.setdefault("analysis_scope", requested_scope())
    return {
        "schema_version": "pending-reply-decision.v1",
        "action": action,
        "confidence": 0.95,
        "target_ordinal": 1 if action in {"supplement", "correct"} else None,
        **kwargs,
    }


def runtime(query, *, replies=(), tasks=None, tmp_path=None, operational=False):
    service, _, store, sessions, envelope, packet = _runtime(query)
    if tmp_path is not None:
        from app.infrastructure.persistence.db import make_engine, init_db, make_session_factory
        from app.infrastructure.persistence.sqlite_pending_route_store import (
            SqlitePendingRouteStore,
        )
        from app.application.query_routing.route_clarification_service import (
            RouteClarificationService,
        )
        from app.tests.test_multi_goal_original_context_store import _Secrets

        engine = make_engine(f"sqlite:///{(tmp_path / 'semantic-pending.db').as_posix()}")
        init_db(engine)
        sessions = make_session_factory(engine)
        store = SqlitePendingRouteStore(sessions, original_context_secrets=_Secrets())
        service._clarification = RouteClarificationService(store)
    generator = Generator(tasks or [proposal(query)], replies)
    service._goal_routing._understanding = SemanticUnderstanding(
        LlmSemanticUnderstander(generator, contract_version="v2"), contract_version="v2"
    )
    service._goal_routing._record_range_lookup_enabled = True
    service._goal_routing._semantic_task_context_enabled = True
    if operational:
        from app.domain.agent_run.registry import SourceRegistration

        routing = service._goal_routing
        routing._governed_order_range_lookup_enabled = True
        routing._record_query_source_bindings = {"order_by_brand": "sales_db"}
        routing._registered_record_query_types = frozenset({"order_by_brand"})
        routing._agent_registry = routing._agent_registry.model_copy(
            update={
                "sources": [
                    *routing._agent_registry.sources,
                    SourceRegistration(
                        source_id="sales_db",
                        source_type="analytics",
                        status="enabled",
                        capabilities=frozenset({"governed_database_lookup"}),
                    ),
                ]
            }
        )
    return service, generator, store, sessions, envelope, packet


@pytest.mark.parametrize("product", ["T03", "A12", "B88"])
@pytest.mark.parametrize("reply", ["7月份", "看7月份"])
def test_registered_order_range_month_reply_uses_request_local_year(product, reply, monkeypatch):
    from types import SimpleNamespace
    from app.domain.db.order_range_query import build_order_range_query

    query = f"查询牌号 {product} 的订单/销售记录，输出成交方式、数量、销售单价、销售总额、采购单价、采购总额、交期。"
    service, generator, _, _, envelope, packet = runtime(
        query, replies=[decision()], operational=True
    )
    now = datetime(2031, 12, 31, 16, 30, tzinfo=UTC)
    envelope = envelope.model_copy(
        update={"request_context": envelope.request_context.model_copy(update={"received_at": now})}
    )
    routing = service._goal_routing
    monkeypatch.setattr(routing, "_source_reference_date", date(2020, 4, 2))
    monkeypatch.setattr(routing, "_clock", lambda: now)
    monkeypatch.setattr(service, "_clock", lambda: now)
    captured = []
    resolve = routing.resolve_slot_reply

    def capture(**kwargs):
        result = resolve(**kwargs)
        captured.append(result[0].resolved)
        return result

    monkeypatch.setattr(routing, "resolve_slot_reply", capture)
    first = service.plan(envelope=envelope, packet=packet)
    assert first.status == "clarify"
    assert first.clarification.missing_requirements == ("time_scope",)
    final = _reply(service, envelope, packet, first, request_id="range:month", text=reply)
    local = captured[-1].goal_resolutions[0]
    assert local.time_scope is not None, final.clarification.safe_question
    assert (local.time_scope.start, local.time_scope.end) == (
        date(2032, 7, 1),
        date(2032, 7, 31),
    )
    candidate = captured[-1].candidate.goal_candidates[0]
    goal = SimpleNamespace(
        goal_id="goal:1",
        standalone_query=candidate.standalone_query,
        resolved_slot_refs=local.resolved_slot_refs,
    )
    parameters = build_order_range_query(
        goal=goal,
        resolved=captured[-1],
        goal_ids={candidate.candidate_id: goal.goal_id},
        data_profile_version="synthetic:operational",
    )
    assert parameters.sql_parameters() == {
        "product_name": product,
        "period_start": "2032-07-01",
        "period_end_exclusive": "2032-08-01",
    }
    assert parameters.requested_fields == (
        "deal_mode",
        "sale_count",
        "sale_price",
        "order_total",
        "purchase_price",
        "purchase_total",
        "delivery_date",
    )
    assert final.reason_codes == ("MULTI_GOAL_EXECUTION_NOT_ENABLED",)
    assert len(generator.calls) == 2


@pytest.mark.parametrize(
    "expression,timezone_name,expected",
    [
        ("7月份", "Asia/Shanghai", ("2032-07-01", "2032-07-31")),
        ("七月份", "UTC", ("2031-07-01", "2031-07-31")),
        ("2025年7月", "Asia/Shanghai", ("2025-07-01", "2025-07-31")),
        ("2024-02-29", "Asia/Shanghai", ("2024-02-29", "2024-02-29")),
        (
            "2031年12月30日到2032年1月2日",
            "Asia/Shanghai",
            ("2031-12-30", "2032-01-02"),
        ),
        ("7月份或8月份", "Asia/Shanghai", None),
    ],
)
def test_registered_order_range_first_query_keeps_explicit_dates_and_timezone(
    expression, timezone_name, expected, monkeypatch
):
    query = f"查询牌号 A12 {expression}的订单记录，输出数量、交期"
    service, generator, _, _, envelope, packet = runtime(query, operational=True)
    envelope = envelope.model_copy(
        update={
            "request_context": envelope.request_context.model_copy(
                update={"received_at": datetime(2031, 12, 31, 16, 30, tzinfo=UTC)}
            ),
            "query_input": envelope.query_input.model_copy(update={"timezone": timezone_name}),
        }
    )
    monkeypatch.setattr(service._goal_routing, "_source_reference_date", date(2020, 4, 2))
    result = service._goal_routing.route(envelope=envelope, packet=packet).resolved
    period = result.goal_resolutions[0].time_scope
    if expected is None:
        assert period is None and "time_scope" in result.goal_resolutions[0].missing_requirements
    else:
        assert (period.start.isoformat(), period.end.isoformat()) == expected
    assert result.candidate.goal_candidates[0].standalone_query == query
    assert len(generator.calls) == 1


@pytest.mark.parametrize(
    "boundary",
    ["range_off", "operational_off", "unregistered", "wrong_source", "disabled_source", "file"],
)
def test_order_range_current_year_requires_registered_operational_source(boundary, monkeypatch):
    from app.domain.query_routing.query_envelope import RequestedResources

    query = "查询牌号 A12 七月份的订单记录，输出数量"
    service, _, _, _, envelope, packet = runtime(query, operational=True)
    routing = service._goal_routing
    if boundary == "range_off":
        monkeypatch.setattr(routing, "_record_range_lookup_enabled", False)
    elif boundary == "operational_off":
        monkeypatch.setattr(routing, "_governed_order_range_lookup_enabled", False)
    elif boundary == "unregistered":
        monkeypatch.setattr(routing, "_registered_record_query_types", frozenset())
    elif boundary == "wrong_source":
        monkeypatch.setattr(routing, "_record_query_source_bindings", {"order_by_brand": "other"})
    elif boundary == "disabled_source":
        routing._agent_registry = routing._agent_registry.model_copy(
            update={
                "sources": [
                    source.model_copy(update={"status": "disabled"})
                    if source.source_id == "sales_db"
                    else source
                    for source in routing._agent_registry.sources
                ]
            }
        )
    else:
        envelope = envelope.model_copy(
            update={"requested_resources": RequestedResources(knowledge_base_ids=("kb_default",))}
        )
    resolved = routing.route(envelope=envelope, packet=packet).resolved
    assert resolved.goal_resolutions[0].time_scope is None


def test_order_range_request_year_cannot_fill_a_sibling_analytics_month():
    order = "查询牌号 A12 七月份的订单记录，输出数量"
    analysis = "分析七月份销售额"
    query = order + "；" + analysis
    task = proposal(query)
    task["requirements"] = [
        dict(
            goal_type="business.order.lookup",
            span=dict(start=0, end=len(order)),
            output_intent="list",
        ),
        dict(
            goal_type="business.descriptive_analysis",
            span=dict(start=len(order) + 1, end=len(query)),
            output_intent="answer",
        ),
    ]
    service, _, _, _, envelope, packet = runtime(query, tasks=[task], operational=True)
    resolved = service._goal_routing.route(envelope=envelope, packet=packet).resolved
    order_goal, analysis_goal = resolved.goal_resolutions
    assert order_goal.time_scope.start.year == envelope.request_context.received_at.year
    assert analysis_goal.time_scope is None and "time_scope" in analysis_goal.missing_requirements


@pytest.mark.parametrize(
    "goal,query",
    [
        ("business.order.lookup", "列出牌号 Y40 的销售明细及数量、销售总额"),
        ("knowledge.question_answer", "解释员工请假制度并注明资料来源"),
        ("conversation.social_reply", "解释牛顿第二定律并举例"),
        (
            "conversation.social_reply",
            "谢谢。接下来我上传一份文件，你能根据文件内容回答并说明不确定的地方吗？",
        ),
        ("conversation.social_reply", "先别查数据，只讨论怎么分析销售情况。"),
        ("conversation.social_reply", "暂时不执行，先解释你能怎样整理附件。"),
        ("business.descriptive_analysis", "统计年度销售额"),
    ],
)
def test_compact_candidate_preserves_source_and_derives_only_known_mappings(goal, query):
    result = adapt_task_candidate(json.dumps(proposal(query, goal)), query, (goal,))
    item = result.goal_candidates[0]
    assert item.standalone_query == query
    assert item.candidate_id == "g1" and item.ordinal == 1
    assert result.intent_families and result.confidence == 0.95
    assert item.requirement_span.text_sha256
    assert item.output_intent == ("answer" if goal == "conversation.social_reply" else "list")


def test_unavailable_or_cancelled_requirement_is_not_downgraded_to_knowledge():
    query = "取消当前查询"
    result = adapt_task_candidate(
        json.dumps(proposal(query, None, reason="CANCELLED_BY_USER")), query, ()
    )
    assert not result.goal_candidates
    assert result.unmapped_requirements[0].safe_reason_code == "CANCELLED_BY_USER"
    with pytest.raises(ValueError):
        adapt_task_candidate(json.dumps(proposal(query, "unknown.tool")), query, ())


def test_catalog_is_semantic_and_uses_the_registered_menu():
    catalog = semantic_catalog(("business.order.lookup",))
    assert "多个字段" in catalog
    assert "knowledge.question_answer" not in catalog
    assert "SQL" not in catalog and "source_id" not in catalog


@pytest.mark.parametrize(
    "query",
    ["请比较两份文档的主要内容差异。", "总结公司的请假制度", "提取采购合同中的付款条款"],
)
@pytest.mark.parametrize(
    "attachment_goal",
    ["knowledge.attachment_targeted_question", "knowledge.attachment_full_text_analysis"],
)
@pytest.mark.parametrize("repair_succeeds", [True, False])
def test_unselected_attachment_goal_is_rejected_before_routing(
    query, attachment_goal, repair_succeeds
):
    from app.application.query_routing.goal_routing_service import MultiGoalRoutingCandidateV1
    from app.tests.test_goal_routing_service import _envelope, _packet, _service

    generator = Generator(
        [
            proposal(query, attachment_goal, output="answer"),
            proposal(
                query,
                "knowledge.question_answer" if repair_succeeds else attachment_goal,
                output="answer",
            ),
        ]
    )
    routing = _service(
        LlmSemanticUnderstander(generator, contract_version="v2"), understanding_version="v2"
    )
    routing._multi_goal_route_entry_enabled = True
    routing._semantic_task_context_enabled = True
    envelope = _envelope(query, workspace_preference="knowledge")
    routed = routing.route(packet=_packet(query, workspace_mode="knowledge"), envelope=envelope)

    assert len(generator.calls) == 2
    assert not envelope.requested_resources.attachment_refs
    assert "knowledge.attachment_targeted_question" not in generator.calls[0]
    assert "knowledge.attachment_full_text_analysis" not in generator.calls[0]
    if repair_succeeds:
        assert isinstance(routed, MultiGoalRoutingCandidateV1)
        item = routed.resolved.candidate.goal_candidates[0]
        assert item.goal_type == "knowledge.question_answer"
        assert item.standalone_query == query
    else:
        assert routed.status == "reject"
        assert "SEMANTIC_TASK_CANDIDATE_INVALID" in routed.reason_codes


@pytest.mark.parametrize(
    "goal,query",
    [
        ("knowledge.question_answer", "解释请假制度"),
        ("business.order.lookup", "查询订单销售明细"),
        ("business.descriptive_analysis", "统计年度销售额"),
    ],
)
def test_ordinary_goals_remain_available_without_attachments(goal, query):
    from app.tests.test_goal_routing_service import _envelope, _packet, _service

    generator = Generator([proposal(query, goal)])
    routing = _service(
        LlmSemanticUnderstander(generator, contract_version="v2"), understanding_version="v2"
    )
    routing._multi_goal_route_entry_enabled = True
    routing._semantic_task_context_enabled = True
    routed = routing.route(packet=_packet(query), envelope=_envelope(query))
    assert routed.resolved.candidate.goal_candidates[0].goal_type == goal
    assert len(generator.calls) == 1


@pytest.mark.parametrize("semantic_enabled", [False, True])
@pytest.mark.parametrize(
    "attachment_goal",
    ["knowledge.attachment_targeted_question", "knowledge.attachment_full_text_analysis"],
)
def test_selected_attachment_keeps_native_scope_checks(semantic_enabled, attachment_goal):
    from app.tests.test_p6_attachment_single_goal_recovery import _case, _candidate, QUERY, REF

    routing, model, store, _, envelope, packet = _case(
        _candidate(goal_type=attachment_goal), full=True, targeted=True
    )
    routing._semantic_task_context_enabled = semantic_enabled
    routed = routing.route(packet=packet, envelope=envelope)

    assert routed.status == "proceed"
    assert routed.goals[0].goal_type == attachment_goal
    assert model.calls == [(QUERY, [], True)]
    assert store.calls == [(REF, "user-1", "session-1")]


def test_repair_is_bounded_and_uses_the_original_strict_parser():
    query = "查制度"
    generator = Generator(["not json", proposal(query, "knowledge.question_answer")])
    model = LlmSemanticUnderstander(generator, contract_version="v2")
    value = model.generate(query, [], semantic_goals=("knowledge.question_answer",))
    assert json.loads(value)["goal_candidates"][0]["standalone_query"] == query
    assert len(generator.calls) == 2
    generator = Generator(["not json", "still invalid"])
    with pytest.raises(MultiGoalUnderstandingError, match="SEMANTIC_TASK_CANDIDATE_INVALID"):
        LlmSemanticUnderstander(generator).generate(
            query, [], semantic_goals=("knowledge.question_answer",)
        )
    assert len(generator.calls) == 2


def test_history_budget_and_literal_placeholders_survive_both_understanding_paths():
    from app.domain.context.rewriter import build_rewrite_prompt
    from app.schemas.chat import ChatTurn

    query = "解释字面量{history}"
    memory = [ChatTurn(role="user", content="原始条件包含{query}")]
    prompt = build_rewrite_prompt(query, memory)
    assert query in prompt and memory[0].content in prompt
    generator = Generator([proposal(query, "conversation.social_reply")])
    model = LlmSemanticUnderstander(generator, contract_version="v2")
    model.generate(query, memory, semantic_goals=("conversation.social_reply",))
    assert memory[0].content in generator.calls[0]
    with pytest.raises(ValueError, match="QUERY_HISTORY_BUDGET_EXCEEDED"):
        model.generate(
            query,
            [ChatTurn(role="user", content="条件" * 1100)],
            semantic_goals=("conversation.social_reply",),
        )
    assert len(generator.calls) == 1


@pytest.mark.parametrize(
    "partial,year,start_month",
    [("七月份", "2025年", 7), ("第三季度", "2024年", 7), ("下半年", "2023年", 7)],
)
def test_partial_periods_use_one_shared_parser_without_reinterpreting_the_goal(
    partial, year, start_month, monkeypatch
):
    query = "查询牌号 ZT7H 的销售记录，输出数量和交期"
    service, generator, store, _, envelope, packet = runtime(
        query, replies=[decision(), decision()]
    )
    first = service.plan(envelope=envelope, packet=packet)
    second = _reply(service, envelope, packet, first, request_id="request:partial", text=partial)
    assert second.status == "clarify", second.reason_codes
    state = store.find_open(
        actor_id=envelope.actor_context.actor_id,
        session_id=envelope.conversation_context.conversation_session_id,
        now=service._clock(),
    )
    source = store.read_original_context_for_resume(state, now=service._clock())
    assert source.original.packet.effective_query == query
    captured = []
    resolve = service._goal_routing.resolve_slot_reply

    def capture(**kwargs):
        value = resolve(**kwargs)
        captured.append(value[0].resolved)
        return value

    monkeypatch.setattr(service._goal_routing, "resolve_slot_reply", capture)
    final = _reply(service, envelope, packet, second, request_id="request:year", text=year)
    assert final.reason_codes == ("MULTI_GOAL_EXECUTION_NOT_ENABLED",)
    local = captured[0].goal_resolutions[0]
    assert (local.time_scope.start.year, local.time_scope.start.month) == (
        int(year[:4]),
        start_month,
    )
    expected_end = {"七月份": (7, 31), "第三季度": (9, 30), "下半年": (12, 31)}[partial]
    assert (local.time_scope.end.month, local.time_scope.end.day) == expected_end
    assert "数量和交期" in captured[0].candidate.goal_candidates[0].standalone_query
    assert len(generator.calls) == 3
    # Reply inference receives no old user text or data-source contents.
    assert query not in generator.calls[1] and "ZT7H" not in generator.calls[1]


def test_identifier_correction_updates_only_current_conditions_and_keeps_original(monkeypatch):
    query = "查询牌号 Y40 的销售记录，输出数量和交期"
    reply = "换为 ZT7H"
    service, _, store, _, envelope, packet = runtime(
        query,
        replies=[
            decision("correct", slot_type="business_identifier", value_span={"start": 3, "end": 7})
        ],
    )
    first = service.plan(envelope=envelope, packet=packet)
    second = _reply(service, envelope, packet, first, request_id="request:correct", text=reply)
    assert second.status == "clarify", second.reason_codes
    state = store.find_open(
        actor_id=envelope.actor_context.actor_id,
        session_id=envelope.conversation_context.conversation_session_id,
        now=service._clock(),
    )
    source = store.read_original_context_for_resume(state, now=service._clock())
    assert source.original.resolved_goals.candidate.goal_candidates[0].standalone_query == query
    current = source.current.resolved_goals.candidate.goal_candidates[0].standalone_query
    assert "ZT7H" in current and "Y40" not in current
    assert "数量和交期" in current
    assert source.current.resolved_goals.goal_resolutions[0].missing_requirements == ("time_scope",)


def test_new_question_retires_pending_and_enters_normal_routing_without_old_context():
    query, new = "查询牌号 Y40 的销售记录", "解释牛顿第二定律并举例"
    service, generator, store, _, envelope, packet = runtime(
        query,
        replies=[decision("new_question")],
        tasks=[proposal(query), proposal(new, "conversation.social_reply", output="answer")],
    )
    first = service.plan(envelope=envelope, packet=packet)
    from app.schemas.chat import ChatTurn

    packet = packet.model_copy(
        update={
            "selected_turns": [ChatTurn(role="user", content="old-private-user-text")],
            "recent_window": [ChatTurn(role="user", content="old-private-user-text")],
            "memory_summary": "old-private-summary",
        }
    )
    result = _reply(service, envelope, packet, first, request_id="request:new", text=new)
    assert result.status in {"planned", "disabled"}, result.reason_codes
    assert (
        store.find_open(
            actor_id=envelope.actor_context.actor_id,
            session_id=envelope.conversation_context.conversation_session_id,
            now=service._clock(),
        )
        is None
    )
    assert "Y40" not in generator.calls[-1]
    assert "old-private" not in generator.calls[-1]
    assert len(generator.calls) == 3


def test_cancel_uses_the_existing_unmapped_contract_and_never_executes(monkeypatch, tmp_path):
    query = "查询牌号 Y40 的销售记录"
    service, generator, store, _, envelope, packet = runtime(
        query, replies=[decision("cancel")], tmp_path=tmp_path
    )
    first = service.plan(envelope=envelope, packet=packet)
    result = _reply(
        service, envelope, packet, first, request_id="request:cancel", text="取消这次查询"
    )
    assert result.status == "planned", result.reason_codes
    assert result.plan.disposition == "reject" and not result.plan.goals
    assert result.plan.unmapped_requirements[0].safe_reason_code == "CANCELLED_BY_USER"
    assert (
        store.find_open(
            actor_id=envelope.actor_context.actor_id,
            session_id=envelope.conversation_context.conversation_session_id,
            now=service._clock(),
        )
        is None
    )
    assert len(generator.calls) == 2
    from app.application.conversation.legacy_execution_intent_adapter import (
        LegacyExecutionIntentAdapter,
    )
    from app.domain.query_routing.route_plan_validator import RoutePlanValidator
    from app.schemas.chat import ChatRequest
    from app.schemas.events import AnswerDeltaEvent, CitationsEvent, RouteEvent
    from app.tests.test_route_plan_cutover import _collect, _ForbiddenTool, _enable_shared_context

    _enable_shared_context(monkeypatch)
    service, generator, store, _, envelope, packet = runtime(
        query, replies=[decision("cancel")], tmp_path=tmp_path
    )
    first = service.plan(envelope=envelope, packet=packet)
    from app.domain.query_routing.pending_state import PendingRouteResume

    current = envelope.model_copy(
        update={
            "request_context": envelope.request_context.model_copy(
                update={"request_id": "request:cancel", "trace_id": "request:cancel"}
            ),
            "query_input": envelope.query_input.model_copy(update={"raw_query": "取消这次查询"}),
        }
    )
    events = _collect(
        ChatRequest(
            message="取消这次查询",
            session_id=envelope.conversation_context.conversation_session_id,
            clarification_resume=PendingRouteResume(
                pending_route_state_id=first.clarification.pending_route_state_ref,
                resume_token=first.clarification.resume_token,
            ),
        ),
        query_envelope=current,
        request_id_override="request:cancel",
        release_id=envelope.runtime_snapshot.release_id,
        route_plan_service=service,
        legacy_execution_intent_adapter=LegacyExecutionIntentAdapter(
            RoutePlanValidator(service._goal_routing._goal_registry), clock=service._clock
        ),
        answer_service=_ForbiddenTool(),
        db_service=_ForbiddenTool(),
        business_service=_ForbiddenTool(),
    )
    assert (
        "".join(e.content for e in events if isinstance(e, AnswerDeltaEvent)) == "本次任务已取消。"
    ), [(type(e).__name__, getattr(e, "flags", {})) for e in events]
    assert all(not e.items for e in events if isinstance(e, CitationsEvent))
    assert next(e for e in events if isinstance(e, RouteEvent)).reason == "CANCELLED_BY_USER"


def test_ambiguous_reply_keeps_the_original_pending_and_expiry():
    query = "查询牌号 Y40 的销售记录"
    service, _, store, _, envelope, packet = runtime(query, replies=[decision("uncertain")])
    first = service.plan(envelope=envelope, packet=packet)
    second = _reply(service, envelope, packet, first, request_id="request:unclear", text="都换一下")
    assert second.status == "clarify"
    assert second.clarification.resume_token == first.clarification.resume_token
    assert second.clarification.expires_at == first.clarification.expires_at


@pytest.mark.parametrize("fault", ["token", "identity", "version", "authority"])
def test_invalid_pending_cannot_classify_cancel_or_change_tasks(fault, monkeypatch):
    from app.application.access.authorized_scope_service import MultiGoalAuthorizationUnavailable

    query = "查询牌号 Y40 的销售记录"
    service, generator, store, _, envelope, packet = runtime(query, replies=[decision("cancel")])
    first = service.plan(envelope=envelope, packet=packet)
    if fault == "token":
        first = first.model_copy(
            update={
                "clarification": first.clarification.model_copy(
                    update={"resume_token": "wrong-token-which-is-long-enough"}
                )
            }
        )
    elif fault == "identity":
        envelope = envelope.model_copy(
            update={
                "actor_context": envelope.actor_context.model_copy(
                    update={"identity_version": "changed"}
                )
            }
        )
    elif fault == "version":
        envelope = envelope.model_copy(
            update={
                "runtime_snapshot": envelope.runtime_snapshot.model_copy(
                    update={"configuration_version": "changed"}
                )
            }
        )
    else:

        def unavailable(*args, **kwargs):
            raise MultiGoalAuthorizationUnavailable("AUTHORIZATION_UNAVAILABLE")

        monkeypatch.setattr(service._goal_routing, "continuation_authorization", unavailable)
    result = _reply(service, envelope, packet, first, request_id="request:invalid", text="取消")
    assert result.status == "failed"
    assert len(generator.calls) == 1
    assert (
        store.find_open(
            actor_id=envelope.actor_context.actor_id,
            session_id=envelope.conversation_context.conversation_session_id,
            now=service._clock(),
        )
        is not None
    )


def test_disabled_path_retains_the_original_understander_and_slot_resolution():
    service, model, _, _, envelope, packet = _runtime("查询牌号 Y40 的销售记录")
    service._goal_routing._record_range_lookup_enabled = True
    assert not service._goal_routing._semantic_task_context_enabled
    first = service.plan(envelope=envelope, packet=packet)
    final = _reply(service, envelope, packet, first, request_id="request:legacy", text="2025年")
    assert final.reason_codes == ("MULTI_GOAL_EXECUTION_NOT_ENABLED",)
    assert len(model.calls) == 1


def test_incomplete_correction_invalidates_the_previous_value_until_it_is_resolved():
    query = "查询2024年销售订单，输出数量"
    service, _, store, _, envelope, packet = runtime(
        query,
        replies=[decision("correct", slot_type="time_scope", value_span={"start": 2, "end": 5})],
    )
    first = service.plan(envelope=envelope, packet=packet)
    second = _reply(
        service, envelope, packet, first, request_id="request:partial-correct", text="改为第三季度"
    )
    assert second.status == "clarify", second.reason_codes
    state = store.find_open(
        actor_id=envelope.actor_context.actor_id,
        session_id=envelope.conversation_context.conversation_session_id,
        now=service._clock(),
    )
    source = store.read_original_context_for_resume(state, now=service._clock())
    local = source.current.resolved_goals.goal_resolutions[0]
    assert local.time_scope is None and "time_scope" in local.missing_requirements
    assert not any(ref.startswith("slot:time_scope:") for ref in local.resolved_slot_refs)


@pytest.mark.parametrize(
    "value",
    [
        decision("correct", slot_type="time_scope"),
        decision("correct", slot_type="entity", value_span={"start": 0, "end": 99}),
        decision("new_question", slot_type="entity"),
    ],
)
def test_reply_actions_cannot_invent_a_value_or_smuggle_a_slot_mutation(value):
    with pytest.raises(ValueError):
        PendingReplyDecisionV1.model_validate(value).verified_text("今年")


def test_reply_to_another_goal_is_rejected_before_any_slot_mutation():
    value = PendingReplyDecisionV1.model_validate(
        decision(
            "correct", slot_type="time_scope", target_ordinal=2, value_span={"start": 0, "end": 5}
        )
    )
    with pytest.raises(ValueError, match="current pending Goal"):
        value.verified_text("2025年", expected_ordinal=1)


def test_multi_goal_reply_keeps_other_goal_period_and_fields(monkeypatch):
    first_text, second_text = (
        "查询牌号 Y40 的销售记录，输出数量；",
        "查询2024年6月牌号 T03 的销售记录，输出交期",
    )
    query = first_text + second_text
    task = proposal(query)
    task["requirements"] = [
        {
            "goal_type": "business.order.lookup",
            "span": {"start": 0, "end": len(first_text)},
            "output_intent": "list",
        },
        {
            "goal_type": "business.order.lookup",
            "span": {"start": len(first_text), "end": len(query)},
            "output_intent": "list",
        },
    ]
    service, _, _, _, envelope, packet = runtime(query, tasks=[task], replies=[decision()])
    initial = service.plan(envelope=envelope, packet=packet)
    captured = []
    resolve = service._goal_routing.resolve_slot_reply

    def capture(**kwargs):
        value = resolve(**kwargs)
        captured.append(value[0].resolved)
        return value

    monkeypatch.setattr(service._goal_routing, "resolve_slot_reply", capture)
    result = _reply(
        service, envelope, packet, initial, request_id="request:first-only", text="2025年"
    )
    assert result.reason_codes == ("MULTI_GOAL_EXECUTION_NOT_ENABLED",)
    assert [
        (g.time_scope.start.year, g.time_scope.start.month) for g in captured[0].goal_resolutions
    ] == [(2025, 1), (2024, 6)]
    assert captured[0].candidate.goal_candidates[1].standalone_query == second_text


def test_invalid_semantic_proposal_retains_its_own_failure_reason():
    query = "查制度"
    service, _, _, _, envelope, packet = runtime(query, tasks=["bad json", "still bad"])
    result = service.plan(envelope=envelope, packet=packet)
    assert result.plan.rejection.rejection_code == "SEMANTIC_TASK_CANDIDATE_INVALID"


def test_report_and_unavailable_requirements_survive_compact_adaptation():
    query = "统计销售额；生成PDF报告；解释原因"
    task = proposal(query)
    task["desired_output"] = "report"
    task["deliverable_spec"] = {
        "response_mode": "analysis_and_report",
        "report_mode": "auto",
        "export_formats": ["pdf"],
    }
    task["requirements"] = [
        {"goal_type": "business.descriptive_analysis", "span": {"start": 0, "end": 6}},
        {
            "goal_type": "delivery.report_request",
            "span": {"start": 6, "end": 14},
            "depends_on": [1],
            "output_intent": "report",
        },
        {
            "goal_type": None,
            "span": {"start": 14, "end": len(query)},
            "unmapped_reason": "UNREGISTERED_GOAL",
            "depends_on": [1],
        },
    ]
    candidate = adapt_task_candidate(
        json.dumps(task), query, ("business.descriptive_analysis", "delivery.report_request")
    )
    assert candidate.desired_output == "report"
    assert candidate.deliverable_spec.export_formats == ["pdf"]
    assert candidate.goal_candidates[1].depends_on_candidate_ids == ("g1",)
    assert candidate.unmapped_requirements[0].depends_on_candidate_ids == ("g1",)


def test_reply_provider_failure_keeps_pending_and_never_uses_stale_conditions(monkeypatch):
    query = "查询牌号 Y40 的销售记录"
    service, _, store, _, envelope, packet = runtime(query, replies=["invalid reply json"])
    initial = service.plan(envelope=envelope, packet=packet)

    def forbidden(**kwargs):
        raise AssertionError("failed semantic reply must not mutate any slot")

    monkeypatch.setattr(service._goal_routing, "resolve_slot_reply", forbidden)
    result = _reply(
        service, envelope, packet, initial, request_id="request:failed-reply", text="改一下"
    )
    assert result.reason_codes == ("SEMANTIC_REPLY_UNAVAILABLE",)
    state = store.find_open(
        actor_id=envelope.actor_context.actor_id,
        session_id=envelope.conversation_context.conversation_session_id,
        now=service._clock(),
    )
    assert state.token_matches(initial.clarification.resume_token)


def test_entity_correction_cannot_borrow_another_goals_authorized_scope(tmp_path, monkeypatch):
    from app.tests.test_multi_goal_slot_continuation import _runtime as analytics_runtime
    import app.application.query_routing.route_clarification_service as clarification

    checks = []
    check = clarification._require_goal_scope_ceiling

    def checked(*args, **kwargs):
        checks.append(True)
        return check(*args, **kwargs)

    monkeypatch.setattr(clarification, "_require_goal_scope_ceiling", checked)
    service, routing, old_model, store, _, envelope, packet = analytics_runtime(
        tmp_path, second_ready=True
    )
    task = proposal(packet.effective_query)
    task["desired_output"] = "analysis"
    task["requirements"] = [
        {
            "goal_type": item["goal_type"],
            "span": {key: item["requirement_span"][key] for key in ("start", "end")},
        }
        for item in old_model.response["goal_candidates"]
    ]
    generator = Generator(
        [task], [decision("correct", slot_type="entity", value_span={"start": 0, "end": 4})]
    )
    routing._understanding = SemanticUnderstanding(
        LlmSemanticUnderstander(generator), contract_version="v2"
    )
    routing._semantic_task_context_enabled = True
    initial = service.plan(envelope=envelope, packet=packet)
    state = store.find_open(
        actor_id=envelope.actor_context.actor_id,
        session_id=envelope.conversation_context.conversation_session_id,
        now=service._clock(),
    )
    before = store.read_original_context_for_resume(state, now=service._clock())
    result = _reply(
        service, envelope, packet, initial, request_id="request:scope-change", text="其他公司"
    )
    assert result.reason_codes == ("PENDING_ROUTE_STATE_UNAVAILABLE",)
    assert checks
    assert store.read_original_context_for_resume(state, now=service._clock()) == before


def test_corrected_goal_reaches_execution_evidence_analysis_and_delivery(monkeypatch, tmp_path):
    import app.tests.test_record_range_runtime as record
    import app.application.conversation.chat_service as chat
    from app.application.query_routing.route_plan_service import RoutePlanningResult
    from app.domain.agent_run.analysis import AnalysisBudget
    from app.domain.evidence.normalizers import default_normalizer_registry
    from app.application.evidence.evidence_assembler import EvidenceAssembler
    from app.schemas.chat import ChatRequest
    from app.schemas.events import CitationsEvent
    from app.tests.test_record_query_filters import _row
    from app.tests.test_route_plan_cutover import (
        _collect,
        _enable_shared_context,
        _FixedRoutePlanService,
        _ForbiddenTool,
        _answer_text,
    )

    query = "查询牌号 Y40 的销售记录，输出数量、销售单价。"

    def semantic_runtime(text):
        values = runtime(
            text,
            replies=[
                decision(
                    "correct", slot_type="business_identifier", value_span={"start": 3, "end": 7}
                ),
                decision(),
                decision(),
            ],
            tmp_path=tmp_path,
        )
        values[0]._clarification._max_attempts = 5
        return values

    monkeypatch.setattr(record, "_runtime", semantic_runtime)
    last = _row("ZT7H", "2026-10-31", row_id="last")
    last = last.model_copy(update={"text": last.text.replace("数量=56", "数量=57")})
    outside = _row("ZT7H", "2026-11-01", row_id="outside")
    outside = outside.model_copy(update={"text": outside.text.replace("数量=56", "数量=58")})
    handoff, execution, retrieval, generator, routing = record._record_runtime(
        query=query,
        rows=[_row("ZT7H", "2026-10-01", row_id="first"), last, outside, _row("Y40", row_id="old")],
        time_reply=("换为 ZT7H", "10月份", "2026年"),
    )
    standalone = handoff.resolved.candidate.goal_candidates[0].standalone_query
    assert "ZT7H" in standalone and "Y40" not in standalone
    _enable_shared_context(monkeypatch)

    class Clock(chat.datetime):
        @classmethod
        def now(cls, tz=None):
            from datetime import timedelta

            return handoff.envelope.request_context.received_at + timedelta(seconds=4)

    class Routes(_FixedRoutePlanService):
        record_range_lookup_enabled = True

        def terminate_multi_goal_handoff(self, value):
            routing.terminate_multi_goal_handoff(value)

    monkeypatch.setattr(chat, "datetime", Clock)
    events = _collect(
        ChatRequest(message=handoff.envelope.query_input.raw_query),
        query_envelope=handoff.envelope,
        route_plan_service=Routes(
            RoutePlanningResult(
                status="planned", authorization_outcome="full", multi_goal_handoff=handoff
            )
        ),
        goal_orchestration_runtime=execution,
        goal_evidence_assembler=EvidenceAssembler(default_normalizer_registry()),
        goal_knowledge_strategy=_ForbiddenTool(),
        goal_knowledge_verifier=_ForbiddenTool(),
        goal_analysis_budget=AnalysisBudget(
            max_claims=24, max_comparison_cells=256, max_output_tokens=8192, max_duration_ms=10000
        ),
        answer_service=_ForbiddenTool(),
        db_service=_ForbiddenTool(),
    )
    text = _answer_text(events)
    assert "数量：56" in text and "销售单价 USD：1275" in text, text
    citations = next(e for e in events if isinstance(e, CitationsEvent)).items
    assert len(citations) == 2 and len({item.citation_id for item in citations}) == 2
    assert "数量：57" in text and "数量：58" not in text
    assert retrieval.calls and len(generator.calls) == 4


def capture_period(service):
    periods = []
    resolve = service._goal_routing.resolve_slot_reply

    def capture(**kwargs):
        value = resolve(**kwargs)
        periods.append(value[0].resolved.goal_resolutions[0].time_scope)
        return value

    service._goal_routing.resolve_slot_reply = capture
    return periods


@pytest.mark.parametrize("brand", ["Y40", "AQ3B", "ZQ4C"])
def test_first_query_partial_period_is_completed_by_year(brand):
    query = f"查询七月份牌号 {brand} 的销售记录，输出数量"
    service, _, _, _, envelope, packet = runtime(query, replies=[decision()])
    first = service.plan(envelope=envelope, packet=packet)
    periods = capture_period(service)
    result = _reply(
        service, envelope, packet, first, request_id="request:review:year", text="2023年"
    )
    assert periods[-1] is not None, result.clarification.safe_question
    assert (periods[-1].start.isoformat(), periods[-1].end.isoformat()) == (
        "2023-07-01",
        "2023-07-31",
    )


def test_month_then_year_keeps_the_entire_month():
    query = "查询牌号 Y40 的销售记录，输出数量"
    service, _, _, _, envelope, packet = runtime(query, replies=[decision(), decision()])
    first = service.plan(envelope=envelope, packet=packet)
    second = _reply(
        service, envelope, packet, first, request_id="request:review:month", text="七月份"
    )
    periods = capture_period(service)
    result = _reply(
        service, envelope, packet, second, request_id="request:review:year2", text="2023年"
    )
    assert result.reason_codes == ("MULTI_GOAL_EXECUTION_NOT_ENABLED",), result.reason_codes
    assert (periods[-1].start.isoformat(), periods[-1].end.isoformat()) == (
        "2023-07-01",
        "2023-07-31",
    )


def test_identifier_correction_does_not_drop_saved_partial_period():
    query = "查询牌号 Y40 的销售记录，输出数量"
    service, _, _, _, envelope, packet = runtime(
        query,
        replies=[
            decision(),
            decision("correct", slot_type="business_identifier", value_span={"start": 3, "end": 7}),
            decision(),
        ],
    )
    service._clarification._max_attempts = 5
    result = service.plan(envelope=envelope, packet=packet)
    for i, reply in enumerate(["七月份", "换为 ZT7H"]):
        result = _reply(
            service, envelope, packet, result, request_id=f"request:review:part:{i}", text=reply
        )
        assert result.status == "clarify", result.reason_codes
    periods = capture_period(service)
    result = _reply(
        service, envelope, packet, result, request_id="request:review:complete", text="2023年"
    )
    assert result.reason_codes == ("MULTI_GOAL_EXECUTION_NOT_ENABLED",), result.reason_codes
    assert (periods[-1].start.isoformat(), periods[-1].end.isoformat()) == (
        "2023-07-01",
        "2023-07-31",
    )


def test_semantic_uncertainty_does_not_become_a_format_failure():
    query = "那个呢"
    task = proposal(query, "knowledge.question_answer", output="answer")
    task["confidence"] = 0.4
    generator = Generator([task, task])
    model = LlmSemanticUnderstander(generator, contract_version="v2")
    with pytest.raises(MultiGoalUnderstandingError) as error:
        model.generate(query, [], semantic_goals=("knowledge.question_answer",))
    assert (error.value.code, len(generator.calls)) == ("SEMANTIC_UNCERTAIN", 1)


def test_incomplete_time_correction_replaces_original_partial_period():
    query = "查询七月份牌号 Y40 的销售记录，输出数量"
    service, _, _, _, envelope, packet = runtime(
        query,
        replies=[
            decision("correct", slot_type="time_scope", value_span={"start": 2, "end": 6}),
            decision(),
        ],
    )
    first = service.plan(envelope=envelope, packet=packet)
    second = _reply(
        service, envelope, packet, first, request_id="request:quarter", text="改为第三季度"
    )
    assert second.status == "clarify"
    periods = capture_period(service)
    result = _reply(
        service, envelope, packet, second, request_id="request:quarter-year", text="2024年"
    )
    assert result.reason_codes == ("MULTI_GOAL_EXECUTION_NOT_ENABLED",)
    assert (periods[-1].start.isoformat(), periods[-1].end.isoformat()) == (
        "2024-07-01",
        "2024-09-30",
    )


@pytest.mark.parametrize(
    "expression,start,end",
    [
        ("2024-02-01 至 2024-02-29", "2024-02-01", "2024-02-29"),
        ("2024年2月1日到2024年2月29日", "2024-02-01", "2024-02-29"),
        ("2024-02-29", "2024-02-29", "2024-02-29"),
    ],
)
def test_shared_time_parser_preserves_serialized_range_and_single_day(expression, start, end):
    from datetime import date
    from app.domain.analytics.time_model import resolve_time_expression

    period = resolve_time_expression(expression, reference_date=date(2026, 10, 15)).time_range
    assert (period.start.isoformat(), period.end.isoformat()) == (start, end)


def test_retry_after_model_failure_uses_same_pending_and_finishes_original_task():
    query = "查询牌号 Y40 的销售记录，输出数量"
    service, model, store, _, envelope, packet = runtime(
        query, replies=["invalid json", decision()]
    )
    initial = service.plan(envelope=envelope, packet=packet)
    failed = _reply(
        service, envelope, packet, initial, request_id="request:outage", text="2024年7月"
    )
    assert failed.reason_codes == ("SEMANTIC_REPLY_UNAVAILABLE",)
    state = store.find_open(
        actor_id=envelope.actor_context.actor_id,
        session_id=envelope.conversation_context.conversation_session_id,
        now=service._clock(),
    )
    assert state.token_matches(initial.clarification.resume_token)
    assert state.expires_at == initial.clarification.expires_at
    periods = capture_period(service)
    result = _reply(
        service, envelope, packet, initial, request_id="request:retry", text="2024年7月"
    )
    assert result.reason_codes == ("MULTI_GOAL_EXECUTION_NOT_ENABLED",)
    assert (periods[-1].start.isoformat(), periods[-1].end.isoformat()) == (
        "2024-07-01",
        "2024-07-31",
    )
    assert len(model.calls) == 3


def test_h5_metric_is_a_supported_slot_and_goal_constraint():
    from pydantic import ValidationError

    from app.domain.agent_run.understanding import SlotCandidate
    from app.domain.query_routing.route_plan import GoalConstraintRefV1

    for model, field, payload in (
        (SlotCandidate, "slot_type", {"value": "sales_amount_total"}),
        (PendingReplyDecisionV1, "slot_type", decision()),
        (
            GoalConstraintRefV1,
            "kind",
            {"resolved_ref": "slot:metric:abc", "origin_requirement_id": "req-1"},
        ),
    ):
        assert getattr(model.model_validate({**payload, field: "metric"}), field) == "metric"
        with pytest.raises(ValidationError) as rejected:
            model.model_validate({**payload, field: "unregistered"})
        assert [(err["loc"], err["type"]) for err in rejected.value.errors()] == [
            ((field,), "literal_error")
        ]


@pytest.mark.parametrize("reply,reply_calls", [("销售额", 0), ("只看销售额", 1)])
def test_h6_d05_metric_reply_counts_decision_and_replanning_separately(reply, reply_calls):
    from app.domain.context.tool import ConversationContextTool
    from app.domain.query_routing.pending_state import PendingRouteResume
    from app.infrastructure.persistence.sqlite_goal_continuation_store import (
        SqliteGoalContinuationStore,
    )
    from app.tests.test_multi_goal_original_context_store import _Secrets

    query = "2026 年 10 月到 11 月经营情况如何"
    service, model, _, sessions, envelope, packet = runtime(
        query,
        tasks=[proposal(query, "business.descriptive_analysis", output="summary")],
        replies=[decision()],
    )
    service._goal_routing._compact_date_range_enabled = True
    service._goal_routing.attach_data_query_rule_guard(
        lambda *_: None,
        enable_single_lf_projection=True,
        goal_analytics_available=True,
    )
    service._multi_goal_execution_enabled = True
    service._goal_continuation_references = SqliteGoalContinuationStore(
        sessions, _Secrets(), enabled=True
    )
    first = service.plan(packet=packet, envelope=envelope)
    assert first.status == "clarify", first.reason_codes
    assert first.clarification.missing_requirements == ("objective",)
    assert len(model.calls) == 1
    resume = PendingRouteResume(
        pending_route_state_id=first.clarification.pending_route_state_ref,
        resume_token=first.clarification.resume_token,
    )
    request_id = "d05-reply"
    current = envelope.model_copy(
        update={
            "request_context": envelope.request_context.model_copy(
                update={"request_id": request_id, "trace_id": request_id}
            ),
            "query_input": envelope.query_input.model_copy(update={"raw_query": reply}),
        }
    )
    plan = service.prepare_subject_reply(envelope=current, continuation=resume, query_rewriter=None)
    followup = ConversationContextTool().build_packet(
        envelope=packet.envelope.model_copy(update={"request_id": request_id, "raw_query": reply}),
        full_history=[],
        query_plan=plan,
    )
    result = service.plan(envelope=current, packet=followup, continuation=resume)
    assert len(model.calls[1:]) == reply_calls
    assert all("pending-reply-decision.v1" in prompt for prompt in model.calls[1:])
    assert result.multi_goal_handoff and result.multi_goal_handoff.route.disposition == "proceed", (
        result.reason_codes
    )
    (local,) = result.multi_goal_handoff.resolved.goal_resolutions
    assert (local.time_scope.start, local.time_scope.end) == (date(2026, 10, 1), date(2026, 11, 30))
