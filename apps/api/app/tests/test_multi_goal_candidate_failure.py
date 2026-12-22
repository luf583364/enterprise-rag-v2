"""Bad case 180a2001: invalid understanding must never impersonate an ACL denial."""

import json
from types import SimpleNamespace

import pytest

from app.application.query_routing.goal_routing_service import GoalRoutingResult
from app.application.access.authorized_scope_service import MultiGoalAuthorizationUnavailable
from app.application.conversation.legacy_execution_intent_adapter import (
    LegacyExecutionIntentAdapter,
)
from app.application.query_routing.route_plan_service import RoutePlanService
from app.domain.agent_run.understanding import (
    DeliverableSpec,
    MultiGoalUnderstandingError,
    UnderstandingCandidateV2,
    parse_understanding_candidate_v2,
)
from app.domain.context.rewriter import build_understanding_prompt
from app.domain.knowledge_base.errors import (
    KnowledgeBaseRealtimeAccessDenied,
    KnowledgeBaseSnapshotError,
)
from app.domain.knowledge_base.eligibility import EligibleKnowledgeBaseSet
from app.domain.query_routing.query_envelope import RequestedResources
from app.schemas.chat import ChatRequest
from app.schemas.events import AnswerDeltaEvent, CitationsEvent, DoneEvent
from app.tests.test_multi_goal_route_entry_v1 import _runtime
from app.tests.test_route_plan_cutover import (
    _CaptureSink,
    _collect,
    _enable_shared_context,
    _FixedRoutePlanService,
    _ForbiddenTool,
)
from app.tests.test_route_plan_fixtures import NOW, _env, _FakeGoalRouting, _packet, _validator
from app.tests.test_multi_goal_slot_isolation import _candidate, _goal, _resolve


def test_default_scope_with_no_active_authorized_documents_stays_closed(tmp_path):
    from app.tests.test_multi_goal_document_authorization import _registry_for_documents
    from app.tests.test_fixed_e0_primary_contract import _grant

    _, service, _, _, envelope, _ = _runtime(tmp_path, enabled=True)
    envelope = envelope.model_copy(
        update={"requested_resources": RequestedResources(selection_mode="auto")}
    )
    routing = service._goal_routing
    grant = _grant(document_ids=("inactive-document",))
    routing._eligible_knowledge_base_resolver = SimpleNamespace(
        resolve=lambda **kwargs: EligibleKnowledgeBaseSet(
            scope_grant_id=grant.grant_id,
            scope_grant_hash=grant.grant_hash,
            knowledge_base_ids=grant.knowledge_base_ids,
        )
    )
    routing._knowledge_snapshot_service = SimpleNamespace(
        capture=lambda **kwargs: SimpleNamespace(document_identities=())
    )
    with pytest.raises(MultiGoalAuthorizationUnavailable, match="KNOWLEDGE_BASE_ELIGIBILITY_EMPTY"):
        routing._decorate_multi_goal_grant(envelope, grant, NOW, _registry_for_documents())


def test_v2_prompt_defines_nested_enums_and_valid_delivery_shape():
    from app.domain.query_routing.attachment_order_question import OrderIntentProposal
    from app.domain.query_routing.semantic_task_context import task_prompt

    query = "分别查询制度和周报中的事实并注明来源"
    prompt = build_understanding_prompt(query, [], contract_version="v2")
    attachment = build_understanding_prompt(
        query, [], contract_version="v2", attachment_context=True, order_calculation_enabled=True
    )
    sales = task_prompt(
        query, "[]", ("business.descriptive_analysis",), analysis_clarification_enabled=True
    )
    assert "monthly_mean" not in prompt and "OrderRoleLabels" not in prompt
    # Old verbatim proposals remain readable, but current prompts only request role labels.
    legacy = OrderIntentProposal.model_validate(
        dict(
            period="四月",
            metric="销售额",
            operation="compare",
            comparisons=["同比", "环比"],
            segments=[
                dict(role=role, text="样本")
                for role in ("period", "metric", "basis", "unit", "source", "request")
            ],
        )
    )
    assert legacy.model_validate_json(legacy.model_dump_json()) == legacy
    assert "OrderIntentProposal" not in attachment and "OrderSegment" not in attachment
    legacy_values = {
        "sum",
        legacy.operation,
        *legacy.comparisons,
        *(s.role for s in legacy.segments),
    }
    schema = UnderstandingCandidateV2.model_json_schema()
    for name, definition in schema["$defs"].items():
        advertised = {
            "AnalysisAnswerV1": sales,
            "OrderRoleLabels": attachment,
            "OrderSemantics": attachment,
            "OrderIntentProposal": legacy_values,
            "OrderSegment": legacy_values,
        }.get(name, prompt)
        for field in definition.get("properties", {}).values():
            for value in field.get("enum", field.get("items", {}).get("enum", [])):
                assert value in advertised, (name, value)
    delivery = json.JSONDecoder().raw_decode(prompt.split("普通问答使用 ", 1)[1])[0]
    assert DeliverableSpec.model_validate(delivery).response_mode == "answer_only"
    assert "不能仅因来源名称含报告或周报就请求生成报告" in prompt
    assert "覆盖当前输入的全部文字和数字" in prompt
    assert "shared_constraints 默认必须为[]" in prompt
    assert "不表示共享时间" in prompt
    assert "单个目标的日期仅写入该目标" in prompt
    assert f"最后一项end必须为{len(query)}" in prompt
    assert "不能因已写入该对象就省略末尾文字" in prompt


