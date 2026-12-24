import json
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Literal

import pytest

from app.application.query_routing.goal_routing_service import (
    GoalRoutingService,
    _execution_compatibility,
)
from app.application.reporting.report_request_resolver import (
    REPORT_ANALYSIS_AUTHORIZATION_UNAVAILABLE,
    ReportRequestResolver,
)
from app.application.conversation.legacy_execution_intent_adapter import (
    LegacyExecutionIntentAdapter,
)
from app.application.query_routing.route_plan_service import RoutePlanService
from app.domain.agent_run.models import AgentRunEnvelope, ContextPacket
from app.domain.agent_run.registry import AgentRunRegistry
from app.domain.agent_run.understanding import SemanticUnderstanding
from app.domain.agent_run.analysis_output_v2 import ANALYSIS_OUTPUT_ENVELOPE_V2
from app.domain.agent_run.versioned_refs import VersionedArtifactRefV1
from app.domain.context.query_plan import QueryPlan
from app.domain.context.temporary_attachment_scope import (
    TemporaryAttachmentManifestBindingV1,
    TemporaryAttachmentScopeResolutionV1,
    owner_session_binding_hash,
)
from app.domain.observability.lineage import TraceLineageRecorder
from app.domain.observability.replay import (
    ReplayCaptureInput,
    ReplayProjectionPolicy,
    ReplayProjector,
)
from app.domain.query_routing.goal_registry import GoalRegistry
from app.domain.query_routing.query_envelope import (
    ActorContext,
    ConversationContext,
    DeliveryPreference,
    QueryEnvelope,
    QueryEnvelopeV2,
    QUERY_ENVELOPE_SCHEMA_VERSION,
    QUERY_ENVELOPE_V2_SCHEMA_VERSION,
    AnalysisOutputArtifactRefV2,
    QueryInput,
    ReplayPolicy,
    RequestContext,
    RequestedResources,
    RuntimeSnapshot,
)
from app.domain.query_routing.route_plan import ROUTE_PLAN_SCHEMA_VERSION
from app.domain.query_routing.route_plan_validator import RoutePlanValidator

NOW = datetime(2026, 7, 20, 8, 30, tzinfo=UTC)


class _Model:
    def __init__(self, response: dict | str | Exception) -> None:
        self.response = response
        self.calls: list[tuple[str, list]] = []

    def generate(self, query: str, memory: list) -> str:
        self.calls.append((query, memory))
        if isinstance(self.response, Exception):
            raise self.response
        if isinstance(self.response, str):
            return self.response
        return json.dumps(self.response, ensure_ascii=False)


class _TemporaryAttachmentScopeResolver:
    def __init__(self) -> None:
        self.calls: list[tuple[str, str, tuple[str, ...]]] = []

    def resolve(
        self,
        *,
        actor_id: str,
        session_id: str,
        attachment_refs: tuple[str, ...],
    ) -> TemporaryAttachmentScopeResolutionV1:
        self.calls.append((actor_id, session_id, attachment_refs))
        owner_hash = owner_session_binding_hash(actor_id=actor_id, session_id=session_id)
        bindings = tuple(
            TemporaryAttachmentManifestBindingV1(
                attachment_ref=attachment_ref,
                content_hash=f"{index:064x}",
                manifest_hash=f"{index + 10:064x}",
                source_truncated=False,
                owner_session_binding_hash=owner_hash,
            )
            for index, attachment_ref in enumerate(sorted(attachment_refs), start=1)
        )
        return TemporaryAttachmentScopeResolutionV1.create(manifest_bindings=bindings)


def _registries(
    agent_registry_name: str = "agent_run_registry.smoke.yaml",
) -> tuple[GoalRegistry, AgentRunRegistry]:
    config_dir = Path(__file__).resolve().parents[2] / "config"
    return (
        GoalRegistry.from_yaml(config_dir / "goal_registry.example.yaml"),
        AgentRunRegistry.from_yaml(config_dir / agent_registry_name),
    )


def _packet(
    query: str,
    *,
    effective_query: str | None = None,
    workspace_mode: str = "business",
) -> ContextPacket:
    effective = effective_query or query
    return ContextPacket(
        context_packet_id="context-1",
        envelope=AgentRunEnvelope(
            agent_run_id="run-1",
            request_id="req-1",
            session_id="session-1",
            workspace_mode=workspace_mode,
            raw_query=query,
            release_id="release-1",
        ),
        effective_query=effective,
        query_plan=QueryPlan(
            raw_query=query,
            action="rewrite" if effective != query else "pass_through",
            relation_type="recent_context_followup" if effective != query else "standalone",
            effective_query=effective,
            history_scope="recent" if effective != query else "none",
        ),
        memory_summary="顶层记忆已选择的安全摘要",
    )


def _envelope(
    query: str,
    *,
    role: str = "analyst",
    workspace_preference: str = "business",
    requested_resources: RequestedResources | None = None,
    timezone_name: str = "Asia/Shanghai",
) -> QueryEnvelope:
    return QueryEnvelope(
        request_context=RequestContext(
            request_id="req-1",
            trace_id="req-1",
            root_span_id="root-span",
            received_at=NOW,
        ),
        actor_context=ActorContext(
            actor_id="user-1",
            role=role,
            auth_session_id="auth-1",
            identity_version="identity-v1",
        ),
        conversation_context=ConversationContext(
            conversation_session_id="session-1",
            message_store_revision=1,
        ),
        query_input=QueryInput(raw_query=query, locale="zh-CN", timezone=timezone_name),
        workspace_preference=workspace_preference,
        requested_resources=requested_resources or RequestedResources(),
        delivery_preference=DeliveryPreference(mode="analysis", stream=True),
        runtime_snapshot=RuntimeSnapshot(
            release_id="release-1",
            configuration_version="config-v1",
            capability_registry_version="capability-v1",
            standard_business_model_version="business-v1",
            data_profile_version="profile-smoke-v1",
            source_binding_version="binding-v1",
        ),
        replay_policy=ReplayPolicy(
            trace_detail_level="standard",
            restricted_snapshot_enabled=True,
        ),
    )


def _service(
    model: _Model,
    *,
    goal_enabled: bool = True,
    scope_enabled: bool = True,
    agent_registry_name: str = "agent_run_registry.smoke.yaml",
    reference_date: date = date(2026, 7, 20),
    compact_date_range_enabled: bool = False,
    relative_time_enabled: bool = False,
    attachment_full_text_analysis_enabled: bool = False,
    attachment_targeted_retrieval_enabled: bool = False,
    sales_report_specialist_enabled: bool = False,
    order_calculation_enabled: bool = False,
    temporary_attachment_scope_resolver: _TemporaryAttachmentScopeResolver | None = None,
    governed_standard_reports_v1_enabled: bool = False,
    understanding_version: Literal["v1", "v2"] = "v1",
):
    goal_registry, agent_registry = _registries(agent_registry_name)
    return GoalRoutingService(
        goal_registry=goal_registry,
        agent_registry=agent_registry,
        semantic_understanding=SemanticUnderstanding(model, contract_version=understanding_version),
        reference_date=reference_date,
        compact_date_range_enabled=compact_date_range_enabled,
        relative_time_enabled=relative_time_enabled,
        attachment_full_text_analysis_enabled=attachment_full_text_analysis_enabled,
        attachment_targeted_retrieval_enabled=attachment_targeted_retrieval_enabled,
        sales_report_specialist_enabled=sales_report_specialist_enabled,
        order_calculation_enabled=order_calculation_enabled,
        goal_routing_enabled=goal_enabled,
        authorized_scope_enabled=scope_enabled,
        clock=lambda: NOW,
        grant_id_factory=lambda: "grant-qr08",
        temporary_attachment_scope_resolver=temporary_attachment_scope_resolver,  # type: ignore[arg-type]
        governed_standard_reports_v1_enabled=governed_standard_reports_v1_enabled,
    )


def _composite_response() -> dict:
    return {
        "workspace_candidate": "business",
        "task_candidate": "analysis_report",
        "capability_candidates": [],
        "entity_mentions": [],
        "time_expression": "2020年",
        "goal_candidates": [
            {
                "candidate_id": "analysis",
                "ordinal": 1,
                "goal_type": "business.descriptive_analysis",
                "objective": "分析销售情况",
                "standalone_query": "分析2020年销售情况",
                "entity_mentions": [],
                "time_expression": "2020年",
                "slot_candidates": [],
                "depends_on_candidate_ids": [],
                "confidence": 0.94,
            },
            {
                "candidate_id": "report",
                "ordinal": 2,
                "goal_type": "delivery.report_request",
                "objective": "生成分析报告",
                "standalone_query": "将2020年销售分析生成报告",
                "entity_mentions": [],
                "time_expression": "2020年",
                "slot_candidates": [],
                "depends_on_candidate_ids": ["analysis"],
                "confidence": 0.93,
            },
        ],
        "desired_output": "report",
        "report_kind": "standard",
        "report_family": "sales_standard_v1",
        "report_period": "2020年",
        "period_mode": "completed",
        "deliverable_spec": {
            "response_mode": "analysis_and_report",
            "report_mode": "auto",
        },
        "missing_information": [],
        "confidence": 0.94,
    }


def _analysis_response() -> dict:
    response = _composite_response()
    response["task_candidate"] = "analysis"
    response["goal_candidates"] = response["goal_candidates"][:1]
    response["desired_output"] = "analysis"
    response["deliverable_spec"] = {"response_mode": "inline_analysis"}
    for field in ("report_kind", "report_family", "report_period", "period_mode"):
        response.pop(field)
    return response


def test_calendar_half_comparison_resolves_before_goals_are_constructed() -> None:
    from app.domain.agent_run.resolver import DeterministicResolver
    from app.domain.agent_run.understanding import UnderstandingCandidate

    query = "对比2025年上半年和下半年的销售额。"
    response = _analysis_response()
    response["time_expression"] = "2025年"
    response["goal_candidates"][0].update(
        goal_type="business.comparison", standalone_query=query, time_expression="2025年"
    )
    candidate = UnderstandingCandidate.model_validate(response)
    resolved = DeterministicResolver(reference_date=date(2025, 12, 31)).resolve(
        candidate, _packet(query)
    )
    goals = _service(_Model(response))._build_goals(
        request_id="half-year-comparison",
        candidate=candidate,
        resolved=resolved,
        attachment_refs=(),
    )

    assert len(goals) == 1
    assert not isinstance(goals[0], str)
    assert goals[0].goal_type == "business.comparison"
    assert any(ref.startswith("slot:comparison_basis:") for ref in goals[0].resolved_slot_refs)
    assert resolved.time_range.start == date(2025, 1, 1)
    assert resolved.time_range.end == date(2025, 12, 31)
    assert resolved.comparison_time_range is None


