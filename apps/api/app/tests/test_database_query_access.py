"""Independent database authorization wiring and fault injection tests."""

from dataclasses import replace
from datetime import timedelta
from types import SimpleNamespace

import pytest

from app.application.access.database_query_access import (
    AuthorizedDatabaseQueryService,
    DatabaseQueryAccessDenied,
    DatabaseQueryAccessFactory,
)
from app.application.data_services.database_source_catalog import (
    database_query_source_bindings,
    with_database_query_sources,
)
from app.application.data_services.db_service import DbService
from app.core.app_config import DatabaseSlotConfig
from app.domain.agent_run.registry import AgentRunRegistry, SourceRegistration
from app.domain.db.catalog import QueryCatalog, build_query_catalog
from app.domain.db.executor import InMemorySqlExecutor
from app.domain.query_routing.scope_grant import AuthorizedScopeGrant
from app.domain.query_routing.hashing import canonical_sha256
from app.tests.audit_fakes import RecordingAuditSink
from app.tests.test_db_catalog_policy import _config_with_catalog, _order_catalog_item
from app.tests.test_route_plan_fixtures import NOW, _env
from app.tests.test_fixed_e0_primary_contract import _route_plan

QUERY = "订单 RD0792504250068 详情"


def binding_plan(grant, envelope):
    plan = _route_plan()
    return plan.model_copy(
        update={
            "request_ref": plan.request_ref.model_copy(
                update={
                    "request_id": grant.request_id,
                    "trace_id": grant.trace_id,
                    "query_envelope_hash": canonical_sha256(envelope),
                }
            ),
            "query_resolution": plan.query_resolution.model_copy(update={"effective_query": QUERY}),
            "scope": plan.scope.model_copy(update={"authorized_scope_grant_ref": grant.to_ref()}),
            "goals": (
                plan.goals[0].model_copy(
                    update={
                        "goal_type": "business.order.lookup",
                        "domain": "business",
                        "standalone_query": QUERY,
                    }
                ),
            ),
        }
    )


def access_fixture():
    envelope = _env("database-access-test")
    envelope = envelope.model_copy(
        update={
            "actor_context": envelope.actor_context.model_copy(
                update={
                    "actor_id": "employee-1",
                    "role": "viewer",
                    "identity_version": "identity.v1",
                    "auth_session_id": "session-1",
                    "authorization_revision": 12,
                }
            )
        }
    )
    grant = AuthorizedScopeGrant(
        grant_id="db-grant",
        request_id="database-access-test",
        trace_id="database-access-test",
        actor_id="employee-1",
        role="viewer",
        authorization_mode="enforce",
        authorization_revision=12,
        workspace="business",
        capability_registry_version="cap-v1",
        data_profile_version="profile-v1",
        source_binding_version="binding-v1",
        requested_goal_types=("business.order.lookup",),
        authorized_goal_types=("business.order.lookup",),
        authorized_capability_ids=("business_lookup",),
        authorized_source_ids=("sales_db",),
        scope_outcome="full",
        issued_at=NOW,
        expires_at=NOW + timedelta(minutes=5),
    )
    state = SimpleNamespace(
        now=NOW,
        databases=("sales_db",),
        user=SimpleNamespace(user_id="employee-1", role="viewer", is_active=True),
        session=SimpleNamespace(
            user_id="employee-1",
            session_id="session-1",
            revoked_at=None,
            expires_at=NOW + timedelta(hours=1),
        ),
        formal=SimpleNamespace(
            authorization_revision=12, capability_keys={"business.analytics.execute"}
        ),
    )
    state.resources = SimpleNamespace(
        authorization_revision=12,
        database_source_ids=lambda: state.databases,
    )
    identity = SimpleNamespace(
        get_user=lambda _actor_id: state.user,
        get_session=lambda _session_id: state.session,
        roles=SimpleNamespace(resolve_user_authorization=lambda _actor_id: state.formal),
    )
    resources = SimpleNamespace(resolve=lambda **_kwargs: state.resources)
    catalog = build_query_catalog(_config_with_catalog(_order_catalog_item()))
    factory = DatabaseQueryAccessFactory(
        catalog=catalog,
        identity_reader=identity,
        resource_reader=resources,
        clock=lambda: state.now,
    )
    return (
        factory.bind(
            grant=grant, envelope=envelope, route_plan=binding_plan(grant, envelope), query=QUERY
        ),
        state,
        factory,
    )


