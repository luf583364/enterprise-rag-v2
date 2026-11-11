from __future__ import annotations

import json
from datetime import UTC, date, datetime
from pathlib import Path

from app.application.execution.entity_execution_filter_compiler import EntityExecutionFilterCompiler
from app.application.data_services.entity_registry_service import (
    EntityDraftChange,
    EntityRegistryService,
)
from app.application.execution.execution_control_context import (
    bind_execution_plan,
    build_execution_control_context,
)
from app.application.query_routing.goal_routing_service import GoalRoutingService
from app.application.knowledge_base.knowledge_scope_registry_provider import (
    StaticScopeRegistryProvider,
)
from app.application.observability.runtime_snapshot_provider import RuntimeSnapshotProvider
from app.application.query_routing.versioned_scope_registry_provider import (
    VersionedEntityScopeRegistryProvider,
)
from app.core.app_config import AppConfig
from app.domain.agent_run.execution_plan import ExecutionNode, ExecutionPlan
from app.domain.agent_run.execution_result import RequestRef, RuntimeRef
from app.domain.agent_run.models import AgentRunEnvelope, ContextPacket
from app.domain.agent_run.registry import AgentRunRegistry
from app.domain.agent_run.understanding import SemanticUnderstanding
from app.domain.context.query_plan import QueryPlan
from app.domain.entity_registry.execution_bindings import (
    EntityExecutionBindingResolver,
)
from app.domain.entity_registry.models import EntityAlias, EntitySourceBinding
from app.domain.query_routing.goal_registry import GoalRegistry
from app.domain.query_routing.hashing import canonical_sha256
from app.domain.query_routing.query_envelope import (
    ActorContext,
    ConversationContext,
    DeliveryPreference,
    QueryEnvelope,
    QueryInput,
    ReplayPolicy,
    RequestContext,
)
from app.domain.query_routing.scope_registry_provider import ScopeRegistryContext
from app.infrastructure.persistence.db import init_db, make_engine, make_session_factory
from app.infrastructure.persistence.sqlite_entity_registry_store import (
    SqliteEntityRegistryStore,
)

_NOW = datetime(2026, 8, 14, 8, 0, tzinfo=UTC)
_ENTITY_ID = "entity-test-resin-a"
_ENTITY_ALIAS = "RESIN-A"
_SOURCE_ID = "analytics-test"
_LOGICAL_FIELD = "catalog.product_family"
_MATCH_VALUE = "FAMILY_A"


class _ApprovedCatalog:
    def is_source_enabled(self, source_id: str) -> bool:
        return source_id == _SOURCE_ID

    def is_logical_field_approved(self, source_id: str, logical_field_ref: str) -> bool:
        return (source_id, logical_field_ref) == (_SOURCE_ID, _LOGICAL_FIELD)


class _BusinessUnderstandingModel:
    def __init__(self, entity_mention: str) -> None:
        self._entity_mention = entity_mention

    def generate(self, _query: str, _memory: list) -> str:
        return json.dumps(
            {
                "workspace_candidate": "business",
                "task_candidate": "test_descriptive_analysis",
                "intent_families": ["descriptive_analysis"],
                "intent_subtypes": [],
                "capability_candidates": ["descriptive_analytics"],
                "entity_mentions": [self._entity_mention],
                "time_expression": "2026年7月",
                "desired_output": "analysis",
                "deliverable_spec": {"response_mode": "inline_analysis"},
                "missing_information": [],
                "confidence": 0.98,
            },
            ensure_ascii=False,
        )


class _ConversationUnderstandingModel:
    def generate(self, _query: str, _memory: list) -> str:
        return json.dumps(
            {
                "workspace_candidate": "general_chat",
                "task_candidate": "social_reply",
                "intent_families": ["general_conversation"],
                "intent_subtypes": [],
                "capability_candidates": [],
                "entity_mentions": [],
                "desired_output": "answer",
                "deliverable_spec": {"response_mode": "answer_only"},
                "missing_information": [],
                "confidence": 0.99,
            }
        )


