from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api.auth import get_identity_service, require_authenticated
from app.api.data_platform import router, query_actor, read_actor, manage_actor
from app.application.bootstrap.container import get_container
from app.application.data_services.data_platform_runtime import (
    CurrentDataQueryRuleAccess,
    configure_data_platform,
)
from app.core.config import FeatureFlags, Settings, get_settings
from app.core.flags import require_flag
from app.domain.identity.models import IdentityPrincipal
from app.domain.knowledge_base.access_grants import GrantStatus, GrantSubjectType, ResourceType
from app.schemas.data_platform import SalesDataQueryResponseV1, LogisticsDataQueryResponseV1
from app.domain.db.catalog import LF_LOGISTICS_SOURCE_ID
from app.domain.observability.sink import NullSink
from app.schemas.data_query_rules import DataQueryRuleResponse
from app.tests.test_answer_view_model_contract_v2 import _answer
from app.tests.test_data_query_rule_service import stack, actor


def client(*, flag=True, authenticate=True, logistics=False):
    _, identities, admin, _, grants, _, _, rules = stack(logistics=logistics)
    resources = (
        (ResourceType.DATABASE_SOURCE, "sales_db"),
        (ResourceType.DATA_QUERY_RULE, "sales_amount_total"),
        (ResourceType.DATA_QUERY_RULE, "sales_order_count"),
    )
    if logistics:
        resources += (
            (ResourceType.DATABASE_SOURCE, LF_LOGISTICS_SOURCE_ID),
            (ResourceType.DATA_QUERY_RULE, "shipment_count"),
            (ResourceType.DATA_QUERY_RULE, "delivery_quantity_total"),
        )
    for resource_type, resource_id in resources:
        grants.upsert_grant(
            resource_id,
            resource_type=resource_type,
            status=GrantStatus.ACTIVE,
            subject_type=GrantSubjectType.USER,
            subject_id=admin.user_id,
            actor_id=admin.user_id,
            valid_until=datetime.now(UTC) + timedelta(days=1),
            grant_reason="HTTP fixture scope",
        )
    context = actor(admin, manage=True)
    principal = IdentityPrincipal(
        user_id=admin.user_id,
        username=admin.username,
        display_name=admin.display_name,
        email=None,
        department=None,
        role=admin.role,
        must_change_password=False,
        session_id="owned-test-session",
        expires_at=datetime.now(UTC) + timedelta(hours=1),
    )
    calls = []

    class Queries:
        async def query(self, request, **kwargs):
            calls.append((request, kwargs))
            response_type = LogisticsDataQueryResponseV1 if logistics else SalesDataQueryResponseV1
            return response_type(
                request_id=kwargs["request_id"],
                trace_id=kwargs["request_id"],
                rule_id=request.rule_id,
                definition_hash=request.definition_hash,
                period_start=request.period_start,
                period_end_exclusive=request.period_end_exclusive,
                source_id=LF_LOGISTICS_SOURCE_ID if logistics else "sales_lf_2024_2025",
                answer_view=_answer()[-1],
            )

    container = SimpleNamespace(
        data_query_rule_service=rules,
        controlled_data_query_service=Queries(),
        data_query_audit=lambda **_: None,
        runtime_snapshot_provider=SimpleNamespace(
            freeze=lambda _: SimpleNamespace(release_id="test-release")
        ),
        observability_sink=NullSink(),
    )
    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_container] = lambda: container
    app.dependency_overrides[get_settings] = lambda: Settings(
        flags=FeatureFlags(
            _env_file=None, controlled_data_api_v1=False, data_query_rule_access_v1=False
        ),
        _env_file=None,
    )
    if authenticate:
        for dependency in (query_actor, read_actor, manage_actor):
            app.dependency_overrides[dependency] = lambda: context
        app.dependency_overrides[require_authenticated] = lambda: principal
        app.dependency_overrides[get_identity_service] = lambda: SimpleNamespace(
            authorization=SimpleNamespace(resolve=lambda _: context),
        )
    if flag:
        for key in ("controlled_data_api_v1", "data_query_rule_access_v1"):
            app.dependency_overrides[require_flag(key)] = lambda: None
    if logistics:
        app.dependency_overrides[require_flag("controlled_logistics_data_v1")] = lambda: None
    return TestClient(app), container, context, calls


