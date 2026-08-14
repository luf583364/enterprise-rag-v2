from __future__ import annotations

import json
from datetime import UTC, date, datetime
from pathlib import Path

import pytest

from app.application.goal_routing_service import GoalRoutingService
from app.application.knowledge_scope_registry_provider import (
    ActiveKnowledgeScopeRegistryProvider,
    StaticScopeRegistryProvider,
)
from app.application.runtime_snapshot_provider import RuntimeSnapshotProvider
from app.application.versioned_scope_registry_provider import (
    VersionedEntityScopeRegistryProvider,
    VersionedScopeRegistryUnavailable,
)
from app.core.app_config import AppConfig
from app.domain.agent_run.models import AgentRunEnvelope, ContextPacket
from app.domain.agent_run.registry import AgentRunRegistry
from app.domain.agent_run.understanding import SemanticUnderstanding
from app.domain.context.query_plan import QueryPlan
from app.domain.entity_registry.models import (
    EntityAlias,
    EntityDraft,
    EntityRegistrySnapshot,
    EntitySourceBinding,
)
from app.domain.knowledge_base.registry import InMemoryKnowledgeRegistry
from app.domain.query_routing.scope_registry_provider import ScopeRegistryContext
from app.domain.query_routing.goal_registry import GoalRegistry
from app.domain.query_routing.query_envelope import (
    ActorContext,
    ConversationContext,
    DeliveryPreference,
    QueryEnvelope,
    QueryInput,
    ReplayPolicy,
    RequestContext,
)
from app.infrastructure.persistence.db import init_db, make_engine, make_session_factory
from app.infrastructure.persistence.sqlite_entity_registry_store import (
    SqliteEntityRegistryStore,
    StoredEntityRegistryRelease,
)

_NOW = datetime(2026, 8, 13, 8, 0, tzinfo=UTC)


class _Model:
    def __init__(self, entity_mention: str = "PP") -> None:
        self._entity_mention = entity_mention

    def generate(self, _query: str, _memory: list) -> str:
        return json.dumps(
            {
                "workspace_candidate": "business",
                "task_candidate": "sales_analysis",
                "intent_families": ["descriptive_analysis"],
                "intent_subtypes": [],
                "capability_candidates": ["descriptive_analytics"],
                "entity_mentions": [self._entity_mention],
                "time_expression": "2020年",
                "desired_output": "analysis",
                "deliverable_spec": {"response_mode": "inline_analysis"},
                "missing_information": [],
                "confidence": 0.95,
            }
        )


def test_disabled_or_unpublished_registry_preserves_base_yaml_entities() -> None:
    store = _store()
    base = _base_registry()

    disabled = VersionedEntityScopeRegistryProvider(
        base_provider=StaticScopeRegistryProvider(base),
        entity_store=store,
        enabled=False,
    )
    unpublished = VersionedEntityScopeRegistryProvider(
        base_provider=StaticScopeRegistryProvider(base),
        entity_store=store,
        enabled=True,
    )

    assert disabled.snapshot().entities == base.entities
    assert unpublished.snapshot().entities == base.entities


def test_published_release_overlays_only_entities_and_historical_version_is_restorable() -> None:
    store = _store()
    provider = _provider(store)
    first = _publish(
        store, release_id="release-1", version=1, entities=(_entity("product_pp", "PP"),)
    )
    first_registry = provider.snapshot()
    first_version = provider.source_binding_version(first_registry)

    _publish(
        store,
        release_id="release-2",
        version=2,
        entities=(_entity("product_pe", "PE"),),
        expected_active_release_id=first.release_id,
    )
    second_registry = provider.snapshot()

    assert [entity.entity_id for entity in first_registry.entities] == ["product_pp"]
    assert [entity.entity_id for entity in second_registry.entities] == ["product_pe"]
    restored = provider.snapshot_for_source_binding_version(first_version)
    assert [entity.entity_id for entity in restored.entities] == ["product_pp"]
    with pytest.raises(VersionedScopeRegistryUnavailable):
        provider.snapshot_for_source_binding_version("source-binding.sha256:" + "0" * 64)


