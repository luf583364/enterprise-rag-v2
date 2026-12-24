"""P6 singleton selection reuses original attachment authorization/compilation."""

import json
from copy import deepcopy
from types import SimpleNamespace

import pytest

from app.application.query_routing.route_plan_service import RoutePlanService
from app.application.execution.temporary_attachment_execution_plan_compiler import (
    AttachmentFullTextExecutionPlanCompiler,
)
from app.application.query_routing.temporary_attachment_scope_resolver import (
    TemporaryAttachmentScopeResolver,
)
from app.domain.context.temporary_attachment_scope import (
    TEMPORARY_ATTACHMENT_FULL_TEXT_GOAL,
    TEMPORARY_ATTACHMENT_TARGETED_GOAL,
    ATTACHMENT_FULL_TEXT_MAX_CALLS,
    ATTACHMENT_FULL_TEXT_MAX_ELAPSED_MS,
)
from app.domain.context.rewriter import build_understanding_prompt
from app.domain.query_routing.hashing import canonical_sha256
from app.domain.query_routing.query_envelope import RequestedResources
from app.domain.query_routing.route_plan import RoutePlan
from app.domain.query_routing.route_plan_validator import RoutePlanValidator
from app.domain.query_routing.scope_grant import AuthorizedScopeGrantV3
from app.schemas.chat import ChatTurn
from app.domain.observability.lineage import TraceLineageRecorder
from app.tests.test_goal_routing_service import NOW, _envelope, _packet, _service, _Sink
from app.tests.test_temporary_attachment_execution_plan import _request_ref, _runtime_ref
from app.tests.test_temporary_attachment_scope_resolver import _entry, _OwnedManifestStore

REF = "att_" + "a" * 32
QUERY = "分析上传的考勤截图。"


def test_selected_attachment_capability_reuses_native_scope_without_second_model_route():
    routing, model, store, resolver, envelope, packet = _case(
        response=AssertionError("duplicate routing")
    )
    result = routing.route(packet=packet, envelope=envelope, attachment_capability=True)
    assert result.status == "proceed"
    assert result.goals[0].goal_type == TEMPORARY_ATTACHMENT_FULL_TEXT_GOAL
    assert not model.calls and store.calls == [(REF, "user-1", "session-1")]
    routing._authorized_scope_enabled = False
    assert (
        routing.route(packet=packet, envelope=envelope, attachment_capability=True).status
        != "proceed"
    )


@pytest.mark.parametrize(
    "goal_type", [TEMPORARY_ATTACHMENT_TARGETED_GOAL, TEMPORARY_ATTACHMENT_FULL_TEXT_GOAL]
)
def test_table_action_does_not_legalize_unknown_requirement_fields(goal_type):
    from app.domain.query_routing.semantic_task_context import (
        SemanticTaskCandidateV1,
        expand_attachment_input,
    )

    query = "这张表的库位列有几个空白单元格？"
    requirement = {"goal_type": goal_type, "span": "whole_input", "output_intent": "answer"}
    proposal = {
        "schema_version": "semantic-task-candidate.v1",
        "requirements": [requirement],
        "desired_output": "analysis",
        "deliverable_spec": {"response_mode": "inline_analysis"},
        "confidence": 0.99,
    }
    valid = expand_attachment_input(json.dumps(proposal), query)
    assert SemanticTaskCandidateV1.model_validate_json(valid).requirements[0].goal_type == goal_type
    requirement["confidence"] = 0.99
    with pytest.raises(ValueError, match="extra_forbidden"):
        SemanticTaskCandidateV1.model_validate_json(
            expand_attachment_input(json.dumps(proposal), query)
        )