def test_new_routes_require_session_and_flag():
    api, *_ = client(authenticate=False)
    assert api.get("/api/data/query-rules").status_code == 401
    api, *_ = client(flag=False)
    assert api.get("/api/data/query-rules").status_code == 503


def test_sales_publication_admin_entry_points():
    from dataclasses import replace
    from app.api.data_platform import publication_actor

    url = "/api/admin/sales/publication"
    unauth, *_ = client(authenticate=False)
    assert unauth.get(url).status_code == 401
    api, container, actor, _ = client()
    admin = replace(actor, capability_keys=actor.capability_keys | {"system.platform.manage"})
    api.app.dependency_overrides[publication_actor] = lambda: admin
    assert api.get(url).json()["enabled"] is False
    assert api.post(url + "/refresh").status_code == 503
    api.app.dependency_overrides[get_settings] = lambda: SimpleNamespace(
        flags=SimpleNamespace(sales_publication_refresh_v1=True)
    )
    session = SimpleNamespace(
        user_id=admin.actor_id, revoked_at=None, expires_at=datetime.now(UTC) + timedelta(minutes=5)
    )
    api.app.dependency_overrides[get_identity_service] = lambda: SimpleNamespace(
        store=SimpleNamespace(get_session=lambda _: session),
        authorization=SimpleNamespace(resolve=lambda _: admin),
    )
    active = []

    def refresh(**args):
        args["authorize"]()
        version = SimpleNamespace(data_version="b" * 64, refreshed_at=datetime.now(UTC))
        active.append(version)
        return version

    container.sales_provider_client = SimpleNamespace(
        active_publication=lambda: active[-1] if active else None,
        binding=SimpleNamespace(data_version=None),
        refresh=refresh,
    )
    container.governed_analytics_closure = SimpleNamespace(
        published_profile=lambda _: SimpleNamespace(source_binding_version="v1")
    )
    audits = []
    container.data_query_audit = lambda **kw: audits.append(kw)
    assert api.get(url).json() == {"enabled": True, "data_version": None, "refreshed_at": None}
    refreshed = api.post(url + "/refresh")
    assert refreshed.status_code == 200 and refreshed.json() == api.get(url).json()
    assert [a["outcome"] for a in audits] == ["started", "activated"]
    session.revoked_at = datetime.now(UTC)
    assert api.post(url + "/refresh").status_code == 403
    assert len(active) == 1 and audits[-1]["outcome"] == "denied"


@pytest.mark.parametrize(
    "code,status,words",
    [
        ("SALES_PROVIDER_SNAPSHOT_NOT_READY", 409, "尚未发布"),
        ("SALES_PROVIDER_RESPONSE_TIMEOUT", 504, "等待查询结果超时"),
        ("LF_RUNTIME_SCOPE_FIELD_POLICY_INVALID", 403, "字段访问规则"),
        ("LF_ANALYTICS_PERIOD_OUTSIDE_SOURCE_COVERAGE", 422, "2025年01月至2025年12月"),
    ],
)
def test_sales_query_returns_specific_public_failure(code, status, words):
    from datetime import date
    from app.application.data_services.lf_runtime_closure import (
        LfAnalyticsPeriodOutsideCoverageError,
        LfRuntimeClosureError,
    )
    from app.application.orchestration.governed_analytics_chat_primary import (
        GovernedAnalyticsChatPrimaryError,
    )

    api, container, context, _ = client()
    rule = container.data_query_rule_service.require_query(
        actor=context, rule_id="sales_amount_total"
    )

    async def fail(*args, **kwargs):
        if code == "LF_ANALYTICS_PERIOD_OUTSIDE_SOURCE_COVERAGE":
            raise LfAnalyticsPeriodOutsideCoverageError(
                date(2024, 1, 1), date(2025, 1, 1), date(2025, 1, 1), date(2025, 12, 1)
            )
        if code == "SALES_PROVIDER_RESPONSE_TIMEOUT":
            raise GovernedAnalyticsChatPrimaryError(code)
        raise LfRuntimeClosureError(code)

    container.controlled_data_query_service.query = fail
    response = api.post(
        "/api/data/sales/query",
        json={
            "schema_version": "sales-data-query.v1",
            "rule_id": rule.rule_id,
            "definition_hash": rule.definition_hash,
            "period_start": "2024-01-01",
            "period_end_exclusive": "2025-01-01",
        },
    )
    detail = response.json()["detail"]
    assert response.status_code == status
    assert detail["code"] == code and words in detail["message"] and detail["request_id"]


