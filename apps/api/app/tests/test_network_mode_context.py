"""Network application boundary with actual SQLite, model releases and owned sessions."""

import hashlib
from dataclasses import replace
from datetime import UTC, datetime, timedelta

import pytest
from pydantic import SecretStr
from sqlalchemy import event, select
from sqlalchemy.exc import OperationalError

from app.application.model_access.model_access_runtime import ModelAccessRuntime
from app.application.access.network_policy_service import NetworkPolicyError, NetworkPolicyService
from app.domain.authorization.capabilities import capabilities_for_roles
from app.domain.identity.models import StoredSession
from app.domain.network_policy.contracts import (
    AttachmentModelPreauthorizationRuleV1,
    EgressCallV1,
    EgressGrantCreateV1,
    NetworkPreferenceV1,
    SourceAuthorizationV1,
    SourceVersionRefV1,
    TurnAdmissionV1,
)
from app.domain.network_policy.targets import DestinationPolicy
from app.domain.query_routing.query_envelope import RuntimeSnapshot
from app.infrastructure.persistence.sqlite_network_policy_store import (
    NetworkPolicyScope,
    SQLiteNetworkPolicyStore,
)
from app.infrastructure.persistence.sqlite_session_message_store import SqliteSessionMessageStore
from app.infrastructure.persistence.tables import NetworkPolicyAuditRow
from app.tests.test_model_access_api import (
    PREFIX,
    _ok,
    _publish,
    _ready,
    _saved_test,
    _write_back,
    harness as shared_harness,
)

harness = shared_harness


def _attachment_rule(h, **changes):
    recipient = next(
        method for method in _availability(h).methods if method.answer_method == "cloud"
    ).recipients[0]
    return AttachmentModelPreauthorizationRuleV1.model_validate(
        {
            "policy_id": "synthetic-deployment",
            "revision": 1,
            "approval_ref": "synthetic-approval",
            "workspace_id": h.scope.workspace_id,
            "data_profile_version": h.runtime.data_profile_version,
            "destination_id": recipient.destination_id,
            "destination_revision": recipient.destination_revision,
            "purposes": ("answer",),
            **changes,
        }
    )


@pytest.fixture
def configured(harness):
    h = harness
    h.draft = _ready(h)
    h.publication = _ok(_publish(h, h.draft))
    h.models = ModelAccessRuntime(h.store, h.scope, tuple(h.service.destinations.values()))
    h.network_store = SQLiteNetworkPolicyStore(h.sessions)
    h.runtime = RuntimeSnapshot(
        release_id="system-release-1",
        configuration_version="system-config-1",
        capability_registry_version="registry-1",
        standard_business_model_version="business-1",
        data_profile_version="runtime-profile-revision-7",
        source_binding_version="sources-3",
    )
    h.network_scope = NetworkPolicyScope(h.scope.workspace_id, h.runtime.data_profile_version)
    h.auth = StoredSession(
        session_id="synthetic-login",
        user_id=h.actor.actor_id,
        created_at=datetime.now(UTC) - timedelta(minutes=1),
        expires_at=datetime.now(UTC) + timedelta(hours=1),
        revoked_at=None,
    )
    h.network_enabled, h.models_enabled, h.search_enabled = True, True, False
    h.original_allowed, h.source_reads, h.sent = True, 0, []
    h.source_facts = ()

    def sources(_):
        h.source_reads += 1
        return h.source_facts

    h.network = NetworkPolicyService(
        h.network_store,
        h.models,
        current_actor=lambda _: h.current,
        current_auth_session=lambda identifier: h.auth if identifier == h.auth.session_id else None,
        source_authorizations=sources,
        original_purpose_authorized=lambda _call, _actor: h.original_allowed,
        network_modes_enabled=lambda: h.network_enabled,
        model_access_enabled=lambda: h.models_enabled,
        web_search_enabled=lambda: h.search_enabled,
    )
    return h


def _availability(h):
    return h.network.availability(h.actor, h.auth.session_id, h.runtime)