def test_unregistered_entity_fails_closed_before_scope_grant() -> None:
    store = _store()
    provider = _provider(store)

    result, _envelope_value, _packet_value = _route_current(
        provider,
        entity_mention="RESIN-Z",
    )

    assert result.status == "clarify"
    assert result.missing_requirements == ("entity",)
    assert result.grant is None


def test_draft_only_entity_is_invisible_to_query_routing() -> None:
    store = _store()
    service = _service(store)
    before_draft, before_envelope, _packet_value = _route_current(
        _provider(store),
        entity_mention=_ENTITY_ALIAS,
    )
    service.create_draft(_change(), actor_id="admin-test")
    provider = _provider(store)

    result, after_envelope, _packet_value = _route_current(
        provider,
        entity_mention=_ENTITY_ALIAS,
    )

    assert before_draft.status == "clarify"
    assert result.status == "clarify"
    assert result.missing_requirements == ("entity",)
    assert result.grant is None
    assert service.runtime_state() is None
    assert (
        before_envelope.runtime_snapshot.source_binding_version
        == after_envelope.runtime_snapshot.source_binding_version
    )


def test_published_entity_is_resolved_and_authorized_from_frozen_release() -> None:
    store = _store()
    service = _service(store)
    draft = service.create_draft(_change(), actor_id="admin-test")
    publication = service.publish(
        expected_draft_revisions={draft.entity_id: draft.revision},
        expected_active_release_id=None,
        idempotency_key="publish-test-resin-a",
        actor_id="admin-test",
    )
    provider = _provider(store)

    result, envelope, _packet_value = _route_current(
        provider,
        entity_mention=_ENTITY_ALIAS,
    )

    assert result.status == "proceed"
    assert result.resolved is not None
    assert [entity.entity_id for entity in result.resolved.entity_refs] == [_ENTITY_ID]
    assert result.grant is not None
    assert result.grant.authorized_entity_ids == (_ENTITY_ID,)
    assert result.grant.authorized_source_ids == (_SOURCE_ID,)
    assert result.grant.source_binding_version == envelope.runtime_snapshot.source_binding_version
    assert publication.runtime_pointer.active_release_id == publication.release.release_id


def test_execution_filter_uses_the_same_published_source_binding_version() -> None:
    store = _store()
    service = _service(store)
    draft = service.create_draft(_change(), actor_id="admin-test")
    service.publish(
        expected_draft_revisions={draft.entity_id: draft.revision},
        expected_active_release_id=None,
        idempotency_key="publish-filter-test",
        actor_id="admin-test",
    )
    provider = _provider(store)
    routed, envelope, packet = _route_current(provider, entity_mention=_ENTITY_ALIAS)
    assert routed.grant is not None

    node = ExecutionNode(
        node_id="node-descriptive-analysis",
        tool_name="descriptive_analytics",
        capability_id="descriptive_analytics",
        requirement_ids=["requirement-sales-summary"],
        source_ids=(_SOURCE_ID,),
        entity_refs=(_ENTITY_ID,),
    )
    plan = ExecutionPlan(
        execution_id="execution-entity-filter",
        shape="single",
        nodes=[node],
        dependencies={node.node_id: []},
        approved_capabilities=["descriptive_analytics"],
        required_evidence_ids=["requirement-sales-summary"],
        max_calls=1,
        max_elapsed_ms=1_000,
    )
    runtime = envelope.runtime_snapshot
    bound = bind_execution_plan(
        plan,
        grant=routed.grant,
        request_ref=RequestRef(
            request_id=envelope.request_context.request_id,
            trace_id=envelope.request_context.trace_id,
            agent_run_id=packet.envelope.agent_run_id,
            actor_id=envelope.actor_context.actor_id,
            workspace="business",
            query_envelope_hash=canonical_sha256(envelope),
            context_packet_id=packet.context_packet_id,
            context_packet_revision=1,
        ),
        runtime_ref=RuntimeRef(
            release_id=runtime.release_id,
            runtime_data_profile_id="test",
            runtime_data_profile_version=runtime.data_profile_version,
            capability_registry_version=runtime.capability_registry_version,
            source_binding_version=runtime.source_binding_version,
            policy_snapshot_version="policy-test-v1",
        ),
        route_plan_id="route-plan-entity-filter",
        route_plan_revision=1,
        route_plan_hash="a" * 64,
    )
    control = build_execution_control_context(bound, validated_at=_NOW)
    compiler = EntityExecutionFilterCompiler(
        snapshots=provider,
        resolver=EntityExecutionBindingResolver(fields=_ApprovedCatalog()),
    )

    resolution = compiler.compile_for_invocation(
        control=control,
        node=node,
        source_ids=(_SOURCE_ID,),
        entity_ids=(_ENTITY_ID,),
    )

    assert resolution.source_binding_version == runtime.source_binding_version
    assert [item.model_dump() for item in resolution.filters] == [
        {
            "entity_id": _ENTITY_ID,
            "source_id": _SOURCE_ID,
            "logical_field_ref": _LOGICAL_FIELD,
            "match_value": _MATCH_VALUE,
        }
    ]


