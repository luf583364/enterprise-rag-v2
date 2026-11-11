"""P2 red/green contract tests; no real model, tool, or authorization call."""

from __future__ import annotations

import json
import hashlib
from datetime import date

import pytest
from pydantic import ValidationError

from app.domain.agent_run.models import AgentRunEnvelope, ContextPacket
from app.domain.agent_run.resolver import DeterministicResolver
from app.domain.agent_run.resolver import _document_condition_text
from app.domain.query_routing.goal_registry import GoalDefinition, GoalRegistry
from app.domain.agent_run.understanding import (
    GoalUnderstandingCandidate,
    GoalUnderstandingCandidateV2,
    UnderstandingCandidate,
    UnderstandingCandidateV2,
    MultiGoalUnderstandingError,
    SemanticUnderstanding,
    parse_understanding_candidate_v2,
    retain_unregistered_requirements,
)
from app.domain.context.query_plan import QueryPlan
from app.domain.context.rewriter import LlmSemanticUnderstander, build_understanding_prompt


def _candidate(goals: list[dict], *, unmapped: list[dict] | None = None) -> dict:
    payload = {
        "workspace_candidate": "business",
        "task_candidate": "multi_goal",
        "goal_candidates": goals,
        "deliverable_spec": {"response_mode": "answer_only"},
        "confidence": 0.95,
    }
    if unmapped is not None:
        payload["unmapped_requirements"] = unmapped
    return payload


def test_answer_subject_paraphrase_does_not_mask_or_reject_current_policy_condition():
    query = "根据公司现行考勤制度，迟到和早退如何界定？请引用原文。"
    goal = GoalUnderstandingCandidateV2.model_validate(
        {
            "candidate_id": "g1",
            "ordinal": 1,
            "goal_type": "knowledge.question_answer",
            "objective": "界定迟到和早退",
            "standalone_query": query,
            "confidence": 1.0,
            "requirement_span": _span(query, query),
            "output_intent": "answer",
            "document_answer_purpose": "business_validity",
            "subject_mentions": [
                {
                    "subject_id": "policy",
                    "label": "公司考勤制度",
                    "span": _span(query, "公司现行考勤制度"),
                    "needs_identity_confirmation": True,
                }
            ],
        }
    )
    assert _document_condition_text(goal, query) == query
    assert goal.subject_mentions[0].needs_identity_confirmation
    with pytest.raises(MultiGoalUnderstandingError, match="REQUIREMENT_SPAN_MISMATCH"):
        _document_condition_text(goal.model_copy(update={"output_intent": "summary"}), query)


def _goal(index: int, *, identifier: str = "RD12345678") -> dict:
    return {
        "candidate_id": f"g{index}",
        "ordinal": index,
        "goal_type": "business.order.lookup",
        "objective": f"查询订单 {identifier}",
        "standalone_query": f"查询订单 {identifier}",
        "slot_candidates": [{"slot_type": "business_identifier", "value": identifier}],
        "confidence": 0.95,
    }


def _span(query: str, text: str) -> dict:
    start = query.index(text)
    return {
        "start": start,
        "end": start + len(text),
        "text_sha256": hashlib.sha256(text.encode("utf-8")).hexdigest(),
    }


def _goal_v2(index: int, query: str, text: str, *, identifier: str) -> dict:
    return _goal(index, identifier=identifier) | {
        "requirement_span": _span(query, text),
        "subject_mentions": [{"subject_id": f"s{index}", "label": identifier}],
        "per_goal_constraints": [{"kind": "business_identifier", "value_candidate": identifier}],
        "output_intent": "answer",
    }


def _candidate_v2(goals: list[dict], *, unmapped: list[dict] | None = None) -> dict:
    return _candidate(goals, unmapped=unmapped or []) | {
        "schema_version": "understanding-candidate.v2"
    }