def _create(h, method="cloud"):
    preference = NetworkPreferenceV1(
        contract_version="network-policy.v1",
        answer_method=method,
        expected_availability_revision=_availability(h).availability_revision,
    )
    conversation, binding = h.network.create_session(
        preference,
        h.actor,
        h.auth.session_id,
        h.runtime,
        session_type="qa",
        title="Network synthetic conversation",
        request_id="create-context",
        trace_id="trace-context",
    )
    h.conversation, h.binding = conversation, binding
    return _resolve(h)


def _resolve(h, **changes):
    return h.network.resolve_context(
        h.actor,
        h.auth.session_id,
        h.runtime,
        **{
            "session_id": h.conversation.session_id,
            "request_id": "network-request-1",
            "trace_id": "network-trace-1",
            "contract_version": "network-policy.v1",
            "answer_method": "cloud",
            "expected_binding_revision": h.binding.revision,
            **changes,
        },
    )


def _source(kind="conversation_turn", source_id="turn-1", version="v1"):
    return SourceVersionRefV1(
        kind=kind,
        source_id=source_id,
        version=version,
        content_hash=hashlib.sha256(b"Synthetic input").hexdigest(),
    )


def _admit(h, context):
    source = _source()
    h.network_store.record_turn_admission(
        h.network_scope,
        TurnAdmissionV1(
            source=source,
            request_id=context.request_id,
            session_id=context.conversation_session_id,
            network_binding_revision=context.network_binding_revision,
            recipient_set_hash=context.recipient_set_hash,
            purposes=("answer",),
        ),
        actor_id=h.actor.actor_id,
        request_id=context.request_id,
        trace_id=context.trace_id,
    )
    h.source_facts = (
        SourceAuthorizationV1(
            source=source,
            in_request_scope=True,
            currently_readable=True,
            lineage_resolved=True,
        ),
    )
    return source


def _call(h, context, source=None):
    return EgressCallV1(
        call_id="synthetic-call",
        context=context,
        binding=h.models.load(context.model_access_release_id).policy_bindings("cloud")[0],
        input_sources=(source or _admit(h, context),),
        input_text=SecretStr("Synthetic input"),
        input_tokens=3,
        max_input_tokens=1024,
        max_input_bytes=4096,
        deadline=datetime.now(UTC) + timedelta(minutes=5),
    )


def _send(h, call):
    decision = h.network.authorize_call(call)
    h.sent.append(call.call_id)
    return decision


@pytest.mark.parametrize("role", ["viewer", "analyst"])
def test_reader_model_use_does_not_grant_document_egress(configured, role):
    h = configured
    h.actor = h.current = replace(
        h.actor, role_keys=(role,), capability_keys=capabilities_for_roles((role,))
    )
    context = _create(h)
    assert _send(h, _call(h, context)).outcome == "allow"
    source = _source("document", "authorized-knowledge-document")
    h.source_facts = (
        SourceAuthorizationV1(
            source=source, in_request_scope=True, currently_readable=True, lineage_resolved=True
        ),
    )
    with pytest.raises(NetworkPolicyError, match="egress_source_denied"):
        _send(h, _call(h, context, source))
    assert h.sent == ["synthetic-call"]


def test_availability_discloses_auxiliary_recipients_and_uses_physical_model_profile(configured):
    h = configured
    calls = len(h.probe.calls)
    availability = _availability(h)
    methods = {item.answer_method: item for item in availability.methods}
    assert availability.default_answer_method == "cloud"
    assert (
        methods["cloud"].available
        and methods["cloud"].recipients[0].service_host == "api.openai.com"
    )
    assert not methods["intranet"].available and not methods["web_search"].available
    assert h.models.scope.data_profile_id != h.runtime.data_profile_version
    assert len(h.probe.calls) == calls
    h.network.required_purposes = ("answer", "query_rewrite")
    assert not next(
        item for item in _availability(h).methods if item.answer_method == "cloud"
    ).available
    assert len(h.probe.calls) == calls


def test_source_binding_change_requires_fresh_session_preference(configured):
    h = configured
    before = _availability(h)
    h.runtime = h.runtime.model_copy(update={"source_binding_version": "sources-4"})
    after = _availability(h)
    assert before.methods == after.methods
    assert before.availability_revision != after.availability_revision
    with pytest.raises(NetworkPolicyError, match="network_availability_changed"):
        h.network.create_session(
            NetworkPreferenceV1(
                contract_version="network-policy.v1",
                answer_method="cloud",
                expected_availability_revision=before.availability_revision,
            ),
            h.actor,
            h.auth.session_id,
            h.runtime,
            session_type="qa",
            title="Stale source binding",
            request_id="stale-source",
            trace_id="stale-source",
        )
    assert SqliteSessionMessageStore(h.sessions).list_sessions(actor_id=h.actor.actor_id) == []
    assert _create(h).source_binding_version == "sources-4"


