"""Catalog-only tests: fake metadata authorities; no application startup or business IO."""

from dataclasses import replace
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace as NS
from unittest.mock import Mock

import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient
from pydantic import ValidationError

from app.api import data_service_hub as api
from app.api.auth import optional_principal
from app.application.data_services.data_service_hub_catalog import (
    CatalogPart,
    CatalogSourceError,
    build_catalog,
    project_knowledge,
    project_mappings,
    project_rules,
    project_trade,
)
from app.application.access.effective_capability_service import (
    AuthorizationContext,
    CapabilityDenied,
)
from app.core.config import FeatureFlags
from app.domain.db.catalog import LF_SALES_SOURCE_ID
from app.domain.identity.models import IdentityPrincipal, UserRole, UserStatus
from app.schemas.data_service_hub import Section, ServiceView, Verification
from app.schemas.foreign_trade import ForeignTradeSnapshot


def rule(**changes):
    fields = dict(
        rule_id="sales.published",
        source_id=LF_SALES_SOURCE_ID,
        display_name="销售已发布规则",
        metric_id="existing_metric",
        rule_version="v2",
        definition_hash="a" * 64,
        source_version="source-v1",
        data_as_of=None,
        enabled=False,
        ready=False,
        source_ready=True,
        revision=3,
        can_execute=False,
        reason_code="PRIVATE_POLICY",
        sql="SELECT private",
        password="private-password",
    )
    return NS(**(fields | changes))


def empty_mapping(*_):
    return CatalogPart()


def test_rules_keep_independent_state_and_only_existing_published_metrics():
    result = project_rules([rule()])
    assert result.services[0].enabled is False and result.services[0].ready is False
    assert result.resources[0].configuration == "ready"
    assert result.services[0].source_ready is True
    assert result.services[0].verification.status == "not_verified"
    assert result.resources[0].data_as_of is None
    text = result.services[0].model_dump_json()
    assert all(
        secret not in text
        for secret in ("SELECT", "private-password", "PRIVATE_POLICY", "can_execute")
    )
    assert project_rules([]).services == ()
    assert project_rules([]).resources == ()


def test_detail_rules_without_metric_do_not_hide_source_or_aggregate_rules():
    result = project_rules([rule(), rule(rule_id="detail", metric_id="")])
    assert len(result.services) == 2
    assert result.services[1].metric_id is None
    assert result.services[1].output_summary == ("已发布查询；输出字段以查询规则合同为准",)
    assert result.services[0].metric_id == "existing_metric"
    assert len(result.resources) == 1


def test_kb_needs_validated_active_pointer_not_health_or_latest_release():
    operations = NS(
        get_document_catalog=Mock(return_value=NS(kb_id="kb-1", active_release_id=None)),
        list_releases=Mock(
            return_value=[
                NS(kb_id="kb-1", release_id="latest-release", status="ready", release_number=9),
                NS(kb_id="kb-1", release_id="active-release", status="ready", release_number=3),
            ]
        ),
    )
    runtime = NS(
        knowledge_bases=[
            NS(kb_id="kb-1", name="公开知识库", health="healthy", index_id="latest-index")
        ]
    )
    actor = NS(actor_id="admin")
    assert project_knowledge(runtime, operations, actor).services == ()
    operations.get_document_catalog.return_value.active_release_id = "active-release"
    result = project_knowledge(runtime, operations, actor)
    assert result.services[0].authority_ref.id == "active-release"
    assert result.services[0].authority_ref.version == "3"
    assert "latest-index" not in result.services[0].model_dump_json()
    operations.list_releases.return_value = []
    assert project_knowledge(runtime, operations, actor).services[0].authority_ref.version is None


def registry():
    binding = dict(
        source_id=LF_SALES_SOURCE_ID,
        logical_field_ref="approved_customer",
        match_value="PRIVATE_CUSTOMER",
    )
    entity = dict(
        entity_id="private-entity",
        revision=1,
        canonical_name="PRIVATE_CUSTOMER",
        entity_type="customer",
        aliases=[dict(value="PRIVATE_ALIAS")],
        source_bindings=[binding],
        enabled=True,
        created_at="t",
        updated_at="t",
    )
    release = NS(
        release_id="published",
        release_version=2,
        entity_content_version="entity.v2",
        content_sha256="b" * 64,
        snapshot_json=dict(entities=[entity]),
    )
    return NS(
        runtime_state=Mock(
            return_value=NS(
                active_release_id="published",
                active_release_version=2,
                entity_content_version="entity.v2",
            )
        ),
        get_release=Mock(return_value=release),
        approved_binding_fields=lambda: [
            NS(source_id=LF_SALES_SOURCE_ID, logical_field_ref="approved_customer")
        ],
        list_drafts=Mock(side_effect=AssertionError("draft access forbidden")),
    )