def _packet(query: str) -> ContextPacket:
    return ContextPacket(
        context_packet_id="context:multi-goal-test",
        envelope=AgentRunEnvelope(
            request_id="request:multi-goal-test",
            raw_query=query,
            session_id=None,
            workspace_mode="business",
        ),
        effective_query=query,
        query_plan=QueryPlan(
            raw_query=query,
            action="pass_through",
            relation_type="standalone",
            effective_query=query,
            history_scope="none",
        ),
    )


def test_v2_prompt_preserves_existing_general_and_business_classification_boundaries():
    prompt = build_understanding_prompt("解释科学原理并举例", [], contract_version="v2")
    assert "general_conversation" in prompt and "conversation.social_reply" in prompt
    assert "只有 analytical_delivery 可以携带 intent_subtypes" in prompt
    assert "普通聊天也必须保留完整 Goal" in prompt
    assert "混合不同独立目的" in prompt
    assert "output_intent、document_answer_purpose" in prompt
    assert '"document_answer_purpose":null' in prompt
    assert "document_answer_purpose" not in build_understanding_prompt("普通问题", [])


def test_v2_invariant_failure_reports_fixed_code_without_raw_values(caplog):
    query = "查询订单 RD12345678"
    payload = _candidate_v2([_goal_v2(1, query, query, identifier="RD12345678")])
    payload.update(intent_families=["general_conversation"], intent_subtypes=["causal_explanation"])
    with pytest.raises(MultiGoalUnderstandingError):
        parse_understanding_candidate_v2(json.dumps(payload), effective_query=query)
    assert "intent_subtype_pair_mismatch" in caplog.text
    assert query not in caplog.text and "RD12345678" not in caplog.text


@pytest.mark.parametrize("with_provider_status", [False, True])
def test_model_failure_diagnostics_keep_safe_code_and_exclude_payload(caplog, with_provider_status):
    from app.infrastructure.governed_http import ProviderRequestFailed

    class Unavailable:
        def generate(self, *_args, **_kwargs):
            if with_provider_status:
                try:
                    raise ProviderRequestFailed("MODEL_PROVIDER_REJECTED", http_status=401)
                except ProviderRequestFailed:
                    raise RuntimeError("customer text and secret-token") from None
            raise RuntimeError("customer text and secret-token")

    with pytest.raises(MultiGoalUnderstandingError) as error:
        SemanticUnderstanding(Unavailable(), contract_version="v2").understand(_packet("test"))
    assert error.value.code == "SEMANTIC_UNDERSTANDING_UNAVAILABLE"
    assert "customer text" not in caplog.text and "secret-token" not in caplog.text
    assert (
        "MODEL_PROVIDER_REJECTED" if with_provider_status else "UNCLASSIFIED_MODEL_FAILURE"
    ) in caplog.text
    assert ("http_status=401" if with_provider_status else "http_status=None") in caplog.text


@pytest.mark.parametrize("contract_version", ["v1", "v2"])
def test_destination_denial_survives_semantic_fallback(contract_version):
    from app.domain.network_policy.errors import EgressPolicyDenied
    from app.domain.network_policy.targets import DestinationDenied

    class Blocked:
        def generate(self, *_args, **_kwargs):
            raise DestinationDenied()

    with pytest.raises(EgressPolicyDenied) as error:
        SemanticUnderstanding(Blocked(), contract_version=contract_version).understand(
            _packet("test")
        )
    assert error.value.code == "egress_destination_denied"
    assert isinstance(error.value, ValueError)


