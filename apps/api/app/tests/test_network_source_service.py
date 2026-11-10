"""Real network persistence and attachment owner guards with synthetic KB versions."""

from dataclasses import replace
from types import SimpleNamespace

import pytest
from sqlalchemy import event, select
from sqlalchemy.exc import OperationalError

from app.application.access.network_policy_service import NetworkPolicyError
from app.application.access.network_source_service import NetworkSourceService
from app.application.query_routing.temporary_attachment_scope_resolver import (
    TemporaryAttachmentScopeResolutionError,
    TemporaryAttachmentScopeResolver,
)
from app.domain.knowledge_base.documents import DocumentRevision, KnowledgeBaseDocument
from app.domain.knowledge_base.evidence_lineage import KnowledgeBaseEvidenceLineageV1
from app.domain.network_policy.contracts import (
    EgressGrantCreateV1,
    EgressGrantStatusWriteV1,
    SourceAuthorizationV1,
)
from app.infrastructure.persistence.sqlite_network_policy_store import NetworkPolicyScope
from app.infrastructure.persistence.tables import EgressGrantRow
from app.tests.test_knowledge_base_release_contract import (
    NOW,
    RETAIN_UNTIL,
    _content_version,
    _release,
)
from app.tests.test_network_mode_context import (
    _call,
    _create,
    _source,
    configured as shared_configured,
    harness as shared_harness,
)
from app.tests.test_temporary_attachment_scope_resolver import _OwnedManifestStore, _entry

configured = shared_configured
harness = shared_harness


@pytest.fixture
def sources(configured):
    h = configured
    h.current = replace(
        h.current, capability_keys=h.current.capability_keys | {"network.egress_grant.manage"}
    )
    h.context = _create(h)
    h.kb_ids, h.readable, h.original = ("kb-1",), True, True
    h.content = {"kb-1": _content_version()}
    h.documents = {"kb-1": KnowledgeBaseDocument(kb_id="kb-1", document_id="doc-1", created_at=NOW)}
    h.revisions = {
        "kb-1": DocumentRevision(
            revision_id="rev-doc-1",
            kb_id="kb-1",
            document_id="doc-1",
            revision_number=1,
            content_hash="a" * 64,
            byte_size=10,
            media_type="text/plain",
            storage_ref="synthetic",
            created_at=NOW,
            retain_until=RETAIN_UNTIL,
        )
    }
    versions = SimpleNamespace(
        get_active_release=lambda kb: _release(kb),
        get_release=lambda kb, _: _release(kb),
        get_content_version=lambda kb, _: h.content[kb],
        get_document=lambda kb, _: h.documents[kb],
        get_revision=lambda kb, _: h.revisions[kb],
    )
    h.manifests = _OwnedManifestStore(
        {"att-1": _entry("att-1", actor_id=h.actor.actor_id, session_id=h.conversation.session_id)}
    )
    h.attachments = TemporaryAttachmentScopeResolver(h.manifests)
    h.sources = NetworkSourceService(
        h.network_store,
        versions,
        h.attachments,
        current_actor=lambda _: h.current,
        readable_kb_ids=lambda _: h.kb_ids,
        document_readable=lambda *_: h.readable,
        original_scope_contains=lambda *_: h.original,
        current_destination_bindings=lambda: h.models.freeze().policy_bindings("cloud"),
        read_attachment_original=lambda ref, actor, session: (
            h.manifests.read_owned_analysis_manifest(ref, actor_id=actor, session_id=session)[0],
            b"x",
        ),
    )
    h.lineage = KnowledgeBaseEvidenceLineageV1(
        source_kind="chunk",
        kb_id="kb-1",
        kb_release_id="kb-release-v1",
        content_version_id="content-v1",
        document_index_version_id="document-index-v1",
        document_id="doc-1",
        document_revision_id="rev-doc-1",
        chunk_id="chunk-1",
        content_hash="a" * 64,
    )
    h.document_source = h.sources.document_source(h.lineage, actor_id=h.actor.actor_id)
    return h


def _grant(h, source=None, **changes):
    source = source or h.document_source
    binding = h.models.freeze().policy_bindings("cloud")[0]
    return EgressGrantCreateV1(
        **{
            "source_kind": source.kind,
            "source_id": source.source_id,
            "source_version": source.version,
            "content_hash": source.content_hash,
            "destination_id": binding.destination_id,
            "destination_revision": binding.destination_revision,
            "purpose": binding.purpose,
            "reason": "Synthetic explicit approval",
            **changes,
        }
    )


def _meta(h):
    return dict(
        actor_id=h.actor.actor_id,
        session_id=h.conversation.session_id,
        request_id="grant-request",
        trace_id="grant-trace",
    )