def test_database_only_user_does_not_require_knowledge_capability():
    access, state, _factory = access_fixture()
    assert "knowledge.query.execute" not in state.formal.capability_keys
    assert not access.grant.knowledge_query_capability_granted
    access.revalidate()
    sink = RecordingAuditSink()
    service = AuthorizedDatabaseQueryService(
        DbService(
            InMemorySqlExecutor({("sales_order", "RD0792504250068"): [["RD0792504250068"]]}),
            catalog=access.catalog,
            observability_sink=sink,
        ),
        access,
    )
    result = service.query(QUERY, role="viewer", request_id=access.grant.request_id)
    assert result.rows == [["RD0792504250068"]]
    assert len(sink.records) == 1 and sink.records[0].outcome == "ok"


@pytest.mark.parametrize(
    "field,value",
    [
        ("actor_id", "another-user"),
        ("role", "admin"),
        ("request_id", "other-request"),
        ("trace_id", "other-trace"),
        ("authorization_mode", "legacy"),
        ("authorization_revision", 11),
        ("authorized_source_ids", ("other-db",)),
        ("authorized_source_ids", ("sales_db", "other-db")),
        ("authorized_goal_types", ("knowledge.question_answer",)),
        ("authorized_capability_ids", ("knowledge_search",)),
        ("knowledge_base_ids", ("policy",)),
        ("document_ids", ("doc-1",)),
        ("attachment_refs", ("att-1",)),
    ],
)
def test_request_grant_mismatch_cannot_become_database_authority(field, value):
    access, _state, _factory = access_fixture()
    corrupted = replace(access, grant=access.grant.model_copy(update={field: value}))
    with pytest.raises(DatabaseQueryAccessDenied):
        corrupted.revalidate()


@pytest.mark.parametrize(
    "field,value",
    [
        ("actor_id", "another-user"),
        ("auth_session_id", "another-session"),
        ("identity_version", "identity.v2"),
        ("authorization_revision", 11),
        ("role", "admin"),
    ],
)
def test_forged_actor_or_auth_session_is_rejected(field, value):
    access, _state, _factory = access_fixture()
    envelope = access.envelope.model_copy(
        update={
            "actor_context": access.envelope.actor_context.model_copy(
                update={field: value},
            )
        }
    )
    with pytest.raises(DatabaseQueryAccessDenied):
        replace(access, envelope=envelope).revalidate()


@pytest.mark.parametrize(
    "fault",
    [
        "user_disabled",
        "user_deleted",
        "session_deleted",
        "session_revoked",
        "session_expired",
        "session_wrong_user",
        "resource_revision_changed",
        "formal_revision_changed",
        "capability_revoked",
        "resource_expired_without_revision_change",
        "grant_expired",
        "grant_not_yet_issued",
    ],
)
def test_current_identity_authorization_and_natural_expiry_are_rechecked(fault):
    access, state, _factory = access_fixture()
    if fault == "user_disabled":
        state.user.is_active = False
    elif fault == "user_deleted":
        state.user = None
    elif fault == "session_deleted":
        state.session = None
    elif fault == "session_revoked":
        state.session.revoked_at = NOW
    elif fault == "session_expired":
        state.session.expires_at = NOW
    elif fault == "session_wrong_user":
        state.session.user_id = "other-user"
    elif fault == "resource_revision_changed":
        state.resources.authorization_revision += 1
    elif fault == "formal_revision_changed":
        state.formal.authorization_revision += 1
    elif fault == "capability_revoked":
        state.formal.capability_keys = set()
    elif fault == "resource_expired_without_revision_change":
        state.databases = ()
    elif fault == "grant_expired":
        state.now = access.grant.expires_at
    elif fault == "grant_not_yet_issued":
        state.now = NOW - timedelta(seconds=1)
    with pytest.raises(DatabaseQueryAccessDenied):
        access.revalidate()