def test_v2_prompt_complete_example_passes_the_actual_parser():
    prompt = build_understanding_prompt("查制度", [], contract_version="v2")
    example = prompt.split("完整格式示例", 1)[1].split("\n", 1)[1].split("\n", 1)[0]
    candidate = parse_understanding_candidate_v2(example, effective_query="查制度")
    assert candidate.task_candidate == "knowledge_question"
    assert candidate.goal_candidates[0].standalone_query == "查制度"
    assert "多个目标也只用一个字符串" in prompt
    assert "time_expression 是一个字符串或 null" in prompt


def test_original_three_fact_query_keeps_weekly_report_date_in_its_own_goal():
    parts = (
        "请分别说明茂名碳纤维项目的建设完成报批总投资、",
        "2025年6月2日南华聚丙烯周报的PP开工率，",
        "以及出差到北京时其他级别的住宿费标准，并分别注明来源。",
    )
    query = "".join(parts)
    candidate = _candidate(
        query,
        [
            _goal(query, text, ordinal, "knowledge.question_answer")
            for ordinal, text in enumerate(parts, start=1)
        ],
        intent_families=["enterprise_knowledge"],
    )
    resolved = _resolve(query, candidate).goal_resolutions
    assert candidate.shared_constraints == ()
    assert resolved[0].time_scope is None and resolved[2].time_scope is None
    assert resolved[1].time_scope.start.isoformat() == "2025-06-02"
    assert all(not goal.missing_requirements for goal in resolved)


@pytest.mark.parametrize(
    "error,code",
    [
        (ValueError("secret-model-body-do-not-log"), "MULTI_GOAL_EXECUTION_FAILED"),
        (
            KnowledgeBaseRealtimeAccessDenied("KNOWLEDGE_BASE_RESOURCE_UNAVAILABLE"),
            "KNOWLEDGE_BASE_RESOURCE_UNAVAILABLE",
        ),
        (
            KnowledgeBaseSnapshotError("KNOWLEDGE_BASE_LEGACY_RELEASE_MIX_FORBIDDEN"),
            "KNOWLEDGE_BASE_LEGACY_RELEASE_MIX_FORBIDDEN",
        ),
    ],
)
def test_multi_goal_execution_failure_logs_only_type_and_frame_names(
    tmp_path,
    monkeypatch,
    caplog,
    error,
    code,
):
    from app.application.query_routing.route_plan_service import RoutePlanningResult
    from app.tests.test_multi_goal_runtime_handoff import _handoff_runtime

    _enable_shared_context(monkeypatch)
    handoff, runtime, _, _ = _handoff_runtime(tmp_path)

    async def fail_execution(*args, **kwargs):
        raise error

    monkeypatch.setattr(runtime, "execute_goal_handoff", fail_execution)
    planned = RoutePlanningResult(
        status="planned",
        authorization_outcome="full",
        multi_goal_handoff=handoff,
    )
    service = _FixedRoutePlanService(planned)
    service.terminate_multi_goal_handoff = lambda _: None
    sink = _CaptureSink()
    events = _collect(
        ChatRequest(message=handoff.envelope.query_input.raw_query, kb_id="kb-a"),
        query_envelope=handoff.envelope,
        route_plan_service=service,
        goal_orchestration_runtime=runtime,
        observability_sink=sink,
        answer_service=_ForbiddenTool(),
        db_service=_ForbiddenTool(),
    )
    assert any(isinstance(event, DoneEvent) for event in events)
    assert f"error_type={type(error).__name__}" in caplog.text and "fail_execution" in caplog.text
    assert "secret-model-body-do-not-log" not in caplog.text
    assert code in sink.queries[-1].reason_codes
    if isinstance(error, KnowledgeBaseRealtimeAccessDenied):
        assert any(
            isinstance(event, AnswerDeltaEvent) and "不可用的资料" in event.content
            for event in events
        )
    if isinstance(error, KnowledgeBaseSnapshotError):
        assert any(
            isinstance(event, AnswerDeltaEvent) and "尚未完成版本发布" in event.content
            for event in events
        )