def test_entity_uses_active_release_and_approved_binding_counts_without_values():
    service = registry()
    result = project_mappings(
        service, {LF_SALES_SOURCE_ID: "sales"}, {LF_SALES_SOURCE_ID: ("existing_metric",)}
    )
    assert result.mappings[0].reviewed_binding_count == 1
    assert "PRIVATE" not in result.mappings[0].model_dump_json()
    service.list_drafts.assert_not_called()
    assert project_mappings(service, {}, {}).mappings == ()
    service.runtime_state.return_value.active_release_version = 3
    with pytest.raises(CatalogSourceError):
        project_mappings(service, {LF_SALES_SOURCE_ID: "sales"}, {})


def trade_artifact():
    buyer = dict(
        key="d" * 24,
        name="PRIVATE_BUYER",
        identity_basis="id",
        logistics_hint=False,
        records=1,
        first_date=None,
        last_date=None,
        active_months=0,
        months=[],
        supplier_count=1,
        evidence=[
            dict(
                record_id="private-row",
                source_index=0,
                date=None,
                supplier="PRIVATE_SUPPLIER",
                product="private-product",
                description="private-description",
                hs_code="private-hs",
                bill="private-bill",
            )
        ],
    )
    groups = []
    for index, key in enumerate(
        (
            "raw_material_candidate",
            "finished_product_candidate",
            "review_required",
            "outside_pp_default",
        )
    ):
        groups.append(
            dict(
                id=key,
                label=key,
                records=1 if index == 0 else 0,
                missing_date=1 if index == 0 else 0,
                missing_buyer=0,
                buyer_count=1 if index == 0 else 0,
                repeat_buyers=0,
                displayed_buyers=1 if index == 0 else 0,
                buyers=[buyer] if index == 0 else [],
                months=[],
                countries=[],
            )
        )
    return ForeignTradeSnapshot.model_validate(
        dict(
            snapshot_id="c" * 64,
            schema_version="foreign-trade-snapshot.v1",
            generated_at=datetime.now(UTC),
            source_id="foreign_trade_local",
            source_file="soho_pp_all_records.json",
            source_sha256="a" * 64,
            rule_hash="b" * 64,
            period_start=None,
            period_end=None,
            limitations=["离线观察，不证明业务事实。"],
            cohorts=groups,
            records=1,
        )
    )


def test_trade_only_projects_safe_snapshot_metadata_not_business_dates():
    result = project_trade(trade_artifact())
    assert result.resources[0].data_as_of is None
    text = result.resources[0].model_dump_json() + result.services[0].model_dump_json()
    assert all(secret not in text for secret in ("PRIVATE", "cohorts", "records"))


def test_partial_empty_forbidden_unavailable_and_version_drift():
    def good():
        return project_rules([rule()])

    unavailable = Mock(side_effect=RuntimeError("PRIVATE_INTERNAL_PATH"))
    result = build_catalog((good, unavailable), empty_mapping, lambda: None)
    assert result.resources.status == "partial" and result.services.status == "partial"
    assert "PRIVATE" not in result.model_dump_json()
    assert (
        build_catalog((lambda: CatalogPart(),), empty_mapping, lambda: None).services.status
        == "empty"
    )
    forbidden = Mock(side_effect=PermissionError("PRIVATE_RESOURCE_NAME"))
    denied = build_catalog((forbidden,), empty_mapping, lambda: None)
    assert denied.resources.status == "forbidden" and not denied.resources.items
    changed = Mock(side_effect=[project_rules([rule()]), project_rules([rule(rule_version="v3")])])
    drift = build_catalog((changed,), empty_mapping, lambda: None)
    assert drift.services.status == "unavailable" and not drift.services.items
    assert drift.services.reason_code == "CATALOG_VERSION_CHANGED"