@pytest.mark.parametrize("output_intent", ["list", "document_catalog"])
def test_one_goal_can_preserve_three_subjects_without_three_tool_goals(output_intent: str) -> None:
    query = "找聚丙烯、碳纤维、差旅制度的资料"
    payload = _candidate_v2(
        [
            {
                **_goal_v2(1, query, query, identifier="RD12345678"),
                "goal_type": "knowledge.question_answer",
                "objective": "查三类资料",
                "standalone_query": query,
                "slot_candidates": [],
                "per_goal_constraints": [],
                "subject_mentions": [
                    {"subject_id": "s1", "label": "聚丙烯"},
                    {"subject_id": "s2", "label": "碳纤维"},
                    {"subject_id": "s3", "label": "差旅制度"},
                ],
                "output_intent": output_intent,
            }
        ]
    )
    result = parse_understanding_candidate_v2(
        json.dumps(payload, ensure_ascii=False), effective_query=query
    )
    assert isinstance(result, UnderstandingCandidateV2)
    assert len(result.goal_candidates) == 1
    assert [item.label for item in result.goal_candidates[0].subject_mentions] == [
        "聚丙烯",
        "碳纤维",
        "差旅制度",
    ]
    assert result.goal_candidates[0].output_intent == output_intent


def test_unavailable_third_requirement_survives_without_becoming_authorized_goal() -> None:
    query = "查订单 RD12345678，再导出产品清单"
    payload = _candidate_v2(
        [_goal_v2(1, query, "查订单 RD12345678", identifier="RD12345678")],
        unmapped=[
            {
                "candidate_id": "g2",
                "ordinal": 2,
                "requirement_span": _span(query, "再导出产品清单"),
                "safe_reason_code": "CAPABILITY_NOT_AVAILABLE",
                "depends_on_candidate_ids": [],
            }
        ],
    )
    result = parse_understanding_candidate_v2(
        json.dumps(payload, ensure_ascii=False), effective_query=query
    )
    assert len(result.goal_candidates) == 1
    assert len(result.unmapped_requirements) == 1
    assert result.unmapped_requirements[0].safe_reason_code == "CAPABILITY_NOT_AVAILABLE"


def test_same_type_goals_keep_distinct_deterministic_slot_results() -> None:
    query = "分别查询订单 RD12345678 和 RD87654321"
    candidate = parse_understanding_candidate_v2(
        json.dumps(
            _candidate_v2(
                [
                    _goal_v2(1, query, "分别查询订单 RD12345678", identifier="RD12345678"),
                    _goal_v2(2, query, "和 RD87654321", identifier="RD87654321"),
                ]
            )
        ),
        effective_query=query,
    )
    registry = GoalRegistry(
        registry_version="test",
        goals=(
            GoalDefinition(
                goal_type="business.order.lookup",
                domain="business",
                blocking_slot_types=("business_identifier",),
            ),
        ),
    )
    resolved = DeterministicResolver(reference_date=date(2026, 9, 24)).resolve_goals(
        candidate, _packet(query), goal_registry=registry
    )
    by_id = {item.candidate_id: item for item in resolved.goal_resolutions}
    assert len(by_id) == 2
    assert by_id["g1"].resolved_slot_refs != by_id["g2"].resolved_slot_refs
    assert all(not item.missing_requirements for item in by_id.values())


def test_prompt_requests_instances_subjects_and_unmapped_requirements() -> None:
    prompt = build_understanding_prompt(
        "分别查询两个订单，另导出产品清单", [], contract_version="v2"
    )
    assert "subject_mentions" in prompt
    assert "unmapped_requirements" in prompt
    assert "独立完成条件" in prompt
    assert "用户要列出事实要点时仍用 list" in prompt


@pytest.mark.parametrize("attachment_context", [False, True])
def test_v2_prompt_closes_nested_goal_fields_against_the_actual_contract(attachment_context):
    prompt = build_understanding_prompt(
        "分析所选附件", [], contract_version="v2", attachment_context=attachment_context
    )
    declared = prompt.split("每个 goal_candidates 元素必须含且只允许 ", 1)[1].split("。", 1)[0]
    assert set(declared.split("、")) == set(GoalUnderstandingCandidateV2.model_fields)
    assert "所有嵌套对象同样禁止额外字段" in prompt
    assert "不能把排版、格式、结论顺序或自定义元数据新增到 Goal" in prompt