@pytest.mark.parametrize("full", [True, False])
def test_column_null_count_requires_native_whole_table_and_grant(full):
    query = "统计附件中“仓位”和“批号”两列各有多少个空值？"
    routing, model, store, _, envelope, packet = _case(
        response=_candidate(query, TEMPORARY_ATTACHMENT_TARGETED_GOAL),
        query=query,
        full=full,
        targeted=full,
    )
    result = routing.route(packet=packet, envelope=envelope)
    assert not model.calls
    if not full:
        assert result.reason_codes == ("CAPABILITY_NOT_AVAILABLE",)
        assert not result.grant and not store.calls
        return
    assert result.status == "proceed"
    (goal,) = result.goals
    assert goal.goal_type == TEMPORARY_ATTACHMENT_FULL_TEXT_GOAL
    assert goal.standalone_query == query
    assert result.grant.attachment_refs == (REF,)
    assert store.calls == [(REF, "user-1", "session-1")]


def test_attachment_capability_cannot_broaden_to_business_identifiers():
    routing, model, store, resolver, envelope, packet = _case(query="查询RD123456789012订单")
    result = routing.route(packet=packet, envelope=envelope, attachment_capability=True)
    assert result.reason_codes == ("ATTACHMENT_CAPABILITY_SCOPE_INVALID",)
    assert not model.calls and not store.calls


def test_prepared_missing_answer_uses_existing_evidence_goal_and_normal_scope_grant():
    query = "这份材料能确认2025年实际完成了多少次设备点检吗？请按已有材料核对；如果没有对应实际记录，就明确说明不能确认及缺少什么，不要把其他年份或计划值当成答案，也不要反复查找没有新增信息的内容。"
    routing, model, store, _, envelope, packet = _case(
        response=AssertionError("prepared candidate must not rerun understanding"),
        query=query,
        targeted=True,
    )
    legacy = routing.route(packet=packet, envelope=envelope, attachment_capability=True)
    assert legacy.goals[0].goal_type == TEMPORARY_ATTACHMENT_TARGETED_GOAL
    planning = RoutePlanService(
        goal_routing=routing,
        validator=RoutePlanValidator(routing._goal_registry),
        clarification=None,
        pending_enabled=False,
        clock=lambda: NOW,
        multi_goal_route_entry_enabled=True,
        analysis_directive_enabled=True,
    )
    planned = planning.plan(
        packet=packet,
        envelope=envelope,
        attachment_capability=True,
        attachment_candidate_verification=True,
    )
    assert planned.status == "planned"
    assert planned.plan.goals[0].goal_type == TEMPORARY_ATTACHMENT_FULL_TEXT_GOAL
    assert planned.plan.goals[0].standalone_query == query
    assert planned.grant.attachment_refs == (REF,)
    assert not model.calls and all(call == (REF, "user-1", "session-1") for call in store.calls)
    routing._authorized_scope_enabled = False
    assert (
        routing.route(
            packet=packet,
            envelope=envelope,
            attachment_capability=True,
            attachment_candidate_verification=True,
        ).status
        != "proceed"
    )


@pytest.mark.parametrize("capability,full", [(False, True), (True, False)])
def test_prepared_candidate_mode_cannot_enable_capability_or_fulltext_flag(capability, full):
    routing, model, store, _, envelope, packet = _case(full=full, targeted=True)
    result = routing.route(
        packet=packet,
        envelope=envelope,
        attachment_capability=capability,
        attachment_candidate_verification=True,
    )
    assert result.status == "reject"
    assert result.reason_codes == ("ATTACHMENT_CANDIDATE_VERIFICATION_UNAVAILABLE",)
    assert not model.calls and not store.calls


def test_prepared_targeted_candidate_uses_full_text_evidence_with_mixed_routing_enabled():
    query = "第1页规定是什么？"
    routing, model, _, _, envelope, packet = _case(
        _candidate(query, TEMPORARY_ATTACHMENT_TARGETED_GOAL), query=query, targeted=True
    )
    routing.attachment_shipment_continuation_enabled = True
    result = routing.route(
        packet=packet,
        envelope=envelope,
        attachment_capability=True,
        attachment_candidate_verification=True,
    )
    assert result.status == "proceed"
    assert result.goals[0].goal_type == TEMPORARY_ATTACHMENT_FULL_TEXT_GOAL
    assert result.goals[0].standalone_query == query
    assert result.grant.attachment_refs == (REF,)
    assert model.calls == [(query, [], True)]