def test_scope_denial_stops_before_execution_filtering() -> None:
    store = _store()
    service = _service(store)
    draft = service.create_draft(_change(), actor_id="admin-test")
    service.publish(
        expected_draft_revisions={draft.entity_id: draft.revision},
        expected_active_release_id=None,
        idempotency_key="publish-denied-test",
        actor_id="admin-test",
    )
    provider = _provider(store, registry=_base_registry(authorized=False))

    result, _envelope_value, _packet_value = _route_current(
        provider,
        entity_mention=_ENTITY_ALIAS,
        registry=_base_registry(authorized=False),
    )

    assert result.status == "reject"
    assert result.reason_codes == ("SCOPE_NOT_AVAILABLE",)
    assert result.grant is not None
    assert result.grant.scope_outcome == "denied"
    assert result.grant.authorized_entity_ids == ()


def test_disabled_release_and_rollback_change_only_new_requests() -> None:
    store = _store()
    service = _service(store)
    first_draft = service.create_draft(_change(), actor_id="admin-test")
    first = service.publish(
        expected_draft_revisions={first_draft.entity_id: first_draft.revision},
        expected_active_release_id=None,
        idempotency_key="publish-enabled-test",
        actor_id="admin-test",
    )
    provider = _provider(store)
    before_disable, _envelope_value, _packet_value = _route_current(
        provider,
        entity_mention=_ENTITY_ALIAS,
    )
    disabled_draft = service.update_draft(
        _change(enabled=False),
        expected_revision=first_draft.revision,
        actor_id="admin-test",
    )
    second = service.publish(
        expected_draft_revisions={disabled_draft.entity_id: disabled_draft.revision},
        expected_active_release_id=first.release.release_id,
        idempotency_key="publish-disabled-test",
        actor_id="admin-test",
    )
    after_disable, _envelope_value, _packet_value = _route_current(
        provider,
        entity_mention=_ENTITY_ALIAS,
    )

    pointer = service.activate_release(
        release_id=first.release.release_id,
        expected_active_release_id=second.release.release_id,
        actor_id="admin-test",
        reason="Batch 9 test rollback",
    )
    after_rollback, _envelope_value, _packet_value = _route_current(
        provider,
        entity_mention=_ENTITY_ALIAS,
    )

    assert before_disable.status == "proceed"
    assert after_disable.status == "clarify"
    assert after_disable.grant is None
    assert after_rollback.status == "proceed"
    assert pointer.active_release_id == first.release.release_id
    assert service.get_release(first.release.release_id) == first.release


def test_unpublished_grade_like_identifier_is_not_invented_as_an_entity() -> None:
    store = _store()
    service = _service(store)
    draft = service.create_draft(
        _change(canonical_name="PX", alias="PX", match_value="FAMILY_PX"),
        actor_id="admin-test",
    )
    service.publish(
        expected_draft_revisions={draft.entity_id: draft.revision},
        expected_active_release_id=None,
        idempotency_key="publish-grade-guard",
        actor_id="admin-test",
    )
    provider = _provider(store)

    result, _envelope_value, _packet_value = _route_current(
        provider,
        entity_mention="PXH G40",
    )

    assert result.status == "clarify"
    assert result.missing_requirements == ("entity",)
    assert result.resolved is not None
    assert result.resolved.entity_refs == []
    assert result.grant is None


