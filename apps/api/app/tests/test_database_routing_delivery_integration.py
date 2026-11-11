"""Formal SQLite identity/resource grants through real routing and DB Delivery.

Only semantic interpretation and SQL rows are synthetic. No grant or route plan
is hand-built, and the analytics registration remains present to catch wrong
source binding rather than masking it with a one-source registry.
"""

import asyncio
from datetime import UTC, datetime, timedelta

import pytest

from app.application.query_routing.analysis_directive_service import AnalysisDirectiveService
from app.application.access.database_query_access import DatabaseQueryAccessFactory
from app.application.data_services.database_source_catalog import (
    database_query_source_bindings,
    with_database_query_sources,
)
from app.application.data_services.db_service import DbService
from app.application.access.effective_capability_service import EffectiveCapabilityService
from app.application.execution.goal_execution_resolver import GoalExecutionResolver
from app.application.query_routing.goal_routing_service import GoalRoutingService
from app.application.orchestration.governed_record_lookup_primary import (
    GovernedRecordLookupPrimary,
    GovernedRecordLookupPrimaryError,
)
from app.application.knowledge_base.knowledge_scope_registry_provider import (
    V2GrantBackedKnowledgeScopeRegistryProvider,
)
from app.application.query_routing.query_envelope_service import QueryEnvelopeService
from app.application.access.resource_authorization_runtime_service import (
    ResourceAuthorizationRuntimeService,
)
from app.application.query_routing.route_plan_service import RoutePlanService
from app.core.app_config import DatabaseSlotConfig, QueryCatalogItemConfig
from app.domain.agent_run.understanding import SemanticUnderstanding
from app.domain.db.catalog import build_query_catalog
from app.domain.query_routing.route_plan_validator import RoutePlanValidator
from app.domain.query_routing.scope_registry_provider import ScopeRegistryContext
from app.tests import test_enterprise_resource_authorization as permissions
from app.tests import test_goal_routing_service as routing
from app.tests import test_query_envelope_service as ingress
from app.tests.audit_fakes import RecordingAuditSink
from app.tests.test_db_catalog_policy import _config_with_catalog

ORDER = "RD0792504250068"
QUERY = f"查询订单 {ORDER} 的数量和状态，输出表格。"


def _setup(monkeypatch, mode, *, composite=False, composite_enabled=True):
    knowledge_query = "解释公司订单付款与取消规则。"
    query = QUERY + "同时" + knowledge_query if composite else QUERY
    now = datetime.now(UTC)
    monkeypatch.setattr(permissions, "NOW", now)
    _, identities, (admin, analyst, _), kbs, store, resources = permissions._stack()
    actor = admin if mode == "super_admin" else analyst
    if mode == "database_only":
        permissions._database_grant(store, admin, actor.user_id)
    elif mode == "super_admin":
        permissions._super(identities, admin, actor)
    elif mode == "wrong_database":
        permissions._database_grant(store, admin, actor.user_id, source="express_db")
    elif mode != "unauthorized":
        raise AssertionError(mode)
    identities.create_session(
        user_id=actor.user_id,
        token_hash="synthetic-test-session",
        expires_at=now + timedelta(hours=1),
        now=now,
    )
    principal = identities.get_principal_by_token_hash("synthetic-test-session", now=now)
    assert principal is not None
    formal = EffectiveCapabilityService(identities).resolve(principal)
    catalog = build_query_catalog(
        _config_with_catalog(
            QueryCatalogItemConfig(
                id="order_detail",
                query_type="sales_order",
                db_slot="sales_db",
                required_slots=["order_no"],
                roles=["system"],
                max_rows=10,
                sql="SELECT ORDERNUM, QUANTITY, STATUS FROM ORDERS WHERE ORDERNUM=:order_no",
                result_fields=["ORDERNUM", "QUANTITY", "STATUS"],
            )
        )
    )
    goal_registry, base_registry = routing._registries()
    registry = with_database_query_sources(
        base_registry,
        catalog,
        {
            "sales_db": DatabaseSlotConfig(
                enabled=True,
                driver="oracle+oracledb",
                host="127.0.0.1",
                user="synthetic",
                database="synthetic",
                readonly=True,
            )
        },
    )
    provider = V2GrantBackedKnowledgeScopeRegistryProvider(
        base_registry=registry,
        knowledge_registry=kbs,
        authorization_store=resources,
        authorization_context_reader=identities.roles,
        enterprise_resource_authorization_enabled=True,
    )
    snapshot = provider.snapshot(
        ScopeRegistryContext(
            actor_id=actor.user_id,
            role=principal.role.value,
            workspace_preference="auto",
            authorization_revision=formal.authorization_revision,
            auth_session_id=principal.session_id,
            identity_version="identity.v1",
        )
    )
    runtime_snapshot = routing._envelope(query).runtime_snapshot.model_copy(
        update={"source_binding_version": provider.source_binding_version(snapshot)}
    )
    envelope = QueryEnvelopeService().build(
        ingress._ingress().model_copy(update={"message": query, "workspace_preference": "auto"}),
        principal=principal,
        authorization_context=formal,
        session_revisions=ingress._RevisionSource(0),
        runtime_snapshot=runtime_snapshot,
        request_id="req-1",
        root_span_id="root-span",
        restricted_snapshot_enabled=False,
        received_at=now,
    )
    packet = routing._packet(query)
    packet = packet.model_copy(
        update={
            "envelope": packet.envelope.model_copy(
                update={"session_id": envelope.conversation_context.conversation_session_id}
            )
        }
    )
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
                "standalone_query": QUERY,
                "confidence": 0.95,
            }
        ],
        "deliverable_spec": {"response_mode": "answer_only"},
        "confidence": 0.95,
    }
    if composite:
        candidate["workspace_candidate"] = "hybrid"
        candidate["goal_candidates"].append(
            {
                "candidate_id": "knowledge",
                "ordinal": 2,
                "goal_type": "knowledge.question_answer",
                "objective": "解释相关业务规则",
                "standalone_query": knowledge_query,
                "confidence": 0.95,
            }
        )
    bindings = database_query_source_bindings(catalog)
    service = GoalRoutingService(
        goal_registry=goal_registry,
        agent_registry=registry,
        semantic_understanding=SemanticUnderstanding(routing._Model(candidate)),
        reference_date=now.date(),
        goal_routing_enabled=True,
        authorized_scope_enabled=True,
        legacy_hybrid_enabled=not composite,
        knowledge_record_enabled=composite and composite_enabled,
        automatic_record_source_binding_enabled=True,
        registered_record_query_types=frozenset(bindings),
        record_query_source_bindings=bindings,
        scope_registry_provider=provider,
        resource_authorization_runtime=ResourceAuthorizationRuntimeService(
            mode="enforce",
            authorization_store=resources,
            authorization_context_reader=identities.roles,
        ),
        clock=lambda: now,
        grant_id_factory=lambda: "formal-record-grant",
    )
    validator = RoutePlanValidator(goal_registry)
    planned = RoutePlanService(
        goal_routing=service,
        validator=validator,
        clarification=None,
        pending_enabled=False,
        clock=lambda: now,
    ).plan(packet=packet, envelope=envelope)
    sink = RecordingAuditSink()

    class SqlRows:
        calls = []

        def execute(self, query):
            self.calls.append(query)
            return [[ORDER, 12, "已完成"]]

    executor = SqlRows()
    primary = GovernedRecordLookupPrimary(
        db_service=DbService(
            executor, catalog=catalog, observability_sink=sink, release_id="release-1"
        ),
        access_factory=DatabaseQueryAccessFactory(
            catalog=catalog,
            identity_reader=identities,
            resource_reader=resources,
            clock=lambda: now,
        ),
        observability_sink=sink,
        clock=lambda: now,
    )
    return planned, envelope, packet, validator, primary, executor, sink, resources, actor, now