def test_prepared_standalone_summary_skips_second_understanding():
    query = "请总结这份附件。"
    routing, model, _, _, envelope, packet = _case(
        response=AssertionError("standalone summary already selected by the main Agent"),
        query=query,
    )
    routing.attachment_shipment_continuation_enabled = True
    result = routing.route(
        packet=packet,
        envelope=envelope,
        attachment_capability=True,
        attachment_candidate_verification=True,
    )
    assert result.status == "proceed"
    assert result.goals[0].goal_type == TEMPORARY_ATTACHMENT_FULL_TEXT_GOAL
    assert result.grant.attachment_refs == (REF,)
    assert not model.calls


def test_prepared_candidate_mode_keeps_business_and_mixed_resource_guards():
    routing, model, store, _, envelope, packet = _case(query="查询RD123456789012订单")
    assert routing.route(
        packet=packet,
        envelope=envelope,
        attachment_capability=True,
        attachment_candidate_verification=True,
    ).reason_codes == ("ATTACHMENT_CAPABILITY_SCOPE_INVALID",)
    routing, model, store, _, envelope, packet = _case()
    envelope = envelope.model_copy(
        update={
            "requested_resources": RequestedResources(
                selection_mode="scoped", attachment_refs=(REF,), knowledge_base_ids=("kb-foreign",)
            )
        }
    )
    assert routing.route(
        packet=packet,
        envelope=envelope,
        attachment_capability=True,
        attachment_candidate_verification=True,
    ).reason_codes == ("ATTACHMENT_CAPABILITY_SCOPE_INVALID",)
    assert not model.calls and not store.calls


class _Model:
    def __init__(self, response):
        self.response = response
        self.calls = []

    def generate(self, query, memory, *, attachment_context=False):
        self.calls.append((query, memory, attachment_context))
        if isinstance(self.response, Exception):
            raise self.response
        return (
            self.response
            if isinstance(self.response, str)
            else json.dumps(self.response, ensure_ascii=False)
        )


def _candidate(query=QUERY, goal_type=TEMPORARY_ATTACHMENT_FULL_TEXT_GOAL):
    return {
        "schema_version": "understanding-candidate.v2",
        "workspace_candidate": "knowledge",
        "task_candidate": goal_type,
        "confidence": 0.99,
        "desired_output": "analysis",
        "deliverable_spec": {"response_mode": "inline_analysis"},
        "goal_candidates": [
            {
                "candidate_id": "attachment-purpose",
                "ordinal": 1,
                "goal_type": goal_type,
                "objective": "Analyze the uploaded attachment",
                "standalone_query": query,
                "confidence": 0.99,
                "output_intent": "summary"
                if goal_type == TEMPORARY_ATTACHMENT_FULL_TEXT_GOAL
                else "answer",
                "requirement_span": {"start": 0, "end": len(query)},
            }
        ],
    }


def _case(response=None, *, query=QUERY, enabled=True, full=True, targeted=False):
    model = _Model(response if response is not None else _candidate(query))
    store = _OwnedManifestStore({REF: _entry(REF, actor_id="user-1", session_id="session-1")})
    resolver = TemporaryAttachmentScopeResolver(store)
    routing = _service(
        model,
        understanding_version="v2",
        attachment_full_text_analysis_enabled=full,
        attachment_targeted_retrieval_enabled=targeted,
        temporary_attachment_scope_resolver=resolver,
    )
    routing._multi_goal_route_entry_enabled = enabled
    envelope = _envelope(
        query,
        workspace_preference="knowledge",
        requested_resources=RequestedResources(
            selection_mode="scoped",
            attachment_refs=(REF,),
        ),
    )
    packet = _packet(query, workspace_mode="knowledge")
    return routing, model, store, resolver, envelope, packet