def test_report_goal_declares_only_the_governed_report_scope_blocker() -> None:
    goal_registry, _ = _registries()

    report_goal = goal_registry.require("delivery.report_request")

    assert report_goal.blocking_slot_types == ("report_scope",)


def test_unbound_company_reference_asks_for_entity_before_issuing_a_grant():
    from app.domain.context.agent import ConversationQueryAgent

    query = "那它什么时候成立的？"
    plan = ConversationQueryAgent().plan(query, [], [])
    model = _Model(AssertionError("unexpected model call"))
    result = _service(model).route(
        packet=_packet(query).model_copy(update={"query_plan": plan}),
        envelope=_envelope(query),
    )
    assert result.status == "clarify" and result.missing_requirements == ("entity",)
    assert result.grant is None and not model.calls


def test_model_report_candidates_cannot_materialize_governed_report_scope() -> None:
    query = "别只给数字，麻烦把二零二零年的销售情况理一理，再整理成报告"
    model = _Model(_composite_response())

    result = _service(model).route(packet=_packet(query), envelope=_envelope(query))

    assert result.status == "clarify"
    assert result.handling_action == "clarify"
    assert result.missing_requirements == ("report_scope",)
    assert result.goals == ()
    assert result.grant is None
    assert result.resolved is not None
    assert all(
        not slot_ref.startswith("slot:report_scope:")
        for slot_ref in result.resolved.resolved_slot_refs
    )


def test_client_report_preference_alone_cannot_switch_route_plan_to_report() -> None:
    query = "分析2020年的销售情况"
    envelope = _envelope(query).model_copy(
        update={
            "delivery_preference": DeliveryPreference(
                mode="report",
                stream=False,
                export_formats=("pdf",),
            )
        }
    )
    goal_registry, _ = _registries()

    result = RoutePlanService(
        goal_routing=_service(_Model(_analysis_response())),
        validator=RoutePlanValidator(goal_registry),
        clarification=None,
        pending_enabled=False,
        clock=lambda: NOW,
    ).plan(packet=_packet(query), envelope=envelope)

    assert result.status == "planned"
    assert result.plan is not None
    assert result.plan.disposition == "proceed"
    assert result.plan.delivery_intent.mode == "answer"
    assert result.plan.delivery_intent.stream is False
    assert result.plan.delivery_intent.export_formats == ("pdf",)
    assert all(goal.goal_type != "delivery.report_request" for goal in result.plan.goals)


def test_service_consumes_top_level_effective_query_without_second_memory_read() -> None:
    raw = "那2020年呢"
    effective = "分析日本东丽2020年的销售额"
    model = _Model(_analysis_response())

    result = _service(model).route(
        packet=_packet(raw, effective_query=effective),
        envelope=_envelope(raw),
    )

    assert result.status == "proceed"
    assert model.calls[0][0] == effective
    assert len(model.calls) == 1


def test_disabled_goal_routing_never_calls_model_or_authorization() -> None:
    model = _Model(AssertionError("disabled path must not call model"))

    result = _service(model, goal_enabled=False).route(
        packet=_packet("查询订单 RD12345678"),
        envelope=_envelope("查询订单 RD12345678"),
    )

    assert result.status == "disabled"
    assert model.calls == []
    assert result.grant is None


def test_disabled_scope_grant_never_authorizes_and_returns_bounded_clarification() -> None:
    query = "请分析2020年的销售情况并生成报告"
    model = _Model(_analysis_response())

    result = _service(model, scope_enabled=False).route(
        packet=_packet(query),
        envelope=_envelope(query),
    )

    assert result.status == "clarify"
    assert result.grant is None
    assert result.reason_codes == ("AUTHORIZED_SCOPE_DISABLED",)
    assert result.missing_requirements == ("authorized_scope",)
    assert len(model.calls) == 1


def test_model_failure_can_proceed_only_for_deterministic_order_goal() -> None:
    model = _Model(TimeoutError("model timeout"))
    query = "帮我看看 RD12345678 这个订单"

    result = _service(model).route(packet=_packet(query), envelope=_envelope(query))

    assert result.status == "proceed"
    assert [goal.goal_type for goal in result.goals] == ["business.order.lookup"]
    assert "DETERMINISTIC_GOAL_FALLBACK" in result.reason_codes


def test_model_failure_can_proceed_for_deterministic_driver_waybill_goal() -> None:
    model = _Model(TimeoutError("model timeout"))
    query = "把司机张三的运单记录给我调出来"

    result = _service(model).route(packet=_packet(query), envelope=_envelope(query))

    assert result.status == "proceed"
    assert [goal.goal_type for goal in result.goals] == ["business.order.lookup"]
    assert "DETERMINISTIC_GOAL_FALLBACK" in result.reason_codes
    assert result.goals[0].resolved_slot_refs[0].startswith("slot:business_identifier:")


@pytest.mark.parametrize(
    "query",
    (
        "\u4ecb\u7ecd\u4e00\u4e0b\u4e1c\u534e\u80fd\u6e90",
        "\u6211\u56fd\u78b3\u7ea4\u7ef4\u4e3b\u8981\u751f\u4ea7\u5382\u5546\u6280\u672f\u8def\u7ebf\u5206\u6790",
    ),
)
def test_auto_unscoped_model_failure_falls_back_to_authorized_knowledge_scope(
    query: str,
) -> None:
    result = _service(
        _Model(TimeoutError("semantic provider unavailable")),
        agent_registry_name="agent_run_registry.smoke.yaml",
    ).route(
        packet=_packet(query),
        envelope=_envelope(
            query,
            workspace_preference="auto",
            requested_resources=RequestedResources(),
        ),
    )

    assert result.status == "proceed"
    assert tuple(goal.goal_type for goal in result.goals) == ("knowledge.question_answer",)
    assert result.scope_intent is not None
    assert result.scope_intent.requested_resource_refs == RequestedResources()
    assert result.grant is not None
    assert result.grant.scope_outcome == "full"
    assert result.grant.knowledge_base_ids == ("kb_default", "pdf")
    assert "DETERMINISTIC_GOAL_FALLBACK" in result.reason_codes


def test_auto_unscoped_model_failure_keeps_role_authorization_fail_closed() -> None:
    query = "\u4ecb\u7ecd\u4e00\u4e0b\u4e1c\u534e\u80fd\u6e90"

    result = _service(
        _Model(TimeoutError("semantic provider unavailable")),
        agent_registry_name="agent_run_registry.smoke.yaml",
    ).route(
        packet=_packet(query),
        envelope=_envelope(
            query,
            role="unassigned-role",
            workspace_preference="auto",
            requested_resources=RequestedResources(),
        ),
    )

    assert result.status == "reject"
    assert result.handling_action == "reject"
    assert result.grant is not None
    assert result.grant.scope_outcome == "denied"
    assert result.grant.knowledge_base_ids == ()
    assert result.reason_codes == ("SCOPE_NOT_AVAILABLE",)


def test_auto_no_retrieval_turn_keeps_zero_tool_conversation_fallback() -> None:
    query = "\u4f60\u597d"
    packet = _packet(query)
    packet = packet.model_copy(
        update={
            "query_plan": packet.query_plan.model_copy(update={"reason_tags": ["no_retrieval"]})
        }
    )

    result = _service(
        _Model(TimeoutError("semantic provider unavailable")),
        agent_registry_name="agent_run_registry.smoke.yaml",
    ).route(
        packet=packet,
        envelope=_envelope(query, workspace_preference="auto"),
    )

    assert result.status == "proceed"
    assert result.handling_action == "direct_answer_no_tools"
    assert tuple(goal.goal_type for goal in result.goals) == ("conversation.social_reply",)
    assert result.grant is not None
    assert result.grant.authorized_source_ids == ()


def test_model_failure_or_low_confidence_reports_retryable_semantic_unavailability() -> None:
    for response in (
        TimeoutError("timeout"),
        "not-json",
        {**_composite_response(), "confidence": 0.2},
    ):
        model = _Model(response)
        query = "评估公司的安全生产制度是否完整"

        result = _service(model).route(packet=_packet(query), envelope=_envelope(query))

        assert result.status == "reject"
        assert result.handling_action == "unavailable"
        assert result.goals == ()
        assert result.grant is None
        assert result.reason_codes == ("SEMANTIC_UNDERSTANDING_UNAVAILABLE",)
        assert result.missing_requirements == ()


def test_model_failure_uses_explicit_governed_knowledge_scope() -> None:
    model = _Model(TimeoutError("timeout"))
    query = "请介绍一下东华能源"
    resources = RequestedResources(knowledge_base_ids=("pdf",))

    result = _service(model, agent_registry_name="agent_run_registry.smoke.yaml").route(
        packet=_packet(query, workspace_mode="knowledge"),
        envelope=_envelope(
            query,
            workspace_preference="knowledge",
            requested_resources=resources,
        ),
    )

    assert result.status == "proceed"
    assert [goal.goal_type for goal in result.goals] == ["knowledge.question_answer"]
    assert "DETERMINISTIC_GOAL_FALLBACK" in result.reason_codes
    assert result.scope_intent is not None
    assert result.scope_intent.derivation == "explicit_user_selection"
    assert result.grant is not None
    assert result.grant.scope_outcome == "full"
    assert result.grant.knowledge_base_ids == ("pdf",)