def test_file_identity_uses_governed_file_hash_and_rejects_chunk_hash(sources):
    h = sources
    assert h.document_source.source_id == "doc-1"
    assert h.document_source.version == "rev-doc-1"
    assert h.document_source.content_hash == h.revisions["kb-1"].content_hash
    with pytest.raises(NetworkPolicyError, match="source_version_changed"):
        h.sources.document_source(
            h.lineage.model_copy(update={"content_hash": "b" * 64}), actor_id=h.actor.actor_id
        )
    with pytest.raises(NetworkPolicyError, match="source_lineage_unresolved"):
        h.sources.document_source(
            h.lineage.model_copy(update={"content_version_id": "other"}), actor_id=h.actor.actor_id
        )


def test_document_source_needs_original_scope_and_current_access_every_call(sources):
    h = sources
    call = _call(h, h.context, h.document_source)
    facts = h.sources.source_authorizations(call, document_lineages=(h.lineage,))
    assert len(facts) == 1 and facts[0].currently_readable and facts[0].in_request_scope
    assert not h.sources.source_authorizations(call)[0].lineage_resolved
    h.original = False
    assert not h.sources.source_authorizations(call, document_lineages=(h.lineage,))[
        0
    ].in_request_scope
    h.readable = False
    with pytest.raises(NetworkPolicyError):
        h.sources.source_authorizations(call, document_lineages=(h.lineage,))


@pytest.mark.parametrize("changed", ["disabled", "version", "hash", "kb"])
def test_document_current_changes_invalidate_source(sources, changed):
    h = sources
    if changed == "disabled":
        h.documents["kb-1"] = h.documents["kb-1"].model_copy(update={"emergency_disabled": True})
    elif changed == "kb":
        h.kb_ids = ()
    else:
        field = "revision_id" if changed == "version" else "content_hash"
        value = "rev-new" if changed == "version" else "b" * 64
        h.revisions["kb-1"] = h.revisions["kb-1"].model_copy(update={field: value})
        item = h.content["kb-1"].manifest[0].model_copy(update={field: value})
        h.content["kb-1"] = h.content["kb-1"].model_copy(update={"manifest": (item,)})
    with pytest.raises(NetworkPolicyError):
        h.sources.source_authorizations(
            _call(h, h.context, h.document_source), document_lineages=(h.lineage,)
        )


def test_attachment_reuses_owned_manifest_and_detects_replacement(sources):
    h = sources
    binding = h.attachments.resolve(
        actor_id=h.actor.actor_id, session_id=h.conversation.session_id, attachment_refs=("att-1",)
    ).manifest_bindings[0]
    source = h.sources.attachment_source(binding)
    assert source.version == binding.manifest_hash
    call = _call(h, h.context, source)
    assert h.sources.source_authorizations(call, attachment_bindings=(binding,))[
        0
    ].currently_readable
    h.manifests._manifests["att-1"] = _entry(
        "att-1",
        actor_id=h.actor.actor_id,
        session_id=h.conversation.session_id,
        content_hash="b" * 64,
    )
    assert not h.sources.source_authorizations(call, attachment_bindings=(binding,))[
        0
    ].currently_readable
    other_session = call.context.model_copy(update={"conversation_session_id": "other-session"})
    with pytest.raises(NetworkPolicyError, match="source_not_readable"):
        h.sources.source_authorizations(
            call.model_copy(update={"context": other_session}), attachment_bindings=(binding,)
        )
    h.manifests._manifests.clear()
    with pytest.raises(TemporaryAttachmentScopeResolutionError):
        h.sources.source_authorizations(call, attachment_bindings=(binding,))


def test_explicit_grant_required_and_derived_database_stays_nonexportable(sources):
    h = sources
    h.network.source_authorizations = lambda call: h.sources.source_authorizations(
        call, document_lineages=(h.lineage,)
    )
    call = _call(h, h.context, h.document_source)
    with pytest.raises(NetworkPolicyError, match="egress_source_denied"):
        h.network.authorize_call(call)
    h.sources.create_grant(h.network_scope, _grant(h), **_meta(h))
    assert h.network.authorize_call(call).outcome == "allow"
    database = _source("database_record", "row-1")
    derived = _source("conversation_turn", "derived-1")
    roots = tuple(
        SourceAuthorizationV1(
            source=ref,
            in_request_scope=True,
            currently_readable=True,
            lineage_resolved=True,
            parents=(database,) if ref == derived else (),
        )
        for ref in (database, derived)
    )
    h.network.source_authorizations = lambda call: h.sources.source_authorizations(
        call, conversation_sources=roots
    )
    with pytest.raises(NetworkPolicyError, match="egress_source_denied"):
        h.network.authorize_call(_call(h, h.context, derived))
    assert roots[0].source.kind == "database_record" and h.sent == []