@pytest.mark.parametrize("capability,enabled", [(True, True), (False, True), (False, False)])
@pytest.mark.parametrize(
    "query",
    [
        "把表中订单和正式系统逐笔核对。",
        "将销售系统中的订单与我上传的明细按金额比对。",
        "请按订单号把附件和系统里的记录对账，列出金额不同的订单。",
        "逐笔识别并分别核对附件订单和正式系统的金额。",
    ],
)
def test_single_attachment_cannot_cover_system_order_reconciliation(query, capability, enabled):
    routing, model, store, _, envelope, packet = _case(query=query, enabled=enabled)
    result = routing.route(packet=packet, envelope=envelope, attachment_capability=capability)
    assert result.status == "reject" and result.handling_action == "unsupported"
    assert result.reason_codes == ("MULTI_GOAL_RESOURCE_BINDING_UNAVAILABLE",)
    assert not model.calls and not store.calls and result.grant is None


@pytest.mark.parametrize("capability", [False, True])
@pytest.mark.parametrize(
    "query",
    [
        "核对附件订单号和正式系统订单号这两列。",
        "核对附件的订单金额列和系统金额列，列出差额。",
        "只核对附件订单，不查询正式系统。",
        "不用拿附件和正式系统核对订单，只汇总文件。",
        "核对从正式系统导出的附件中订单金额和数量。",
        "核对附件和正式系统导出的订单表。",
        "请别把附件订单与正式系统比对，只核对文件。",
        "分析上传的考勤截图。",
    ],
)
def test_single_attachment_local_requests_keep_native_route(query, capability):
    routing, _, store, _, envelope, packet = _case(query=query)
    result = routing.route(packet=packet, envelope=envelope, attachment_capability=capability)
    assert result.status == "proceed" and store.calls
    assert result.goals[0].goal_type == TEMPORARY_ATTACHMENT_FULL_TEXT_GOAL


def test_order_reconciliation_explanation_stays_a_conversation():
    query = "只解释如何核对附件订单与正式系统，暂时不要查询。"
    routing, model, store, _, envelope, packet = _case(query=query)
    result = routing.route(packet=packet, envelope=envelope)
    assert "REQUIREMENT_EXPLANATION_ONLY" in result.reason_codes
    assert not model.calls and not store.calls


def test_verified_attachment_child_uses_existing_scoped_route():
    query = "核对附件订单与正式系统。"
    routing, model, store, _, envelope, packet = _case(query=query)
    result = routing.route(
        packet=packet, envelope=envelope, attachment_capability=True, verified_attachment_child=True
    )
    assert result.status == "proceed" and store.calls and not model.calls
    assert result.goals[0].goal_type == TEMPORARY_ATTACHMENT_FULL_TEXT_GOAL