@pytest.mark.parametrize(
    ("query", "expected_scope"),
    [
        ("今天的知识总结", "2026-07-20/2026-07-20"),
        ("昨天的知识总结", "2026-07-19/2026-07-19"),
        ("前天的知识总结", "2026-07-18/2026-07-18"),
        ("本周的知识总结", "2026-07-20/2026-07-20"),
        ("上周的知识总结", "2026-07-13/2026-07-19"),
        ("最近3天的知识总结", "2026-07-18/2026-07-20"),
        ("2026-07-22的知识总结", "2026-07-22/2026-07-22"),
        ("2026年7月22日的知识总结", "2026-07-22/2026-07-22"),
        ("7月22日的知识总结", "2026-07-22/2026-07-22"),
    ],
)
def test_knowledge_time_scope_uses_request_date_not_business_source_cutoff(
    query: str,
    expected_scope: str,
) -> None:
    resources = RequestedResources(knowledge_base_ids=("pdf",))

    result = _service(
        _Model(TimeoutError("timeout")),
        agent_registry_name="agent_run_registry.smoke.yaml",
        reference_date=date(2026, 7, 18),
        relative_time_enabled=True,
    ).route(
        packet=_packet(query, workspace_mode="knowledge"),
        envelope=_envelope(
            query,
            workspace_preference="knowledge",
            requested_resources=resources,
        ),
    )

    assert result.status == "proceed"
    assert result.scope_intent is not None
    assert result.scope_intent.time_scope == expected_scope
    assert result.goals[0].evidence_requirements[0].time_scope == expected_scope
    assert "KNOWLEDGE_REQUEST_TIME_REFERENCE" in result.reason_codes


def test_same_month_compact_range_reaches_knowledge_scope_end_to_end() -> None:
    query = "总结当前知识库7月20号-22号三天的内容"
    resources = RequestedResources(knowledge_base_ids=("pdf",))
    envelope = _envelope(
        query,
        workspace_preference="knowledge",
        requested_resources=resources,
    )
    envelope = envelope.model_copy(
        update={
            "request_context": envelope.request_context.model_copy(
                update={
                    "received_at": datetime(
                        2026,
                        7,
                        24,
                        3,
                        46,
                        tzinfo=UTC,
                    )
                }
            )
        }
    )

    result = _service(
        _Model(TimeoutError("timeout")),
        agent_registry_name="agent_run_registry.smoke.yaml",
        reference_date=date(2020, 4, 2),
        compact_date_range_enabled=True,
        relative_time_enabled=True,
    ).route(
        packet=_packet(query, workspace_mode="knowledge"),
        envelope=envelope,
    )

    assert result.status == "proceed"
    assert result.scope_intent is not None
    assert result.scope_intent.time_scope == "2026-07-20/2026-07-22"
    assert result.goals[0].evidence_requirements[0].time_scope == ("2026-07-20/2026-07-22")


def test_yesterday_knowledge_query_builds_governed_route_plan_end_to_end() -> None:
    query = "\u6628\u5929\u7684\u77e5\u8bc6\u603b\u7ed3"
    resources = RequestedResources(knowledge_base_ids=("pdf",))
    goal_registry, _ = _registries("agent_run_registry.smoke.yaml")
    envelope = _envelope(
        query,
        workspace_preference="knowledge",
        requested_resources=resources,
    )
    envelope = envelope.model_copy(
        update={
            "request_context": envelope.request_context.model_copy(
                update={"received_at": datetime(2026, 7, 23, 7, 30, tzinfo=UTC)}
            )
        }
    )
    goal_routing = _service(
        _Model(TimeoutError("timeout")),
        agent_registry_name="agent_run_registry.smoke.yaml",
        reference_date=date(2020, 4, 2),
        relative_time_enabled=True,
    )
    service = RoutePlanService(
        goal_routing=goal_routing,
        validator=RoutePlanValidator(goal_registry),
        clarification=None,
        pending_enabled=False,
        clock=lambda: NOW,
    )

    result = service.plan(
        packet=_packet(query, workspace_mode="knowledge"),
        envelope=envelope,
    )

    assert result.status == "planned"
    assert result.plan is not None
    assert result.plan.disposition == "proceed"
    assert result.plan.scope.scope_intent.time_scope == "2026-07-22/2026-07-22"
    assert result.plan.goals[0].evidence_requirements[0].time_scope == "2026-07-22/2026-07-22"


def test_missing_tzdata_uses_safe_fixed_offset_at_local_date_boundary(
    monkeypatch,
) -> None:
    query = "\u6628\u5929\u7684\u77e5\u8bc6\u603b\u7ed3"
    resources = RequestedResources(knowledge_base_ids=("pdf",))
    envelope = _envelope(
        query,
        workspace_preference="knowledge",
        requested_resources=resources,
    )
    envelope = envelope.model_copy(
        update={
            "request_context": envelope.request_context.model_copy(
                update={"received_at": datetime(2026, 7, 22, 16, 30, tzinfo=UTC)}
            )
        }
    )

    def missing_zoneinfo(_name: str):
        from zoneinfo import ZoneInfoNotFoundError

        raise ZoneInfoNotFoundError

    monkeypatch.setattr(
        "app.application.query_routing.goal_routing_service.ZoneInfo",
        missing_zoneinfo,
    )
    result = _service(
        _Model(TimeoutError("timeout")),
        agent_registry_name="agent_run_registry.smoke.yaml",
        reference_date=date(2020, 4, 2),
        relative_time_enabled=True,
    ).route(
        packet=_packet(query, workspace_mode="knowledge"),
        envelope=envelope,
    )

    assert result.status == "proceed"
    assert result.scope_intent is not None
    assert result.scope_intent.time_scope == "2026-07-22/2026-07-22"
    assert "TIMEZONE_FIXED_OFFSET_FALLBACK" in result.reason_codes


def test_missing_tzdata_for_dst_zone_returns_controlled_clarification(
    monkeypatch,
) -> None:
    query = "\u6628\u5929\u7684\u77e5\u8bc6\u603b\u7ed3"

    def missing_zoneinfo(_name: str):
        from zoneinfo import ZoneInfoNotFoundError

        raise ZoneInfoNotFoundError

    monkeypatch.setattr(
        "app.application.query_routing.goal_routing_service.ZoneInfo",
        missing_zoneinfo,
    )
    result = _service(
        _Model(TimeoutError("timeout")),
        agent_registry_name="agent_run_registry.smoke.yaml",
        reference_date=date(2020, 4, 2),
        relative_time_enabled=True,
    ).route(
        packet=_packet(query, workspace_mode="knowledge"),
        envelope=_envelope(
            query,
            workspace_preference="knowledge",
            requested_resources=RequestedResources(knowledge_base_ids=("pdf",)),
            timezone_name="America/New_York",
        ),
    )

    assert result.status == "clarify"
    assert result.reason_codes == ("TIMEZONE_DATA_UNAVAILABLE",)
    assert result.missing_requirements == ("timezone",)


def test_explicit_knowledge_overrides_business_analysis_candidate() -> None:
    query = "我国碳纤维主要生产厂商技术路线分析"
    resources = RequestedResources(knowledge_base_ids=("pdf",))

    result = _service(
        _Model(_composite_response()),
        agent_registry_name="agent_run_registry.smoke.yaml",
    ).route(
        packet=_packet(query, workspace_mode="knowledge"),
        envelope=_envelope(
            query,
            workspace_preference="knowledge",
            requested_resources=resources,
        ),
    )

    assert result.status == "proceed"
    assert [goal.goal_type for goal in result.goals] == ["knowledge.question_answer"]
    assert result.goals[0].standalone_query == query
    assert "EXPLICIT_KNOWLEDGE_GOAL_OVERRIDE" in result.reason_codes
    assert result.grant is not None
    assert result.grant.knowledge_base_ids == ("pdf",)


def test_explicit_knowledge_does_not_bind_lf_profile_for_document_field_names() -> None:
    query = "查询牌号 T03 的订单记录，输出销售总额和采购总额"
    resources = RequestedResources(knowledge_base_ids=("pdf",))
    envelope = _envelope(
        query,
        workspace_preference="knowledge",
        requested_resources=resources,
    )
    goal_registry, _ = _registries("agent_run_registry.smoke.yaml")
    planned = RoutePlanService(
        goal_routing=_service(
            _Model(_composite_response()),
            agent_registry_name="agent_run_registry.smoke.yaml",
        ),
        validator=RoutePlanValidator(goal_registry),
        clarification=None,
        pending_enabled=False,
        clock=lambda: NOW,
    ).plan(
        packet=_packet(query, workspace_mode="knowledge"),
        envelope=envelope,
    )

    assert planned.status == "planned"
    assert planned.plan is not None
    assert planned.grant is not None
    assert [goal.goal_type for goal in planned.plan.goals] == ["knowledge.question_answer"]
    assert planned.grant.data_profile_version == envelope.runtime_snapshot.data_profile_version
    assert planned.grant.source_binding_version == envelope.runtime_snapshot.source_binding_version

    intent = LegacyExecutionIntentAdapter(
        RoutePlanValidator(goal_registry),
        clock=lambda: NOW,
    ).adapt(
        plan=planned.plan,
        grant=planned.grant,
        envelope=envelope,
    )

    assert intent.route == "doc"
    assert intent.workspace == "knowledge"
    assert intent.knowledge_base_ids == ("pdf",)


def test_explicit_knowledge_overrides_taxonomy_only_business_candidate() -> None:
    query = "公司的年休假制度是什么样的啊？"
    model = _Model(
        {
            "workspace_candidate": "knowledge",
            "task_candidate": "analyze company leave policy",
            "intent_families": ["descriptive_analysis"],
            "intent_subtypes": [],
            "entity_mentions": ["公司年休假制度"],
            "time_expression": None,
            "goal_candidates": [],
            "desired_output": "answer",
            "deliverable_spec": {"response_mode": "answer_only"},
            "missing_information": [],
            "confidence": 0.91,
        }
    )

    result = _service(model, agent_registry_name="agent_run_registry.smoke.yaml").route(
        packet=_packet(query, workspace_mode="knowledge"),
        envelope=_envelope(
            query,
            workspace_preference="knowledge",
            requested_resources=RequestedResources(selection_mode="all_authorized"),
        ),
    )

    assert result.status == "proceed"
    assert tuple(goal.goal_type for goal in result.goals) == ("knowledge.question_answer",)
    assert result.grant is not None
    assert result.grant.knowledge_base_ids == ("kb_default", "pdf")
    assert "EXPLICIT_KNOWLEDGE_GOAL_OVERRIDE" in result.reason_codes


