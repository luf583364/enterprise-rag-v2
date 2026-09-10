import json

import pytest

from app.domain.agent_run.understanding import (
    UnderstandingCandidate,
    parse_understanding_candidate,
)
from app.domain.context.rewriter import build_understanding_prompt
from app.domain.query_routing.intent_taxonomy import IntentFamily, IntentSubtype
from app.schemas.chat import ChatTurn


def _valid_payload(**updates) -> dict:
    payload = {
        "workspace_candidate": "business",
        "task_candidate": "sales_analysis",
        "intent_families": ["descriptive_analysis"],
        "intent_subtypes": [],
        "entity_mentions": ["PP"],
        "time_expression": "上个月",
        "goal_candidates": [],
        "desired_output": "analysis",
        "deliverable_spec": {"response_mode": "inline_analysis"},
        "missing_information": [],
        "confidence": 0.91,
    }
    payload.update(updates)
    return payload


def test_prompt_contains_the_single_taxonomy_and_required_subtypes() -> None:
    prompt = build_understanding_prompt("上个月 PP 销量怎么样", [])

    for family in IntentFamily:
        assert family.value in prompt
    for subtype in IntentSubtype:
        assert subtype.value in prompt
    assert "intent_families" in prompt
    assert "intent_subtypes" in prompt
    assert "capability_candidates" not in prompt
    assert '"task_candidate":"string"' in prompt
    assert '"deliverable_spec":{' in prompt
    assert '"goal_candidates":[' in prompt
    assert "对象/数组字段不得序列化成字符串" in prompt


def test_prompt_includes_only_untrusted_report_candidates_in_complete_shape() -> None:
    prompt = build_understanding_prompt("把当前分析做成报告", [])

    for field in (
        "report_kind",
        "report_family",
        "report_period",
        "period_mode",
        "analysis_reference_candidate",
    ):
        assert field in prompt
        assert f'"{field}":null' in prompt
    assert "只是不可信语义候选" in prompt
    assert "缺失或不确定时使用 null" in prompt
    assert "不能声称候选存在、有效或已授权" in prompt


def test_prompt_defines_compound_goal_and_causal_boundaries() -> None:
    prompt = build_understanding_prompt("对比销量并出报告", [])

    assert "多个意图" in prompt
    assert "depends_on_candidate_ids" in prompt
    assert "delivery.report_request" in prompt
    assert "causal_explanation" in prompt
    assert "不得伪装成 descriptive_analysis" in prompt


def test_prompt_freezes_slot_type_enums_and_entity_projection() -> None:
    prompt = build_understanding_prompt("上个月虚构产品甲销量如何", [])

    assert "business_identifier/time_scope/entity/comparison_basis" in prompt
    assert "产品、公司、客户等业务对象统一使用 entity" in prompt
    assert "不能自行创造 product、company、date 等新枚举" in prompt
    assert "不能把服务端生成的不透明 report_scope 放入 slot_candidates" in prompt


def test_prompt_distinguishes_open_knowledge_enterprise_knowledge_and_analysis() -> None:
    prompt = build_understanding_prompt("解释牛顿第一定律", [])

    assert "不需要企业私有资料的普通知识问答" in prompt
    assert "询问“流程是什么”属于知识问答" in prompt
    assert "不得路由到企业知识库" in prompt
    assert "answer_only/inline_analysis/report_only/analysis_and_report" in prompt
    assert '唯一 goal_type 必须为 "conversation.social_reply"' in prompt
    assert "goal_candidates 必须为 []" in prompt


def test_prompt_treats_total_amount_as_a_field_without_an_aggregation_action() -> None:
    prompt = build_understanding_prompt("查询牌号 T03 的订单记录", [])

    assert "字段列举不是聚合" in prompt
    assert "输出销售总额、采购总额" in prompt
    assert "只有用户明确要求统计、汇总、合计、平均、趋势、同比、环比、分布或按时间分组" in prompt


@pytest.mark.parametrize(
    "forbidden",
    ["SQL", "物理表", "列名", "连接器", "知识库 ID", "工具参数", "角色", "授权"],
)
def test_prompt_explicitly_forbids_executable_or_governed_fields(forbidden: str) -> None:
    assert forbidden in build_understanding_prompt("查询销售", [])


