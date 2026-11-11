"""Fake-only regressions for ordinary-chat record source authorization."""

from pathlib import Path

import pytest
import yaml

from app.application.execution.authorized_resource_routing_service import (
    AuthorizedResourceRoutingError,
    AuthorizedResourceRoutingService,
)
from app.application.access.authorized_scope_service import AuthorizedScopeService
from app.application.bootstrap.container import validate_query_routing_runtime_dependencies
from app.application.execution.goal_execution_resolver import GoalExecutionResolver
from app.application.query_routing.goal_routing_service import GoalRoutingService
from app.application.knowledge_base.knowledge_scope_registry_provider import (
    StaticScopeRegistryProvider,
)
from app.application.query_routing.query_envelope_service import QueryEnvelopeService
from app.application.query_routing.route_plan_service import RoutePlanService
from app.core.config import FeatureFlags
from app.domain.agent_run.understanding import SemanticUnderstanding
from app.domain.db.slots import extract_slots
from app.domain.identity.models import UserRole
from app.domain.query_routing.hashing import canonical_sha256
from app.domain.query_routing.query_envelope import RequestedResources
from app.domain.query_routing.route_plan_validator import RoutePlanValidator
from app.domain.query_routing.scope_grant import has_structured_file_lookup_binding
from app.tests import test_authorized_resource_routing_service as resources
from app.tests import test_authorized_scope_grant as scope
from app.tests import test_goal_routing_service as routing
from app.tests import test_query_envelope_service as ingress
from app.tests import test_knowledge_base_realtime_security as security
from app.tests._configuration_surface_fixtures import (
    environment_surfaces,
    local_application_config,
    local_environment_text,
)

QUERY = "查询牌号 T03 的订单/销售记录，输出成交方式、数量、销售单价、销售总额、采购单价、采购总额、交期。"


def _planned(*, query=QUERY, effective_query=None, enabled=True, registered=frozenset()):
    goal_registry, registry = routing._registries()
    envelope = QueryEnvelopeService().build(
        ingress._ingress().model_copy(update={"message": query, "workspace_preference": "auto"}),
        principal=ingress._principal("user-1", UserRole.ADMIN),
        session_revisions=ingress._RevisionSource(0),
        runtime_snapshot=routing._envelope(query).runtime_snapshot,
        request_id="req-1",
        root_span_id="root-span",
        restricted_snapshot_enabled=False,
    )
    effective = effective_query or query
    candidate = {
        "workspace_candidate": "business",
        "task_candidate": "lookup",
        "entity_mentions": [],
        "goal_candidates": [
            {
                "candidate_id": "lookup",
                "ordinal": 1,
                "goal_type": "business.order.lookup",
                "objective": "查询记录",
                "standalone_query": effective,
                "confidence": 0.95,
            }
        ],
        "deliverable_spec": {"response_mode": "answer_only"},
        "confidence": 0.95,
    }
    service = GoalRoutingService(
        goal_registry=goal_registry,
        agent_registry=registry,
        semantic_understanding=SemanticUnderstanding(routing._Model(candidate)),
        reference_date=routing.NOW.date(),
        goal_routing_enabled=True,
        authorized_scope_enabled=True,
        automatic_record_source_binding_enabled=enabled,
        registered_record_query_types=registered,
        clock=lambda: routing.NOW,
        grant_id_factory=lambda: "grant-automatic",
    )
    validator = RoutePlanValidator(goal_registry)
    result = RoutePlanService(
        goal_routing=service,
        validator=validator,
        clarification=None,
        pending_enabled=False,
        clock=lambda: routing.NOW,
    ).plan(packet=routing._packet(query, effective_query=effective), envelope=envelope)
    assert result.status == "planned"
    resolution = GoalExecutionResolver(
        validator,
        clock=lambda: routing.NOW,
        structured_file_lookup_enabled=True,
    ).resolve(plan=result.plan, grant=result.grant, envelope=envelope)
    return envelope, registry, result, resolution


