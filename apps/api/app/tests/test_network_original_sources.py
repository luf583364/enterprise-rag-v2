"""Original-file grants use real owned catalog/blob reads before and after extraction."""

from dataclasses import replace
from hashlib import sha256

import pytest

from app.application.access.network_policy_service import NetworkPolicyError
from app.application.query_routing.temporary_attachment_scope_resolver import (
    TemporaryAttachmentScopeResolver,
)
from app.domain.network_policy.contracts import EgressGrantStatusWriteV1
from app.infrastructure.storage.catalog_chat_attachment_store import CatalogChatAttachmentStore
from app.tests.test_network_grants_api import (
    PATH,
    configured as shared_configured,
    grants as shared_grants,
    harness as shared_harness,
    sources as shared_sources,
)
from app.tests.test_network_mode_context import _call
from app.tests.test_network_source_service import _grant, _meta
from app.tests.test_temporary_attachment_scope_resolver import _entry

configured, grants, harness, sources = (
    shared_configured,
    shared_grants,
    shared_harness,
    shared_sources,
)


@pytest.fixture
def original(grants, tmp_path):
    h = grants
    h.original_bytes = b"Original file bytes, distinct from extracted text"
    record, h.ready_manifest = _entry(
        "att_" + "e" * 32,
        actor_id=h.actor.actor_id,
        session_id=h.conversation.session_id,
        content_hash=sha256(b"Extracted text").hexdigest(),
    )
    h.original_record = replace(record, size_bytes=len(h.original_bytes))
    h.original_root = tmp_path / "originals"
    h.original_store = CatalogChatAttachmentStore(h.catalog, h.original_root)
    h.original_store.save_original(h.original_record, original=h.original_bytes, suffix=".txt")
    h.sources.read_attachment_original = lambda ref, actor, session: (
        h.original_store.read_owned_uploaded_original(ref, actor_id=actor, session_id=session)
    )
    h.attachments = TemporaryAttachmentScopeResolver(h.original_store)
    h.sources.attachments = h.attachments
    h.container.chat_attachment_store = h.original_store
    h.container.temporary_attachment_scope_resolver = h.attachments
    h.raw = h.sources.original_attachment_source(
        actor_id=h.actor.actor_id,
        session_id=h.conversation.session_id,
        attachment_ref=h.original_record.attachment_ref,
    )
    h.network.source_authorizations = h.sources.source_authorizations
    return h


def _ready(h):
    h.original_store.complete_uploaded(
        h.original_record, extracted_text="Extracted text", analysis_manifest_json=h.ready_manifest
    )
    binding = h.attachments.resolve(
        actor_id=h.actor.actor_id,
        session_id=h.conversation.session_id,
        attachment_refs=(h.original_record.attachment_ref,),
    ).manifest_bindings[0]
    h.network.source_authorizations = lambda call: h.sources.source_authorizations(
        call, attachment_bindings=(binding,)
    )
    return binding


def test_uploaded_original_grant_api_works_without_manifest_or_chat_message(original):
    h = original
    ref = h.original_record.attachment_ref
    assert h.catalog.get(ref, h.actor.actor_id).state == "uploaded"
    assert h.raw.source_id == f"original:{ref}"
    assert h.raw.version == f"sha256:{sha256(h.original_bytes).hexdigest()}"
    response = h.client.post(PATH, json=_grant(h, h.raw).model_dump(mode="json"))
    assert response.status_code == 201, response.text
    listed = h.client.get(PATH, params={"source_kind": "attachment", "source_id": h.raw.source_id})
    assert listed.json()["items"] == [response.json()]
    assert h.network.authorize_call(_call(h, h.context, h.raw)).outcome == "allow"
    assert h.sent == [] and len(h.probe.calls) == h.probe_count


def test_ready_text_inherits_exact_original_grant_and_revocation(original):
    h = original
    binding = _ready(h)
    text = h.sources.attachment_source(binding)
    assert text.content_hash == sha256(b"Extracted text").hexdigest()
    assert text.content_hash != h.raw.content_hash and text.version == binding.manifest_hash
    call = _call(h, h.context, text)
    facts = h.network.source_authorizations(call)
    assert {fact.source.source_id for fact in facts} == {text.source_id, h.raw.source_id}
    assert next(f for f in facts if f.source == text).parents == (h.raw,)
    with pytest.raises(NetworkPolicyError, match="egress_source_denied"):
        h.network.authorize_call(call)
    grant = h.sources.create_grant(h.network_scope, _grant(h, h.raw), **_meta(h))
    assert h.network.authorize_call(call).outcome == "allow"
    h.sources.set_grant_status(
        h.network_scope,
        grant.grant_id,
        EgressGrantStatusWriteV1(expected_revision=1, status="REVOKED"),
        **_meta(h),
    )
    with pytest.raises(NetworkPolicyError, match="egress_source_denied"):
        h.network.authorize_call(call)
    assert h.sent == []


@pytest.mark.parametrize("ready", [False, True])
@pytest.mark.parametrize("change", ["scope", "tamper", "missing", "deleted"])
def test_original_and_derived_reads_revalidate_current_file_and_scope(original, ready, change):
    h = original
    source = h.sources.attachment_source(_ready(h)) if ready else h.raw
    h.sources.create_grant(h.network_scope, _grant(h, h.raw), **_meta(h))
    call = _call(h, h.context, source)
    assert h.network.authorize_call(call).outcome == "allow"
    if change == "scope":
        # Derived attachment being in scope must not automatically admit its parent.
        h.sources.original_scope_contains = lambda _call, ref, _kb: ref != h.raw
    elif change == "deleted":
        h.catalog.revoke(h.original_record.attachment_ref, h.actor.actor_id)
    else:
        path = h.original_root / h.original_record.attachment_ref / "original.txt"
        if change == "tamper":
            path.write_bytes(b"X" * len(h.original_bytes))
        else:
            path.unlink()
    # Ready deletion is also rejected by the existing manifest resolver first.
    from app.application.query_routing.temporary_attachment_scope_resolver import (
        TemporaryAttachmentScopeResolutionError,
    )

    with pytest.raises((NetworkPolicyError, TemporaryAttachmentScopeResolutionError)):
        h.network.authorize_call(call)
    assert h.sent == []


def test_admin_grant_management_does_not_read_another_actors_original(original):
    h = original
    payload = _grant(h, h.raw).model_dump(mode="json")
    h.current = replace(h.current, actor_id="foreign-admin")
    h.actor = h.current
    response = h.client.post(PATH, json=payload)
    assert response.status_code == 403, response.text
    assert h.network_store.list_grants(h.network_scope)["items"] == ()


def test_raw_identity_is_exact_and_original_reader_is_required(original):
    h = original
    call = _call(h, h.context, h.raw)
    wrong_session = call.context.model_copy(update={"conversation_session_id": "foreign-session"})
    with pytest.raises(NetworkPolicyError, match="source_not_readable"):
        h.sources.source_authorizations(call.model_copy(update={"context": wrong_session}))
    stale = h.raw.model_copy(update={"content_hash": "f" * 64})
    fact = h.sources.source_authorizations(_call(h, h.context, stale))[0]
    assert not fact.currently_readable and not fact.lineage_resolved
    response = h.client.post(
        PATH, json=_grant(h, h.raw, source_version="sha256:" + "f" * 64).model_dump(mode="json")
    )
    assert response.status_code == 409
    _ready(h)
    h.sources.read_attachment_original = None
    with pytest.raises(NetworkPolicyError, match="source_not_readable"):
        h.network.source_authorizations(call)