def test_published_registry_does_not_change_direct_answer_routing() -> None:
    store = _store()
    service = _service(store)
    draft = service.create_draft(_change(), actor_id="admin-test")
    service.publish(
        expected_draft_revisions={draft.entity_id: draft.revision},
        expected_active_release_id=None,
        idempotency_key="publish-direct-answer-guard",
        actor_id="admin-test",
    )
    provider = _provider(store)
    base = _base_registry()
    query = "你好"
    context = ScopeRegistryContext(
        actor_id="actor-test",
        role="analyst",
        workspace_preference="business",
    )
    runtime = RuntimeSnapshotProvider(
        release_id="runtime-release-test",
        app_config=AppConfig(analytics={"source_profile": "test"}),
        registry=base,
        registry_provider=provider,
    ).freeze(context)
    config_dir = Path(__file__).resolve().parents[2] / "config"
    result = GoalRoutingService(
        goal_registry=GoalRegistry.from_yaml(config_dir / "goal_registry.example.yaml"),
        agent_registry=base,
        semantic_understanding=SemanticUnderstanding(_ConversationUnderstandingModel()),
        reference_date=date(2026, 8, 14),
        goal_routing_enabled=True,
        authorized_scope_enabled=True,
        clock=lambda: _NOW,
        grant_id_factory=lambda: "grant-direct-answer-e2e",
        scope_registry_provider=provider,
    ).route(packet=_packet(query), envelope=_envelope(query, runtime))

    assert result.status == "proceed"
    assert result.handling_action == "direct_answer_no_tools"
    assert result.reason_codes == ("DIRECT_ANSWER_NO_TOOLS",)
    assert result.grant is not None
    assert result.grant.authorized_source_ids == ()
    assert result.grant.authorized_entity_ids == ()
    assert result.grant.source_binding_version == runtime.source_binding_version


def test_feature_off_uses_legacy_registry_without_deleting_published_state() -> None:
    store = _store()
    service = _service(store)
    draft = service.create_draft(_change(), actor_id="admin-test")
    publication = service.publish(
        expected_draft_revisions={draft.entity_id: draft.revision},
        expected_active_release_id=None,
        idempotency_key="publish-feature-rollback",
        actor_id="admin-test",
    )

    enabled_result, _envelope_value, _packet_value = _route_current(
        _provider(store, enabled=True),
        entity_mention=_ENTITY_ALIAS,
    )
    disabled_result, _envelope_value, _packet_value = _route_current(
        _provider(store, enabled=False),
        entity_mention=_ENTITY_ALIAS,
    )
    restored_result, _envelope_value, _packet_value = _route_current(
        _provider(store, enabled=True),
        entity_mention=_ENTITY_ALIAS,
    )

    assert enabled_result.status == "proceed"
    assert disabled_result.status == "clarify"
    assert disabled_result.grant is None
    assert restored_result.status == "proceed"
    assert service.runtime_state() is not None
    assert service.runtime_state().active_release_id == publication.release.release_id
    assert service.get_release(publication.release.release_id) == publication.release


def _store() -> SqliteEntityRegistryStore:
    engine = make_engine("sqlite:///:memory:")
    init_db(engine)
    return SqliteEntityRegistryStore(make_session_factory(engine))


def _service(store: SqliteEntityRegistryStore) -> EntityRegistryService:
    catalog = _ApprovedCatalog()
    return EntityRegistryService(
        store=store,
        sources=catalog,
        fields=catalog,
        clock=lambda: _NOW,
    )


def _provider(
    store: SqliteEntityRegistryStore,
    *,
    registry: AgentRunRegistry | None = None,
    enabled: bool = True,
) -> VersionedEntityScopeRegistryProvider:
    return VersionedEntityScopeRegistryProvider(
        base_provider=StaticScopeRegistryProvider(registry or _base_registry()),
        entity_store=store,
        enabled=enabled,
    )