class _RecordSnapshot(resources._FakeSnapshotService):
    def capture(self, *, allow_structured_business_lookup=False, **kwargs):
        assert allow_structured_business_lookup is True
        return super().capture(**kwargs)


@pytest.mark.parametrize("query", [QUERY, "查询订单 RD3601803140042", "查询牌号 K800 的订单"])
def test_ordinary_chat_binds_unregistered_records_without_client_resource_ids(query, monkeypatch):
    monkeypatch.setattr(resources, "NOW", routing.NOW)
    envelope, registry, result, resolution = _planned(query=query)
    assert envelope.requested_resources == RequestedResources(selection_mode="all_authorized")
    assert resolution.target == "document"
    assert result.plan.goals[0].goal_type == "business.order.lookup"
    assert result.grant.authorized_capability_ids == ("business_lookup", "knowledge_search")
    assert resolution.grant_hash == result.grant.grant_hash
    assert resolution.source_binding_version == envelope.runtime_snapshot.source_binding_version
    before = result.grant.model_dump_json()
    kb_id = result.grant.knowledge_base_ids[0]
    eligibility = resources._FakeEligibilityResolver((kb_id,))
    snapshots = _RecordSnapshot({kb_id: "profile-index-1"})
    selector = AuthorizedResourceRoutingService(
        registry_provider=StaticScopeRegistryProvider(registry),
        release_id="release-1",
        snapshot_pinning_enabled=True,
        snapshot_service=snapshots,
        eligible_knowledge_base_resolver=eligibility,
        clock=lambda: routing.NOW,
    )
    decision = selector.select(envelope=envelope, route_planning=result)
    assert decision.plan.selected_resource_ids == (kb_id,)
    assert snapshots.calls == [(kb_id,)]
    assert decision.knowledge_base_snapshot.scope_grant_hash == result.grant.grant_hash
    assert decision.knowledge_base_snapshot.knowledge_bases[0].table_fact_index_version_id
    assert result.grant.model_dump_json() == before


@pytest.mark.parametrize(
    "enabled,registered", [(False, frozenset()), (True, frozenset({"order_by_brand"}))]
)
def test_disabled_or_registered_query_preserves_original_database_binding(enabled, registered):
    _, _, result, resolution = _planned(enabled=enabled, registered=registered)
    assert resolution.target == "record_lookup"
    assert result.grant.authorized_capability_ids == ("business_lookup",)
    assert result.grant.knowledge_base_ids == ()
    assert result.grant.row_policy_refs and result.grant.field_policy_refs


def test_authorization_uses_resolved_context_query_without_second_memory_read():
    _, _, _, resolution = _planned(query="继续查询这些记录", effective_query=QUERY)
    assert resolution.target == "document"


@pytest.mark.parametrize(
    "fault", ["no-business-capability", "no-knowledge-capability", "no-kb", "unknown-query"]
)
def test_automatic_binding_never_adds_missing_capability_or_scope(fault):
    registry = scope._registry()
    role = "viewer" if fault == "no-business-capability" else "analyst"
    if fault == "no-knowledge-capability":
        roles = dict(registry.roles)
        roles[role] = roles[role].model_copy(update={"capabilities": {"business_lookup"}})
        registry = registry.model_copy(update={"roles": roles})
    if fault == "no-kb":
        registry = registry.model_copy(
            update={"sources": [s for s in registry.sources if s.source_type != "knowledge"]}
        )
    grant = AuthorizedScopeService(
        registry, automatic_record_source_binding_enabled=True
    ).authorize(
        envelope=scope._envelope(role=role),
        goal_types=("business.order.lookup",),
        resolved=scope._resolved(),
        grant_id="grant-denial",
        issued_at=scope.NOW,
        record_query_type="unknown" if fault == "unknown-query" else "order_by_brand",
    )
    assert not has_structured_file_lookup_binding(grant)
    assert grant.knowledge_base_ids == ()
    assert "knowledge_search" not in grant.authorized_capability_ids