def test_bound_availability_revision_can_create_another_controlled_session(configured):
    h = configured
    _create(h)
    bound = h.network.availability(
        h.actor,
        h.auth.session_id,
        h.runtime,
        session_id=h.conversation.session_id,
    )
    unbound = _availability(h)

    assert bound.network_binding_revision == h.binding.revision
    assert bound.availability_revision == unbound.availability_revision

    second, second_binding = h.network.create_session(
        NetworkPreferenceV1(
            contract_version="network-policy.v1",
            answer_method="cloud",
            expected_availability_revision=bound.availability_revision,
        ),
        h.actor,
        h.auth.session_id,
        h.runtime,
        session_type="qa",
        title="Second controlled conversation",
        request_id="switch-answer-method",
        trace_id="switch-answer-method",
    )

    assert second.session_id != h.conversation.session_id
    assert second_binding.answer_method == "cloud"


def test_session_create_context_preserves_system_runtime_ids_and_no_old_history(configured):
    h = configured
    context = _create(h)
    assert context.release_id == "system-release-1"
    assert context.model_access_release_id == h.publication["release"]["release_id"]
    assert context.data_profile_version == h.runtime.data_profile_version
    assert context.source_binding_version == h.runtime.source_binding_version
    assert (
        h.network_store.get_binding(
            h.network_scope, h.conversation.session_id, actor_id=h.actor.actor_id
        )
        == h.binding
    )
    assert (
        SqliteSessionMessageStore(h.sessions).context_history(
            session_id=h.conversation.session_id,
            actor_id=h.actor.actor_id,
            limit=20,
        )
        == []
    )
    for changes in ({"answer_method": "intranet"}, {"expected_binding_revision": 0}):
        with pytest.raises(NetworkPolicyError, match="network_context_changed"):
            _resolve(h, **changes)
    assert h.sent == []


@pytest.mark.parametrize("concurrent_change", ["model_publication", "network_policy"])
def test_session_creation_has_transactional_availability_cas(
    configured, monkeypatch, concurrent_change
):
    h = configured
    availability = _availability(h)
    actual_create = h.network_store.create_bound_session

    def raced(*args, **kwargs):
        if concurrent_change == "model_publication":
            h.store.publish(
                h.scope,
                h.draft["revision"],
                1,
                actor_id=h.actor.actor_id,
                request_id="competing-publish",
                trace_id="competing",
                change_reason="Synthetic race",
            )
        else:
            h.network_store.mark_cutover(
                h.network_scope,
                1,
                actor_id=h.actor.actor_id,
                request_id="competing-cutover",
                trace_id="competing",
            )
        return actual_create(*args, **kwargs)

    monkeypatch.setattr(h.network_store, "create_bound_session", raced)
    with pytest.raises(NetworkPolicyError, match="network_availability_changed"):
        h.network.create_session(
            NetworkPreferenceV1(
                contract_version="network-policy.v1",
                answer_method="cloud",
                expected_availability_revision=availability.availability_revision,
            ),
            h.actor,
            h.auth.session_id,
            h.runtime,
            session_type="qa",
            title="Must not persist",
            request_id="creation-race",
            trace_id="creation-race",
        )
    assert SqliteSessionMessageStore(h.sessions).list_sessions(actor_id=h.actor.actor_id) == []