@pytest.mark.parametrize(
    "field,value",
    [
        ("row_filters", {"admin": "STATE=1"}),
        ("role_fields", {"admin": ("ORDERNUM",)}),
        ("role_fields", {"viewer": ()}),
    ],
)
def test_missing_catalog_row_or_field_policy_never_means_unrestricted(field, value):
    access, _state, factory = access_fixture()
    item = replace(access.catalog.all()[0], **{field: value})
    factory.catalog = QueryCatalog([item])
    with pytest.raises(DatabaseQueryAccessDenied) as error:
        factory.bind(
            grant=access.grant,
            envelope=access.envelope,
            query=QUERY,
            route_plan=binding_plan(access.grant, access.envelope),
        )
    assert error.value.code == "governed_database_policy_unresolved"


def test_catalog_change_after_binding_invalidates_access():
    access, _state, _factory = access_fixture()
    access.catalog._items[0] = replace(
        access.catalog.all()[0], sql="SELECT ORDERNUM FROM other_table"
    )
    with pytest.raises(DatabaseQueryAccessDenied):
        access.revalidate()


def test_adapter_cannot_replace_the_bound_business_identifier():
    access, _state, _factory = access_fixture()
    service = AuthorizedDatabaseQueryService(
        SimpleNamespace(
            query=lambda *args, **kwargs: pytest.fail(
                "query mismatch must fail before service execution",
            )
        ),
        access,
    )
    with pytest.raises(DatabaseQueryAccessDenied) as error:
        service.query(
            "订单 RD0792504250069 详情", role="viewer", request_id=access.grant.request_id
        )
    assert error.value.code == "governed_database_query_mismatch"


def test_revocation_during_sql_blocks_data_and_still_audits_attempted_read():
    access, state, _factory = access_fixture()
    sink = RecordingAuditSink()

    class RevokingExecutor:
        def execute(self, _query):
            state.databases = ()
            return [["RD0792504250068"]]

    service = AuthorizedDatabaseQueryService(
        DbService(
            RevokingExecutor(),
            catalog=access.catalog,
            observability_sink=sink,
        ),
        access,
    )
    with pytest.raises(DatabaseQueryAccessDenied):
        service.query(QUERY, role="viewer", request_id=access.grant.request_id)
    assert len(sink.records) == 1, "SQL was executed; refusing output must not omit mandatory audit"
    assert sink.records[0].outcome == "denied"


def test_wrong_catalog_instance_cannot_execute_different_sql_with_same_id():
    access, _state, _factory = access_fixture()
    catalog = QueryCatalog(
        [
            replace(
                access.catalog.all()[0],
                sql=("SELECT ORDERNUM FROM private_orders WHERE ORDERNUM=:order_no"),
            )
        ]
    )
    calls = []

    class Executor:
        def execute(self, query):
            calls.append(query)
            return [["unexpected private record"]]

    service = AuthorizedDatabaseQueryService(
        DbService(
            Executor(),
            catalog=catalog,
            observability_sink=RecordingAuditSink(),
        ),
        access,
    )
    try:
        result = service.query(QUERY, role="viewer", request_id=access.grant.request_id)
    except DatabaseQueryAccessDenied:
        result = None
    assert not calls, "same query ID does not authorize a different SQL template or policy"
    assert result is None or result.rows == []


@pytest.mark.parametrize("field", ["row_policy_refs", "field_policy_refs"])
def test_unresolved_grant_policy_references_cannot_be_ignored(field):
    access, _state, factory = access_fixture()
    with pytest.raises(DatabaseQueryAccessDenied):
        grant = access.grant.model_copy(update={field: ("unresolved-policy",)})
        factory.bind(
            grant=grant,
            envelope=access.envelope,
            query=QUERY,
            route_plan=binding_plan(grant, access.envelope),
        )