def test_explicit_knowledge_keeps_product_grade_on_knowledge_fallback() -> None:
    query = "聚丙烯腈基碳纤维GQ3522的性能指标"
    resources = RequestedResources(knowledge_base_ids=("pdf",))

    result = _service(
        _Model(TimeoutError("timeout")),
        agent_registry_name="agent_run_registry.smoke.yaml",
    ).route(
        packet=_packet(query, workspace_mode="knowledge"),
        envelope=_envelope(
            query,
            workspace_preference="knowledge",
            requested_resources=resources,
        ),
    )

    assert result.status == "proceed"
    assert [goal.goal_type for goal in result.goals] == ["knowledge.question_answer"]
    assert "EXPLICIT_KNOWLEDGE_SCOPE_SELECTED" in result.reason_codes
    assert "DETERMINISTIC_GOAL_FALLBACK" in result.reason_codes


def test_explicit_knowledge_scope_keeps_unregistered_terms_as_retrieval_text() -> None:
    query = "Does the selected PP knowledge base mention polypropylene?"
    resources = RequestedResources(knowledge_base_ids=("pdf",))
    model = _Model(
        {
            "workspace_candidate": "knowledge",
            "task_candidate": "answer selected knowledge question",
            "intent_families": ["enterprise_knowledge"],
            "intent_subtypes": [],
            "entity_mentions": ["PP"],
            "time_expression": None,
            "goal_candidates": [],
            "desired_output": "answer",
            "deliverable_spec": {"response_mode": "answer_only"},
            "missing_information": [],
            "confidence": 0.97,
        }
    )

    result = _service(model, agent_registry_name="agent_run_registry.smoke.yaml").route(
        packet=_packet(query, workspace_mode="knowledge"),
        envelope=_envelope(
            query,
            workspace_preference="knowledge",
            requested_resources=resources,
        ),
    )

    assert result.status == "proceed"
    assert tuple(goal.goal_type for goal in result.goals) == ("knowledge.question_answer",)
    assert result.grant is not None
    assert result.grant.knowledge_base_ids == ("pdf",)
    assert result.resolved is not None
    assert result.resolved.entity_refs == []
    assert "UNRESOLVED_KNOWLEDGE_TERM_PRESERVED" in result.reason_codes


@pytest.mark.parametrize("workspace_preference", ("auto", "knowledge"))
def test_all_authorized_knowledge_scope_keeps_policy_term_as_retrieval_text(
    workspace_preference: str,
) -> None:
    query = "公司的年休假制度是什么样的啊？"
    model = _Model(
        {
            "workspace_candidate": "knowledge",
            "task_candidate": "answer company policy question",
            "intent_families": ["enterprise_knowledge"],
            "intent_subtypes": [],
            "entity_mentions": ["公司年休假制度"],
            "time_expression": None,
            "goal_candidates": [],
            "desired_output": "answer",
            "deliverable_spec": {"response_mode": "answer_only"},
            "missing_information": [],
            "confidence": 0.97,
        }
    )

    result = _service(model, agent_registry_name="agent_run_registry.smoke.yaml").route(
        packet=_packet(query, workspace_mode="knowledge"),
        envelope=_envelope(
            query,
            workspace_preference=workspace_preference,
            requested_resources=RequestedResources(selection_mode="all_authorized"),
        ),
    )

    assert result.status == "proceed"
    assert tuple(goal.goal_type for goal in result.goals) == ("knowledge.question_answer",)
    assert result.resolved is not None
    assert result.resolved.entity_refs == []
    assert result.scope_intent is not None
    assert result.scope_intent.requested_resource_refs.selection_mode == "all_authorized"
    assert result.grant is not None
    assert result.grant.knowledge_base_ids == ("kb_default", "pdf")
    assert "UNRESOLVED_KNOWLEDGE_TERM_PRESERVED" in result.reason_codes


@pytest.mark.parametrize("selection_mode", ["auto", "all_authorized"])
def test_governed_knowledge_scope_keeps_company_name_as_retrieval_text(
    selection_mode: str,
) -> None:
    query = "介绍一下东华能源"
    model = _Model(AssertionError("deterministic knowledge routing must not call the model"))

    result = _service(model, agent_registry_name="agent_run_registry.smoke.yaml").route(
        packet=_packet(query),
        envelope=_envelope(
            query,
            workspace_preference="auto",
            requested_resources=RequestedResources(selection_mode=selection_mode),
        ),
    )

    assert result.status == "proceed"
    assert tuple(goal.goal_type for goal in result.goals) == ("knowledge.question_answer",)
    assert result.resolved is not None
    assert result.resolved.entity_refs == []
    assert result.scope_intent is not None
    assert result.scope_intent.requested_resource_refs.selection_mode == selection_mode
    assert result.grant is not None
    assert "INTRODUCTION_KNOWLEDGE_QUERY" in result.reason_codes
    assert "KNOWLEDGE_CONSTRAINT_FAST_PATH" in result.reason_codes
    assert "EXPLICIT_KNOWLEDGE_GOAL_OVERRIDE" in result.reason_codes
    assert model.calls == []


@pytest.mark.parametrize("selection_mode", ["auto", "all_authorized"])
def test_explicit_knowledge_workspace_uses_fast_path_without_semantic_model(
    selection_mode: str,
) -> None:
    query = "介绍一下东华能源"
    model = _Model(AssertionError("explicit knowledge routing must not call the model"))

    result = _service(model, agent_registry_name="agent_run_registry.smoke.yaml").route(
        packet=_packet(query, workspace_mode="knowledge"),
        envelope=_envelope(
            query,
            workspace_preference="knowledge",
            requested_resources=RequestedResources(selection_mode=selection_mode),
        ),
    )

    assert result.status == "proceed"
    assert tuple(goal.goal_type for goal in result.goals) == ("knowledge.question_answer",)
    assert "KNOWLEDGE_CONSTRAINT_FAST_PATH" in result.reason_codes
    assert "EXPLICIT_KNOWLEDGE_GOAL_OVERRIDE" in result.reason_codes
    assert model.calls == []


def test_first_session_turn_uses_initial_context_packet_artifact_revision() -> None:
    query = "\u4ecb\u7ecd\u4e00\u4e0b\u4e1c\u534e\u80fd\u6e90"
    model = _Model(
        {
            "workspace_candidate": "business",
            "task_candidate": "analyze company",
            "intent_families": ["descriptive_analysis"],
            "intent_subtypes": [],
            "entity_mentions": ["\u4e1c\u534e\u80fd\u6e90"],
            "time_expression": None,
            "goal_candidates": [],
            "desired_output": "answer",
            "deliverable_spec": {"response_mode": "answer_only"},
            "missing_information": [],
            "confidence": 0.97,
        }
    )
    envelope = _envelope(
        query,
        workspace_preference="auto",
        requested_resources=RequestedResources(selection_mode="all_authorized"),
    ).model_copy(
        update={
            "conversation_context": ConversationContext(
                conversation_session_id="session-1",
                message_store_revision=0,
            )
        }
    )
    goal_registry, _ = _registries()

    result = RoutePlanService(
        goal_routing=_service(model, agent_registry_name="agent_run_registry.smoke.yaml"),
        validator=RoutePlanValidator(goal_registry),
        clarification=None,
        pending_enabled=False,
        clock=lambda: NOW,
    ).plan(packet=_packet(query), envelope=envelope)

    assert result.status == "planned"
    assert result.plan is not None
    assert result.plan.request_ref.context_packet_revision == 1
    assert envelope.conversation_context.message_store_revision == 0


def test_auto_workspace_does_not_bypass_missing_report_scope() -> None:
    query = "分析2020年销售情况并生成报告"

    result = _service(_Model(_composite_response())).route(
        packet=_packet(query),
        envelope=_envelope(query, workspace_preference="auto"),
    )

    assert result.status == "clarify"
    assert result.missing_requirements == ("report_scope",)
    assert result.grant is None


def test_model_failure_keeps_unregistered_knowledge_scope_denied() -> None:
    model = _Model(TimeoutError("timeout"))
    query = "请介绍一下未授权知识"

    result = _service(model, agent_registry_name="agent_run_registry.smoke.yaml").route(
        packet=_packet(query, workspace_mode="knowledge"),
        envelope=_envelope(
            query,
            workspace_preference="knowledge",
            requested_resources=RequestedResources(knowledge_base_ids=("customer-private-kb",)),
        ),
    )

    assert result.status == "reject"
    assert result.grant is not None
    assert result.grant.scope_outcome == "denied"
    assert result.grant.knowledge_base_ids == ()
    assert result.reason_codes == ("SCOPE_NOT_AVAILABLE",)


def test_deterministic_business_identifier_outranks_explicit_knowledge_scope() -> None:
    model = _Model(TimeoutError("timeout"))
    query = "请查询订单 RD3601803140042"
    packet = _packet(query, workspace_mode="knowledge")
    envelope = _envelope(
        query,
        workspace_preference="knowledge",
        requested_resources=RequestedResources(knowledge_base_ids=("kb_default",)),
    )
    goal_registry, _ = _registries()
    planned = RoutePlanService(
        goal_routing=_service(model),
        validator=RoutePlanValidator(goal_registry),
        clarification=None,
        pending_enabled=False,
        clock=lambda: NOW,
    ).plan(
        packet=packet,
        envelope=envelope,
    )

    assert planned.status == "planned"
    assert planned.plan is not None
    assert [goal.goal_type for goal in planned.plan.goals] == ["business.order.lookup"]
    intent = LegacyExecutionIntentAdapter(
        RoutePlanValidator(goal_registry),
        clock=lambda: NOW,
        structured_file_lookup_enabled=True,
    ).adapt(
        plan=planned.plan,
        grant=planned.grant,
        envelope=envelope,
    )

    assert intent.route == "doc"
    assert "STRUCTURED_FILE_LOOKUP_SOURCE_SELECTED" in intent.reason_codes
    assert intent.workspace == "business"
    assert intent.knowledge_base_ids == ("kb_default",)
    assert "KNOWLEDGE_RESOURCE_INTENT_NOT_APPLICABLE" not in intent.reason_codes