def test_grant_rejects_unknown_ambiguous_or_stale_identity_and_destination(sources):
    h = sources
    for change in (
        {"source_id": "unknown"},
        {"source_version": "other"},
        {"content_hash": "b" * 64},
        {"destination_revision": 2},
        {"purpose": "query_understanding"},
    ):
        with pytest.raises(NetworkPolicyError):
            h.sources.create_grant(h.network_scope, _grant(h, **change), **_meta(h))
    h.kb_ids = ("kb-1", "kb-2")
    h.content["kb-2"] = _content_version("kb-2")
    h.documents["kb-2"] = h.documents["kb-1"].model_copy(update={"kb_id": "kb-2"})
    h.revisions["kb-2"] = h.revisions["kb-1"].model_copy(update={"kb_id": "kb-2"})
    with pytest.raises(NetworkPolicyError, match="source_not_readable"):
        h.sources.create_grant(h.network_scope, _grant(h), **_meta(h))
    assert h.network_store.list_grants(h.network_scope)["items"] == ()


def test_grant_lists_filter_current_read_scope_and_revoke_survives_lost_read(sources):
    h = sources
    grant = h.sources.create_grant(h.network_scope, _grant(h), **_meta(h))
    assert h.sources.list_grants(h.network_scope, actor_id=h.actor.actor_id)["items"] == (grant,)
    h.readable = False
    assert h.sources.list_grants(h.network_scope, actor_id=h.actor.actor_id)["items"] == ()
    revoked = h.sources.set_grant_status(
        h.network_scope,
        grant.grant_id,
        EgressGrantStatusWriteV1(expected_revision=1, status="REVOKED"),
        **_meta(h),
    )
    assert revoked.status == "REVOKED"
    with pytest.raises(NetworkPolicyError, match="source_not_readable"):
        h.sources.set_grant_status(
            h.network_scope,
            grant.grant_id,
            EgressGrantStatusWriteV1(expected_revision=2, status="ACTIVE"),
            **_meta(h),
        )
    with pytest.raises(NetworkPolicyError, match="egress_grant_not_found"):
        h.sources.set_grant_status(
            NetworkPolicyScope(h.scope.workspace_id, "other-profile"),
            grant.grant_id,
            EgressGrantStatusWriteV1(expected_revision=2, status="REVOKED"),
            **_meta(h),
        )


def test_management_capability_is_rechecked_and_audit_failure_rolls_back(sources):
    h = sources
    actor = h.current
    h.current = replace(
        actor, capability_keys=actor.capability_keys - {"network.egress_grant.manage"}
    )
    with pytest.raises(NetworkPolicyError, match="network_permission_denied"):
        h.sources.create_grant(h.network_scope, _grant(h), **_meta(h))
    h.current = actor
    revision = h.network_store.get_state(h.network_scope)["revision"]

    def fail_audit(_conn, _cursor, statement, _parameters, _context, _executemany):
        if statement.startswith("INSERT INTO network_policy_audit"):
            raise OperationalError("synthetic audit failure", {}, None)

    event.listen(h.engine, "before_cursor_execute", fail_audit)
    try:
        with pytest.raises(OperationalError):
            h.sources.create_grant(h.network_scope, _grant(h), **_meta(h))
    finally:
        event.remove(h.engine, "before_cursor_execute", fail_audit)
    assert h.network_store.get_state(h.network_scope)["revision"] == revision
    with h.sessions() as session:
        assert session.scalar(select(EgressGrantRow)) is None


def test_attachment_grants_require_current_owned_manifest_and_exact_version(sources):
    h = sources
    binding = h.attachments.resolve(
        actor_id=h.actor.actor_id,
        session_id=h.conversation.session_id,
        attachment_refs=("att-1",),
    ).manifest_bindings[0]
    source = h.sources.attachment_source(binding)
    wrong_session = {**_meta(h), "session_id": "other-session"}
    with pytest.raises(TemporaryAttachmentScopeResolutionError):
        h.sources.create_grant(h.network_scope, _grant(h, source), **wrong_session)
    grant = h.sources.create_grant(h.network_scope, _grant(h, source), **_meta(h))
    h.sources.set_grant_status(
        h.network_scope,
        grant.grant_id,
        EgressGrantStatusWriteV1(expected_revision=1, status="REVOKED"),
        **_meta(h),
    )
    h.manifests._manifests["att-1"] = _entry(
        "att-1",
        actor_id=h.actor.actor_id,
        session_id=h.conversation.session_id,
        content_hash="c" * 64,
    )
    with pytest.raises(NetworkPolicyError, match="source_version_changed"):
        h.sources.set_grant_status(
            h.network_scope,
            grant.grant_id,
            EgressGrantStatusWriteV1(expected_revision=2, status="ACTIVE"),
            **_meta(h),
        )
    assert h.network_store.get_grant(h.network_scope, grant.grant_id).status == "REVOKED"