@pytest.mark.parametrize("metric", ["shipment_count", "delivery_quantity_total"])
def test_logistics_endpoint_uses_same_rules_definition_and_lifecycle(metric):
    api, container, context, calls = client(logistics=True)
    rule = container.data_query_rule_service.require_query(actor=context, rule_id=metric)
    payload = dict(
        schema_version="logistics-data-query.v1",
        rule_id=metric,
        definition_hash=rule.definition_hash,
        period_start="2025-01-01",
        period_end_exclusive="2026-01-01",
    )
    response = api.post("/api/data/logistics/query", json=payload)
    assert response.status_code == 200, response.text
    assert response.json()["schema_version"] == "logistics-data-result.v1"
    assert response.json()["source_id"] == LF_LOGISTICS_SOURCE_ID
    assert len(calls) == 1
    assert api.post("/api/data/sales/query", json=payload).status_code == 422
    assert (
        api.post("/api/data/logistics/query", json={**payload, "sql": "select secret"}).status_code
        == 422
    )
    assert (
        api.post(
            "/api/data/logistics/query", json={**payload, "definition_hash": "0" * 64}
        ).status_code
        == 409
    )
    container.data_query_rule_service.set_state(
        actor=context,
        rule_id=metric,
        enabled=False,
        expected_revision=0,
        definition_hash=rule.definition_hash,
        reason="Test logistics rollback",
    )
    assert api.post("/api/data/logistics/query", json=payload).status_code == 422
    assert len(calls) == 1


def test_logistics_endpoint_is_closed_by_default_and_requires_a_session():
    payload = dict(
        rule_id="shipment_count",
        definition_hash="a" * 64,
        period_start="2025-01-01",
        period_end_exclusive="2026-01-01",
    )
    api, *_ = client()
    assert api.post("/api/data/logistics/query", json=payload).status_code == 503
    api, *_ = client(logistics=True, authenticate=False)
    assert api.post("/api/data/logistics/query", json=payload).status_code == 401


def test_query_failure_logs_location_without_exception_payload(caplog):
    api, container, context, _ = client(logistics=True)
    rule = container.data_query_rule_service.require_query(actor=context, rule_id="shipment_count")

    async def fail(*_, **__):
        exc = RuntimeError("secret-dsn private-result-row")
        exc.add_note("internal_execution=failed:EXECUTION_TIMEOUT:none")
        exc.add_note("private_result=secret")
        raise exc

    container.controlled_data_query_service.query = fail
    response = api.post(
        "/api/data/logistics/query",
        json={
            "rule_id": rule.rule_id,
            "definition_hash": rule.definition_hash,
            "period_start": "2025-01-01",
            "period_end_exclusive": "2026-01-01",
        },
    )
    assert response.status_code == 503
    assert response.json() == {"detail": "data_query_unavailable"}
    assert "shipment_count" in caplog.text and "RuntimeError" in caplog.text
    assert "internal_execution=failed:EXECUTION_TIMEOUT:none" in caplog.text
    assert "secret" not in caplog.text and "private-result-row" not in caplog.text


def test_management_state_is_cas_checked_and_excludes_execution_details():
    api, *_ = client()
    rules = api.get("/api/admin/data-query-rules").json()
    rule = rules[0]
    assert "query_id" not in rule and "sql" not in rule
    path = f"/api/admin/data-query-rules/{rule['rule_id']}"
    update = dict(
        enabled=False,
        expected_revision=0,
        definition_hash=rule["definition_hash"],
        reason="Disable for test",
    )
    result = api.patch(path, json=update)
    assert result.status_code == 200, result.text
    assert result.json()["enabled"] is False
    assert api.patch(path, json=update).status_code == 409
    assert api.patch(path, json={**update, "sql": "select secret"}).status_code == 422


