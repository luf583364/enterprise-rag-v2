"""Synthetic policy matrix: no source, role, version or mode silently grants egress."""

from dataclasses import replace
from datetime import UTC, datetime, timedelta

import pytest
from pydantic import ValidationError

from app.application.access.effective_capability_service import AuthorizationContext
from app.domain.identity.models import StoredSession, UserStatus
from app.domain.network_policy.contracts import (
    EgressCallV1,
    EgressGrantCreateV1,
    NetworkPolicyFactsV1,
    NetworkPreferenceV1,
    PurposeDestinationBindingV1,
    ResolvedNetworkContextV1,
    ScopedEgressGrantV1,
    SessionNetworkBindingV1,
    SourceAuthorizationV1,
    SourceVersionRefV1,
    TurnAdmissionV1,
)
from app.domain.network_policy.policy import authorize_egress, contains_obvious_credentials
from app.domain.network_policy.targets import DestinationPolicy

NOW = datetime(2026, 9, 14, 12, tzinfo=UTC)


def source(kind="document", identifier="source-1"):
    return SourceVersionRefV1(kind=kind, source_id=identifier, version="v1", content_hash="a" * 64)


def authorized_source(ref, **changes):
    return SourceAuthorizationV1(
        source=ref,
        in_request_scope=True,
        currently_readable=True,
        lineage_resolved=True,
        **changes,
    )


def state(*, method="cloud", purpose="answer", internal=False):
    actor = AuthorizationContext(
        actor_id="actor-1",
        actor_username="synthetic",
        user_status=UserStatus.ACTIVE,
        role_keys=("admin",),
        capability_keys=frozenset({"network.external_model.use", "network.web_search.use"}),
        authorization_revision=3,
    )
    auth = StoredSession(
        "auth-1", "actor-1", NOW - timedelta(minutes=5), NOW + timedelta(hours=1), None
    )
    session = SessionNetworkBindingV1(
        session_id="chat-1",
        actor_id=actor.actor_id,
        workspace_id="workspace-1",
        data_profile_version="profile-1",
        answer_method=method,
        recipient_set_hash="b" * 64,
        revision=1,
        created_at=NOW - timedelta(minutes=1),
    )
    context = ResolvedNetworkContextV1(
        schema_version="resolved-network-context.v1",
        request_id="request-1",
        trace_id="trace-1",
        actor_id=actor.actor_id,
        auth_session_id=auth.session_id,
        workspace_id=session.workspace_id,
        conversation_session_id=session.session_id,
        network_binding_revision=session.revision,
        answer_method=method,
        recipient_set_hash=session.recipient_set_hash,
        release_id="runtime-release-1",
        data_profile_version=session.data_profile_version,
        source_binding_version="sources-1",
        model_access_release_id="models-release-1",
        authorization_revision=actor.authorization_revision,
        network_policy_revision=1,
    )
    binding = PurposeDestinationBindingV1(
        model_access_release_id=context.model_access_release_id,
        purpose=purpose,
        network_mode="intranet" if method == "intranet" else "connected",
        connection_id="connection-1",
        connection_revision=1,
        credential_revision=1,
        model_entry_id=None if purpose == "web_search" else "model-1",
        model_revision=None if purpose == "web_search" else 1,
        destination_id="destination-1",
        destination_revision=1,
    )
    document = source()
    call = EgressCallV1(
        call_id="call-1",
        context=context,
        binding=binding,
        input_sources=[document],
        input_text="Synthetic body",
        input_tokens=10,
        max_input_tokens=20,
        max_input_bytes=1000,
        deadline=NOW + timedelta(seconds=10),
    )
    grant = ScopedEgressGrantV1(
        source_kind="document",
        source_id=document.source_id,
        source_version=document.version,
        content_hash=document.content_hash,
        destination_id=binding.destination_id,
        destination_revision=binding.destination_revision,
        purpose=purpose,
        reason="Synthetic review",
        grant_id="grant-1",
        status="ACTIVE",
        revision=1,
        approved_by="reviewer-1",
        approved_at=NOW - timedelta(seconds=1),
        workspace_id=context.workspace_id,
        data_profile_version=context.data_profile_version,
    )
    facts = NetworkPolicyFactsV1(
        workspace_id=context.workspace_id,
        data_profile_version=context.data_profile_version,
        network_policy_revision=1,
        session_binding=session,
        purpose_bindings=[binding],
        destinations=[
            DestinationPolicy(
                destination_id=binding.destination_id,
                destination_revision=1,
                display_name="Synthetic recipient",
                network_mode="intranet" if internal else "connected",
                base_url="https://synthetic.example.test/v1",
            )
        ],
        sources=[authorized_source(document)],
        grants=[grant],
        original_purpose_authorized=True,
        audit_available=True,
    )
    return call, facts, actor, auth


