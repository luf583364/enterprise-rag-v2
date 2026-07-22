import json
from datetime import UTC, date, datetime
from pathlib import Path

from app.application.goal_routing_service import GoalRoutingService
from app.domain.agent_run.models import AgentRunEnvelope, ContextPacket
from app.domain.agent_run.registry import AgentRunRegistry
from app.domain.agent_run.understanding import SemanticUnderstanding
from app.domain.context.query_plan import QueryPlan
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
    QueryInput,
    ReplayPolicy,
    RequestContext,
    RequestedResources,
    RuntimeSnapshot,
)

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


def _registries(
    agent_registry_name: str = "agent_run_registry.example.yaml",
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
        query_input=QueryInput(raw_query=query, locale="zh-CN", timezone="Asia/Shanghai"),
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
    agent_registry_name: str = "agent_run_registry.example.yaml",
):
    goal_registry, agent_registry = _registries(agent_registry_name)
    return GoalRoutingService(
        goal_registry=goal_registry,
        agent_registry=agent_registry,
        semantic_understanding=SemanticUnderstanding(model),
        reference_date=date(2026, 7, 20),
        goal_routing_enabled=goal_enabled,
        authorized_scope_enabled=scope_enabled,
        clock=lambda: NOW,
        grant_id_factory=lambda: "grant-qr08",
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
        "deliverable_spec": {
            "response_mode": "analysis_and_report",
            "report_mode": "auto",
        },
        "missing_information": [],
        "confidence": 0.94,
    }


def test_non_fixed_natural_language_produces_governed_composite_goals() -> None:
    query = "别只给数字，麻烦把二零二零年的销售情况理一理，再整理成报告"
    model = _Model(_composite_response())

    result = _service(model).route(packet=_packet(query), envelope=_envelope(query))

    assert result.status == "proceed"
    assert [goal.goal_type for goal in result.goals] == [
        "business.descriptive_analysis",
        "delivery.report_request",
    ]
    assert result.goals[1].depends_on_goal_ids == (result.goals[0].goal_id,)
    assert result.grant is not None
    assert result.grant.scope_outcome == "full"
    assert result.scope_intent is not None
    assert result.scope_intent.derivation == "deterministic_slot"


def test_service_consumes_top_level_effective_query_without_second_memory_read() -> None:
    raw = "那2020年呢"
    effective = "分析日本东丽2020年的销售额"
    model = _Model(_composite_response())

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
    model = _Model(_composite_response())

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


def test_model_failure_or_low_confidence_never_uses_legacy_router_for_knowledge() -> None:
    for response in (TimeoutError("timeout"), "not-json", {**_composite_response(), "confidence": 0.2}):
        model = _Model(response)
        query = "请介绍公司的安全管理制度"

        result = _service(model).route(packet=_packet(query), envelope=_envelope(query))

        assert result.status == "clarify"
        assert result.goals == ()
        assert result.grant is None
        assert result.reason_codes == ("SEMANTIC_CANDIDATE_UNAVAILABLE",)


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


def test_auto_without_selected_resources_preserves_semantic_business_candidate() -> None:
    query = "分析2020年销售情况并生成报告"

    result = _service(_Model(_composite_response())).route(
        packet=_packet(query),
        envelope=_envelope(query, workspace_preference="auto"),
    )

    assert result.status == "proceed"
    assert [goal.goal_type for goal in result.goals] == [
        "business.descriptive_analysis",
        "delivery.report_request",
    ]


def test_model_failure_keeps_unregistered_knowledge_scope_denied() -> None:
    model = _Model(TimeoutError("timeout"))
    query = "请介绍一下未授权知识"

    result = _service(model, agent_registry_name="agent_run_registry.smoke.yaml").route(
        packet=_packet(query, workspace_mode="knowledge"),
        envelope=_envelope(
            query,
            workspace_preference="knowledge",
            requested_resources=RequestedResources(
                knowledge_base_ids=("customer-private-kb",)
            ),
        ),
    )

    assert result.status == "reject"
    assert result.grant is not None
    assert result.grant.scope_outcome == "denied"
    assert result.grant.knowledge_base_ids == ()
    assert result.reason_codes == ("SCOPE_NOT_AVAILABLE",)


def test_deterministic_business_identifier_outranks_explicit_knowledge_scope() -> None:
    model = _Model(TimeoutError("timeout"))
    query = "请查询订单 RD12345678"

    result = _service(model).route(
        packet=_packet(query, workspace_mode="knowledge"),
        envelope=_envelope(
            query,
            workspace_preference="knowledge",
            requested_resources=RequestedResources(knowledge_base_ids=("kb_default",)),
        ),
    )

    assert result.status == "proceed"
    assert [goal.goal_type for goal in result.goals] == ["business.order.lookup"]


def test_full_authorization_denial_returns_safe_reject() -> None:
    model = _Model(_composite_response())
    query = "生成2020年销售分析报告"

    result = _service(model).route(
        packet=_packet(query),
        envelope=_envelope(query, role="unknown-role"),
    )

    assert result.status == "reject"
    assert result.grant is not None
    assert result.grant.denied_reason_codes == ("SCOPE_NOT_AVAILABLE",)
    assert result.reason_codes == ("SCOPE_NOT_AVAILABLE",)


def test_ordinary_trace_contains_only_safe_candidate_slot_and_scope_projections() -> None:
    query = "请分析2020年的销售情况并生成报告"
    sink = _Sink()
    lineage = TraceLineageRecorder(sink, request_id="req-1")

    result = _service(_Model(_composite_response())).route(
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
    assert all(set(span.attributes) <= {"schema", "version", "hash", "ref", "count", "reason"} for span in sink.spans)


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