def test_model_failure_does_not_silently_drop_second_compound_goal() -> None:
    model = _Model(TimeoutError("timeout"))
    query = "查询订单RD3601803140042并解释该产品对应的技术标准"

    result = _service(model).route(
        packet=_packet(query, workspace_mode="knowledge"),
        envelope=_envelope(
            query,
            workspace_preference="knowledge",
            requested_resources=RequestedResources(knowledge_base_ids=("kb_default",)),
        ),
    )

    assert result.status == "reject"
    assert result.handling_action == "unavailable"
    assert result.goals == ()
    assert result.reason_codes == ("SEMANTIC_UNDERSTANDING_UNAVAILABLE",)
    assert result.missing_requirements == ()


def test_business_identifier_constrains_slot_without_dropping_knowledge_goal() -> None:
    query = "查询订单RD3601803140042并解释该产品对应的技术标准"
    semantic_response = {
        "workspace_candidate": "knowledge",
        "task_candidate": "knowledge.question_answer",
        "capability_candidates": [],
        "entity_mentions": [],
        "time_expression": None,
        "goal_candidates": [
            {
                "candidate_id": "technical-standard",
                "ordinal": 1,
                "goal_type": "knowledge.question_answer",
                "objective": "解释订单产品对应的技术标准",
                "standalone_query": query,
                "entity_mentions": [],
                "time_expression": None,
                "slot_candidates": [],
                "depends_on_candidate_ids": [],
                "confidence": 0.95,
            }
        ],
        "desired_output": "answer",
        "deliverable_spec": {
            "response_mode": "answer_only",
            "report_mode": "none",
        },
        "missing_information": [],
        "confidence": 0.95,
    }
    envelope = _envelope(
        query,
        workspace_preference="knowledge",
        requested_resources=RequestedResources(knowledge_base_ids=("kb_default",)),
    )

    result = _service(_Model(semantic_response)).route(
        packet=_packet(query, workspace_mode="knowledge"),
        envelope=envelope,
    )

    assert result.status == "proceed"
    assert [goal.goal_type for goal in result.goals] == [
        "business.order.lookup",
        "knowledge.question_answer",
    ]
    assert len(result.goals[0].resolved_slot_refs) == 1
    assert result.goals[0].resolved_slot_refs[0].startswith("slot:business_identifier:")
    assert "RD3601803140042" not in result.goals[0].resolved_slot_refs[0]
    assert "DETERMINISTIC_GOAL_AUGMENTED" in result.reason_codes

    goal_registry, _ = _registries()
    planned = RoutePlanService(
        goal_routing=_service(_Model(semantic_response)),
        validator=RoutePlanValidator(goal_registry),
        clarification=None,
        pending_enabled=False,
        clock=lambda: NOW,
    ).plan(
        packet=_packet(query, workspace_mode="knowledge"),
        envelope=envelope,
    )
    assert planned.plan is not None
    intent = LegacyExecutionIntentAdapter(
        RoutePlanValidator(goal_registry),
        clock=lambda: NOW,
    ).adapt(
        plan=planned.plan,
        grant=planned.grant,
        envelope=envelope,
    )
    assert intent.route == "hybrid"


@pytest.mark.parametrize("entity_mentions", [[], ["RD3601803140042"]])
def test_identifier_field_lookup_does_not_require_analytics_time_scope(
    entity_mentions: list[str],
) -> None:
    query = "查询订单 RD3601803140042 的记录，输出数量和销售单价"
    semantic_response = {
        "workspace_candidate": "business",
        "task_candidate": "business_lookup",
        "capability_candidates": [],
        "entity_mentions": entity_mentions,
        "time_expression": None,
        "goal_candidates": [
            {
                "candidate_id": "model-lookup",
                "ordinal": 1,
                "goal_type": "business.order.lookup",
                "objective": "查询订单记录",
                "standalone_query": query,
                "slot_candidates": [],
                "depends_on_candidate_ids": [],
                "confidence": 0.95,
            },
            {
                "candidate_id": "model-analysis",
                "ordinal": 2,
                "goal_type": "business.descriptive_analysis",
                "objective": "分析销售数据",
                "standalone_query": query,
                "slot_candidates": [],
                "depends_on_candidate_ids": [],
                "confidence": 0.95,
            },
        ],
        "desired_output": "answer",
        "deliverable_spec": {"response_mode": "answer_only", "report_mode": "none"},
        "missing_information": [],
        "confidence": 0.95,
    }

    result = _service(_Model(semantic_response)).route(
        packet=_packet(query),
        envelope=_envelope(query),
    )

    assert result.status == "proceed"
    assert [goal.goal_type for goal in result.goals] == ["business.order.lookup"]
    assert "UNSUPPORTED_ANALYTICS_GOAL_REMOVED" in result.reason_codes


@pytest.mark.parametrize("entity_mentions", [[], ["T03"]])
def test_brand_field_lookup_does_not_require_analytics_time_scope(
    entity_mentions: list[str],
) -> None:
    query = (
        "查询牌号 T03 的订单/销售记录，输出成交方式、数量、销售单价、销售总额、采购单价、采购总额"
    )
    semantic_response = {
        "workspace_candidate": "business",
        "task_candidate": "business_lookup",
        "capability_candidates": [],
        "entity_mentions": entity_mentions,
        "time_expression": None,
        "goal_candidates": [
            {
                "candidate_id": "model-analysis",
                "ordinal": 1,
                "goal_type": "business.descriptive_analysis",
                "objective": "分析销售数据",
                "standalone_query": query,
                "slot_candidates": [],
                "depends_on_candidate_ids": [],
                "confidence": 0.95,
            }
        ],
        "desired_output": "answer",
        "deliverable_spec": {"response_mode": "answer_only", "report_mode": "none"},
        "missing_information": [],
        "confidence": 0.95,
    }

    result = _service(_Model(semantic_response)).route(
        packet=_packet(query),
        envelope=_envelope(query),
    )

    assert result.status == "proceed"
    assert [goal.goal_type for goal in result.goals] == ["business.order.lookup"]
    assert "UNSUPPORTED_ANALYTICS_GOAL_REMOVED" in result.reason_codes
    assert result.grant is not None
    assert result.grant.data_profile_version == "profile-smoke-v1"


def test_full_authorization_denial_returns_safe_reject() -> None:
    model = _Model(RuntimeError("fixed report selection is deterministic"))
    query = "生成2025年6月销售月报"

    result = _service(model).route(
        packet=_packet(query),
        envelope=_envelope(query, role="unknown-role"),
    )

    assert result.status == "reject"
    assert result.handling_action == "reject"
    assert result.resolved is not None
    assert any(
        slot_ref.startswith("slot:report_scope:") for slot_ref in result.resolved.resolved_slot_refs
    )
    assert result.grant is not None
    assert result.grant.denied_reason_codes == ("SCOPE_NOT_AVAILABLE",)
    assert result.reason_codes == ("SCOPE_NOT_AVAILABLE",)


def test_ordinary_trace_contains_only_safe_candidate_slot_and_scope_projections() -> None:
    query = "请分析2020年的销售情况并生成报告"
    sink = _Sink()
    lineage = TraceLineageRecorder(sink, request_id="req-1")

    result = _service(_Model(_analysis_response())).route(
        packet=_packet(query),
        envelope=_envelope(query),
        lineage=lineage,
    )

    assert result.status == "proceed"
    assert [span.name for span in sink.spans] == [
        "understanding.candidate.created",
        "slots.resolved",
        "scope.authorized",
    ]
    serialized = json.dumps(
        [span.model_dump(mode="json") for span in sink.spans],
        ensure_ascii=False,
    )
    assert query not in serialized
    assert "分析销售情况" not in serialized
    assert all(
        set(span.attributes) <= {"schema", "version", "hash", "ref", "count", "reason"}
        for span in sink.spans
    )


def test_taxonomy_only_candidate_enters_governed_planning() -> None:
    query = "分析2020年的销售情况"
    model = _Model(
        {
            "workspace_candidate": "business",
            "task_candidate": "分析销售情况",
            "intent_families": ["descriptive_analysis"],
            "intent_subtypes": [],
            "entity_mentions": [],
            "time_expression": "2020年",
            "goal_candidates": [],
            "desired_output": "analysis",
            "deliverable_spec": {"response_mode": "inline_analysis"},
            "missing_information": [],
            "confidence": 0.92,
        }
    )

    result = _service(model).route(packet=_packet(query), envelope=_envelope(query))

    assert result.status == "proceed"
    assert result.handling_action == "governed_plan"
    assert tuple(goal.goal_type for goal in result.goals) == ("business.descriptive_analysis",)
    assert "TAXONOMY_GOAL_MAPPED" in result.reason_codes


def test_understood_but_unsupported_intent_does_not_become_clarification() -> None:
    query = "解释销量下降的根本原因"
    model = _Model(
        {
            "workspace_candidate": "business",
            "task_candidate": "解释销量下降原因",
            "intent_families": ["analytical_delivery"],
            "intent_subtypes": ["causal_explanation"],
            "entity_mentions": [],
            "time_expression": None,
            "goal_candidates": [],
            "desired_output": "analysis",
            "deliverable_spec": {"response_mode": "inline_analysis"},
            "missing_information": [],
            "confidence": 0.93,
        }
    )

    result = _service(model).route(packet=_packet(query), envelope=_envelope(query))

    assert result.status == "reject"
    assert result.handling_action == "unsupported"
    assert result.grant is None
    assert result.reason_codes == ("LF_ANALYTICS_METRIC_NOT_APPROVED",)
    assert result.missing_requirements == ()