def evaluate(call, facts, actor, auth):
    return authorize_egress(call, facts, actor=actor, auth_session=auth, now=NOW)


@pytest.mark.parametrize("method", ["intranet", "cloud", "web_search"])
@pytest.mark.parametrize("internal", [True, False])
@pytest.mark.parametrize("purpose", ["answer", "web_search"])
def test_answer_mode_destination_and_search_matrix(method, internal, purpose):
    call, facts, actor, auth = state(method=method, purpose=purpose, internal=internal)
    allowed = (method != "intranet" or internal) and (
        purpose != "web_search" or method == "web_search"
    )
    assert (evaluate(call, facts, actor, auth).outcome == "allow") == allowed


@pytest.mark.parametrize("capability", ["network.external_model.use", "network.web_search.use"])
def test_model_admin_and_grant_approval_do_not_imply_usage(capability):
    call, facts, actor, auth = state(
        method="web_search",
        purpose="web_search" if capability.endswith("web_search.use") else "answer",
    )
    actor = replace(
        actor, capability_keys=frozenset({"model_access.manage", "network.egress_grant.manage"})
    )
    assert evaluate(call, facts, actor, auth).reason_code == "network_permission_denied"


@pytest.mark.parametrize(
    "field,value",
    [
        ("workspace_id", "other"),
        ("data_profile_version", "other"),
        ("source_version", "v2"),
        ("content_hash", "c" * 64),
        ("destination_id", "other"),
        ("destination_revision", 2),
        ("purpose", "query_rewrite"),
        ("status", "REVOKED"),
        ("expires_at", NOW),
        ("approved_at", NOW + timedelta(seconds=1)),
        ("revoked_at", NOW),
    ],
)
def test_grant_matches_every_source_destination_purpose_and_current_status(field, value):
    call, facts, actor, auth = state()
    changed = facts.grants[0].model_copy(update={field: value})
    assert (
        evaluate(call, facts.model_copy(update={"grants": (changed,)}), actor, auth).reason_code
        == "egress_source_denied"
    )


def test_new_policy_revision_rechecks_revocation_instead_of_replaying_old_allow():
    call, facts, actor, auth = state()
    assert evaluate(call, facts, actor, auth).outcome == "allow"
    revoked = facts.grants[0].model_copy(update={"status": "REVOKED", "revision": 2})
    fresh = facts.model_copy(update={"network_policy_revision": 2, "grants": (revoked,)})
    decision = evaluate(call, fresh, actor, auth)
    assert decision.outcome == "deny" and decision.policy_revision == 2
    assert (
        evaluate(
            call, fresh.model_copy(update={"grants": (facts.grants[0], revoked)}), actor, auth
        ).outcome
        == "deny"
    )


@pytest.mark.parametrize("field", ["in_request_scope", "currently_readable", "lineage_resolved"])
def test_egress_grant_does_not_replace_source_read_scope_or_known_lineage(field):
    call, facts, actor, auth = state()
    facts = facts.model_copy(
        update={"sources": (facts.sources[0].model_copy(update={field: False}),)}
    )
    assert evaluate(call, facts, actor, auth).reason_code == "egress_source_denied"