@pytest.mark.parametrize(
    "fault", ["no-published-candidates", "snapshot-timeout", "authorization-changed"]
)
def test_file_binding_fails_closed_at_original_publication_gate(fault):
    envelope, registry, result, resolution = _planned()
    assert resolution.target == "document"
    before = result.grant.grant_hash
    ids = result.grant.knowledge_base_ids
    eligibility = resources._FakeEligibilityResolver(
        () if fault == "no-published-candidates" else ids
    )

    class SnapshotFailure:
        def capture(self, **kwargs):
            raise TimeoutError("synthetic failure")

    selector = AuthorizedResourceRoutingService(
        registry_provider=(
            resources._ChangedVersionProvider(registry)
            if fault == "authorization-changed"
            else StaticScopeRegistryProvider(registry)
        ),
        release_id="release-1",
        snapshot_pinning_enabled=True,
        snapshot_service=SnapshotFailure(),
        eligible_knowledge_base_resolver=eligibility,
        clock=lambda: routing.NOW,
    )
    if fault == "no-published-candidates":
        decision = selector.select(envelope=envelope, route_planning=result)
        assert not decision.plan.selected_resource_ids
        assert decision.knowledge_base_snapshot is None
        with pytest.raises(AuthorizedResourceRoutingError, match="RESOURCE_ROUTING_NO_CANDIDATE"):
            selector.bind_answer_service(object(), decision)
    else:
        with pytest.raises(AuthorizedResourceRoutingError):
            selector.select(envelope=envelope, route_planning=result)
    assert result.grant.grant_hash == before
    assert has_structured_file_lookup_binding(result.grant)


def test_explicit_scope_is_not_replaced_by_automatic_authorization():
    grant = AuthorizedScopeService(
        scope._registry(), automatic_record_source_binding_enabled=True
    ).authorize(
        envelope=scope._envelope(
            requested_resources=RequestedResources(knowledge_base_ids=("kb-default",))
        ),
        goal_types=("business.order.lookup",),
        resolved=scope._resolved(),
        grant_id="grant-explicit",
        issued_at=scope.NOW,
        record_query_type="order_by_brand",
    )
    assert has_structured_file_lookup_binding(grant)
    assert grant.knowledge_base_ids == ("kb-default",)


def test_flag_defaults_off_and_configuration_surfaces_agree(monkeypatch):
    field = "automatic_record_source_binding_v1"
    env_name = "FF_V2_AUTOMATIC_RECORD_SOURCE_BINDING_V1"
    monkeypatch.delenv(env_name, raising=False)
    assert getattr(FeatureFlags(_env_file=None), field) is False
    root = Path(__file__).resolve().parents[4]
    for path in environment_surfaces(root):
        lines = path.read_text(encoding="utf-8").splitlines()
        index = next(i for i, line in enumerate(lines) if line.startswith(env_name + "="))
        assert (
            "依赖" in lines[index - 1] and "权限" in lines[index - 1] and "关闭" in lines[index - 1]
        )
        assert lines[index].endswith("false" if path.name == ".env.example" else "true")
    example = yaml.safe_load(
        (root / "apps/api/config/application.example.yaml").read_text(encoding="utf-8")
    )
    assert example["feature_flags"][field] is False
    local = local_application_config(root)
    assert local["feature_flags"][field] is True
    runtime = local_environment_text(root)
    assert env_name + "=true" in runtime
    with pytest.raises(RuntimeError, match="automatic record source binding missing dependencies"):
        validate_query_routing_runtime_dependencies(
            FeatureFlags(_env_file=None, automatic_record_source_binding_v1=True),
            persistence_backend="sqlite",
        )


def test_registered_catalog_support_changes_configuration_version():
    from app.application.observability.runtime_snapshot_provider import _safe_configuration
    from app.core.app_config import AppConfig, GovernedQueryConfig, QueryCatalogItemConfig

    before = AppConfig()
    # Catalog support is part of the immutable configuration fingerprint.
    after = before.model_copy(
        update={
            "governed_query": GovernedQueryConfig(
                catalog=[
                    QueryCatalogItemConfig(
                        id="synthetic",
                        query_type=extract_slots(QUERY).query_type,
                        db_slot="synthetic",
                        sql="SELECT 1",
                    ),
                ]
            )
        }
    )
    assert canonical_sha256(_safe_configuration(before)) != canonical_sha256(
        _safe_configuration(after)
    )