def test_fixed_sales_monthly_report_routes_three_metrics_before_delivery() -> None:
    query = "生成2025年6月销售月报"
    result = _service(_Model(RuntimeError("model must not decide fixed report"))).route(
        packet=_packet(query),
        envelope=_envelope(query),
    )

    assert result.status == "proceed"
    assert tuple(goal.goal_type for goal in result.goals) == (
        "business.descriptive_analysis",
        "business.descriptive_analysis",
        "business.descriptive_analysis",
        "delivery.report_request",
    )
    report_goal = result.goals[-1]
    assert report_goal.depends_on_goal_ids == tuple(goal.goal_id for goal in result.goals[:3])
    assert len(report_goal.resolved_slot_refs) == 1
    assert report_goal.resolved_slot_refs[0].startswith("slot:report_scope:")
    assert "fixed_sales_monthly" not in report_goal.resolved_slot_refs[0]
    assert result.resolved is not None
    assert "FIXED_SALES_MONTHLY_REPORT_SCOPE" in result.resolved.deterministic_rule_hits
    assert result.grant is not None
    assert result.grant.authorized_source_ids == ("sales_lf_2024_2025",)
    assert set(result.grant.authorized_capability_ids) == {
        "descriptive_analytics",
        "report_generation",
    }


@pytest.mark.parametrize(
    ("query", "period_type", "period_start", "period_end"),
    (
        ("生成销售日报", "day", date(2026, 7, 19), date(2026, 7, 19)),
        ("生成销售周报", "week", date(2026, 7, 13), date(2026, 7, 19)),
        ("生成销售月报", "month", date(2026, 6, 1), date(2026, 6, 30)),
    ),
)
def test_governed_standard_sales_report_defaults_to_previous_completed_period(
    query: str,
    period_type: str,
    period_start: date,
    period_end: date,
) -> None:
    result = _service(
        _Model(RuntimeError("model must not decide governed reports")),
        governed_standard_reports_v1_enabled=True,
    ).route(packet=_packet(query), envelope=_envelope(query))

    assert result.status == "proceed"
    assert result.report_request is not None
    assert result.report_request.kind == "standard"
    assert result.report_request.report_family_id == "sales_standard_v1"
    assert result.report_request.main_period.period_type == period_type
    assert result.report_request.main_period.period_start == period_start
    assert result.report_request.main_period.period_end == period_end
    assert result.report_request.period_mode == "completed"
    assert tuple(goal.goal_type for goal in result.goals) == (
        "business.descriptive_analysis",
        "business.descriptive_analysis",
        "business.descriptive_analysis",
        "delivery.report_request",
    )
    assert result.goals[-1].resolved_slot_refs[0].startswith("slot:report_scope:")
    assert "GOVERNED_STANDARD_REPORT_RESOLVED" in result.reason_codes


def test_governed_standard_month_report_resolves_exact_period_and_builds_sidecar() -> None:
    query = "生成2025年6月销售月报"
    envelope = _envelope(query)
    resolution = ReportRequestResolver().resolve(envelope=envelope)

    assert resolution.status == "resolved"
    assert resolution.request is not None
    assert resolution.request.kind == "standard"
    assert resolution.request.period_mode == "exact"
    assert resolution.request.main_period.period_start == date(2025, 6, 1)
    assert resolution.request.main_period.period_end == date(2025, 6, 30)

    sidecar = resolution.build_plan(
        query_envelope_ref=VersionedArtifactRefV1(
            artifact_id="req-1",
            artifact_schema_version=QUERY_ENVELOPE_SCHEMA_VERSION,
            revision=1,
            artifact_hash="a" * 64,
        ),
        route_plan_ref=VersionedArtifactRefV1(
            artifact_id="route-plan-1",
            artifact_schema_version=ROUTE_PLAN_SCHEMA_VERSION,
            revision=1,
            artifact_hash="b" * 64,
        ),
        report_goal_id="report-goal-1",
    )
    assert sidecar.request == resolution.request
    assert sidecar.request_id == envelope.request_context.request_id


def test_governed_standard_report_resolves_current_month_to_date() -> None:
    resolution = ReportRequestResolver().resolve(envelope=_envelope("生成截至目前销售月报"))

    assert resolution.status == "resolved"
    assert resolution.request is not None
    assert resolution.request.kind == "standard"
    assert resolution.request.period_mode == "current_to_date"
    assert resolution.request.main_period.period_start == date(2026, 7, 1)
    assert resolution.request.main_period.period_end == date(2026, 7, 20)


@pytest.mark.parametrize(
    ("query", "reason_code"),
    (
        ("生成物流月报", "REPORT_FAMILY_NOT_SUPPORTED"),
        ("生成销售成本月报", "REPORT_FAMILY_NOT_SUPPORTED"),
        ("生成客户销售月报", "REPORT_FAMILY_NOT_SUPPORTED"),
        ("生成产品销售月报", "REPORT_FAMILY_NOT_SUPPORTED"),
        ("生成地区销售月报", "REPORT_FAMILY_NOT_SUPPORTED"),
        ("生成销售季报", "REPORT_GRANULARITY_NOT_SUPPORTED"),
        ("生成销售半年报", "REPORT_GRANULARITY_NOT_SUPPORTED"),
        ("生成销售年报", "REPORT_GRANULARITY_NOT_SUPPORTED"),
    ),
)
def test_governed_standard_report_never_silently_coerces_unsupported_scope(
    query: str,
    reason_code: str,
) -> None:
    result = _service(
        _Model(RuntimeError("model must not reinterpret unsupported reports")),
        governed_standard_reports_v1_enabled=True,
    ).route(packet=_packet(query), envelope=_envelope(query))

    assert result.status == "reject"
    assert result.handling_action == "unsupported"
    assert result.reason_codes == (reason_code,)
    assert result.grant is None


def test_governed_generic_report_request_clarifies_only_report_scope() -> None:
    query = "生成一份报告"
    result = _service(
        _Model(RuntimeError("model must not invent report scope")),
        governed_standard_reports_v1_enabled=True,
    ).route(packet=_packet(query), envelope=_envelope(query))

    assert result.status == "clarify"
    assert result.handling_action == "clarify"
    assert result.missing_requirements == ("report_scope",)
    assert result.reason_codes == ("REPORT_SCOPE_UNRESOLVED",)


def test_governed_report_flag_preserves_non_report_lf_metric_routing() -> None:
    query = "统计2025年6月销售总额"
    result = _service(
        _Model(RuntimeError("model must not decide approved LF metrics")),
        governed_standard_reports_v1_enabled=True,
    ).route(packet=_packet(query), envelope=_envelope(query))

    assert result.status == "proceed"
    assert tuple(goal.goal_type for goal in result.goals) == ("business.descriptive_analysis",)
    assert result.report_request is None


@pytest.mark.parametrize(
    "failure,code",
    [
        (PermissionError("not granted"), "DATA_QUERY_RULE_FORBIDDEN"),
        (RuntimeError("rule disabled"), "DATA_QUERY_RULE_UNAVAILABLE"),
    ],
)
def test_lf_rule_access_rejects_in_routing_before_grant_or_execution(monkeypatch, failure, code):
    query = "统计2025年6月销售总额"
    service = _service(_Model(RuntimeError("deterministic LF selection")))
    checked = []

    def guard(envelope, rule_ids):
        checked.append(rule_ids)
        raise failure

    service.attach_data_query_rule_guard(guard)
    monkeypatch.setattr(
        service, "_authorization_service", lambda *args: pytest.fail("no grant for denied rule")
    )
    result = service.route(packet=_packet(query), envelope=_envelope(query))
    assert result.status == "reject"
    assert result.handling_action == (
        None if isinstance(failure, PermissionError) else "unavailable"
    )
    assert result.reason_codes == (code,) and result.grant is None
    assert checked == [("sales_amount_total",)]


def test_lf_routing_guard_checks_only_selected_allowed_rule_and_disabled_hook_keeps_compatibility():
    query = "统计2025年6月销售订单数"
    service = _service(_Model(RuntimeError("deterministic LF selection")))
    checked = []
    service.attach_data_query_rule_guard(lambda envelope, rule_ids: checked.append(rule_ids))
    result = service.route(packet=_packet(query), envelope=_envelope(query))
    assert result.status == "proceed"
    assert checked == [("sales_order_count",)]
    assert (
        _service(_Model(RuntimeError("deterministic LF selection")))
        .route(
            packet=_packet(query),
            envelope=_envelope(query),
        )
        .status
        == "proceed"
    )


@pytest.mark.parametrize(
    "query", ["查询RD3601803140042的销售总额", "RD3601803140042的销售额是多少"]
)
def test_lf_rule_guard_preserves_deterministic_order_lookup_and_clarification(query):
    baseline = _service(_Model(RuntimeError("use deterministic business slots"))).route(
        packet=_packet(query), envelope=_envelope(query)
    )
    service = _service(_Model(RuntimeError("use deterministic business slots")))
    service.attach_data_query_rule_guard(
        lambda *args: pytest.fail("order slots/clarification must precede LF rule checks")
    )
    result = service.route(packet=_packet(query), envelope=_envelope(query))
    assert result == baseline
    assert result.status in {"proceed", "clarify"}


def test_historical_analysis_report_defers_without_exact_v2_authorization() -> None:
    query = "把这个分析生成报告"
    base = _envelope(query)
    envelope = QueryEnvelopeV2.model_validate(
        {
            **base.model_dump(mode="json"),
            "schema_version": QUERY_ENVELOPE_V2_SCHEMA_VERSION,
            "delivery_preference": {"mode": "report", "stream": True},
            "requested_analysis_output_ref": AnalysisOutputArtifactRefV2(
                artifact_id="analysis-output-1",
                artifact_schema_version=ANALYSIS_OUTPUT_ENVELOPE_V2,
                revision=3,
                artifact_hash="c" * 64,
            ).model_dump(mode="json"),
        }
    )
    result = _service(
        _Model(RuntimeError("model must not authorize historical artifacts")),
        governed_standard_reports_v1_enabled=True,
    ).route(packet=_packet(query), envelope=envelope)

    assert result.status == "reject"
    assert result.handling_action == "unavailable"
    assert result.reason_codes == (REPORT_ANALYSIS_AUTHORIZATION_UNAVAILABLE,)
    assert result.grant is None