@pytest.mark.parametrize(
    ("parent_path", "safe_path"),
    [
        (("goal_candidates", 0), "goal_candidates[*].<extra>"),
        (
            ("goal_candidates", 0, "subject_mentions", 0),
            "goal_candidates[*].subject_mentions[*].<extra>",
        ),
        (
            ("goal_candidates", 0, "slot_candidates", 0),
            "goal_candidates[*].slot_candidates[*].<extra>",
        ),
        (("goal_candidates", 0, "requirement_span"), "goal_candidates[*].requirement_span.<extra>"),
        (("deliverable_spec",), "deliverable_spec.<extra>"),
    ],
)
def test_v2_nested_extra_fields_stay_rejected_with_private_schema_diagnostics(
    caplog, parent_path, safe_path
):
    query = "查订单 RD12345678"
    payload = _candidate_v2([_goal_v2(1, query, query, identifier="RD12345678")])
    target = payload
    for segment in parent_path:
        target = target[segment]
    secret = "private-field-and-value"
    target[secret] = secret
    with pytest.raises(MultiGoalUnderstandingError, match="MULTI_GOAL_CANDIDATE_INVALID"):
        parse_understanding_candidate_v2(json.dumps(payload), effective_query=query)
    assert f"{safe_path}:extra_forbidden" in caplog.text
    assert secret not in caplog.text and query not in caplog.text


def test_v2_nested_schema_error_logs_fixed_field_without_model_value(caplog):
    query = "查订单 RD12345678"
    payload = _candidate_v2([_goal_v2(1, query, query, identifier="RD12345678")])
    payload["goal_candidates"][0]["slot_candidates"][0]["slot_type"] = "private-slot-value"
    with pytest.raises(MultiGoalUnderstandingError, match="MULTI_GOAL_CANDIDATE_INVALID"):
        parse_understanding_candidate_v2(json.dumps(payload), effective_query=query)
    assert "goal_candidates[*].slot_candidates[*].slot_type:literal_error" in caplog.text
    assert "private-slot-value" not in caplog.text


def test_attachment_context_reaches_the_same_model_once_without_affecting_other_prompts() -> None:
    query = "分析所选截图，同时查订单 RD12345678"
    native_goal = "knowledge.attachment_full_text_analysis"
    assert native_goal not in build_understanding_prompt(query, [], contract_version="v2")
    assert native_goal not in build_understanding_prompt(query, [], attachment_context=True)
    calls = []

    class Generator:
        def generate(self, prompt, evidence):
            calls.append((prompt, evidence))
            assert native_goal in prompt
            assert "knowledge.attachment_targeted_question" in prompt
            assert "不得合并或遗漏" in prompt
            assert prompt.count("\n当前输入：") == 1
            _, input_section = prompt.rsplit("\n当前输入：", 1)
            original_query, coverage_reminder = input_section.split("\nJSON：\n", 1)
            assert original_query == query
            assert coverage_reminder.startswith(
                f"本次输入长度为{len(query)}个Unicode字符，全文区间为[0,{len(query)})。"
                "输出前逐项核对覆盖："
            )
            assert f"最后一项end必须为{len(query)}，相邻项end/start相接。" in coverage_reminder
            assert coverage_reminder.endswith(
                "保持每个目标独立的语义与时间，不把完整原问题复制到每个standalone_query。\nJSON："
            )
            assert coverage_reminder.count("\nJSON：") == 1
            return json.dumps(_candidate_v2([_goal_v2(1, query, query, identifier="RD12345678")]))

    result = SemanticUnderstanding(
        LlmSemanticUnderstander(Generator(), contract_version="v2"),
        contract_version="v2",
    ).understand(_packet(query), attachment_context=True)
    assert isinstance(result, UnderstandingCandidateV2)
    assert len(calls) == 1 and calls[0][1].query == query and calls[0][1].items == []
    assert native_goal not in build_understanding_prompt(query, [], contract_version="v2")