def test_query_rejects_untrusted_control_fields_before_execution():
    api, _, _, calls = client()
    payload = dict(
        schema_version="sales-data-query.v1",
        rule_id="sales_amount_total",
        rule_version="1",
        definition_hash="a" * 64,
        period_start="2024-01-01",
        period_end_exclusive="2024-04-01",
        granularity="month",
    )
    for injection in (
        {"sql": "select * from private"},
        {"role": "admin"},
        {"source_id": "another-source"},
    ):
        assert api.post("/api/data/sales/query", json={**payload, **injection}).status_code == 422
    assert calls == []


def test_query_uses_shared_service_and_refuses_post_execution_rule_change():
    api, container, context, calls = client()
    audits = []
    container.data_query_audit = lambda **row: audits.append(row)
    rule = DataQueryRuleResponse(
        rule_id="sales_amount_total",
        source_id="sales_lf_2024_2025",
        display_name="Sales",
        metric_id="sales_amount_total",
        rule_version="1",
        definition_hash="a" * 64,
        source_ready=True,
        enabled=True,
        ready=True,
        revision=0,
        can_execute=True,
        reason_code="allowed",
    )
    checked = []

    def require(**kwargs):
        checked.append(kwargs)
        if len(checked) > 2:
            raise PermissionError("revoked")
        return rule

    container.data_query_rule_service = SimpleNamespace(require_query=require)
    payload = dict(
        rule_id="sales_amount_total",
        rule_version="1",
        definition_hash="a" * 64,
        period_start="2024-01-01",
        period_end_exclusive="2024-04-01",
        granularity="month",
    )
    result = api.post("/api/data/sales/query", json=payload)
    assert result.status_code == 200, result.text
    assert len(calls) == 1 and calls[0][1]["authorization_context"] == context
    assert checked[1]["expected_revision"] == 0
    assert [row["outcome"] for row in audits] == ["started", "delivered"]
    assert api.post("/api/data/sales/query", json=payload).status_code == 403
    assert audits[-1]["outcome"] == "failed"


@pytest.mark.parametrize("fail_on_exit", [False, True])
def test_http_audit_failure_stops_query_or_withholds_result(fail_on_exit):
    from app.domain.observability.sink import AuditPersistenceError

    api, container, client_context, calls = client()

    def audit(**record):
        if not fail_on_exit or record["outcome"] != "started":
            raise AuditPersistenceError()

    payload = {
        "rule_id": "sales_amount_total",
        "rule_version": "1",
        "definition_hash": container.data_query_rule_service.require_query(
            actor=client_context, rule_id="sales_amount_total"
        ).definition_hash,
        "period_start": "2024-01-01",
        "period_end_exclusive": "2024-04-01",
        "granularity": "month",
    }
    baseline = api.post("/api/data/sales/query", json=payload)
    assert baseline.status_code == 200, baseline.text
    assert len(calls) == 1
    calls.clear()
    container.data_query_audit = audit
    response = api.post("/api/data/sales/query", json=payload)
    assert response.status_code == 503
    assert response.json() == {"detail": "data_query_audit_unavailable"}
    assert len(calls) == int(fail_on_exit)


def test_query_rejects_missing_or_stale_rule_definition_before_shared_execution():
    api, container, context, calls = client()
    rule = container.data_query_rule_service.require_query(
        actor=context, rule_id="sales_amount_total"
    )
    payload = dict(
        rule_id=rule.rule_id,
        rule_version=rule.rule_version,
        period_start="2024-01-01",
        period_end_exclusive="2024-04-01",
        granularity="month",
    )
    assert api.post("/api/data/sales/query", json=payload).status_code == 422
    assert (
        api.post("/api/data/sales/query", json={**payload, "definition_hash": "0" * 64}).status_code
        == 409
    )
    assert calls == []
    response = api.post(
        "/api/data/sales/query", json={**payload, "definition_hash": rule.definition_hash}
    )
    assert response.status_code == 200, response.text
    assert response.json()["definition_hash"] == rule.definition_hash
    assert len(calls) == 1