def test_fixed_sales_monthly_goal_sets_report_delivery_for_legacy_answer_default() -> None:
    query = "生成2025年6月销售月报"
    envelope = _envelope(query).model_copy(
        update={
            "delivery_preference": DeliveryPreference(
                mode="answer",
                stream=True,
                export_formats=("pdf", "xlsx"),
            )
        }
    )
    goal_registry, _ = _registries()

    result = RoutePlanService(
        goal_routing=_service(_Model(RuntimeError("fixed governed meaning"))),
        validator=RoutePlanValidator(goal_registry),
        clarification=None,
        pending_enabled=False,
        clock=lambda: NOW,
    ).plan(packet=_packet(query), envelope=envelope)

    assert result.status == "planned"
    assert result.plan is not None
    assert result.plan.disposition == "proceed"
    assert result.plan.delivery_intent.mode == "report"
    assert result.plan.delivery_intent.stream is True
    assert result.plan.delivery_intent.export_formats == ("pdf", "xlsx")
    assert sum(goal.goal_type == "delivery.report_request" for goal in result.plan.goals) == 1


@pytest.mark.parametrize(
    "metric",
    [
        "销售订单数",
        "销售总额",
        "实际应付金额",
        "实际出库吨数",
        "物流运单数",
        "销售月报",
    ],
)
def test_lf_semantic_scope_preserves_execution_source_versions(metric, monkeypatch):
    from app.application.data_services import lf_analytics_request
    from app.application.data_services import lf_runtime_closure

    query = f"2025年6月{metric}"
    selection = lf_analytics_request.select_lf_analytics_request(query)
    report = lf_analytics_request.select_lf_fixed_sales_monthly_report(query)
    query_id = selection.query_id if selection else report.query_ids[0]
    source_id = selection.source_id if selection else report.source_id
    expected_versions = lf_runtime_closure.lf_runtime_versions_for_query(query_id)

    def forbidden_execution_selection(*_args, **_kwargs):
        raise AssertionError("QR must not choose an Execution query ID")

    monkeypatch.setattr(
        lf_analytics_request, "select_lf_analytics_request", forbidden_execution_selection
    )
    monkeypatch.setattr(
        lf_runtime_closure, "lf_runtime_versions_for_query", forbidden_execution_selection
    )
    result = _service(_Model(RuntimeError("fixed governed meaning"))).route(
        packet=_packet(query),
        envelope=_envelope(query),
    )
    assert result.status == "proceed"
    assert result.grant.authorized_source_ids == (source_id,)
    assert (
        result.grant.data_profile_version,
        result.grant.source_binding_version,
    ) == expected_versions


@pytest.mark.parametrize(
    ("query", "reports_enabled"),
    [
        ("你好", False),
        ("今天要提交销售日报，帮我改写这段话：客户正在复核方案。", True),
    ],
)
def test_general_conversation_routes_to_zero_tool_direct_answer(
    query: str, reports_enabled: bool
) -> None:
    model = _Model(
        {
            "workspace_candidate": "general_chat",
            "task_candidate": "友好回应",
            "intent_families": ["general_conversation"],
            "intent_subtypes": [],
            "entity_mentions": [],
            "time_expression": None,
            "goal_candidates": [],
            "desired_output": "answer",
            "deliverable_spec": {"response_mode": "answer_only"},
            "missing_information": [],
            "confidence": 0.98,
        }
    )

    result = _service(model, governed_standard_reports_v1_enabled=reports_enabled).route(
        packet=_packet(query),
        envelope=_envelope(
            query,
            requested_resources=RequestedResources(knowledge_base_ids=("kb_default",)),
        ),
    )

    assert result.status == "proceed"
    assert result.report_request is None
    assert result.handling_action == "direct_answer_no_tools"
    assert tuple(goal.goal_type for goal in result.goals) == ("conversation.social_reply",)
    assert result.goals[0].evidence_requirements == ()
    assert result.scope_intent is not None
    assert result.scope_intent.requested_resource_refs == RequestedResources()
    assert result.grant is not None
    assert result.grant.authorized_source_ids == ()
    assert "DIRECT_ANSWER_NO_TOOLS" in result.reason_codes


@pytest.mark.parametrize(
    "query",
    (
        "请总结我上传的考勤截图.png",
        "请分析我上传的事业合伙人协议与修改建议汇总.docx",
        "请总结附件；附件正文包含订单号 RD3601803140042",
    ),
)
def test_validated_chat_attachment_routes_to_zero_tool_direct_analysis_when_full_text_flag_off(
    query: str,
) -> None:
    model = _Model(
        {
            "workspace_candidate": "business",
            "task_candidate": "descriptive_analysis",
            "intent_families": ["descriptive_analysis"],
            "intent_subtypes": [],
            "entity_mentions": [],
            "time_expression": None,
            "goal_candidates": [
                {
                    "candidate_id": "analysis",
                    "ordinal": 1,
                    "goal_type": "business.descriptive_analysis",
                    "objective": "Analyze the requested object",
                    "standalone_query": query,
                    "slot_candidates": [],
                    "confidence": 0.94,
                }
            ],
            "desired_output": "answer",
            "deliverable_spec": {"response_mode": "answer_only"},
            "missing_information": ["entity"],
            "confidence": 0.94,
        }
    )

    result = _service(model, attachment_full_text_analysis_enabled=False).route(
        packet=_packet(query),
        envelope=_envelope(
            query,
            requested_resources=RequestedResources(
                selection_mode="scoped",
                attachment_refs=("att_" + "a" * 32,),
            ),
        ),
    )

    assert model.calls == []
    assert result.status == "proceed"
    assert result.handling_action == "direct_answer_no_tools"
    assert tuple(goal.goal_type for goal in result.goals) == ("conversation.social_reply",)
    assert result.scope_intent is not None
    assert result.scope_intent.requested_resource_refs == RequestedResources()
    assert result.grant is not None
    assert result.grant.attachment_refs == ()
    assert result.grant.authorized_source_ids == ()
    assert "ATTACHMENT_CONTEXT_DIRECT_ANALYSIS" in result.reason_codes
    assert "DIRECT_ANSWER_NO_TOOLS" in result.reason_codes


def test_full_text_attachment_flag_routes_sales_terms_to_native_attachment_goal() -> None:
    query = "分析附件中的销售总额并给出结论"
    attachment_refs = ("att_" + "a" * 32, "att_" + "b" * 32)
    requested = RequestedResources(
        selection_mode="scoped",
        attachment_refs=attachment_refs,
    )
    model = _Model(RuntimeError("attachment routing must not call semantic understanding"))

    result = _service(
        model,
        attachment_full_text_analysis_enabled=True,
        scope_enabled=False,
    ).route(
        packet=_packet(query),
        envelope=_envelope(query, requested_resources=requested),
    )

    assert result.status == "clarify"
    assert result.handling_action == "clarify"
    assert model.calls == []
    assert result.candidate is not None
    assert result.candidate.goal_candidates[0].standalone_query == query
    assert tuple(goal.goal_type for goal in result.goals) == (
        "knowledge.attachment_full_text_analysis",
    )
    assert all(goal.goal_type != "business.descriptive_analysis" for goal in result.goals)
    assert result.goals[0].evidence_requirements[0].evidence_kind == "temporary_attachment"
    assert result.goals[0].evidence_requirements[0].subject_refs == attachment_refs
    assert result.scope_intent is not None
    assert result.scope_intent.requested_resource_refs == requested


def test_targeted_attachment_question_routes_to_native_targeted_goal() -> None:
    query = "第八条的违约责任怎么规定？"
    attachment_ref = "att_" + "a" * 32
    result = _service(
        _Model(RuntimeError("attachment routing must not call semantic understanding")),
        attachment_full_text_analysis_enabled=True,
        attachment_targeted_retrieval_enabled=True,
        scope_enabled=False,
    ).route(
        packet=_packet(query),
        envelope=_envelope(
            query,
            requested_resources=RequestedResources(
                selection_mode="scoped",
                attachment_refs=(attachment_ref,),
            ),
        ),
    )

    assert result.status == "clarify"
    assert tuple(goal.goal_type for goal in result.goals) == (
        "knowledge.attachment_targeted_question",
    )


def test_targeted_attachment_flag_keeps_full_document_request_on_full_text_goal() -> None:
    query = "总结全文并重点看第八条"
    result = _service(
        _Model(RuntimeError("attachment routing must not call semantic understanding")),
        attachment_full_text_analysis_enabled=True,
        attachment_targeted_retrieval_enabled=True,
        scope_enabled=False,
    ).route(
        packet=_packet(query),
        envelope=_envelope(
            query,
            requested_resources=RequestedResources(
                selection_mode="scoped",
                attachment_refs=("att_" + "a" * 32,),
            ),
        ),
    )

    assert tuple(goal.goal_type for goal in result.goals) == (
        "knowledge.attachment_full_text_analysis",
    )


def test_full_text_attachment_flag_without_refs_uses_existing_semantic_route() -> None:
    query = "你好"
    result = _service(
        _Model(
            {
                "workspace_candidate": "general_chat",
                "task_candidate": "friendly_reply",
                "intent_families": ["general_conversation"],
                "intent_subtypes": [],
                "entity_mentions": [],
                "time_expression": None,
                "goal_candidates": [],
                "desired_output": "answer",
                "deliverable_spec": {"response_mode": "answer_only"},
                "missing_information": [],
                "confidence": 0.98,
            }
        ),
        attachment_full_text_analysis_enabled=True,
    ).route(
        packet=_packet(query),
        envelope=_envelope(query),
    )

    assert result.status == "proceed"
    assert tuple(goal.goal_type for goal in result.goals) == ("conversation.social_reply",)


def test_native_attachment_goal_is_execution_compatible_without_legacy_adapter() -> None:
    compatibility = _execution_compatibility(("knowledge.attachment_full_text_analysis",))

    assert compatibility.outcome == "available"
    assert compatibility.reason_codes == ()


def test_targeted_attachment_goal_is_execution_compatible_without_legacy_adapter() -> None:
    compatibility = _execution_compatibility(("knowledge.attachment_targeted_question",))

    assert compatibility.outcome == "available"
    assert compatibility.reason_codes == ()