def test_runtime_snapshot_and_goal_routing_share_one_published_entity_version() -> None:
    store = _store()
    provider = _provider(store)
    _publish(store, release_id="release-1", version=1, entities=(_entity("product_pp", "PP"),))
    runtime = RuntimeSnapshotProvider(
        release_id="release-runtime",
        app_config=AppConfig(analytics={"source_profile": "test"}),
        registry=_base_registry(),
        registry_provider=provider,
    ).freeze()
    router = _router(provider)

    result = router.route(
        packet=_packet("2020年 PP 销量"),
        envelope=_envelope("2020年 PP 销量", runtime),
    )

    assert result.status == "proceed", (result.reason_codes, result.missing_requirements)
    assert result.resolved is not None
    assert [item.entity_id for item in result.resolved.entity_refs] == ["product_pp"]
    assert result.grant is not None
    assert result.grant.source_binding_version == runtime.source_binding_version
    assert result.grant.authorized_entity_ids == ("product_pp",)


def test_request_pinned_before_a_new_release_keeps_the_original_entity_snapshot() -> None:
    store = _store()
    provider = _provider(store)
    first = _publish(
        store, release_id="release-1", version=1, entities=(_entity("product_pp", "PP"),)
    )
    runtime = RuntimeSnapshotProvider(
        release_id="release-runtime",
        app_config=AppConfig(analytics={"source_profile": "test"}),
        registry=_base_registry(),
        registry_provider=provider,
    ).freeze()
    _publish(
        store,
        release_id="release-2",
        version=2,
        entities=(_entity("product_pe", "PE"),),
        expected_active_release_id=first.release_id,
    )

    result = _router(provider).route(
        packet=_packet("2020年 PP 销量"),
        envelope=_envelope("2020年 PP 销量", runtime),
    )

    assert result.status == "proceed"
    assert result.resolved is not None
    assert [item.entity_id for item in result.resolved.entity_refs] == ["product_pp"]
    assert result.grant is not None
    assert result.grant.authorized_entity_ids == ("product_pp",)


def test_unrestorable_source_binding_version_fails_closed_before_scope_grant() -> None:
    store = _store()
    provider = _provider(store)
    _publish(store, release_id="release-1", version=1, entities=(_entity("product_pp", "PP"),))
    runtime = (
        RuntimeSnapshotProvider(
            release_id="release-runtime",
            app_config=AppConfig(analytics={"source_profile": "test"}),
            registry=_base_registry(),
            registry_provider=provider,
        )
        .freeze()
        .model_copy(update={"source_binding_version": "source-binding.sha256:" + "0" * 64})
    )

    result = _router(provider).route(
        packet=_packet("2020年 PP 销量"),
        envelope=_envelope("2020年 PP 销量", runtime),
    )

    assert result.status == "clarify"
    assert result.reason_codes == ("SOURCE_BINDING_VERSION_UNAVAILABLE",)
    assert result.grant is None


def test_published_matcher_does_not_capture_pp_inside_pph_identifier() -> None:
    store = _store()
    provider = _provider(store)
    _publish(store, release_id="release-1", version=1, entities=(_entity("product_pp", "PP"),))
    runtime = RuntimeSnapshotProvider(
        release_id="release-runtime",
        app_config=AppConfig(analytics={"source_profile": "test"}),
        registry=_base_registry(),
        registry_provider=provider,
    ).freeze()

    result = _router(provider, entity_mention="PPH Y40").route(
        packet=_packet("2020年 PPH Y40 销量"),
        envelope=_envelope("2020年 PPH Y40 销量", runtime),
    )

    assert result.resolved is not None
    assert result.resolved.entity_refs == []


def test_dynamic_knowledge_change_keeps_request_pinned_snapshot_from_cache() -> None:
    store = _store()
    knowledge = InMemoryKnowledgeRegistry()
    knowledge.create("kb-before", "Before")
    context = _scope_context()
    provider = _dynamic_provider(store, knowledge=knowledge)

    frozen = provider.snapshot(context)
    frozen_version = provider.source_binding_version(frozen)
    knowledge.create("kb-after", "After")

    current = provider.snapshot(context)
    restored = provider.snapshot_for_source_binding_version(frozen_version, context)

    assert _knowledge_ids(current) == {"kb-before", "kb-after"}
    assert _knowledge_ids(restored) == {"kb-before"}


def test_dynamic_knowledge_change_fails_closed_after_cache_eviction() -> None:
    store = _store()
    knowledge = InMemoryKnowledgeRegistry()
    knowledge.create("kb-before", "Before")
    context = _scope_context()
    provider = _dynamic_provider(store, knowledge=knowledge, snapshot_cache_size=1)
    frozen_version = provider.source_binding_version(provider.snapshot(context))
    knowledge.create("kb-after", "After")
    provider.snapshot(context)

    with pytest.raises(VersionedScopeRegistryUnavailable):
        provider.snapshot_for_source_binding_version(frozen_version, context)