def test_delivery_rechecks_authorities_after_other_reads_and_revocation():
    rows = [rule()]

    def another_source():
        rows[0] = rule(revision=4)
        return CatalogPart()

    result = build_catalog(
        (lambda: project_rules(rows), another_source), empty_mapping, lambda: None
    )
    assert not result.services.items
    auth = Mock(side_effect=[None, PermissionError("revoked")])
    with pytest.raises(PermissionError):
        build_catalog((lambda: CatalogPart(),), empty_mapping, auth)


def test_partition_issues_preserve_authority_and_distinguish_faults_without_details():
    readers = (
        lambda: project_rules([rule()]),
        Mock(side_effect=PermissionError("PRIVATE_KB")),
        Mock(side_effect=HTTPException(503, "foreign_trade_not_preprocessed")),
    )
    result = build_catalog(
        readers,
        Mock(side_effect=CatalogSourceError(reason="CATALOG_NOT_WIRED")),
        lambda: None,
        reader_authorities=("queries", "knowledge", "foreign_trade"),
    )
    assert [(issue.authority, issue.reason_code) for issue in result.issues] == [
        ("knowledge", "CATALOG_READ_FORBIDDEN"),
        ("foreign_trade", "CATALOG_NOT_PREPARED"),
        ("entity_registry", "CATALOG_NOT_WIRED"),
    ]
    assert result.resources.status == "partial"
    assert "PRIVATE" not in result.model_dump_json()


@pytest.mark.parametrize(
    "policy_status,policy_reason",
    [("disabled", "CATALOG_DISABLED"), ("forbidden", "CATALOG_READ_FORBIDDEN")],
)
@pytest.mark.parametrize("reverse", [False, True])
@pytest.mark.parametrize("with_items", [False, True])
def test_dependency_failure_is_not_masked_by_policy_status(
    policy_status, policy_reason, reverse, with_items
):
    readers = [
        Mock(side_effect=CatalogSourceError(policy_status, policy_reason)),
        Mock(side_effect=TimeoutError("PRIVATE_HOST")),
    ]
    if reverse:
        readers.reverse()
    if with_items:
        readers.append(lambda: project_rules([rule()]))
    result = build_catalog(tuple(readers), empty_mapping, lambda: None)
    for section in (result.resources, result.services):
        assert section.status == ("partial" if with_items else "unavailable")
        assert section.reason_code == "CATALOG_DEPENDENCY_UNAVAILABLE"
        assert bool(section.items) is with_items
    assert "PRIVATE_HOST" not in result.model_dump_json()


def test_mapping_is_withheld_when_its_source_changes_before_delivery():
    reader = Mock(side_effect=[project_rules([rule()]), project_rules([rule(rule_version="v3")])])
    service = registry()
    result = build_catalog(
        (reader,),
        lambda sources, metrics: project_mappings(service, sources, metrics),
        lambda: None,
    )
    assert result.mappings.status == "unavailable" and result.mappings.items == ()


def test_verification_and_section_contract_reject_false_proof_and_hidden_items():
    with pytest.raises(ValidationError):
        Verification(status="verified", checked_at=datetime.now(UTC), basis_ref="old-test")
    with pytest.raises(ValidationError):
        Section(status="forbidden", items=("hidden",))
    with pytest.raises(ValidationError):
        Verification(status="not_verified", password="secret")


def test_timeout_is_unavailable_and_old_subject_is_not_current_proof():
    result = build_catalog(
        (Mock(side_effect=TimeoutError("private-host")),), empty_mapping, lambda: None
    )
    assert result.resources.status == "unavailable" and not result.resources.items
    service = project_rules([rule()]).services[0]
    now = datetime.now(UTC)
    receipt = dict(
        status="verified",
        checked_at=now - timedelta(seconds=1),
        basis_ref="approved-receipt",
        subject_ref=service.authority_ref.model_copy(update={"version": "old"}),
        dependency_refs=[],
        coverage_ref="approved-coverage",
        valid_until=now + timedelta(hours=1),
    )
    with pytest.raises(ValidationError):
        ServiceView.model_validate(service.model_dump() | {"verification": receipt})