def test_prompt_keeps_bounded_history_and_current_query() -> None:
    prompt = build_understanding_prompt(
        "上个月呢",
        [ChatTurn(role="user", content="PP 产品销售情况")],
    )

    assert "user: PP 产品销售情况" in prompt
    assert "当前输入：上个月呢" in prompt


def test_parser_accepts_exactly_one_structured_object() -> None:
    candidate = parse_understanding_candidate(
        json.dumps(
            _valid_payload(
                intent_families=["descriptive_analysis", "analytical_delivery"],
                intent_subtypes=["report_delivery"],
            ),
            ensure_ascii=False,
        )
    )

    assert candidate.intent_families == (
        IntentFamily.DESCRIPTIVE_ANALYSIS,
        IntentFamily.ANALYTICAL_DELIVERY,
    )
    assert candidate.intent_subtypes == (IntentSubtype.REPORT_DELIVERY,)


def test_parser_accepts_untrusted_report_candidates_without_authorization() -> None:
    candidate = parse_understanding_candidate(
        json.dumps(
            _valid_payload(
                intent_families=["analytical_delivery"],
                intent_subtypes=["report_delivery"],
                desired_output="report",
                deliverable_spec={"response_mode": "report_only"},
                report_kind="ad_hoc",
                report_family=None,
                report_period=None,
                period_mode=None,
                analysis_reference_candidate="当前分析",
            ),
            ensure_ascii=False,
        )
    )

    assert candidate.report_kind == "ad_hoc"
    assert candidate.analysis_reference_candidate == "当前分析"
    assert not any(field.startswith("authorized") for field in UnderstandingCandidate.model_fields)


@pytest.mark.parametrize(
    "forbidden_field",
    (
        "report_template",
        "authorized_analysis_output_ref",
        "sql",
        "tool_name",
    ),
)
def test_parser_rejects_report_template_authorization_and_execution_fields(
    forbidden_field: str,
) -> None:
    payload = _valid_payload(**{forbidden_field: "model-controlled"})

    assert parse_understanding_candidate(json.dumps(payload)) == UnderstandingCandidate.empty()


def test_parser_rejects_model_generated_report_scope_slot() -> None:
    payload = _valid_payload(
        goal_candidates=[
            {
                "candidate_id": "goal_report",
                "ordinal": 1,
                "goal_type": "delivery.report_request",
                "objective": "生成报告",
                "standalone_query": "生成报告",
                "slot_candidates": [{"slot_type": "report_scope", "value": "opaque-slot"}],
                "confidence": 0.9,
            }
        ]
    )

    assert parse_understanding_candidate(json.dumps(payload)) == UnderstandingCandidate.empty()


@pytest.mark.parametrize(
    "raw",
    [
        '```json\n{"workspace_candidate":"clarify"}\n```',
        '解释：{"workspace_candidate":"clarify"}',
        '{"workspace_candidate":"clarify"} 后续说明',
        '{"workspace_candidate":"clarify"}{"workspace_candidate":"business"}',
        '[{"workspace_candidate":"clarify"}]',
    ],
)
def test_parser_rejects_markdown_explanations_multiple_objects_and_arrays(raw: str) -> None:
    assert parse_understanding_candidate(raw) == UnderstandingCandidate.empty()


def test_parser_rejects_oversized_response_before_json_validation() -> None:
    raw = json.dumps(_valid_payload(), ensure_ascii=False) + (" " * 70_000)

    assert parse_understanding_candidate(raw) == UnderstandingCandidate.empty()


def test_parser_rejects_unknown_fields_and_low_confidence() -> None:
    executable = _valid_payload(tool_parameters={"database": "production"})
    low_confidence = _valid_payload(confidence=0.59)

    assert parse_understanding_candidate(json.dumps(executable)) == UnderstandingCandidate.empty()
    assert (
        parse_understanding_candidate(json.dumps(low_confidence)) == UnderstandingCandidate.empty()
    )


def test_parser_accepts_legacy_candidate_shape_for_flag_off_compatibility() -> None:
    legacy = _valid_payload()
    legacy.pop("intent_families")
    legacy.pop("intent_subtypes")
    legacy["capability_candidates"] = ["descriptive_analytics"]

    candidate = parse_understanding_candidate(json.dumps(legacy))

    assert candidate.confidence == 0.91
    assert candidate.intent_families == ()
    assert candidate.capability_candidates == ["descriptive_analytics"]