def test_current_source_version_and_original_purpose_are_still_required():
    call, facts, actor, auth = state()
    changed = source().model_copy(update={"version": "v2"})
    assert (
        evaluate(
            call, facts.model_copy(update={"sources": (authorized_source(changed),)}), actor, auth
        ).reason_code
        == "source_version_changed"
    )
    assert (
        evaluate(
            call, facts.model_copy(update={"original_purpose_authorized": False}), actor, auth
        ).reason_code
        == "network_permission_denied"
    )


def test_derived_summary_inherits_every_parent_and_database_never_exports():
    call, facts, actor, auth = state()
    summary = source("conversation_turn", "summary")
    call = call.model_copy(update={"input_sources": (summary,)})
    facts = facts.model_copy(
        update={"sources": (facts.sources[0], authorized_source(summary, parents=(source(),)))}
    )
    assert evaluate(call, facts, actor, auth).outcome == "allow"
    database = source("database_record", "row")
    facts = facts.model_copy(
        update={
            "sources": (
                facts.sources[0],
                authorized_source(summary, parents=(source(), database)),
                authorized_source(database),
            )
        }
    )
    assert evaluate(call, facts, actor, auth).reason_code == "egress_source_denied"
    local_call, local_facts, actor, auth = state(method="intranet", internal=True)
    assert (
        evaluate(
            local_call.model_copy(update={"input_sources": (database,)}),
            local_facts.model_copy(
                update={"sources": (authorized_source(database),), "grants": ()}
            ),
            actor,
            auth,
        ).outcome
        == "allow"
    )


def test_missing_and_cyclic_lineage_fail_closed():
    call, facts, actor, auth = state()
    summary = source("conversation_turn", "summary")
    call = call.model_copy(update={"input_sources": (summary,)})
    assert evaluate(call, facts, actor, auth).outcome == "deny"
    missing_parent = facts.model_copy(
        update={"sources": (authorized_source(summary, parents=(source(),)),)}
    )
    assert evaluate(call, missing_parent, actor, auth).outcome == "deny"
    cyclic = facts.model_copy(
        update={
            "sources": (
                authorized_source(summary, parents=(source(),)),
                authorized_source(source(), parents=(summary,)),
            )
        }
    )
    assert evaluate(call, cyclic, actor, auth).outcome == "deny"


def test_original_turn_admission_allows_later_request_only_in_the_same_approved_context():
    call, facts, actor, auth = state()
    turn = source("conversation_turn", "user-turn")
    admission = TurnAdmissionV1(
        source=turn,
        request_id=call.context.request_id,
        session_id=call.context.conversation_session_id,
        network_binding_revision=1,
        recipient_set_hash=call.context.recipient_set_hash,
        purposes=["answer"],
    )
    call = call.model_copy(update={"input_sources": (turn,)})
    facts = facts.model_copy(
        update={
            "sources": (authorized_source(turn),),
            "grants": (),
            "turn_admissions": (admission,),
        }
    )
    assert evaluate(call, facts, actor, auth).outcome == "allow"
    later = call.model_copy(
        update={"context": call.context.model_copy(update={"request_id": "later-request"})}
    )
    assert evaluate(later, facts, actor, auth).outcome == "allow"
    for field, value in [
        ("session_id", "old-chat"),
        ("source", turn.model_copy(update={"version": "v2"})),
        ("source", turn.model_copy(update={"content_hash": "c" * 64})),
        ("network_binding_revision", 2),
        ("recipient_set_hash", "c" * 64),
        ("purposes", ("web_search",)),
    ]:
        assert (
            evaluate(
                call,
                facts.model_copy(
                    update={"turn_admissions": (admission.model_copy(update={field: value}),)}
                ),
                actor,
                auth,
            ).outcome
            == "deny"
        )