def test_source_binding_and_catalog_share_first_match_semantics():
    catalog = QueryCatalog(
        [
            _replace
            for _replace in (
                replace(
                    build_query_catalog(_config_with_catalog(_order_catalog_item())).all()[0],
                    id="first",
                    db_slot="first-db",
                ),
                replace(
                    build_query_catalog(_config_with_catalog(_order_catalog_item())).all()[0],
                    id="second",
                    db_slot="second-db",
                ),
            )
        ]
    )
    assert database_query_source_bindings(catalog)["sales_order"] == "first-db"


@pytest.mark.parametrize("fault", ["query", "request", "trace", "envelope", "grant", "disposition"])
def test_factory_binds_to_authoritative_routing_artifacts(fault):
    access, _state, factory = access_fixture()
    plan = binding_plan(access.grant, access.envelope)
    query = QUERY
    if fault == "query":
        query = "订单 RD0792504250069 详情"
    elif fault == "request":
        plan = plan.model_copy(
            update={
                "request_ref": plan.request_ref.model_copy(update={"request_id": "other-request"})
            }
        )
    elif fault == "trace":
        plan = plan.model_copy(
            update={"request_ref": plan.request_ref.model_copy(update={"trace_id": "other-trace"})}
        )
    elif fault == "envelope":
        plan = plan.model_copy(
            update={
                "request_ref": plan.request_ref.model_copy(update={"query_envelope_hash": "0" * 64})
            }
        )
    elif fault == "grant":
        plan = plan.model_copy(
            update={
                "scope": plan.scope.model_copy(
                    update={
                        "authorized_scope_grant_ref": access.grant.model_copy(
                            update={"grant_id": "other-grant"}
                        ).to_ref()
                    }
                )
            }
        )
    elif fault == "disposition":
        plan = plan.model_copy(update={"disposition": "clarify"})
    with pytest.raises(DatabaseQueryAccessDenied) as error:
        factory.bind(grant=access.grant, envelope=access.envelope, query=query, route_plan=plan)
    assert error.value.code == "governed_database_query_mismatch"


@pytest.mark.parametrize("fault", ["identity", "formal", "resources", "catalog"])
def test_unavailable_security_dependencies_fail_closed(fault):
    access, _state, _factory = access_fixture()

    def unavailable(*_args, **_kwargs):
        raise OSError("synthetic security dependency failure")

    if fault == "identity":
        access.identity_reader.get_user = unavailable
    elif fault == "formal":
        access.identity_reader.roles.resolve_user_authorization = unavailable
    elif fault == "resources":
        access.resource_reader.resolve = unavailable
    elif fault == "catalog":
        access.catalog.resolve = unavailable
    with pytest.raises(DatabaseQueryAccessDenied) as error:
        access.revalidate()
    assert error.value.code == "governed_database_security_unavailable"


@pytest.mark.parametrize(
    "config",
    [
        None,
        DatabaseSlotConfig(enabled=False),
        DatabaseSlotConfig(enabled=True),
        DatabaseSlotConfig(
            enabled=True, host="127.0.0.1", user="synthetic", database="sample", readonly=False
        ),
    ],
)
def test_unavailable_or_writable_database_source_is_not_executable(config):
    catalog = build_query_catalog(_config_with_catalog(_order_catalog_item()))
    registry = with_database_query_sources(
        AgentRunRegistry(), catalog, {} if config is None else {"sales_db": config}
    )
    assert registry.enabled_source("sales_db") is None
    assert registry.sources[0].status == "disabled"


def test_database_source_cannot_overwrite_existing_knowledge_binding():
    catalog = build_query_catalog(_config_with_catalog(_order_catalog_item()))
    registry = AgentRunRegistry(
        sources=[
            SourceRegistration(
                source_id="sales_db",
                display_name="knowledge",
                source_type="knowledge",
                status="enabled",
            )
        ]
    )
    with pytest.raises(ValueError, match="conflicts"):
        with_database_query_sources(registry, catalog, {})