@pytest.mark.parametrize("explicit,enabled", [(False, True), (True, True), (False, False)])
@pytest.mark.parametrize("record_lookup", [False, True])
@pytest.mark.parametrize("unready", ["deleted", "unpublished"])
def test_default_multi_goal_grants_use_eligible_scope_but_explicit_and_rollback_keep_targets(
    tmp_path,
    explicit,
    enabled,
    record_lookup,
    unready,
):
    from dataclasses import replace
    from app.application.query_routing.eligible_knowledge_base_resolver import (
        EligibleKnowledgeBaseResolver,
    )
    from app.domain.knowledge_base.registry import KnowledgeBaseClassificationStatus
    from app.tests.test_knowledge_base_eligibility import _Catalog, _Artifacts
    from app.tests.test_multi_goal_document_authorization import _registry_for_documents, _source
    from app.application.knowledge_base.authorized_knowledge_base_snapshot_service import (
        AuthorizedKnowledgeBaseSnapshotService,
    )
    from app.tests.test_multi_goal_scope_issuance import _GOAL_REGISTRY, _query_context, _resolved
    from app.tests.test_goal_routing_service import _registries

    _, service, _, _, _, _ = _runtime(tmp_path, enabled=True)
    routing = service._goal_routing
    routing._multi_goal_route_entry_enabled = enabled
    routing._record_range_lookup_enabled = record_lookup
    routing._automatic_record_source_binding_enabled = record_lookup
    snapshot_source = _source()
    ready, unavailable = snapshot_source.records
    ready = replace(
        ready,
        knowledge_base=ready.knowledge_base.model_copy(
            update={
                "owner_department_id": "department-1",
                "classification_status": KnowledgeBaseClassificationStatus.CONFIRMED,
            }
        ),
    )
    unavailable = replace(
        unavailable,
        knowledge_base=unavailable.knowledge_base.model_copy(
            update={
                "owner_department_id": "department-1",
                "classification_status": KnowledgeBaseClassificationStatus.CONFIRMED,
                "migration_state": "legacy",
                "active_release_id": None,
            }
        ),
    )
    catalog = _Catalog((ready,) if unready == "deleted" else (ready, unavailable))
    routing._eligible_knowledge_base_resolver = EligibleKnowledgeBaseResolver(
        knowledge_bases=catalog, snapshot_source=snapshot_source, artifact_resolver=_Artifacts()
    )
    snapshot_source.records = (ready,)
    routing._knowledge_snapshot_service = AuthorizedKnowledgeBaseSnapshotService(
        snapshot_source, clock=lambda: NOW
    )
    queries = (
        (("查询2023年7月牌号 Y40 的销售记录", "business.order.lookup"),)
        if record_lookup
        else (
            ("介绍企业制度", "knowledge.question_answer"),
            ("介绍采购流程", "knowledge.question_answer"),
        )
    )
    candidate, envelope, packet = _query_context(queries)
    envelope = envelope.model_copy(
        update={
            "requested_resources": RequestedResources(
                selection_mode="scoped" if explicit else "auto",
                knowledge_base_ids=("kb-b",) if explicit else (),
            )
        }
    )
    resolved = _resolved(candidate, (None,) * len(queries))
    if record_lookup:
        resolved = resolved.model_copy(
            update={
                "goal_resolutions": (
                    resolved.goal_resolutions[0].model_copy(
                        update={"record_query_type": "order_by_brand"}
                    ),
                )
            }
        )
    grant = routing._authorization_service(_registry_for_documents()).authorize_goal_instances(
        envelope=envelope,
        packet=packet,
        resolved=resolved,
        goal_ids={f"g{i}": f"goal:{i}" for i in range(1, len(queries) + 1)},
        goal_registry=_registries()[0] if record_lookup else _GOAL_REGISTRY,
        grant_id="grant:eligible",
        issued_at=NOW,
    )
    expected = ("kb-b",) if explicit else ("kb-a",) if enabled else ("kb-a", "kb-b")
    assert grant.scope_outcome == "full" and grant.knowledge_base_ids == expected
    assert all(goal.knowledge_base_ids == expected for goal in grant.goal_grants)
    assert catalog.calls == (["kb-a", "kb-b"] if enabled and not explicit else [])
    if enabled and not explicit:
        assert grant.document_ids == ("doc-a",)
        assert "kb_second" not in grant.authorized_source_ids
        assert all(goal.document_ids == ("doc-a",) for goal in grant.goal_grants)