@pytest.mark.parametrize("recalculate", [False, True])
def test_valid_singleton_issues_native_grant_plan_and_original_bounded_execution_request(
    recalculate,
):
    from app.domain.context.query_plan import ATTACHMENT_MONTH_RECALCULATION, QueryPlan

    query = "只按新附件重算同月" if recalculate else QUERY
    effective = (
        "只按本次新上传的附件，重新计算2024年9月的销售额是多少万元？" if recalculate else query
    )
    routing, model, store, resolver, envelope, packet = _case(query=query)
    if recalculate:
        packet = packet.model_copy(
            update={
                "effective_query": effective,
                "memory_summary": "",
                "query_plan": QueryPlan(
                    raw_query=query,
                    action="rewrite",
                    relation_type="recent_context_followup",
                    effective_query=effective,
                    history_scope="none",
                    rule_hit=ATTACHMENT_MONTH_RECALCULATION,
                ),
            }
        )
    planning = RoutePlanService(
        goal_routing=routing,
        validator=RoutePlanValidator(routing._goal_registry),
        clarification=None,
        pending_enabled=False,
        clock=lambda: NOW,
        multi_goal_route_entry_enabled=True,
        analysis_directive_enabled=True,
    )
    planned = planning.plan(packet=packet, envelope=envelope)
    assert type(planned.plan) is RoutePlan and planned.plan.disposition == "proceed"
    assert (
        not isinstance(planned.grant, AuthorizedScopeGrantV3) and planned.multi_goal_handoff is None
    )
    assert planned.plan.goals[0].goal_type == TEMPORARY_ATTACHMENT_FULL_TEXT_GOAL
    assert "ATTACHMENT_SINGLE_GOAL_V2_VERIFIED" in planned.reason_codes
    assert model.calls == [(query, [], True)]
    assert planned.analysis_directive.resolved_query == effective
    assert store.calls == [(REF, "user-1", "session-1")]
    request = _request_ref().model_copy(
        update={
            "request_id": envelope.request_context.request_id,
            "trace_id": envelope.request_context.trace_id,
            "query_envelope_hash": canonical_sha256(envelope),
            "context_packet_id": packet.context_packet_id,
        }
    )
    runtime = _runtime_ref().model_copy(
        update={
            "runtime_data_profile_version": planned.grant.data_profile_version,
            "source_binding_version": planned.grant.source_binding_version,
            "policy_snapshot_version": envelope.runtime_snapshot.configuration_version,
        }
    )
    compiled = AttachmentFullTextExecutionPlanCompiler(
        resolver, enabled=True, clock=lambda: NOW
    ).compile(
        route_plan=planned.plan,
        scope_grant=planned.grant,
        request_ref=request,
        runtime_ref=runtime,
        conversation_session_id=envelope.conversation_context.conversation_session_id,
    )
    assert compiled.execution_request.max_calls == ATTACHMENT_FULL_TEXT_MAX_CALLS
    assert compiled.execution_request.max_elapsed_ms == ATTACHMENT_FULL_TEXT_MAX_ELAPSED_MS
    assert compiled.execution_request.attachment_refs == (REF,)
    assert compiled.execution_request.original_query == effective
    assert store.calls == [(REF, "user-1", "session-1")] * 2
    assert model.calls == [(query, [], True)]


def test_original_query_and_attachment_metadata_bit_are_the_only_model_inputs():
    routing, model, _, _, envelope, packet = _case()
    packet = packet.model_copy(
        update={
            "effective_query": "SOURCE_BYTES_MUST_NOT_ENTER_ROUTING\n" + QUERY,
            "selected_turns": [ChatTurn(role="assistant", content="HISTORY_ATTACHMENT_BYTES")],
            "recent_window": [ChatTurn(role="user", content="RECENT_ATTACHMENT_BYTES")],
            "memory_summary": "SUMMARY_ATTACHMENT_BYTES",
        }
    )
    result = routing.route(packet=packet, envelope=envelope)
    assert result.status == "proceed"
    assert model.calls == [(QUERY, [], True)]
    assert result.goals[0].standalone_query == QUERY


def test_attachment_prompt_example_passes_the_approved_native_entry():
    query = "分析附件"
    prompt = build_understanding_prompt(query, [], contract_version="v2", attachment_context=True)
    example = json.loads(prompt.split("完整格式示例", 1)[1].split("\n", 2)[1])
    routing, model, store, _, envelope, packet = _case(example, query=query)
    result = routing.route(packet=packet, envelope=envelope)
    assert result.status == "proceed" and result.grant.attachment_refs == (REF,)
    assert result.goals[0].goal_type == TEMPORARY_ATTACHMENT_FULL_TEXT_GOAL
    assert model.calls == [(query, [], True)] and store.calls
    assert "清晰排版不表示生成独立报告或导出" in prompt