@pytest.mark.parametrize("mode", ["database_only", "super_admin"])
def test_formal_authorization_routes_exact_database_through_verified_delivery(monkeypatch, mode):
    planned, envelope, packet, validator, primary, sql, audit, resources, actor, now = _setup(
        monkeypatch, mode
    )
    assert planned.status == "planned" and planned.plan.disposition == "proceed"
    assert planned.grant.authorized_source_ids == ("sales_db",)
    assert planned.grant.authorized_capability_ids == ("business_lookup",)
    assert planned.grant.authorization_mode == "enforce"
    assert planned.grant.knowledge_base_ids == ()
    assert planned.grant.row_policy_refs == planned.grant.field_policy_refs == ()
    resource_scope = resources.resolve(actor_id=actor.user_id, evaluated_at=now)
    if mode == "database_only":
        assert resource_scope.knowledge_base_ids() == ()
        assert resource_scope.database_source_ids() == ("sales_db",)
    else:
        assert "SUPER_ADMIN_ROLE" in planned.grant.authorization_source_kinds
        assert "sales_lf_2024_2025" in resource_scope.database_source_ids()
    resolution = GoalExecutionResolver(validator, clock=lambda: now).resolve(
        plan=planned.plan, grant=planned.grant, envelope=envelope
    )
    assert resolution.target == "record_lookup"
    sidecar = AnalysisDirectiveService().build(planned.plan)
    result = asyncio.run(
        primary.run(
            envelope=envelope,
            route_plan=planned.plan,
            grant=planned.grant,
            context_packet=packet,
            analysis_directive=sidecar.directive,
            analysis_directive_decision=sidecar.decision,
        )
    )
    assert len(sql.calls) == len(audit.records) == 1
    assert audit.records[0].outcome == "ok" and audit.records[0].db_slot == "sales_db"
    assert ORDER in result.compatibility_text and "已完成" in result.compatibility_text
    assert "来源未提供数据更新时间" in result.compatibility_text
    assert result.citations == result.view_model.citations
    assert any(block.kind == "data_table" for block in result.view_model.blocks)


@pytest.mark.parametrize("mode", ["unauthorized", "wrong_database"])
def test_real_resource_denial_cannot_reach_sql_or_fall_back_to_analytics(monkeypatch, mode):
    planned, envelope, packet, _, primary, sql, audit, *_ = _setup(monkeypatch, mode)
    assert planned.status == "planned" and planned.plan.disposition == "reject"
    assert planned.grant.scope_outcome == "denied"
    assert planned.grant.authorized_source_ids == ()
    sidecar = AnalysisDirectiveService().build(planned.plan)
    with pytest.raises(GovernedRecordLookupPrimaryError):
        asyncio.run(
            primary.run(
                envelope=envelope,
                route_plan=planned.plan,
                grant=planned.grant,
                context_packet=packet,
                analysis_directive=sidecar.directive,
                analysis_directive_decision=sidecar.decision,
            )
        )
    assert not sql.calls and not audit.records