def _change(
    *,
    enabled: bool = True,
    canonical_name: str = "Test resin A",
    alias: str = _ENTITY_ALIAS,
    match_value: str = _MATCH_VALUE,
) -> EntityDraftChange:
    return EntityDraftChange(
        entity_id=_ENTITY_ID,
        canonical_name=canonical_name,
        entity_type="test_product_family",
        aliases=(EntityAlias(value=alias),),
        source_bindings=(
            EntitySourceBinding(
                source_id=_SOURCE_ID,
                logical_field_ref=_LOGICAL_FIELD,
                match_value=match_value,
            ),
        ),
        enabled=enabled,
    )


def _base_registry(*, authorized: bool = True) -> AgentRunRegistry:
    return AgentRunRegistry.model_validate(
        {
            "roles": {
                "analyst": {
                    "capabilities": ["descriptive_analytics"],
                    "data_policy": {},
                    "row_policy_refs": ["row-policy:test"] if authorized else [],
                    "field_policy_refs": ["field-policy:test"] if authorized else [],
                }
            },
            "sources": [
                {
                    "source_id": _SOURCE_ID,
                    "source_type": "analytics",
                    "status": "enabled",
                }
            ],
            "entities": [],
        }
    )


def _route_current(
    provider: VersionedEntityScopeRegistryProvider,
    *,
    entity_mention: str,
    registry: AgentRunRegistry | None = None,
):
    base = registry or _base_registry()
    # This suite verifies versioned entity resolution, not an LF metric.  The
    # former placeholder "销量" is now intentionally rejected by the frozen
    # Sales & Logistics V1 selector, so keep the fixture metric-neutral.
    query = f"2026年7月 {entity_mention} 经营分析"
    context = ScopeRegistryContext(
        actor_id="actor-test",
        role="analyst",
        workspace_preference="business",
    )
    runtime = RuntimeSnapshotProvider(
        release_id="runtime-release-test",
        app_config=AppConfig(analytics={"source_profile": "test"}),
        registry=base,
        registry_provider=provider,
    ).freeze(context)
    envelope = _envelope(query, runtime)
    packet = _packet(query)
    config_dir = Path(__file__).resolve().parents[2] / "config"
    router = GoalRoutingService(
        goal_registry=GoalRegistry.from_yaml(config_dir / "goal_registry.example.yaml"),
        agent_registry=base,
        semantic_understanding=SemanticUnderstanding(_BusinessUnderstandingModel(entity_mention)),
        reference_date=date(2026, 8, 14),
        goal_routing_enabled=True,
        authorized_scope_enabled=True,
        clock=lambda: _NOW,
        grant_id_factory=lambda: "grant-entity-e2e",
        scope_registry_provider=provider,
    )
    return router.route(packet=packet, envelope=envelope), envelope, packet


def _packet(query: str) -> ContextPacket:
    return ContextPacket(
        context_packet_id="packet-entity-e2e",
        envelope=AgentRunEnvelope(
            agent_run_id="run-entity-e2e",
            request_id="request-entity-e2e",
            session_id="session-entity-e2e",
            workspace_mode="business",
            raw_query=query,
            release_id="runtime-release-test",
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


def _envelope(query: str, runtime) -> QueryEnvelope:
    return QueryEnvelope(
        request_context=RequestContext(
            request_id="request-entity-e2e",
            trace_id="request-entity-e2e",
            root_span_id="root-entity-e2e",
            received_at=_NOW,
        ),
        actor_context=ActorContext(
            actor_id="actor-test",
            role="analyst",
            auth_session_id="auth-entity-e2e",
            identity_version="identity-test-v1",
        ),
        conversation_context=ConversationContext(
            conversation_session_id="session-entity-e2e",
            message_store_revision=1,
        ),
        query_input=QueryInput(
            raw_query=query,
            locale="zh-CN",
            timezone="Asia/Shanghai",
        ),
        workspace_preference="business",
        delivery_preference=DeliveryPreference(mode="analysis", stream=True),
        runtime_snapshot=runtime,
        replay_policy=ReplayPolicy(
            trace_detail_level="standard",
            restricted_snapshot_enabled=False,
        ),
    )