@pytest.mark.parametrize("enabled", [False, True])
def test_targeted_profile_and_disabled_multigoal_compatibility_remain_native(enabled):
    query = "第1页规定是什么？"
    routing, model, _, _, envelope, packet = _case(
        _candidate(query, TEMPORARY_ATTACHMENT_TARGETED_GOAL),
        query=query,
        enabled=enabled,
        targeted=True,
    )
    result = routing.route(packet=packet, envelope=envelope)
    assert (
        result.status == "proceed"
        and result.goals[0].goal_type == TEMPORARY_ATTACHMENT_TARGETED_GOAL
    )
    assert model.calls == ([(query, [], True)] if enabled else [])


@pytest.mark.parametrize(
    "full,targeted,goal_type",
    [
        (False, False, TEMPORARY_ATTACHMENT_FULL_TEXT_GOAL),
        (True, False, TEMPORARY_ATTACHMENT_TARGETED_GOAL),
    ],
)
def test_original_capability_off_has_no_no_tool_answer(full, targeted, goal_type):
    routing, model, store, _, envelope, packet = _case(
        _candidate(goal_type=goal_type), full=full, targeted=targeted
    )
    result = routing.route(packet=packet, envelope=envelope)
    assert result.status == "reject" and result.reason_codes == ("CAPABILITY_NOT_AVAILABLE",)
    assert not result.goals and result.grant is None and store.calls == []
    assert model.calls == [(QUERY, [], True)]


@pytest.mark.parametrize("unmapped", [False, True])
def test_mixed_or_unmapped_requirement_never_flattens_to_native_attachment(unmapped):
    query = "分析附件；查询客户资料。"
    response = _candidate(query)
    first = response["goal_candidates"][0]
    first["requirement_span"] = {"start": 0, "end": 5}
    first["standalone_query"] = query[:5]
    second = {
        "candidate_id": "other-purpose",
        "ordinal": 2,
        "requirement_span": {"start": 5, "end": len(query)},
    }
    if unmapped:
        response["unmapped_requirements"] = [
            {**second, "safe_reason_code": "CAPABILITY_NOT_AVAILABLE"}
        ]
    else:
        response["goal_candidates"].append(
            {
                **second,
                "goal_type": "knowledge.question_answer",
                "objective": "Query customer records",
                "standalone_query": query[5:],
                "confidence": 0.99,
                "output_intent": "answer",
                "depends_on_candidate_ids": ["attachment-purpose"],
            }
        )
    routing, model, store, _, envelope, packet = _case(response, query=query)
    result = routing.route(packet=packet, envelope=envelope)
    assert result.status == "reject" and result.reason_codes == (
        "MULTI_GOAL_RESOURCE_BINDING_UNAVAILABLE",
    )
    assert store.calls == [] and model.calls == [(query, [], True)]


@pytest.mark.parametrize(
    "mutation,reason",
    [
        ("omitted_words", "REQUIREMENT_COVERAGE_INCOMPLETE"),
        ("omitted_punctuation", "MULTI_GOAL_RESOURCE_BINDING_UNAVAILABLE"),
        ("bad_hash", "REQUIREMENT_SPAN_MISMATCH"),
        ("new_constraints", "MULTI_GOAL_RESOURCE_BINDING_UNAVAILABLE"),
        ("subjects", "MULTI_GOAL_RESOURCE_BINDING_UNAVAILABLE"),
        ("report", "MULTI_GOAL_RESOURCE_BINDING_UNAVAILABLE"),
    ],
)
def test_singleton_must_preserve_complete_original_request(mutation, reason, caplog):
    response = deepcopy(_candidate())
    goal = response["goal_candidates"][0]
    if mutation == "omitted_words":
        goal["requirement_span"]["end"] = 4
    elif mutation == "omitted_punctuation":
        goal["requirement_span"]["end"] = len(QUERY) - 1
    elif mutation == "bad_hash":
        goal["requirement_span"]["text_sha256"] = "0" * 64
    elif mutation == "new_constraints":
        goal["per_goal_constraints"] = [{"kind": "version", "value_candidate": "latest"}]
    elif mutation == "subjects":
        goal["subject_mentions"] = [{"subject_id": "file", "label": "PRIVATE_FILE_NAME"}]
    else:
        goal["output_intent"] = "report"
    routing, model, store, _, envelope, packet = _case(response)
    result = routing.route(packet=packet, envelope=envelope)
    assert result.status == "reject" and result.reason_codes == (reason,)
    assert store.calls == [] and model.calls == [(QUERY, [], True)]
    if mutation in {"new_constraints", "subjects", "report"}:
        assert "gate=native_projection" in caplog.text
        assert QUERY not in caplog.text and "PRIVATE_FILE_NAME" not in caplog.text


