"""Office source closure uses real egress policy/grants with synthetic transport."""

from dataclasses import replace
from hashlib import sha256

import pytest

from app.application.chat_model_sources import ChatModelSources
from app.application.model_request_runtime import ModelRequestRuntime
from app.application.network_policy_service import NetworkPolicyError
from app.domain.network_policy.contracts import TurnAdmissionV1, EgressGrantStatusWriteV1
from app.domain.retrieval.evidence import EvidencePack
from app.domain.skill_runtime.office import OfficeSourceV1
from app.schemas.chat import OfficeSkillSelectionV1
from app.tests.test_chat_model_sources import (
    chat as shared_chat, sources as shared_sources, configured as shared_configured,
    harness as shared_harness, collector, complete, document_pack, metrics,
)
from app.tests.test_model_access_generator import FakeClient, full_reply
from app.tests.test_network_source_service import _grant, _meta
from app.tests.test_office_skill_runtime import request as office_request

chat, sources, configured, harness = shared_chat, shared_sources, shared_configured, shared_harness


def office_sources(h, *, prepared=None, attachments=(), reference=None):
    prepared = prepared or h.prepared
    request = prepared.request.model_copy(update={
        "skill_selection": OfficeSkillSelectionV1(pin=office_request().invocation.pin),
        "attachment_refs": [item.attachment_ref for item in attachments],
        "requested_analysis_output_ref": reference,
    })
    return ChatModelSources(h.context, replace(prepared, request=request), h.sources,
                           require_owned=h.owned, attachments=attachments)


def test_office_current_only_closure_never_selects_or_inherits_old_history(chat):
    first = collector(chat)
    first.for_model("answer", document_pack(chat))
    prepared = complete(chat, first)
    current = office_sources(chat, prepared=prepared)
    selected = current.for_model("answer", None)
    assert current.safe_history == [] and selected.input_sources == (current.user_source,)
    assert not selected.document_lineages
    class ForbiddenHistory:
        def requires_history(self, *_):
            raise AssertionError("Office must not call an LLM for history selection")
    assert current.select_history(ForbiddenHistory()) == []
    current.observe_bundle(metrics())
    assert current.observed == selected
    with pytest.raises(NetworkPolicyError, match="egress_source_denied"):
        current.for_model("query_rewrite", None)


@pytest.mark.parametrize("revoke", ["grant", "recipient"])
def test_office_requires_all_attachment_bindings_and_original_parent_grant_each_round(chat, revoke):
    h = chat
    bindings = h.attachments.resolve(actor_id=h.actor.actor_id,
        session_id=h.context.conversation_session_id, attachment_refs=("att-1",)).manifest_bindings
    current = office_sources(h, attachments=bindings)
    selected = current.for_model("answer", None)
    assert selected.attachment_bindings == bindings
    assert len(selected.input_sources) == 3
    original = next(item for item in selected.input_sources if item.source_id == "original:att-1")
    h.network_store.record_turn_admission(h.network_scope, TurnAdmissionV1(
        source=current.user_source, request_id=h.context.request_id,
        session_id=h.context.conversation_session_id,
        network_binding_revision=h.context.network_binding_revision,
        recipient_set_hash=h.context.recipient_set_hash, purposes=("answer",)),
        actor_id=h.actor.actor_id, request_id=h.context.request_id, trace_id=h.context.trace_id)
    client = FakeClient(full_reply())
    runtime = ModelRequestRuntime(h.context, h.models, h.network, h.sources, current.for_model, client)
    with pytest.raises(NetworkPolicyError, match="egress_source_denied"):
        runtime.resolve("answer", None).generate("synthetic first prompt", EvidencePack(query="q"))
    assert client.calls == []
    grant = h.sources.create_grant(h.network_scope, _grant(h, original), **_meta(h))
    assert runtime.resolve("answer", None).generate("synthetic first prompt", EvidencePack(query="q"))
    if revoke == "grant":
        h.sources.set_grant_status(h.network_scope, grant.grant_id,
            EgressGrantStatusWriteV1(expected_revision=grant.revision, status="REVOKED"), **_meta(h))
    else:
        h.models.destinations = tuple(item.model_copy(update={
            "destination_revision": item.destination_revision + 1}) for item in h.models.destinations)
    with pytest.raises(NetworkPolicyError):
        runtime.resolve("answer", None).generate("synthetic tool result and next prompt", EvidencePack(query="q"))
    assert len(client.calls) == 1


def test_office_analysis_is_not_reclassified_as_user_text(chat):
    with pytest.raises(NetworkPolicyError, match="skill_analysis_egress_unavailable"):
        office_sources(chat, reference=object())


def test_office_invocation_must_equal_current_owned_input(chat):
    current = office_sources(chat)
    text = chat.prepared.request.message
    source = OfficeSourceV1(source_id="current", source_kind="owned_text", source_version="v1",
        content_sha256=sha256(text.encode()).hexdigest(), text=text,
        text_sha256=sha256(text.encode()).hexdigest(), actor_id=chat.actor.actor_id,
        session_id=chat.context.conversation_session_id, locator="input")
    invocation = office_request(sources=(source,)).invocation
    current.require_office_inputs(invocation)
    changed = source.model_copy(update={"text": "unrelated content"})
    with pytest.raises(NetworkPolicyError, match="source_version_changed"):
        current.require_office_inputs(invocation.model_copy(update={"sources": (changed,)}))
    other = source.model_copy(update={"actor_id": "other"})
    with pytest.raises(NetworkPolicyError, match="source_not_readable"):
        current.require_office_inputs(invocation.model_copy(update={"sources": (other,)}))