@pytest.mark.parametrize(
    "ids,stale,code",
    [
        ((), False, "KNOWLEDGE_BASE_ELIGIBILITY_EMPTY"),
        (("kb-a",), True, "KNOWLEDGE_BASE_ELIGIBILITY_SCOPE_MISMATCH"),
        (("kb-outside-scope",), False, "AUTHORIZATION_SCOPE_CHANGED"),
    ],
)
def test_default_eligibility_empty_stale_or_broadened_results_fail_closed(
    tmp_path,
    ids,
    stale,
    code,
):
    from types import SimpleNamespace
    from app.application.access.authorized_scope_service import MultiGoalAuthorizationUnavailable
    from app.tests.test_multi_goal_document_authorization import _registry_for_documents
    from app.tests.test_multi_goal_scope_issuance import _GOAL_REGISTRY, _query_context, _resolved

    _, service, _, _, _, _ = _runtime(tmp_path, enabled=True)
    routing = service._goal_routing
    routing._eligible_knowledge_base_resolver = SimpleNamespace(
        resolve=lambda *, grant: EligibleKnowledgeBaseSet(
            scope_grant_id=grant.grant_id,
            scope_grant_hash="0" * 64 if stale else grant.grant_hash,
            knowledge_base_ids=ids,
        )
    )
    candidate, envelope, packet = _query_context((("介绍制度", "knowledge.question_answer"),))
    envelope = envelope.model_copy(update={"requested_resources": RequestedResources()})
    with pytest.raises(MultiGoalAuthorizationUnavailable, match=code):
        routing._authorization_service(_registry_for_documents()).authorize_goal_instances(
            envelope=envelope,
            packet=packet,
            resolved=_resolved(candidate, (None,)),
            goal_ids={"g1": "goal:1"},
            goal_registry=_GOAL_REGISTRY,
            grant_id="grant:eligible",
            issued_at=NOW,
        )


@pytest.mark.parametrize(
    "query",
    [
        "分别查询投资、周报开工率，以及住宿标准，并注明来源。",
        '查制度😀\n包含"引号"和{query}，并注明来源。',
        "查" * 512,
    ],
)
def test_v2_prompt_supplies_exact_unicode_indices_without_changing_query(query):
    prompt = build_understanding_prompt(query, [], contract_version="v2")
    table = json.loads(prompt.split("：", 1)[1].split("\n", 1)[0])
    assert table == [[index, char] for index, char in enumerate(query)]
    assert f"当前输入：{query}\nJSON：" in prompt
    assert f"最后一项end必须为{len(query)}" in prompt
    assert "字符位置表" not in build_understanding_prompt(query, [], contract_version="v1")


def test_long_query_is_preserved_without_expanding_character_table():
    query = "查" * 513
    prompt = build_understanding_prompt(query, [], contract_version="v2")
    assert "字符位置表" not in prompt
    assert f"当前输入：{query}\nJSON：" in prompt
    assert f"全文区间为[0,{len(query)})" in prompt


def test_uncovered_delivery_words_are_rejected_with_content_free_diagnostics(caplog):
    prompt = build_understanding_prompt("查制度", [], contract_version="v2")
    example = prompt.split("完整格式示例", 1)[1].split("\n", 1)[1].split("\n", 1)[0]
    with pytest.raises(MultiGoalUnderstandingError, match="REQUIREMENT_COVERAGE_INCOMPLETE"):
        parse_understanding_candidate_v2(example, effective_query="查制度并注明来源")
    assert "missing_count=5" in caplog.text
    assert "first_positions=[3, 4, 5, 6, 7]" in caplog.text
    assert "注明来源" not in caplog.text


