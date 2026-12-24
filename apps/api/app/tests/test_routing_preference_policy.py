from datetime import UTC, datetime

from app.domain.agent_run.models import AgentRunEnvelope, ContextPacket
from app.domain.context.query_plan import QueryPlan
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
from app.domain.query_routing.routing_preference import SelectionAwareRoutingPolicy

NOW = datetime(2026, 7, 21, tzinfo=UTC)


def _packet(query: str) -> ContextPacket:
    return ContextPacket(
        context_packet_id="context-1",
        envelope=AgentRunEnvelope(
            agent_run_id="run-1",
            request_id="req-1",
            session_id="session-1",
            workspace_mode="knowledge",
            raw_query=query,
            release_id="release-1",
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


def _envelope(
    query: str,
    *,
    workspace: str,
    resources: RequestedResources | None = None,
) -> QueryEnvelope:
    return QueryEnvelope(
        request_context=RequestContext(
            request_id="req-1",
            trace_id="req-1",
            root_span_id="root-1",
            received_at=NOW,
        ),
        actor_context=ActorContext(
            actor_id="user-1",
            role="analyst",
            auth_session_id="auth-1",
            identity_version="identity-v1",
        ),
        conversation_context=ConversationContext(
            conversation_session_id="session-1",
            message_store_revision=1,
        ),
        query_input=QueryInput(
            raw_query=query,
            locale="zh-CN",
            timezone="Asia/Shanghai",
        ),
        workspace_preference=workspace,
        requested_resources=resources or RequestedResources(),
        delivery_preference=DeliveryPreference(mode="answer", stream=True),
        runtime_snapshot=RuntimeSnapshot(
            release_id="release-1",
            configuration_version="config-v1",
            capability_registry_version="cap-v1",
            standard_business_model_version="business-v1",
            data_profile_version="profile-v1",
            source_binding_version="binding-v1",
        ),
        replay_policy=ReplayPolicy(
            trace_detail_level="standard",
            restricted_snapshot_enabled=False,
        ),
    )


def test_numeric_calendar_after_chinese_text_is_not_an_implicit_product_grade() -> None:
    from app.domain.db.slots import extract_brand_identifiers, extract_slots

    for calendar in ("2025-04", "2024/9", "2023.11", "2026-01-04", "2025年4月"):
        query = f"汇总{calendar}的订单金额"
        assert extract_slots(query).brand_number is None
        assert not extract_brand_identifiers(query)
        decision = SelectionAwareRoutingPolicy().decide(
            packet=_packet(query), envelope=_envelope(query, workspace="auto")
        )
        assert decision.constraint == "semantic" and not decision.business_identifier


def test_calendar_does_not_hide_an_independent_brand_or_protected_number() -> None:
    from app.domain.db.slots import extract_brand_identifiers

    for identifier in ("GQ3522", "PP2025", "树脂882", "RD3601803140042", "EP3601803140042"):
        query = f"请查2025-04的订单，{identifier}"
        decision = SelectionAwareRoutingPolicy().decide(
            packet=_packet(query), envelope=_envelope(query, workspace="auto")
        )
        assert decision.constraint == "business_identifier"
        assert decision.business_identifier == identifier
        if not identifier.startswith(("RD", "EP")):
            assert extract_brand_identifiers(query) == (identifier,)

    assert extract_brand_identifiers("查型号树脂2025-04的订单") == ("树脂2025",)


def test_explicit_knowledge_treats_product_grade_as_document_subject() -> None:
    query = "聚丙烯腈基碳纤维GQ3522的性能指标"

    decision = SelectionAwareRoutingPolicy().decide(
        packet=_packet(query),
        envelope=_envelope(
            query,
            workspace="knowledge",
            resources=RequestedResources(knowledge_base_ids=("pdf",)),
        ),
    )

    assert decision.constraint == "knowledge"
    assert decision.business_identifier is None


def test_protected_order_identifier_still_escapes_manual_knowledge_scope() -> None:
    query = "查询订单RD3601803140042"

    decision = SelectionAwareRoutingPolicy().decide(
        packet=_packet(query),
        envelope=_envelope(
            query,
            workspace="knowledge",
            resources=RequestedResources(knowledge_base_ids=("pdf",)),
        ),
    )

    assert decision.constraint == "business_identifier"
    assert decision.business_identifier == "RD3601803140042"


def test_brand_identifier_honors_explicit_knowledge_workspace() -> None:
    query = "查询牌号 Y40 的订单记录"

    decision = SelectionAwareRoutingPolicy().decide(
        packet=_packet(query),
        envelope=_envelope(
            query,
            workspace="knowledge",
            resources=RequestedResources(selection_mode="all_authorized"),
        ),
    )

    assert decision.constraint == "knowledge"
    assert decision.business_identifier is None


def test_brand_identifier_remains_protected_in_automatic_workspace() -> None:
    query = "查询牌号 Y40 的订单记录"

    decision = SelectionAwareRoutingPolicy().decide(
        packet=_packet(query),
        envelope=_envelope(query, workspace="auto"),
    )

    assert decision.constraint == "business_identifier"
    assert decision.business_identifier == "Y40"


def test_auto_without_selected_resource_keeps_semantic_strategy_replaceable() -> None:
    query = "我国碳纤维主要生产厂商技术路线分析"

    decision = SelectionAwareRoutingPolicy().decide(
        packet=_packet(query),
        envelope=_envelope(query, workspace="auto"),
    )

    assert decision.constraint == "semantic"


def test_auto_introduction_uses_governed_knowledge_route() -> None:
    query = "介绍一下东华能源"

    decision = SelectionAwareRoutingPolicy().decide(
        packet=_packet(query),
        envelope=_envelope(
            query,
            workspace="auto",
            resources=RequestedResources(selection_mode="all_authorized"),
        ),
    )

    assert decision.constraint == "knowledge"
    assert decision.reason_code == "INTRODUCTION_KNOWLEDGE_QUERY"


def test_auto_with_selected_document_honors_explicit_resource_scope() -> None:
    query = "总结这个文件"

    decision = SelectionAwareRoutingPolicy().decide(
        packet=_packet(query),
        envelope=_envelope(
            query,
            workspace="auto",
            resources=RequestedResources(document_ids=("document-1",)),
        ),
    )

    assert decision.constraint == "knowledge"