@pytest.fixture
def http(monkeypatch):
    flags = NS(
        ui=True,
        data_query_rule_access_v1=True,
        kb_runtime_console=False,
        foreign_trade_dashboard_v1=False,
        entity_registry_v1=False,
    )
    caps = frozenset({"system.platform.manage", "authorization.grant.read"})
    actor = AuthorizationContext("admin", "admin", UserStatus.ACTIVE, ("admin",), caps, 1)
    state = NS(actor=actor)

    def require(current, key):
        if not current.has_capability(key):
            raise CapabilityDenied((key,))
        return current

    identities = NS(
        authorization=NS(resolve=Mock(side_effect=lambda _: state.actor), require=require),
        store=NS(record_activity=Mock()),
    )
    principal = IdentityPrincipal(
        "admin",
        "admin",
        "admin",
        None,
        None,
        UserRole.ADMIN,
        False,
        "session",
        datetime.now(UTC) + timedelta(hours=1),
    )
    rules = NS(list_rules=Mock(return_value=[rule()]))
    container = NS(data_query_rule_service=rules)
    app = FastAPI()
    app.include_router(api.router)
    app.dependency_overrides.update(
        {
            api.get_identity_service: lambda: identities,
            optional_principal: lambda: principal,
            api.get_settings: lambda: NS(flags=flags),
            api.get_container: lambda: container,
        }
    )
    return NS(
        client=TestClient(app),
        app=app,
        flags=flags,
        state=state,
        identities=identities,
        container=container,
    )


def test_api_session_admin_guards_and_reused_default_off_flag(http):
    assert FeatureFlags().ui is False
    assert http.client.get("/api/admin/data-services/catalog").status_code == 200
    http.state.actor = replace(http.state.actor, capability_keys=frozenset())
    assert http.client.get("/api/admin/data-services/catalog").status_code == 403
    http.app.dependency_overrides[optional_principal] = lambda: None
    assert http.client.get("/api/admin/data-services/catalog").status_code == 401
    http.flags.ui = False
    assert http.client.get("/api/admin/data-services/catalog").status_code == 503


def test_formal_application_mounts_catalog_once_with_existing_guards(http):
    from app.main import create_app

    app = create_app()
    path = "/api/admin/data-services/catalog"

    # FastAPI supports both flattened routes and lazy included-router groups.
    def route_leaves(router):
        for route in router.routes:
            included = getattr(route, "original_router", None)
            if included is not None:
                yield from route_leaves(included)
            else:
                yield route

    routes = [route for route in route_leaves(app.router) if getattr(route, "path", None) == path]
    assert len(routes) == 1 and routes[0].methods == {"GET"}
    app.dependency_overrides.update(http.app.dependency_overrides)
    # No lifespan: all management providers are synthetic; no real container is started.
    client = TestClient(app)
    try:
        response = client.get(path)
        assert response.status_code == 200
        assert response.headers["cache-control"] == "no-store"
        http.state.actor = replace(http.state.actor, capability_keys=frozenset())
        assert client.get(path).status_code == 403
        app.dependency_overrides[optional_principal] = lambda: None
        assert client.get(path).status_code == 401
        http.flags.ui = False
        assert client.get(path).status_code == 503
    finally:
        client.close()


def test_api_source_permission_does_not_grant_business_execution(http):
    http.state.actor = replace(
        http.state.actor, capability_keys=frozenset({"system.platform.manage"})
    )
    response = http.client.get("/api/admin/data-services/catalog")
    assert response.status_code == 200 and response.headers["cache-control"] == "no-store"
    assert response.json()["services"]["items"] == []
    http.container.data_query_rule_service.list_rules.assert_not_called()


def test_api_reauthorization_fails_closed(http):
    actor = http.state.actor
    http.identities.authorization.resolve.side_effect = [
        actor,
        actor,
        replace(actor, authorization_revision=2),
    ]
    assert http.client.get("/api/admin/data-services/catalog").status_code == 403


def test_api_legacy_key_cannot_read_catalog(http):
    http.state.actor = replace(http.state.actor, credential_kind="legacy_api_key")
    assert (
        http.client.get(
            "/api/admin/data-services/catalog", headers={"X-API-Key": "test-key"}
        ).status_code
        == 403
    )