def test_agent_rule_guard_checks_session_revision_and_persisted_actor():
    now = datetime.now(UTC)
    current = SimpleNamespace(authorization_revision=4)
    required = []
    session = SimpleNamespace(user_id="actor", revoked_at=None, expires_at=now + timedelta(hours=1))
    guard = CurrentDataQueryRuleAccess(
        identities=SimpleNamespace(get_session=lambda _: session),
        capabilities=SimpleNamespace(resolve_actor=lambda _: current),
        rules=SimpleNamespace(require_query=lambda **kw: required.append(kw)),
        clock=lambda: now,
    )
    envelope = SimpleNamespace(
        actor_context=SimpleNamespace(
            actor_id="actor",
            auth_session_id="session",
            authorization_revision=4,
        )
    )
    guard(envelope, ("sales_amount_total",))
    assert required[0]["rule_id"] == "sales_amount_total"
    session.revoked_at = now
    with pytest.raises(PermissionError):
        guard(envelope, ("sales_amount_total",))
    session.revoked_at = None
    current.authorization_revision = 5
    with pytest.raises(PermissionError):
        guard(envelope, ("sales_amount_total",))


def test_query_guards_audit_allowed_denied_and_refuse_audit_failure():
    from app.domain.observability.sink import AuditPersistenceError

    now = datetime.now(UTC)
    records = []
    session = SimpleNamespace(user_id="actor", revoked_at=None, expires_at=now + timedelta(hours=1))
    identity = SimpleNamespace(actor_id="actor", authorization_revision=4)
    guard = CurrentDataQueryRuleAccess(
        identities=SimpleNamespace(get_session=lambda _: session),
        capabilities=SimpleNamespace(resolve_actor=lambda _: identity),
        rules=SimpleNamespace(require_query=lambda **_: None),
        clock=lambda: now,
        record_access=lambda **record: records.append(record),
    )
    envelope = SimpleNamespace(
        actor_context=SimpleNamespace(**vars(identity), auth_session_id="session"),
        request_context=SimpleNamespace(request_id="request-1"),
    )
    typed_input = SimpleNamespace(
        scope_grant=SimpleNamespace(**vars(identity), request_id="request-1"),
        query_spec=SimpleNamespace(metric_ids=("sales_amount_total",)),
    )
    guard(envelope, ("sales_amount_total",))
    guard.require_tool_input(typed_input)
    session.revoked_at = now
    with pytest.raises(PermissionError):
        guard(envelope, ("sales_amount_total",))
    assert [(row["stage"], row["outcome"]) for row in records] == [
        ("primary", "allowed"),
        ("tool", "allowed"),
        ("primary", "denied"),
    ]
    assert all(row["request_id"] == "request-1" for row in records)

    def broken_audit(**_):
        raise AuditPersistenceError()

    guard._record_access = broken_audit
    session.revoked_at = None
    with pytest.raises(AuditPersistenceError):
        guard(envelope, ("sales_amount_total",))
    with pytest.raises(AuditPersistenceError):
        guard.require_tool_input(typed_input)