def test_legacy_cutover_and_flag_rollback_remain_closed_across_profile_versions(configured):
    h = configured
    legacy = dict(session_id="unbound-session", request_id="legacy", trace_id="legacy")
    assert h.network.resolve_context(h.actor, h.auth.session_id, h.runtime, **legacy) is None
    _create(h)
    with pytest.raises(NetworkPolicyError, match="network_context_required"):
        h.network.resolve_context(
            h.actor,
            h.auth.session_id,
            h.runtime,
            **{**legacy, "session_id": h.conversation.session_id},
        )
    h.network_store.mark_cutover(
        h.network_scope, 1, actor_id=h.actor.actor_id, request_id="cutover", trace_id="cutover"
    )
    h.runtime = h.runtime.model_copy(update={"data_profile_version": "new-runtime-profile"})
    with pytest.raises(NetworkPolicyError, match="network_context_changed"):
        _resolve(h)
    h.network_enabled = False
    with pytest.raises(NetworkPolicyError, match="network_modes_unavailable"):
        _resolve(h)
    with pytest.raises(NetworkPolicyError, match="network_context_required"):
        h.network.resolve_context(h.actor, h.auth.session_id, h.runtime, **legacy)
    assert h.network_store.has_cutover(h.scope.workspace_id)


def test_new_model_release_keeps_recipient_context_but_changed_destination_requires_new_session(
    configured,
):
    h = configured
    original_context = _create(h)
    original_call = _call(h, original_context)
    payload = _write_back(h.draft)
    payload["connections"][0]["models"][0]["model_id"] = "updated-synthetic-model"
    second = _ok(h.client.put(PREFIX + "/draft", json=payload))
    _ok(
        h.client.post(
            PREFIX + "/connection-tests",
            json={**_saved_test(second), "model_id": "updated-synthetic-model"},
        )
    )
    _ok(_publish(h, second, activation=1))
    assert _resolve(h).model_access_release_id != original_context.model_access_release_id
    assert _send(h, original_call).outcome == "allow"
    payload = _write_back(second)
    payload["connections"][0]["input"]["base_url"] += "/another-recipient"
    payload["connections"][0]["credential"] = {
        "action": "replace",
        "value": "synthetic-reentered-key",
    }
    third = _ok(h.client.put(PREFIX + "/draft", json=payload))
    _ok(
        h.client.post(
            PREFIX + "/connection-tests",
            json={**_saved_test(third), "model_id": "updated-synthetic-model"},
        )
    )
    _ok(_publish(h, third, activation=2))
    with pytest.raises(NetworkPolicyError, match="network_context_changed"):
        _resolve(h)


@pytest.mark.parametrize("revocation", ["login", "capability_revision", "original_scope"])
def test_actual_call_rechecks_identity_before_resolving_sources(configured, revocation):
    h = configured
    call = _call(h, _create(h))
    if revocation == "login":
        h.auth = replace(h.auth, revoked_at=datetime.now(UTC))
    elif revocation == "capability_revision":
        h.current = replace(h.current, authorization_revision=h.current.authorization_revision + 1)
    else:
        h.original_allowed = False
    with pytest.raises(NetworkPolicyError, match="network_permission_denied"):
        _send(h, call)
    assert h.sent == [] and h.source_reads == 0
    with h.sessions() as session:
        audit = list(
            session.scalars(
                select(NetworkPolicyAuditRow).where(
                    NetworkPolicyAuditRow.operation == "egress_decision"
                )
            )
        )
        assert audit[-1].outcome == "network_permission_denied"


def test_grants_are_exact_and_rechecked_after_revocation_and_source_changes(configured):
    h = configured
    context = _create(h)
    source = _source("document", "source-document")
    h.source_facts = (
        SourceAuthorizationV1(
            source=source, in_request_scope=True, currently_readable=True, lineage_resolved=True
        ),
    )
    call = _call(h, context, source)
    with pytest.raises(NetworkPolicyError, match="egress_source_denied"):
        _send(h, call)
    grant = h.network_store.create_grant(
        h.network_scope,
        EgressGrantCreateV1(
            source_kind="document",
            source_id=source.source_id,
            source_version=source.version,
            content_hash=source.content_hash,
            destination_id=call.binding.destination_id,
            destination_revision=call.binding.destination_revision,
            purpose="answer",
            reason="Synthetic source permission",
        ),
        actor_id=h.actor.actor_id,
        request_id="grant",
        trace_id="grant",
    )
    assert _send(h, call).outcome == "allow"
    h.source_facts = (
        h.source_facts[0].model_copy(
            update={"source": source.model_copy(update={"version": "v2"})}
        ),
    )
    with pytest.raises(NetworkPolicyError, match="source_version_changed"):
        _send(h, call)
    h.source_facts = (
        SourceAuthorizationV1(
            source=source, in_request_scope=True, currently_readable=True, lineage_resolved=True
        ),
    )
    h.network_store.set_grant_status(
        h.network_scope,
        grant.grant_id,
        1,
        "REVOKED",
        actor_id=h.actor.actor_id,
        request_id="revoke",
        trace_id="revoke",
    )
    with pytest.raises(NetworkPolicyError, match="egress_source_denied"):
        _send(h, call)
    assert h.sent == ["synthetic-call"]