def test_only_leading_trailing_unicode_whitespace_can_be_outside_singleton_span():
    query = " \t" + QUERY + "\n\u3000"
    response = _candidate(query)
    response["goal_candidates"][0]["requirement_span"] = {"start": 2, "end": 2 + len(QUERY)}
    routing, model, _, _, envelope, packet = _case(response, query=query)
    assert routing.route(packet=packet, envelope=envelope).status == "proceed"
    assert model.calls == [(query, [], True)]


@pytest.mark.parametrize("rewrite", ["概括上传文件", "查询订单 RD0792504250068 并导出报告"])
def test_model_rewrite_cannot_replace_the_original_native_execution_query(rewrite):
    response = _candidate()
    response["goal_candidates"][0]["standalone_query"] = rewrite
    routing, model, _, _, envelope, packet = _case(response)
    result = routing.route(packet=packet, envelope=envelope)
    assert result.status == "proceed"
    assert result.goals[0].standalone_query == QUERY
    assert result.candidate.goal_candidates[0].standalone_query == QUERY
    assert model.calls == [(QUERY, [], True)]


@pytest.mark.parametrize("capability,continuation", [(False, False), (False, True), (True, True)])
def test_lineage_records_original_v2_artifact_once_before_native_authorization(
    capability, continuation
):
    routing, model, _, _, envelope, packet = _case()
    routing.attachment_shipment_continuation_enabled = continuation
    sink = _Sink()
    result = routing.route(
        packet=packet,
        envelope=envelope,
        lineage=TraceLineageRecorder(sink, request_id="req-1"),
        attachment_capability=capability,
        attachment_candidate_verification=capability,
    )
    assert result.status == "proceed"
    assert [span.name for span in sink.spans] == [
        "understanding.candidate.created",
        "slots.resolved",
        "scope.authorized",
    ]
    from app.domain.agent_run.understanding import parse_understanding_candidate_v2

    original = parse_understanding_candidate_v2(json.dumps(model.response), effective_query=QUERY)
    assert sink.spans[0].attributes["hash"] == f"sha256:{canonical_sha256(original)}"
    assert model.calls == [(QUERY, [], True)]


@pytest.mark.parametrize(
    "response,reason",
    [
        ("bad json", "MULTI_GOAL_CANDIDATE_INVALID"),
        (TimeoutError("synthetic"), "SEMANTIC_UNDERSTANDING_UNAVAILABLE"),
    ],
)
def test_understanding_failure_is_terminal_once_without_native_fallback(response, reason):
    routing, model, store, _, envelope, packet = _case(response)
    result = routing.route(packet=packet, envelope=envelope)
    assert result.status == "reject" and result.reason_codes == (reason,)
    assert model.calls == [(QUERY, [], True)] and store.calls == []