@pytest.mark.parametrize(
    "rule_access_enabled,lf_enabled", [(False, True), (True, True), (True, False)]
)
def test_missing_optional_profile_preserves_rag_startup_and_persisted_restrictions(
    rule_access_enabled,
    lf_enabled,
):
    sessions, _, admin, _, _, _, store, rules = stack()
    rule = rules.list_rules(actor=actor(admin, manage=True), management=True)[0]
    rules.set_state(
        actor=actor(admin, manage=True),
        rule_id=rule.rule_id,
        enabled=False,
        expected_revision=0,
        definition_hash=rule.definition_hash,
        reason="Preserve restriction",
    )
    hooks = []

    def unavailable(_):
        raise FileNotFoundError("optional profile")

    routing_hooks = []
    container = SimpleNamespace(
        state_sessions=sessions,
        database_authorization_sources=(),
        governed_analytics_closure=SimpleNamespace(published_profile=unavailable),
        governed_analytics_chat_primary=SimpleNamespace(attach_query_access_guard=hooks.append),
        governed_analytics_tool=SimpleNamespace(attach_query_access_guard=hooks.append),
        historical_analysis_scope_revalidator=SimpleNamespace(
            attach_query_access_guard=hooks.append
        ),
        report_artifact_scope_authorizer=SimpleNamespace(attach_query_access_guard=hooks.append),
        goal_routing_service=SimpleNamespace(
            attach_data_query_rule_guard=lambda guard, **kwargs: routing_hooks.append(
                (guard, kwargs)
            )
        ),
    )
    settings = SimpleNamespace(
        flags=SimpleNamespace(
            controlled_data_api_v1=False,
            data_query_rule_access_v1=rule_access_enabled,
            sales_logistics_analytics_v1=lf_enabled,
            enterprise_resource_authorization_v1=True,
            product_linkage_v1=False,
            attachment_shipment_continuation_v1=False,
        ),
        canonical_organization_id="org",
    )
    configure_data_platform(container, settings, SimpleNamespace(databases={}))
    assert container.controlled_data_query_service is None
    assert len(hooks) == 4 and store.has_history()
    assert len(routing_hooks) == 1
    assert routing_hooks[0][1] == {
        "enable_single_lf_projection": rule_access_enabled and lf_enabled,
        "enable_logistics_projection": False,
        "goal_analytics_available": False,
    }
    directory = container.data_query_rule_service.list_rules(
        actor=actor(admin, manage=True),
        management=True,
    )
    assert len(directory) == 3 and all(not rule.ready for rule in directory)


def test_logistics_uses_independent_source_readiness_and_retains_history_when_disabled():
    from app.domain.db.catalog import LF_SALES_SOURCE_ID

    sessions, _, admin, _, _, _, store, _ = stack()
    profiles = {
        "sales_amount_total_by_month": SimpleNamespace(
            profile_version="sales-v1", data_as_of=datetime.now(UTC)
        ),
        "shipment_count_by_outbound_month": SimpleNamespace(
            profile_version="logistics-v1", data_as_of=datetime.now(UTC)
        ),
    }
    slot = SimpleNamespace(enabled=True, is_complete=True, readonly=True, driver="oracle+oracledb")
    container = SimpleNamespace(
        state_sessions=sessions,
        database_authorization_sources=tuple(
            SimpleNamespace(source_id=source, status="enabled")
            for source in (LF_SALES_SOURCE_ID, LF_LOGISTICS_SOURCE_ID)
        ),
        governed_analytics_closure=SimpleNamespace(published_profile=profiles.__getitem__),
        governed_analytics_chat_primary=SimpleNamespace(attach_query_access_guard=lambda _: None),
        governed_analytics_tool=SimpleNamespace(attach_query_access_guard=lambda _: None),
    )
    flags = SimpleNamespace(
        controlled_data_api_v1=False,
        data_query_rule_access_v1=True,
        sales_logistics_analytics_v1=True,
        enterprise_resource_authorization_v1=True,
        controlled_logistics_data_v1=True,
        product_linkage_v1=False,
    )
    settings = SimpleNamespace(flags=flags, canonical_organization_id="org")
    config = SimpleNamespace(databases={"sales_db": slot, "express_db": slot})

    def directory():
        configure_data_platform(container, settings, config)
        return {
            rule.rule_id: rule
            for rule in container.data_query_rule_service.list_rules(
                actor=actor(admin, manage=True), management=True
            )
        }

    rules = directory()
    assert len(rules) == 5 and rules["shipment_count"].source_ready
    assert rules["shipment_count"].source_version == "logistics-v1"
    config.databases["express_db"] = SimpleNamespace(**{**vars(slot), "readonly": False})
    rules = directory()
    assert rules["sales_amount_total"].source_ready and not rules["shipment_count"].source_ready
    store.record_access(
        rule_id="shipment_count",
        actor_id=admin.user_id,
        request_id="rollout-test",
        stage="http",
        outcome="started",
        authorization_revision=1,
    )
    assert store.has_history(("shipment_count",)) and not store.has_history(("sales_amount_total",))
    flags.controlled_logistics_data_v1 = False
    rules = directory()
    assert len(rules) == 5 and not rules["shipment_count"].source_ready
    assert rules["sales_amount_total"].source_ready