def test_dynamic_knowledge_change_fails_closed_after_provider_restart() -> None:
    store = _store()
    knowledge = InMemoryKnowledgeRegistry()
    knowledge.create("kb-before", "Before")
    context = _scope_context()
    original = _dynamic_provider(store, knowledge=knowledge)
    frozen_version = original.source_binding_version(original.snapshot(context))
    knowledge.create("kb-after", "After")
    restarted = _dynamic_provider(store, knowledge=knowledge)

    with pytest.raises(VersionedScopeRegistryUnavailable):
        restarted.snapshot_for_source_binding_version(frozen_version, context)


def test_request_pinned_cache_isolated_by_actor_and_role_context() -> None:
    store = _store()
    knowledge = InMemoryKnowledgeRegistry()
    knowledge.create("kb-private", "Private", owner_actor_id="actor-1")
    provider = _dynamic_provider(store, knowledge=knowledge)
    owner_context = _scope_context()
    owner = provider.snapshot(owner_context)
    owner_version = provider.source_binding_version(owner)
    other_context = ScopeRegistryContext(
        actor_id="actor-2",
        role="analyst",
        workspace_preference="hybrid",
    )

    with pytest.raises(VersionedScopeRegistryUnavailable):
        provider.snapshot_for_source_binding_version(owner_version, other_context)


def test_cached_registry_is_not_mutable_by_a_caller() -> None:
    store = _store()
    provider = _provider(store)
    _publish(store, release_id="release-1", version=1, entities=(_entity("product_pp", "PP"),))
    first = provider.snapshot()
    frozen_version = provider.source_binding_version(first)
    first.entities.clear()

    restored = provider.snapshot_for_source_binding_version(frozen_version)

    assert [entity.entity_id for entity in restored.entities] == ["product_pp"]


def test_entity_content_and_complete_runtime_versions_change_independently() -> None:
    store = _store()
    knowledge = InMemoryKnowledgeRegistry()
    context = _scope_context()
    provider = _dynamic_provider(store, knowledge=knowledge)
    release = _publish(
        store,
        release_id="release-1",
        version=1,
        entities=(_entity("product_pp", "PP"),),
    )
    before = provider.snapshot(context)
    before_runtime_version = provider.source_binding_version(before)
    knowledge.create("kb-new", "New")
    after = provider.snapshot(context)

    assert (
        release.entity_content_version
        == store.get_release(release.release_id).entity_content_version
    )
    assert provider.source_binding_version(after) != before_runtime_version


def test_execution_binding_snapshot_preserves_logical_fields_and_match_values() -> None:
    store = _store()
    provider = _provider(store)
    _publish(
        store,
        release_id="release-1",
        version=1,
        entities=(_entity("product_pp", "PP"),),
    )
    registry = provider.snapshot()
    version = provider.source_binding_version(registry)

    first = provider.entity_binding_snapshot_for_source_binding_version(version)
    first.registry.entities[0].source_bindings[0].model_copy()
    second = provider.entity_binding_snapshot_for_source_binding_version(version)

    binding = second.registry.entities[0].source_bindings[0]
    assert binding.source_id == "sales"
    assert binding.logical_field_ref == "sales.product_code"
    assert binding.match_value == "PP"


def _store() -> SqliteEntityRegistryStore:
    engine = make_engine("sqlite:///:memory:")
    init_db(engine)
    return SqliteEntityRegistryStore(make_session_factory(engine))


def _provider(store: SqliteEntityRegistryStore) -> VersionedEntityScopeRegistryProvider:
    return VersionedEntityScopeRegistryProvider(
        base_provider=StaticScopeRegistryProvider(_base_registry()),
        entity_store=store,
        enabled=True,
    )


def _dynamic_provider(
    store: SqliteEntityRegistryStore,
    *,
    knowledge: InMemoryKnowledgeRegistry,
    snapshot_cache_size: int = 256,
) -> VersionedEntityScopeRegistryProvider:
    return VersionedEntityScopeRegistryProvider(
        base_provider=ActiveKnowledgeScopeRegistryProvider(
            base_registry=_base_registry_with_knowledge(),
            knowledge_registry=knowledge,
        ),
        entity_store=store,
        enabled=True,
        snapshot_cache_size=snapshot_cache_size,
    )