@pytest.mark.parametrize("stage", security.STAGES)
@pytest.mark.parametrize(
    "fault",
    [
        None,
        "actor",
        "business-capability",
        "knowledge-capability",
        "source-version",
        "kb",
        "row-policy",
        "field-policy",
        "emergency",
    ],
)
def test_file_lookup_realtime_guard_checks_current_dual_capabilities_and_scope(stage, fault):
    from app.domain.knowledge_base.errors import KnowledgeBaseRealtimeAccessDenied

    grant = security._grant(
        workspace="business",
        requested_goal_types=("business.order.lookup",),
        authorized_goal_types=("business.order.lookup",),
        authorized_capability_ids=("business_lookup", "knowledge_search"),
    )
    updates = {
        "workspace": "business",
        "authorized_goal_types": ("business.order.lookup", "knowledge.question_answer"),
        "authorized_capability_ids": ("business_lookup", "knowledge_search"),
    }
    failures = {
        "actor": {"actor_active": False},
        "business-capability": {"authorized_capability_ids": ("knowledge_search",)},
        "knowledge-capability": {"authorized_capability_ids": ("business_lookup",)},
        "source-version": {"source_binding_version": "revoked-binding"},
        "kb": {"knowledge_base_ids": ()},
        "row-policy": {"row_policy_refs": ()},
        "field-policy": {"field_policy_refs": ()},
    }
    updates.update(failures.get(fault, {}))
    documents = security._DocumentReader()
    if fault == "emergency":
        documents.states[("kb-a", "doc-a")] = security._document_state(kb_emergency_disabled=True)
    guard = security._guard(
        authorization=security._AuthorizationReader(security._authorization(**updates)),
        documents=documents,
    )
    kwargs = dict(
        stage=stage,
        grant=grant,
        actor_id=grant.actor_id,
        targets=(security._target(),),
        source_bindings=security._source_bindings(),
        checked_at=security.NOW,
    )
    if fault is None:
        approval = guard.require_access(**kwargs)
        assert approval.grant_hash == grant.grant_hash
    else:
        with pytest.raises(KnowledgeBaseRealtimeAccessDenied):
            guard.require_access(**kwargs)


@pytest.mark.parametrize(
    "capabilities",
    [set(), {"business_lookup"}, {"knowledge_search"}, {"business_lookup", "knowledge_search"}],
)
def test_realtime_reader_projects_lookup_only_when_current_role_has_both_capabilities(capabilities):
    from datetime import timedelta
    from types import SimpleNamespace
    from app.application.access.knowledge_base_access_guard import (
        ScopeRegistryCurrentKnowledgeBaseAuthorizationReader,
    )

    registry = scope._registry()
    roles = dict(registry.roles)
    roles["analyst"] = roles["analyst"].model_copy(update={"capabilities": capabilities})
    registry = registry.model_copy(update={"roles": roles})
    identity = SimpleNamespace(
        get_session=lambda session_id: SimpleNamespace(
            session_id=session_id,
            user_id="user-1",
            revoked_at=None,
            expires_at=scope.NOW + timedelta(hours=1),
        ),
        get_user=lambda user_id: SimpleNamespace(user_id=user_id, is_active=True),
    )
    reader = ScopeRegistryCurrentKnowledgeBaseAuthorizationReader(
        registry_provider=StaticScopeRegistryProvider(registry),
        identity_reader=identity,
        clock=lambda: scope.NOW,
    )
    current = reader.inspect_current_authorization(
        grant_id="grant-1",
        actor_id="user-1",
        role="analyst",
        workspace="business",
        auth_session_id="auth-1",
        identity_version="identity.v1",
    )
    assert ("business.order.lookup" in current.authorized_goal_types) is (
        {"business_lookup", "knowledge_search"}.issubset(capabilities)
    )