@pytest.mark.parametrize("change", ["actor", "session", "manifest", "runtime_revocation"])
def test_original_current_ownership_manifest_and_acl_rechecks_remain_mandatory(change):
    routing, model, store, _, envelope, packet = _case()
    if change == "actor":
        envelope = envelope.model_copy(
            update={
                "actor_context": envelope.actor_context.model_copy(update={"actor_id": "foreign"})
            }
        )
    elif change == "session":
        envelope = envelope.model_copy(
            update={
                "conversation_context": envelope.conversation_context.model_copy(
                    update={"conversation_session_id": "foreign"}
                )
            }
        )
    elif change == "manifest":
        record, _ = store._manifests[REF]
        store._manifests[REF] = (record, "invalid manifest")
    else:

        class _Revoked:
            def decorate(self, *, envelope, grant, issued_at):
                return SimpleNamespace(
                    grant=grant.model_copy(
                        update={
                            "scope_outcome": "denied",
                            "authorized_goal_types": (),
                            "authorized_capability_ids": (),
                            "authorized_source_ids": (),
                            "attachment_refs": (),
                            "denied_reason_codes": ("REVOKED",),
                        }
                    ),
                    shadow_comparison=None,
                    shadow_error=None,
                )

        routing._resource_authorization_runtime = _Revoked()
    result = routing.route(packet=packet, envelope=envelope)
    assert result.status == "reject" and result.grant.scope_outcome == "denied"
    assert model.calls == [(QUERY, [], True)] and store.calls


def test_protected_order_slot_cannot_be_overridden_by_native_attachment_candidate():
    query = "分析附件并查询RD0792504250068"
    routing, model, store, _, envelope, packet = _case(query=query)
    result = routing.route(packet=packet, envelope=envelope)
    assert result.status == "reject" and result.reason_codes == (
        "MULTI_GOAL_RESOURCE_BINDING_UNAVAILABLE",
    )
    assert model.calls == [] and store.calls == []


@pytest.mark.parametrize(
    "query",
    [
        "仅依据我上传的附件核算今年的开支。",
        "不用查系统只看附件，汇总一下。",
        "请只从这份附件提取合同的到期日。",
        "我上传的表中，‘车次’列有几个空值？",
    ],
)
def test_exclusive_source_requires_selection_then_fresh_authorization(query):
    from app.domain.query_routing.pending_state import PendingRouteResume
    from app.tests.test_semantic_task_context import runtime

    routing, model, store, _, selected, packet = _case(query=query, targeted=True)
    service, *_ = runtime(query)
    service._goal_routing = routing
    service._validator = RoutePlanValidator(routing._goal_registry)
    service._clock = lambda: NOW
    missing = selected.model_copy(update={"requested_resources": RequestedResources()})
    result = service.plan(packet=packet, envelope=missing)
    assert result.status == "clarify" and not result.plan and not result.grant
    assert not result.multi_goal_handoff and not result.analysis_directive_v2
    assert "选择附件" in result.clarification.safe_question
    assert not model.calls and not store.calls
    resume = PendingRouteResume(
        pending_route_state_id=result.clarification.pending_route_state_ref,
        resume_token=result.clarification.resume_token,
    )
    selected = selected.model_copy(
        update={
            "request_context": selected.request_context.model_copy(
                update={"request_id": "second", "trace_id": "second"}
            )
        }
    )
    ready = service.plan(packet=packet, envelope=selected, continuation=resume)
    assert ready.status == "planned" and ready.plan.disposition == "proceed", ready.reason_codes
    assert ready.grant.attachment_refs == (REF,)
    assert store.calls == [(REF, "user-1", "session-1")]


@pytest.mark.parametrize(
    "query",
    [
        "不要只看附件，请比较其他来源。",
        "附件上传步骤是什么？",
        "请列出制度的附件目录。",
        "别用附件，按系统记录汇总。",
        "是否仅支持附件上传？",
    ],
)
def test_mention_or_negation_is_not_an_exclusive_source(query):
    from app.domain.context.attachment_query_strategy import requires_attachment_only

    assert not requires_attachment_only(query)
