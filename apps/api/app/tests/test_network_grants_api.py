"""Grant HTTP routes use real source checks, SQLite and owned attachment catalog."""

from dataclasses import replace
from types import SimpleNamespace

import pytest
from sqlalchemy import event, select
from sqlalchemy.exc import OperationalError

from app.api import network_grants as api
from app.api.knowledge_bases import get_readable_knowledge_base_service
from app.application.bootstrap.container import get_container
from app.application.knowledge_base.readable_knowledge_base_service import (
    ReadableKnowledgeBaseService,
)
from app.core.config import FeatureFlags, get_settings
from app.infrastructure.persistence.sqlite_chat_attachment_catalog import (
    SqliteChatAttachmentCatalog,
)
from app.infrastructure.persistence.tables import EgressGrantRow, NetworkPolicyAuditRow
from app.tests.test_network_source_service import (
    _grant,
    configured as shared_configured,
    harness as shared_harness,
    sources as shared_sources,
)
from app.tests.test_network_mode_context import _call
from app.tests.test_readable_knowledge_base_service import (
    _AuthorizationStore,
    _Availability,
    _authorization,
    _record,
    _resource,
)

configured, harness, sources = shared_configured, shared_harness, shared_sources
PATH = "/api/admin/network-policy/egress-grants"


@pytest.fixture
def grants(sources, monkeypatch):
    h = sources
    h.current = replace(
        h.current,
        capability_keys=h.current.capability_keys
        | {"knowledge.kb.read", "knowledge.query.execute"},
    )
    h.actor = h.current
    h.api_network_enabled = h.api_models_enabled = True
    h.authz = _AuthorizationStore(
        replace(
            _authorization(resources=(_resource(),)),
            actor_id=h.actor.actor_id,
            authorization_revision=h.actor.authorization_revision,
        )
    )
    h.readable_service = ReadableKnowledgeBaseService(
        resource_authorization=h.authz,
        availability=_Availability((_record(),)),
        authorization_mode="enforce",
    )
    h.catalog = SqliteChatAttachmentCatalog(h.sessions)
    record, _ = h.manifests._manifests["att-1"]
    h.catalog.reserve(record, "a" * 64, None)
    h.catalog.publish("att-1", h.actor.actor_id)
    h.container = SimpleNamespace(
        state_sessions=h.sessions,
        knowledge_base_version_store=h.sources.versions,
        temporary_attachment_scope_resolver=h.attachments,
        chat_attachment_store=SimpleNamespace(catalog=h.catalog),
        document_available=lambda kb, doc: h.readable and kb == "kb-1" and doc == "doc-1",
        runtime_snapshot_provider=SimpleNamespace(freeze=lambda _: h.runtime),
    )
    app = h.client.app
    app.include_router(api.router)
    app.dependency_overrides[get_container] = lambda: h.container
    app.dependency_overrides[get_readable_knowledge_base_service] = lambda: h.readable_service
    app.dependency_overrides[get_settings] = lambda: SimpleNamespace(
        flags=FeatureFlags(
            _env_file=None,
            network_modes_v1=h.api_network_enabled,
            model_access_v1=h.api_models_enabled,
        ),
        canonical_organization_id=h.scope.workspace_id,
    )
    monkeypatch.setattr(api, "get_model_access_service", lambda *_: h.service)
    h.probe_count = len(h.probe.calls)
    return h


def _create(h, **changes):
    return h.client.post(PATH, json={**_grant(h).model_dump(mode="json"), **changes})


def test_grant_routes_create_page_revoke_and_conflict_without_internal_scope(grants):
    h = grants
    response = _create(h)
    assert response.status_code == 201, response.text
    grant = response.json()
    assert grant["source_id"] == "doc-1" and grant["approved_by"] == h.actor.actor_id
    assert "workspace_id" not in grant and "data_profile_version" not in grant
    listed = h.client.get(PATH, params={"source_kind": "document", "source_id": "doc-1"})
    assert listed.status_code == 200 and listed.json()["items"] == [grant]
    patched = h.client.patch(
        f"{PATH}/{grant['grant_id']}", json={"status": "REVOKED", "expected_revision": 1}
    )
    assert patched.status_code == 200 and patched.json()["revision"] == 2
    conflict = h.client.patch(
        f"{PATH}/{grant['grant_id']}", json={"status": "ACTIVE", "expected_revision": 1}
    )
    assert conflict.status_code == 409 and conflict.json()["detail"]["code"] == "revision_conflict"
    assert h.authz.resolve_calls and len(h.probe.calls) == h.probe_count


def test_current_resource_authorization_and_live_document_guard_both_apply(grants):
    h = grants
    grant = _create(h).json()
    h.authz.result = replace(h.authz.result, authorized_resources=())
    assert h.client.get(PATH).json()["items"] == []
    assert _create(h).status_code == 403
    # Revoke still works after read scope is revoked.
    assert (
        h.client.patch(
            f"{PATH}/{grant['grant_id']}", json={"status": "REVOKED", "expected_revision": 1}
        ).status_code
        == 200
    )
    h.authz.result = replace(h.authz.result, authorized_resources=(_resource(),))
    h.readable = False
    assert _create(h).status_code == 403
    assert len(h.probe.calls) == h.probe_count