def test_mixed_user_input_and_unapproved_attachment_rejects_entire_call():
    call, facts, actor, auth = state()
    attachment = source("attachment", "upload")
    call = call.model_copy(update={"input_sources": (*call.input_sources, attachment)})
    facts = facts.model_copy(update={"sources": (*facts.sources, authorized_source(attachment))})
    assert evaluate(call, facts, actor, auth).reason_code == "egress_source_denied"


def test_old_release_is_pinned_but_current_disable_and_session_changes_win():
    call, facts, actor, auth = state()
    assert evaluate(call, facts, actor, auth).outcome == "allow"
    assert (
        evaluate(
            call,
            facts.model_copy(update={"disabled_connection_ids": (call.binding.connection_id,)}),
            actor,
            auth,
        ).reason_code
        == "egress_destination_denied"
    )
    changed_session = facts.session_binding.model_copy(update={"recipient_set_hash": "c" * 64})
    assert (
        evaluate(
            call, facts.model_copy(update={"session_binding": changed_session}), actor, auth
        ).reason_code
        == "network_context_changed"
    )
    changed_key = call.binding.model_copy(update={"credential_revision": 2})
    assert (
        evaluate(call.model_copy(update={"binding": changed_key}), facts, actor, auth).reason_code
        == "purpose_model_unavailable"
    )


def test_authentication_revocation_and_capability_revision_are_current():
    call, facts, actor, auth = state()
    for changed_actor in [
        replace(actor, authorization_revision=4),
        replace(actor, user_status=UserStatus.DISABLED),
        replace(actor, credential_kind="legacy_api_key"),
    ]:
        assert evaluate(call, facts, changed_actor, auth).reason_code == "network_permission_denied"
    for changed_auth in [
        replace(auth, revoked_at=NOW),
        replace(auth, expires_at=NOW),
        replace(auth, user_id="other"),
    ]:
        assert evaluate(call, facts, actor, changed_auth).reason_code == "network_permission_denied"


@pytest.mark.parametrize(
    "text",
    [
        'api_key="synthetic-secret-123"',
        "Authorization: Bearer synthetic-token",
        "sk-1234567890abcdefghijklmnop",
        "-----BEGIN PRIVATE KEY-----",
        '{"password": "synthetic-password"}',
    ],
)
def test_shared_obvious_credential_check_applies_to_actual_external_payload(text):
    call, facts, actor, auth = state()
    assert contains_obvious_credentials(text)
    call = EgressCallV1.model_validate({**call.model_dump(), "input_text": text})
    decision = evaluate(call, facts, actor, auth)
    assert decision.reason_code == "sensitive_input_detected"
    assert (
        text not in repr(call)
        and text not in call.model_dump_json()
        and text not in decision.model_dump_json()
    )


def test_budget_and_audit_gate_prevent_egress_without_changing_sources():
    call, facts, actor, auth = state()
    for changes in [{"deadline": NOW}, {"input_tokens": 21}, {"max_input_bytes": 1}]:
        assert (
            evaluate(call.model_copy(update=changes), facts, actor, auth).reason_code
            == "egress_budget_exceeded"
        )
    assert (
        evaluate(call, facts.model_copy(update={"audit_available": False}), actor, auth).reason_code
        == "required_audit_unavailable"
    )


def test_client_preference_and_grant_input_cannot_forge_authority_or_database_permission():
    with pytest.raises(ValidationError):
        NetworkPreferenceV1.model_validate(
            {
                "contract_version": "network-policy.v1",
                "answer_method": "cloud",
                "expected_availability_revision": "available-1",
                "capabilities": ["network.external_model.use"],
            }
        )
    call, facts, _, _ = state()
    payload = facts.grants[0].model_dump(include=set(EgressGrantCreateV1.model_fields))
    with pytest.raises(ValidationError):
        EgressGrantCreateV1.model_validate({**payload, "approved_by": "forged"})
    with pytest.raises(ValidationError):
        EgressGrantCreateV1.model_validate({**payload, "source_kind": "database_record"})
    with pytest.raises(ValidationError):
        call.context.answer_method = "intranet"