@pytest.mark.parametrize(
    "field,value",
    [
        ("task_candidate", ["query_one", "query_two"]),
        ("time_expression", ["2025年", "2026年"]),
    ],
)
def test_model_scalar_type_errors_remain_fail_closed(field, value):
    prompt = build_understanding_prompt("查制度", [], contract_version="v2")
    example = prompt.split("完整格式示例", 1)[1].split("\n", 1)[1].split("\n", 1)[0]
    payload = json.loads(example)
    payload[field] = value
    with pytest.raises(MultiGoalUnderstandingError, match="MULTI_GOAL_CANDIDATE_INVALID"):
        parse_understanding_candidate_v2(json.dumps(payload), effective_query="查制度")


def test_invalid_model_response_stops_before_authorization(tmp_path):
    routing, service, model, _, envelope, packet = _runtime(tmp_path, enabled=True)
    model.response = {"deliverable_spec": "answer"}
    routing._registry_for_envelope = lambda *_: pytest.fail(
        "must not authorize an invalid candidate"
    )
    result = service.plan(packet=packet, envelope=envelope)
    assert len(model.calls) == 1
    assert result.grant is None and result.plan.goals == ()
    assert result.plan.rejection.rejection_code == "MULTI_GOAL_CANDIDATE_INVALID"
    assert result.plan.rejection.safe_message_key == "route.request.unsupported"


@pytest.mark.parametrize(
    "reason",
    [
        "MULTI_GOAL_CANDIDATE_INVALID",
        "REQUIREMENT_SPAN_MISMATCH",
        "REQUIREMENT_COVERAGE_INCOMPLETE",
        "SEMANTIC_UNCERTAIN",
    ],
)
def test_candidate_failure_is_a_routing_terminal_without_execution(monkeypatch, reason):
    _enable_shared_context(monkeypatch)
    result = RoutePlanService(
        goal_routing=_FakeGoalRouting(
            GoalRoutingResult(
                status="reject",
                handling_action="unsupported",
                reason_codes=(reason,),
            )
        ),
        validator=_validator(),
        clarification=None,
        pending_enabled=False,
        clock=lambda: NOW,
    ).plan(packet=_packet("multi-goal request", "request-1"), envelope=_env("request-1"))
    sink = _CaptureSink()
    events = _collect(
        ChatRequest(message="multi-goal request", kb_id="kb-1"),
        query_envelope=_env("request-1"),
        route_plan_service=_FixedRoutePlanService(result),
        legacy_execution_intent_adapter=LegacyExecutionIntentAdapter(
            _validator(), clock=lambda: NOW
        ),
        answer_service=_ForbiddenTool(),
        db_service=_ForbiddenTool(),
        business_service=_ForbiddenTool(),
        observability_sink=sink,
    )
    assert "".join(e.content for e in events if isinstance(e, AnswerDeltaEvent)) == (
        "我还不能确定你想完成的具体任务。请补充要查询的对象和希望得到的结果。"
        if reason == "SEMANTIC_UNCERTAIN"
        else "当前请求未通过路由校验，请调整问题后重试。"
    )
    assert events[1].terminal_stage == "routing"
    assert reason in events[1].flags["reason_codes"]
    assert isinstance(events[-1], DoneEvent)
    assert next(e for e in events if isinstance(e, CitationsEvent)).items == []
    assert sink.queries[0].authorization_outcome == "unavailable"
    assert not sink.queries[0].execution_invoked and not sink.queries[0].retrieval_invoked


def test_invalid_candidate_logs_only_fixed_fields_and_error_types(caplog):
    secret = "private-model-content"
    with pytest.raises(MultiGoalUnderstandingError, match="MULTI_GOAL_CANDIDATE_INVALID"):
        parse_understanding_candidate_v2(
            json.dumps(
                {
                    "deliverable_spec": secret,
                    secret: secret,
                }
            ),
            effective_query=secret,
        )
    assert "deliverable_spec:model_type" in caplog.text
    assert "candidate:extra_forbidden" in caplog.text
    assert secret not in caplog.text