def test_original_turn_admission_can_be_reused_but_not_for_a_different_purpose(configured):
    h = configured
    call = _call(h, _create(h))
    assert _send(h, call).outcome == "allow"
    assert (
        _send(
            h,
            call.model_copy(
                update={"context": call.context.model_copy(update={"request_id": "new-turn"})}
            ),
        ).outcome
        == "allow"
    )
    with pytest.raises(NetworkPolicyError, match="purpose_model_unavailable"):
        _send(
            h,
            call.model_copy(
                update={"binding": call.binding.model_copy(update={"purpose": "query_rewrite"})}
            ),
        )
    assert h.sent == ["synthetic-call", "synthetic-call"]


def test_old_unadmitted_display_text_and_changed_source_never_gain_admission(configured):
    h = configured
    call = _call(h, _create(h))
    later = call.model_copy(
        update={"context": call.context.model_copy(update={"request_id": "later-turn"})}
    )
    for changes in (
        {"source_id": "unadmitted-old-message"},
        {"version": "changed"},
        {"content_hash": "b" * 64},
    ):
        changed = call.input_sources[0].model_copy(update=changes)
        h.source_facts = (
            SourceAuthorizationV1(
                source=changed,
                in_request_scope=True,
                currently_readable=True,
                lineage_resolved=True,
            ),
        )
        with pytest.raises(NetworkPolicyError, match="egress_source_denied"):
            _send(h, later.model_copy(update={"input_sources": (changed,)}))
    assert h.sent == []


def test_admitted_history_rechecks_readability_and_cannot_cross_owned_sessions(configured):
    h = configured
    call = _call(h, _create(h))
    original = h.source_facts[0]
    later = call.model_copy(
        update={"context": call.context.model_copy(update={"request_id": "later-turn"})}
    )
    h.source_facts = (original.model_copy(update={"currently_readable": False}),)
    with pytest.raises(NetworkPolicyError, match="egress_source_denied"):
        _send(h, later)
    h.source_facts = (original,)
    other_context = _create(h)
    with pytest.raises(NetworkPolicyError, match="egress_source_denied"):
        _send(h, call.model_copy(update={"context": other_context}))
    assert h.sent == []


def test_audit_failure_blocks_send_and_disabled_connection_blocks_pinned_call(configured):
    h = configured
    call = _call(h, _create(h))

    def fail_audit(_connection, _cursor, statement, _parameters, _context, _many):
        if statement.startswith("INSERT INTO network_policy_audit"):
            raise OperationalError("synthetic audit failure", None, RuntimeError("unavailable"))

    event.listen(h.engine, "before_cursor_execute", fail_audit)
    try:
        with pytest.raises(NetworkPolicyError, match="required_audit_unavailable"):
            _send(h, call)
    finally:
        event.remove(h.engine, "before_cursor_execute", fail_audit)
    h.store.set_connection_disabled(
        h.scope,
        call.binding.connection_id,
        True,
        1,
        actor_id=h.actor.actor_id,
        request_id="disable",
        trace_id="disable",
        reason="Synthetic",
    )
    with pytest.raises(NetworkPolicyError, match="purpose_model_unavailable"):
        _send(h, call)
    assert h.sent == []