def test_api_total_dependency_failure_uses_503_without_private_reason(http):
    http.container.data_query_rule_service.list_rules.side_effect = RuntimeError("PRIVATE_HOST")
    response = http.client.get("/api/admin/data-services/catalog")
    assert response.status_code == 503 and response.headers["cache-control"] == "no-store"
    assert "PRIVATE_HOST" not in response.text


@pytest.mark.parametrize("rules_disabled", [False, True])
def test_formal_app_does_not_mask_snapshot_failure_after_policy_rejection(
    http, monkeypatch, rules_disabled
):
    from app.main import create_app

    http.flags.data_query_rule_access_v1 = not rules_disabled
    http.flags.foreign_trade_dashboard_v1 = True
    if not rules_disabled:
        http.state.actor = replace(
            http.state.actor, capability_keys=frozenset({"system.platform.manage"})
        )
    http.app.dependency_overrides[api.get_settings] = lambda: NS(
        flags=http.flags, foreign_trade_data_root="unused"
    )
    read_snapshot = Mock(side_effect=RuntimeError("PRIVATE_SNAPSHOT_PATH"))
    monkeypatch.setattr("app.api.foreign_trade.read_foreign_trade_snapshot", read_snapshot)
    app = create_app()
    app.dependency_overrides.update(http.app.dependency_overrides)
    # No lifespan or real providers; exercise the actual registered route.
    client = TestClient(app)
    try:
        response = client.get("/api/admin/data-services/catalog")
        assert response.status_code == 503
        assert response.json() == {"detail": "catalog_unavailable"}
        assert response.headers["cache-control"] == "no-store"
        assert "PRIVATE_SNAPSHOT_PATH" not in response.text
        read_snapshot.assert_called_once_with("unused")
        http.container.data_query_rule_service.list_rules.assert_not_called()
        assert http.identities.store.record_activity.call_count == 1
    finally:
        client.close()


def test_api_foreign_success_still_never_exposes_buyers_or_runtime_proof(http, monkeypatch):
    http.flags.foreign_trade_dashboard_v1 = True
    http.app.dependency_overrides[api.get_settings] = lambda: NS(
        flags=http.flags, foreign_trade_data_root="unused"
    )
    artifact = trade_artifact()
    monkeypatch.setattr("app.api.foreign_trade.read_foreign_trade_snapshot", lambda _: artifact)
    response = http.client.get("/api/admin/data-services/catalog")
    assert response.status_code == 200
    trade = next(
        item
        for item in response.json()["services"]["items"]
        if item["resource_key"] == "foreign_trade"
    )
    assert trade["verification"]["status"] == "not_verified" and trade["data_as_of"] is None
    assert "PRIVATE_BUYER" not in response.text and "PRIVATE_PATH" not in response.text
    assert http.identities.store.record_activity.call_count == 2


def test_api_foreign_original_audit_failure_withholds_only_that_source(http, monkeypatch):
    http.flags.foreign_trade_dashboard_v1 = True
    settings = NS(flags=http.flags, foreign_trade_data_root="unused")
    http.app.dependency_overrides[api.get_settings] = lambda: settings
    monkeypatch.setattr(
        "app.api.foreign_trade.read_foreign_trade_snapshot", lambda _: trade_artifact()
    )
    http.identities.store.record_activity.side_effect = RuntimeError("private audit sink")
    response = http.client.get("/api/admin/data-services/catalog")
    assert response.status_code == 200
    assert response.json()["services"]["status"] == "partial"
    assert all(
        item["resource_key"] != "foreign_trade" for item in response.json()["resources"]["items"]
    )
    assert "private audit sink" not in response.text


def test_catalog_has_no_execution_or_write_calls():
    from pathlib import Path
    import ast

    paths = [
        Path(api.__file__),
        Path(api.__file__).parents[1] / "application/data_services/data_service_hub_catalog.py",
    ]
    forbidden = {
        "execute",
        "query",
        "run",
        "publish",
        "sync",
        "preprocess",
        "build_index",
        "list_drafts",
        "save",
        "commit",
    }
    for path in paths:
        tree = ast.parse(path.read_text(encoding="utf-8"))
        assert not [
            node.func.attr
            for node in ast.walk(tree)
            if isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and node.func.attr in forbidden
        ]