def test_v1_structural_ceiling_rejects_33_without_silent_truncation() -> None:
    goals = [_goal(index, identifier=f"RD{index:08d}") for index in range(1, 33)]
    assert len(UnderstandingCandidate.model_validate(_candidate(goals)).goal_candidates) == 32
    with pytest.raises(ValidationError):
        UnderstandingCandidate.model_validate(
            _candidate([*goals, _goal(33, identifier="RD00000033")])
        )


def test_model_output_cannot_supply_authorization_or_tools() -> None:
    with pytest.raises(ValidationError):
        GoalUnderstandingCandidate.model_validate(_goal(1) | {"authorized_scope_grant_id": "fake"})
    with pytest.raises(ValidationError):
        GoalUnderstandingCandidate.model_validate(_goal(1) | {"tool_name": "business_lookup"})


def test_v2_rejects_33_total_instances_with_explicit_code() -> None:
    query = "查订单 " + "".join(f"RD{index:08d}" for index in range(1, 34))
    goals = [
        _goal_v2(index, query, f"RD{index:08d}", identifier=f"RD{index:08d}")
        for index in range(1, 33)
    ]
    for goal in goals:
        goal["requirement_span"] = _span(query, query)
    assert (
        len(
            parse_understanding_candidate_v2(
                json.dumps(_candidate_v2(goals)), effective_query=query
            ).goal_candidates
        )
        == 32
    )
    with pytest.raises(MultiGoalUnderstandingError, match="TOO_MANY_REQUIREMENTS"):
        parse_understanding_candidate_v2(
            json.dumps(
                _candidate_v2([*goals, _goal_v2(33, query, query, identifier="RD00000033")])
            ),
            effective_query=query,
        )


def test_v2_unknown_goal_is_retained_but_not_executable() -> None:
    query = "执行尚未注册的导出需求"
    goal = _goal_v2(1, query, query, identifier="RD12345678") | {
        "goal_type": "delivery.product_export"
    }
    candidate = parse_understanding_candidate_v2(
        json.dumps(_candidate_v2([goal])), effective_query=query
    )
    retained = retain_unregistered_requirements(
        candidate, registered_goal_types=frozenset({"business.order.lookup"})
    )
    assert retained.goal_candidates == ()
    assert retained.unmapped_requirements[0].safe_reason_code == "UNREGISTERED_GOAL"


def test_v1_candidate_rejects_v2_fields_instead_of_silent_contract_change() -> None:
    query = "查订单 RD12345678"
    with pytest.raises(ValidationError, match="Extra inputs are not permitted"):
        UnderstandingCandidate.model_validate(
            _candidate([_goal_v2(1, query, query, identifier="RD12345678")])
        )


@pytest.mark.parametrize("count", [8, 10])
def test_v2_preserves_all_same_type_instances_at_acceptance_scale(count: int) -> None:
    query = "分别查询这些订单：" + "、".join(f"RD{index:08d}" for index in range(1, count + 1))
    goals = [
        _goal_v2(index, query, query, identifier=f"RD{index:08d}") for index in range(1, count + 1)
    ]
    result = parse_understanding_candidate_v2(
        json.dumps(_candidate_v2(goals)), effective_query=query
    )
    assert len(result.goal_candidates) == count
    assert len({item.goal_type for item in result.goal_candidates}) == 1
    assert len({item.candidate_id for item in result.goal_candidates}) == count


def test_v2_rejects_forged_span_and_uncovered_requirement() -> None:
    query = "查订单 RD12345678，再导出产品清单"
    goal = _goal_v2(1, query, "查订单 RD12345678", identifier="RD12345678")
    with pytest.raises(MultiGoalUnderstandingError, match="REQUIREMENT_COVERAGE_INCOMPLETE"):
        parse_understanding_candidate_v2(json.dumps(_candidate_v2([goal])), effective_query=query)
    goal["requirement_span"]["text_sha256"] = "0" * 64
    with pytest.raises(MultiGoalUnderstandingError, match="REQUIREMENT_SPAN_MISMATCH"):
        parse_understanding_candidate_v2(json.dumps(_candidate_v2([goal])), effective_query=query)