def test_owned_attachment_goal_receives_exact_dynamic_scope_in_query_routing() -> None:
    query = "分析附件中的销售总额并给出结论"
    attachment_refs = ("att_" + "b" * 32, "att_" + "a" * 32)
    resolver = _TemporaryAttachmentScopeResolver()

    result = _service(
        _Model(RuntimeError("attachment routing must not call semantic understanding")),
        attachment_full_text_analysis_enabled=True,
        temporary_attachment_scope_resolver=resolver,
    ).route(
        packet=_packet(query),
        envelope=_envelope(
            query,
            requested_resources=RequestedResources(
                selection_mode="scoped",
                attachment_refs=attachment_refs,
            ),
        ),
    )

    assert result.status == "proceed"
    assert result.grant is not None
    assert result.grant.scope_outcome == "full"
    assert result.grant.authorized_goal_types == ("knowledge.attachment_full_text_analysis",)
    assert result.grant.authorized_capability_ids == ("attachment_full_text_analysis.v1",)
    assert result.grant.authorized_source_ids == ("temporary-chat-attachment-store-v1",)
    assert result.grant.attachment_refs == tuple(sorted(attachment_refs))
    assert result.grant.knowledge_base_ids == ()
    assert result.grant.document_ids == ()
    assert result.grant.authorized_entity_ids == ()
    assert result.grant.row_policy_refs == ()
    assert result.grant.field_policy_refs == ()
    assert resolver.calls == [("user-1", "session-1", attachment_refs)]


def test_long_validated_attachment_context_does_not_overflow_or_steer_routing() -> None:
    user_query = "请分析上传文件，先给出结论，再总结核心发现和行动建议。"
    attachment_context = (
        f"{user_query}\n\n<<<CHAT_ATTACHMENT_CONTEXT_V1_BEGIN>>>\n"
        + ("销售总额、采购总额、订单明细。" * 1_500)
        + "\n<<<CHAT_ATTACHMENT_CONTEXT_V1_END>>>"
    )
    attachment_ref = "att_" + "a" * 32

    model = _Model({})
    result = _service(model).route(
        packet=_packet(attachment_context),
        envelope=_envelope(
            user_query,
            requested_resources=RequestedResources(
                selection_mode="scoped",
                attachment_refs=(attachment_ref,),
            ),
        ),
    )

    assert len(attachment_context) > 16_000
    assert model.calls == []
    assert result.status == "proceed"
    assert result.handling_action == "direct_answer_no_tools"
    assert tuple(goal.goal_type for goal in result.goals) == ("conversation.social_reply",)
    assert result.candidate is not None
    assert result.candidate.goal_candidates[0].standalone_query == user_query
    assert "ATTACHMENT_CONTEXT_DIRECT_ANALYSIS" in result.reason_codes
    assert "DIRECT_ANSWER_NO_TOOLS" in result.reason_codes

    goal_registry, _ = _registries()
    planned = RoutePlanService(
        goal_routing=_service(_Model({})),
        validator=RoutePlanValidator(goal_registry),
        clarification=None,
        pending_enabled=False,
        clock=lambda: NOW,
    ).plan(
        packet=_packet(attachment_context),
        envelope=_envelope(
            user_query,
            requested_resources=RequestedResources(
                selection_mode="scoped",
                attachment_refs=(attachment_ref,),
            ),
        ),
    )

    assert planned.status == "planned"
    assert planned.plan is not None
    assert planned.plan.query_resolution.effective_query == attachment_context
    assert planned.plan.goals[0].standalone_query == user_query
    intent = LegacyExecutionIntentAdapter(
        RoutePlanValidator(goal_registry),
        clock=lambda: NOW,
    ).adapt(
        plan=planned.plan,
        grant=planned.grant,
        envelope=_envelope(
            user_query,
            requested_resources=RequestedResources(
                selection_mode="scoped",
                attachment_refs=(attachment_ref,),
            ),
        ),
    )
    assert intent.route == "chat"
    assert "DIRECT_ANSWER_NO_TOOLS" in intent.reason_codes


def test_lossy_composite_cannot_skip_the_report_scope_blocker() -> None:
    query = "查询订单RD3601803140042并生成报告"
    response = {
        "workspace_candidate": "business",
        "task_candidate": "查询订单并生成报告",
        "intent_families": ["business_lookup", "analytical_delivery"],
        "intent_subtypes": ["report_delivery"],
        "entity_mentions": [],
        "time_expression": None,
        "goal_candidates": [
            {
                "candidate_id": "lookup",
                "ordinal": 1,
                "goal_type": "business.order.lookup",
                "objective": "查询订单",
                "standalone_query": "查询订单RD3601803140042",
                "slot_candidates": [
                    {"slot_type": "business_identifier", "value": "RD3601803140042"}
                ],
                "confidence": 0.95,
            },
            {
                "candidate_id": "report",
                "ordinal": 2,
                "goal_type": "delivery.report_request",
                "objective": "生成报告",
                "standalone_query": "生成订单报告",
                "depends_on_candidate_ids": ["lookup"],
                "confidence": 0.93,
            },
        ],
        "desired_output": "report",
        "deliverable_spec": {"response_mode": "report_only", "report_mode": "auto"},
        "missing_information": [],
        "confidence": 0.94,
    }

    result = _service(_Model(response)).route(
        packet=_packet(query),
        envelope=_envelope(query),
    )

    assert result.status == "clarify"
    assert result.handling_action == "clarify"
    assert result.missing_requirements == ("report_scope",)
    assert result.goals == ()
    assert result.grant is None

    denied = _service(_Model(response)).route(
        packet=_packet(query),
        envelope=_envelope(query, role="unknown-role"),
    )
    assert denied.status == "clarify"
    assert denied.handling_action == "clarify"
    assert denied.missing_requirements == ("report_scope",)
    assert denied.grant is None


def test_candidate_content_requires_explicit_restricted_replay_projection() -> None:
    candidate = SemanticUnderstanding(_Model(_composite_response())).understand(
        _packet("请分析2020年的销售情况并生成报告")
    )
    source = ReplayCaptureInput(
        effective_query="请分析2020年的销售情况并生成报告",
        understanding_candidate=candidate,
    )

    ordinary = ReplayProjector.project(
        source,
        policy=ReplayProjectionPolicy(visible_fields={"query"}),
    )
    restricted = ReplayProjector.project(
        source,
        policy=ReplayProjectionPolicy(visible_fields={"understanding_candidate"}),
    )

    assert ordinary.understanding_candidate is None
    assert restricted.effective_query is None
    assert restricted.understanding_candidate == candidate


class _Sink:
    def __init__(self) -> None:
        self.spans = []

    def record_span(self, record) -> None:
        self.spans.append(record)

    def record_query(self, _record) -> None:
        return None

    def record_audit(self, _record) -> None:
        return None


@pytest.mark.parametrize("query", ("你好，你在吗？", "解释一下牛顿第一定律"))
def test_v2_single_conversation_preserves_authorized_zero_tool_route(query) -> None:
    model = _Model(
        {
            "schema_version": "understanding-candidate.v2",
            "workspace_candidate": "general_chat",
            "task_candidate": "friendly_reply",
            "intent_families": ["general_conversation"],
            "goal_candidates": [
                {
                    "candidate_id": "g1",
                    "ordinal": 1,
                    "goal_type": "conversation.social_reply",
                    "objective": query,
                    "standalone_query": query,
                    "requirement_span": {"start": 0, "end": len(query)},
                    "output_intent": "answer",
                    "confidence": 0.98,
                }
            ],
            "deliverable_spec": {"response_mode": "answer_only"},
            "confidence": 0.98,
        }
    )
    service = _service(model, understanding_version="v2")
    service._multi_goal_route_entry_enabled = True
    result = service.route(packet=_packet(query), envelope=_envelope(query))
    assert result.status == "proceed"
    assert result.handling_action == "direct_answer_no_tools"
    assert result.grant.authorized_source_ids == ()
    assert result.grant.authorized_capability_ids == ()
    assert len(model.calls) == 1

    planner = RoutePlanService(
        goal_routing=service,
        validator=RoutePlanValidator(_registries()[0]),
        clarification=None,
        pending_enabled=False,
        clock=lambda: NOW,
        multi_goal_route_entry_enabled=True,
        multi_goal_execution_enabled=True,
    )
    planned = planner.plan(packet=_packet(query), envelope=_envelope(query))
    assert planned.multi_goal_handoff is None
    assert planned.plan.disposition == "proceed"
    assert "DIRECT_ANSWER_NO_TOOLS" in planned.reason_codes

    # V2-only semantics must not be silently dropped into the direct path.
    from app.application.query_routing.goal_routing_service import _single_social_v2_candidate
    from app.domain.agent_run.understanding import UnderstandingCandidateV2
    from copy import deepcopy

    for change in (
        {"output_intent": "report"},
        {"goal_type": "knowledge.question_answer"},
        {"subject_mentions": [{"subject_id": "s1", "label": "private document"}]},
        {"per_goal_constraints": [{"kind": "time", "value_candidate": "latest"}]},
        {"requirement_span": {"start": 1, "end": len(query)}},
    ):
        payload = deepcopy(model.response)
        payload["goal_candidates"][0].update(change)
        assert (
            _single_social_v2_candidate(UnderstandingCandidateV2.model_validate(payload), query)
            is None
        )

    # Turning authorization off must still block the same singleton path.
    service._authorized_scope_enabled = False
    blocked = service.route(packet=_packet(query), envelope=_envelope(query))
    assert blocked.status == "clarify"
    assert blocked.grant is None


def test_v2_candidate_cannot_fall_into_v1_taxonomy_or_authorization() -> None:
    query = "查订单 RD12345678"
    model = _Model(
        {
            "schema_version": "understanding-candidate.v2",
            "workspace_candidate": "business",
            "task_candidate": "lookup",
            "intent_families": ["business_lookup"],
            "goal_candidates": [
                {
                    "candidate_id": "g1",
                    "ordinal": 1,
                    "goal_type": "business.order.lookup",
                    "objective": query,
                    "standalone_query": query,
                    "requirement_span": {"start": 0, "end": len(query)},
                    "output_intent": "answer",
                    "confidence": 0.95,
                }
            ],
            "unmapped_requirements": [],
            "deliverable_spec": {"response_mode": "answer_only"},
            "confidence": 0.95,
        }
    )
    result = _service(model, understanding_version="v2").route(
        packet=_packet(query), envelope=_envelope(query)
    )
    assert result.status == "reject"
    assert result.reason_codes == ("MULTI_GOAL_ROUTE_PLAN_UNAVAILABLE",)
    assert result.goals == ()
    assert result.grant is None