def test_grant_management_is_independent_and_rechecked(grants):
    h = grants
    h.actor = replace(
        h.actor, capability_keys=h.actor.capability_keys - {"network.egress_grant.manage"}
    )
    assert _create(h).status_code == 403
    h.actor = h.current
    h.current = replace(
        h.current, capability_keys=h.current.capability_keys - {"network.egress_grant.manage"}
    )
    assert _create(h).status_code == 403
    assert h.network_store.list_grants(h.network_scope)["items"] == ()


def test_session_only_feature_off_and_safe_bounded_validation(grants):
    h = grants
    h.logged_in = False
    assert h.client.get(PATH, headers={"X-API-Key": "synthetic"}).status_code == 401
    h.logged_in = True
    h.actor = replace(h.actor, credential_kind="legacy_api_key")
    assert _create(h).status_code == 403
    h.actor = h.current
    h.api_network_enabled = False
    assert _create(h).status_code == 503
    h.api_network_enabled = True
    private = "SYNTHETIC-PRIVATE-INPUT"
    response = _create(h, workspace_id=private)
    assert response.status_code == 422 and private not in response.text
    assert h.client.get(PATH, params={"limit": 101}).status_code == 422
    assert h.client.post(PATH, content="x" * 16385).status_code == 413
    assert len(h.probe.calls) == h.probe_count


def test_attachment_session_is_resolved_from_owned_catalog(grants):
    h = grants
    binding = h.attachments.resolve(
        actor_id=h.actor.actor_id, session_id=h.conversation.session_id, attachment_refs=("att-1",)
    ).manifest_bindings[0]
    payload = _grant(h, h.sources.attachment_source(binding)).model_dump(mode="json")
    assert "session_id" not in payload
    response = h.client.post(PATH, json=payload)
    assert response.status_code == 201, response.text
    assert h.manifests.calls[-1] == ("att-1", h.actor.actor_id, h.conversation.session_id)
    h.catalog.revoke("att-1", h.actor.actor_id)
    assert h.client.post(PATH, json=payload).status_code == 403
    assert h.client.get(PATH, params={"source_kind": "attachment"}).json()["items"] == []


def test_runtime_scope_changes_do_not_leak_or_modify_other_profile(grants):
    h = grants
    grant = _create(h).json()
    h.runtime = h.runtime.model_copy(update={"data_profile_version": "profile-other"})
    assert h.client.get(PATH).json()["items"] == []
    response = h.client.patch(
        f"{PATH}/{grant['grant_id']}", json={"status": "REVOKED", "expected_revision": 1}
    )
    assert response.status_code == 404
    assert h.network_store.get_grant(h.network_scope, grant["grant_id"]).status == "ACTIVE"


def test_stale_version_destination_and_disabled_model_cannot_create_grant(grants):
    h = grants
    assert _create(h, content_hash="b" * 64).status_code == 409
    assert _create(h, destination_revision=2).status_code == 409
    h.api_models_enabled = False
    assert _create(h).status_code == 503
    assert h.network_store.list_grants(h.network_scope)["items"] == ()


def test_audit_failure_rolls_back_grant_and_returns_safe_error(grants):
    h = grants

    def fail_audit(_conn, _cursor, statement, _parameters, _context, _executemany):
        if statement.startswith("INSERT INTO network_policy_audit"):
            raise OperationalError("synthetic sensitive database error", {}, None)

    event.listen(h.engine, "before_cursor_execute", fail_audit)
    try:
        response = _create(h)
    finally:
        event.remove(h.engine, "before_cursor_execute", fail_audit)
    assert response.status_code == 503 and "sensitive database" not in response.text
    with h.sessions() as session:
        assert session.scalar(select(EgressGrantRow)) is None
    assert len(h.probe.calls) == h.probe_count


def test_read_operation_records_audit_and_page_limit(grants):
    h = grants
    assert _create(h).status_code == 201
    assert _create(h).status_code == 201
    first = h.client.get(PATH, params={"limit": 1}).json()
    assert len(first["items"]) == 1 and first["next_cursor"]
    second = h.client.get(PATH, params={"limit": 1, "cursor": first["next_cursor"]}).json()
    assert len(second["items"]) == 1 and second["next_cursor"] is None
    with h.sessions() as session:
        assert any(
            item.operation == "list_grants"
            for item in session.scalars(select(NetworkPolicyAuditRow))
        )


def test_shared_builder_preserves_pinned_publication_and_original_request_scope(
    grants, monkeypatch
):
    h = grants
    snapshot = h.models.freeze()
    service = api.build_network_source_service(
        h.container,
        SimpleNamespace(flags=FeatureFlags(_env_file=None, model_access_v1=True)),
        h.models,
        lambda _: h.current,
        original_scope_contains=lambda call, source, kb: (
            h.original
            and call.context == h.context
            and source == h.document_source
            and kb == "kb-1"
        ),
        snapshot=snapshot,
        readable=h.readable_service,
    )
    monkeypatch.setattr(h.models, "freeze", lambda: pytest.fail("must retain pinned publication"))
    assert service.current_destination_bindings() == snapshot.policy_bindings("cloud")
    call = _call(h, h.context, h.document_source)
    assert service.source_authorizations(call, document_lineages=(h.lineage,))[0].in_request_scope
    h.original = False
    assert not service.source_authorizations(call, document_lineages=(h.lineage,))[
        0
    ].in_request_scope