def _publish_local_model_with_search(h):
    # Synthetic immutable release fixture; no search provider or network is contacted.
    raw = h.store.get_draft(h.scope)
    local = raw["connections"][0]
    local.update(
        provider_key="ollama",
        adapter_id="ollama",
        base_url="http://127.0.0.1:11434",
        destination_id="local-model",
        credential_ref=None,
        credential_revision=None,
        credential_configured=False,
        credential_source="none",
    )
    search = {
        **local,
        "connection_id": "synthetic-search",
        "display_name": "Synthetic search",
        "provider_key": "brave",
        "adapter_id": "brave_search",
        "service_kind": "search",
        "base_url": "https://api.search.brave.com",
        "destination_id": "external-search",
    }
    raw["connections"].append(search)
    raw["search_service"] = {
        "connection_id": search["connection_id"],
        "connection_revision": search["revision"],
        "adapter_id": "brave_search",
        "timeout_seconds": 10,
        "max_results": 5,
        "max_page_bytes": 1048576,
        "max_total_bytes": 5242880,
        "max_pages": 5,
    }
    h.models.destinations = (
        DestinationPolicy(
            destination_id="local-model",
            destination_revision=1,
            display_name="Local model",
            network_mode="intranet",
            base_url="http://127.0.0.1:11434",
            allowed_ip_ranges=("127.0.0.1/32",),
        ),
        DestinationPolicy(
            destination_id="external-search",
            destination_revision=1,
            display_name="Synthetic search",
            network_mode="connected",
            base_url="https://api.search.brave.com",
        ),
    )
    saved = h.store.save_draft(
        h.scope,
        raw["revision"],
        raw,
        actor_id=h.actor.actor_id,
        request_id="synthetic-mixed-draft",
        trace_id="synthetic-mixed",
        credentials={search["connection_id"]: "synthetic-search-secret"},
    )
    h.store.publish(
        h.scope,
        saved["revision"],
        1,
        actor_id=h.actor.actor_id,
        request_id="synthetic-mixed-publish",
        trace_id="synthetic-mixed",
        change_reason="Synthetic fixture",
    )
    h.actor = h.current = replace(
        h.actor, capability_keys=h.actor.capability_keys - {"network.external_model.use"}
    )
    h.search_enabled = True


def test_local_model_with_external_search_requires_search_permission_only(configured):
    h = configured
    _publish_local_model_with_search(h)
    methods = {item.answer_method: item for item in _availability(h).methods}
    assert methods["web_search"].available
    assert {item.destination_id for item in methods["web_search"].recipients} == {
        "local-model",
        "external-search",
    }
    h.actor = h.current = replace(
        h.actor, capability_keys=h.actor.capability_keys - {"network.web_search.use"}
    )
    methods = {item.answer_method: item for item in _availability(h).methods}
    assert (
        not methods["web_search"].available
        and methods["web_search"].reason_code == "network_permission_denied"
    )
    assert h.sent == []


def test_revocation_between_fact_read_and_decision_audit_overrides_allow(configured, monkeypatch):
    h = configured
    context = _create(h)
    source = _source("document", "revocation-race-document")
    h.source_facts = (
        SourceAuthorizationV1(
            source=source, in_request_scope=True, currently_readable=True, lineage_resolved=True
        ),
    )
    call = _call(h, context, source)
    grant = h.network_store.create_grant(
        h.network_scope,
        EgressGrantCreateV1(
            source_kind="document",
            source_id=source.source_id,
            source_version=source.version,
            content_hash=source.content_hash,
            destination_id=call.binding.destination_id,
            destination_revision=call.binding.destination_revision,
            purpose="answer",
            reason="Synthetic race",
        ),
        actor_id=h.actor.actor_id,
        request_id="race-grant",
        trace_id="race-grant",
    )
    record = h.network_store.record_decision

    def revoke_before_audit(scope, decision, **metadata):
        assert decision.outcome == "allow"
        h.network_store.set_grant_status(
            h.network_scope,
            grant.grant_id,
            1,
            "REVOKED",
            actor_id=h.actor.actor_id,
            request_id="race-revoke",
            trace_id="race-revoke",
        )
        return record(scope, decision, **metadata)

    monkeypatch.setattr(h.network_store, "record_decision", revoke_before_audit)
    with pytest.raises(NetworkPolicyError, match="revision_conflict") as denied:
        _send(h, call)
    assert denied.value.status == 409 and h.sent == []
    with h.sessions() as session:
        audit = session.scalar(
            select(NetworkPolicyAuditRow).where(
                NetworkPolicyAuditRow.operation == "egress_decision"
            )
        )
        assert audit.outcome == "revision_conflict"
        assert audit.policy_revision == h.network_store.get_state(h.network_scope)["revision"]