def test_v2_server_computes_span_hash_without_asking_model_to_do_it() -> None:
    query = "查订单 RD12345678"
    goal = _goal_v2(1, query, query, identifier="RD12345678")
    del goal["requirement_span"]["text_sha256"]
    result = parse_understanding_candidate_v2(
        json.dumps(_candidate_v2([goal])), effective_query=query
    )
    assert (
        result.goal_candidates[0].requirement_span.text_sha256
        == hashlib.sha256(query.encode("utf-8")).hexdigest()
    )


def test_v2_rejects_partial_json_and_executable_extra_field() -> None:
    with pytest.raises(MultiGoalUnderstandingError, match="MULTI_GOAL_CANDIDATE_INVALID"):
        parse_understanding_candidate_v2('{"goal_candidates": [', effective_query="查订单")
    query = "查订单 RD12345678"
    goal = _goal_v2(1, query, query, identifier="RD12345678") | {"tool_name": "business_lookup"}
    with pytest.raises(MultiGoalUnderstandingError, match="MULTI_GOAL_CANDIDATE_INVALID"):
        parse_understanding_candidate_v2(json.dumps(_candidate_v2([goal])), effective_query=query)


def test_v2_adapter_uses_existing_packet_and_fails_closed_on_model_timeout() -> None:
    query = "查订单 RD12345678"
    raw = json.dumps(_candidate_v2([_goal_v2(1, query, query, identifier="RD12345678")]))

    class _Understander:
        def generate(self, received_query, memory):
            assert received_query == query
            assert memory == []
            return raw

    result = SemanticUnderstanding(_Understander(), contract_version="v2").understand(
        _packet(query)
    )
    assert isinstance(result, UnderstandingCandidateV2)

    class _Timeout:
        def generate(self, received_query, memory):
            raise TimeoutError("synthetic timeout")

    with pytest.raises(MultiGoalUnderstandingError, match="SEMANTIC_UNDERSTANDING_UNAVAILABLE"):
        SemanticUnderstanding(_Timeout(), contract_version="v2").understand(_packet(query))


def test_v2_model_adapter_selects_v2_prompt_without_second_memory_read() -> None:
    class _Generator:
        def generate(self, prompt, evidence):
            assert "understanding-candidate.v2" in prompt
            assert "subject_mentions" in prompt
            assert evidence.query == "查订单 RD12345678"
            return "{}"

    assert (
        LlmSemanticUnderstander(_Generator(), contract_version="v2").generate(
            "查订单 RD12345678", []
        )
        == "{}"
    )


@pytest.mark.parametrize("repaired", [True, False])
def test_model_span_repair_is_bounded_and_keeps_full_coverage(repaired):
    query = "查询订单RD12345678"
    good = _candidate_v2([_goal_v2(1, query, query, identifier="RD12345678")])
    bad = json.loads(json.dumps(good))
    bad["goal_candidates"][0]["requirement_span"] = {"start": 0, "end": len(query) - 1}

    class Generator:
        def __init__(self):
            self.calls = []

        def generate(self, prompt, evidence):
            self.calls.append(prompt)
            return json.dumps(good if repaired and len(self.calls) == 2 else bad)

    generator = Generator()
    understanding = SemanticUnderstanding(
        LlmSemanticUnderstander(generator, contract_version="v2"), contract_version="v2"
    )
    if repaired:
        result = understanding.understand(_packet(query))
        assert result.goal_candidates[0].requirement_span.end == len(query)
    else:
        with pytest.raises(MultiGoalUnderstandingError, match="REQUIREMENT_COVERAGE_INCOMPLETE"):
            understanding.understand(_packet(query))
    assert len(generator.calls) == 2
    assert "REQUIREMENT_COVERAGE_INCOMPLETE" in generator.calls[-1]