def _scope_context() -> ScopeRegistryContext:
    return ScopeRegistryContext(
        actor_id="actor-1",
        role="analyst",
        workspace_preference="hybrid",
    )


def _router(
    provider: VersionedEntityScopeRegistryProvider,
    *,
    entity_mention: str = "PP",
) -> GoalRoutingService:
    config_dir = Path(__file__).resolve().parents[2] / "config"
    return GoalRoutingService(
        goal_registry=GoalRegistry.from_yaml(config_dir / "goal_registry.example.yaml"),
        agent_registry=_base_registry(),
        semantic_understanding=SemanticUnderstanding(_Model(entity_mention)),
        reference_date=date(2026, 8, 13),
        goal_routing_enabled=True,
        authorized_scope_enabled=True,
        clock=lambda: _NOW,
        grant_id_factory=lambda: "grant-versioned-1",
        scope_registry_provider=provider,
    )


def _base_registry() -> AgentRunRegistry:
    return AgentRunRegistry.model_validate(
        {
            "roles": {
                "analyst": {
                    "capabilities": ["descriptive_analytics"],
                    "data_policy": {},
                    "row_policy_refs": ["row-policy:test"],
                    "field_policy_refs": ["field-policy:test"],
                }
            },
            "sources": [{"source_id": "sales", "source_type": "analytics", "status": "enabled"}],
            "entities": [],
        }
    )


def _base_registry_with_knowledge() -> AgentRunRegistry:
    payload = _base_registry().model_dump(mode="json")
    payload["sources"].append(
        {"source_id": "knowledge", "source_type": "knowledge", "status": "enabled"}
    )
    return AgentRunRegistry.model_validate(payload)


def _knowledge_ids(registry: AgentRunRegistry) -> set[str]:
    return {
        kb_id
        for source in registry.sources
        if source.source_type == "knowledge"
        for kb_id in source.knowledge_base_ids
    }


def _entity(entity_id: str, alias: str) -> EntityDraft:
    return EntityDraft(
        entity_id=entity_id,
        revision=1,
        canonical_name=alias,
        entity_type="product",
        aliases=(EntityAlias(value=alias),),
        source_bindings=(
            EntitySourceBinding(
                source_id="sales",
                logical_field_ref="sales.product_code",
                match_value=alias,
            ),
        ),
        enabled=True,
        created_at=_NOW.isoformat(),
        updated_at=_NOW.isoformat(),
    )


def _publish(
    store: SqliteEntityRegistryStore,
    *,
    release_id: str,
    version: int,
    entities: tuple[EntityDraft, ...],
    expected_active_release_id: str | None = None,
) -> StoredEntityRegistryRelease:
    snapshot = EntityRegistrySnapshot(entities=entities)
    release = StoredEntityRegistryRelease(
        release_id=release_id,
        release_version=version,
        content_sha256=f"{version:064x}",
        entity_content_version=f"entity-registry-v{version}",
        snapshot_json=snapshot.model_dump(mode="json"),
        idempotency_key=f"publish-{release_id}",
        published_at=_NOW.isoformat(),
        published_by="admin-test",
        change_summary="test",
    )
    stored, _pointer = store.publish_and_activate(
        release=release,
        expected_draft_revisions={},
        expected_active_release_id=expected_active_release_id,
    )
    return stored


def _packet(query: str) -> ContextPacket:
    return ContextPacket(
        context_packet_id="packet-1",
        envelope=AgentRunEnvelope(
            agent_run_id="run-1",
            request_id="request-1",
            session_id="session-1",
            workspace_mode="business",
            raw_query=query,
            release_id="release-runtime",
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
            request_id="request-1",
            trace_id="request-1",
            root_span_id="root-1",
            received_at=_NOW,
        ),
        actor_context=ActorContext(
            actor_id="actor-1",
            role="analyst",
            auth_session_id="auth-1",
            identity_version="identity-v1",
        ),
        conversation_context=ConversationContext(
            conversation_session_id="session-1",
            message_store_revision=1,
        ),
        query_input=QueryInput(raw_query=query, locale="zh-CN", timezone="Asia/Shanghai"),
        workspace_preference="business",
        delivery_preference=DeliveryPreference(mode="analysis", stream=True),
        runtime_snapshot=runtime,
        replay_policy=ReplayPolicy(
            trace_detail_level="standard", restricted_snapshot_enabled=False
        ),
    )