def test_attachment_policy_preparation_and_live_revocation(configured, monkeypatch):
    h = configured
    h.actor = h.current = replace(
        h.actor,
        capability_keys=frozenset(
            key for key in h.actor.capability_keys if key != "network.egress_grant.manage"
        ),
    )
    before = _availability(h)
    rule = _attachment_rule(h)
    h.network.attachment_preauthorizations = lambda: (rule,)
    probes = len(h.probe.calls)
    prepared = _availability(h)
    assert prepared.attachment_preauthorization is not None
    assert prepared.availability_revision != before.availability_revision
    assert len(h.probe.calls) == probes and h.source_reads == 0
    context = _create(h)
    original = SourceVersionRefV1(
        kind="attachment",
        source_id="original:fixture-file",
        version="sha256:" + "a" * 64,
        content_hash="a" * 64,
    )
    h.source_facts = (
        SourceAuthorizationV1(
            source=original, in_request_scope=True, currently_readable=True, lineage_resolved=True
        ),
    )
    call = _call(h, context, original)
    grant_reads = []
    old_grants = h.network_store.list_grants

    def count_grants(*args, **kwargs):
        grant_reads.append(kwargs)
        return old_grants(*args, **kwargs)

    monkeypatch.setattr(h.network_store, "list_grants", count_grants)
    assert _send(h, call).outcome == "allow"
    assert not grant_reads
    with h.sessions() as session:
        operations = set(session.scalars(select(NetworkPolicyAuditRow.operation)))
        assert {
            "attachment_policy",
            "attachment_policy_sources",
            "attachment_policy_destination",
        } <= operations
    # The prepared browser hint is not authority for a later call.
    h.original_allowed = False
    with pytest.raises(NetworkPolicyError, match="network_permission_denied"):
        _send(h, call.model_copy(update={"call_id": "revoked-purpose"}))
    h.original_allowed = True
    h.network.attachment_preauthorizations = lambda: ()
    with pytest.raises(NetworkPolicyError, match="egress_source_denied"):
        _send(h, call.model_copy(update={"call_id": "disabled-preauthorization"}))
    assert h.sent == [call.call_id] and len(grant_reads) == 1


def test_attachment_policy_hint_is_scope_filtered_and_order_stable(configured):
    h = configured
    first = _attachment_rule(h)
    second = first.model_copy(update={"policy_id": "second-policy"})
    h.network.attachment_preauthorizations = lambda: (first, second)
    one = _availability(h)
    h.network.attachment_preauthorizations = lambda: (second, first)
    two = _availability(h)
    assert one == two
    h.network.attachment_preauthorizations = lambda: (
        first.model_copy(update={"workspace_id": "another"}),
    )
    assert _availability(h).attachment_preauthorization is None
    h.network.attachment_preauthorizations = lambda: (
        first.model_copy(update={"destination_revision": 999}),
    )
    assert _availability(h).attachment_preauthorization is None
    h.current = replace(h.actor, capability_keys=frozenset())
    h.network.attachment_preauthorizations = lambda: (first,)
    assert _availability(h).attachment_preauthorization is None


def test_attachment_policy_hint_does_not_relabel_a_retained_session_recipient(configured):
    h = configured
    rule = _attachment_rule(h)
    h.network.attachment_preauthorizations = lambda: (rule,)
    _create(h)

    def bound_availability():
        return h.network.availability(
            h.actor, h.auth.session_id, h.runtime, h.conversation.session_id
        )

    assert bound_availability().attachment_preauthorization is not None
    payload = _write_back(h.draft)
    payload["connections"][0]["input"]["base_url"] += "/another-recipient"
    payload["connections"][0]["credential"] = {
        "action": "replace",
        "value": "synthetic-reentered-key",
    }
    changed = _ok(h.client.put(PREFIX + "/draft", json=payload))
    _ok(h.client.post(PREFIX + "/connection-tests", json=_saved_test(changed)))
    _ok(_publish(h, changed, activation=1))
    assert _availability(h).attachment_preauthorization is not None
    assert bound_availability().network_binding_revision == h.binding.revision
    assert bound_availability().attachment_preauthorization is None
    with pytest.raises(NetworkPolicyError, match="network_context_changed"):
        _resolve(h)
    assert h.sent == []
