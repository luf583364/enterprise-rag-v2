"""Selection HTTP uses real permission/grant/catalog stores and fresh source versions."""

from dataclasses import replace

import pytest
from sqlalchemy import select

from app.domain.knowledge_base.documents import DocumentRevision
from app.domain.network_policy.contracts import SourceVersionRefV1
from app.infrastructure.persistence.tables import NetworkPolicyAuditRow, SessionRow
from app.tests.test_network_grants_api import PATH
from app.tests.test_network_original_sources import (
    _ready,
    configured as shared_configured,
    grants as shared_grants,
    harness as shared_harness,
    original as shared_original,
    sources as shared_sources,
)
from app.tests.test_network_source_service import _grant

configured, grants, harness, original, sources = (
    shared_configured,
    shared_grants,
    shared_harness,
    shared_original,
    shared_sources,
)


def _choices(h, kind="document", **params):
    return h.client.get(f"{PATH}/sources", params={"source_kind": kind, **params})


def _resolve(h, kind="document", source_id="doc-1"):
    return h.client.get(f"{PATH}/source", params={"source_kind": kind, "source_id": source_id})


def test_readable_published_document_choices_need_no_kb_maintenance_permission(grants):
    h = grants
    assert not h.actor.has_capability("knowledge.kb.manage")
    response = _choices(h, kb_id="kb-1")
    assert response.status_code == 200, response.text
    data = response.json()
    assert data["schema_version"] == "network-grant-selection.v1"
    assert data["next_cursor"] is None
    assert len(data["items"]) == 1
    item = data["items"][0]
    assert item["source_id"] == "doc-1" and item["display_name"] == "doc-1.pdf"
    assert item["scope_id"] == "kb-1" and item["scope_display_name"]
    assert item["status"] == "published" and "content_hash" not in item
    selected = _resolve(h)
    assert selected.status_code == 200, selected.text
    assert selected.json()["source"] == h.document_source.model_dump(mode="json")
    assert h.network_store.list_grants(h.network_scope)["items"] == ()
    with h.sessions() as db:
        operations = list(db.scalars(select(NetworkPolicyAuditRow.operation)))
    assert "source_choices" in operations and "resolve_source" in operations


@pytest.mark.parametrize("change", ["read_revoked", "unpublished", "disabled", "content_building"])
def test_current_document_visibility_is_rechecked_for_list_and_exact_selection(grants, change):
    h = grants
    assert _resolve(h).status_code == 200
    if change == "read_revoked":
        h.authz.result = replace(h.authz.result, authorized_resources=())
    elif change == "unpublished":
        h.sources.versions.get_active_release = lambda _: None
    elif change == "disabled":
        h.documents["kb-1"] = h.documents["kb-1"].model_copy(update={"emergency_disabled": True})
    else:
        h.content["kb-1"] = h.content["kb-1"].model_copy(update={"status": "building"})
    listed = _choices(h, kb_id="kb-1")
    if change == "read_revoked":
        assert listed.status_code == 403
    else:
        assert listed.status_code == 200 and listed.json()["items"] == []
    assert _resolve(h).status_code == 403


def test_selected_version_changes_are_visible_and_old_grant_payload_is_rejected(grants):
    h = grants
    old = SourceVersionRefV1.model_validate(_resolve(h).json()["source"])
    previous = h.revisions["kb-1"]
    current = DocumentRevision.model_validate(
        {
            **previous.model_dump(),
            "revision_id": "rev-doc-1-next",
            "revision_number": 2,
            "content_hash": "b" * 64,
        }
    )
    h.revisions["kb-1"] = current
    item = (
        h.content["kb-1"]
        .manifest[0]
        .model_copy(
            update={
                "revision_id": current.revision_id,
                "revision_number": 2,
                "content_hash": current.content_hash,
            }
        )
    )
    h.content["kb-1"] = h.content["kb-1"].model_copy(update={"manifest": (item,)})
    selected = _resolve(h)
    assert selected.status_code == 200
    assert selected.json()["source"]["version"] == current.revision_id
    assert selected.json()["source"]["content_hash"] == current.content_hash
    rejected = h.client.post(PATH, json=_grant(h, old).model_dump(mode="json"))
    assert rejected.status_code == 409
    assert h.network_store.list_grants(h.network_scope)["items"] == ()


def test_owned_original_choices_are_metadata_only_and_exact_selection_reads_bytes(
    original, monkeypatch
):
    h = original
    seen = []
    reader = h.original_store.read_owned_uploaded_original

    def read(*args, **kwargs):
        seen.append(args[0])
        return reader(*args, **kwargs)

    monkeypatch.setattr(h.original_store, "read_owned_uploaded_original", read)
    response = _choices(h, "attachment", status="uploaded")
    assert response.status_code == 200, response.text
    assert seen == []
    assert response.json()["items"] == [
        {
            "source_kind": "attachment",
            "source_id": h.raw.source_id,
            "display_name": h.original_record.file_name,
            "scope_id": h.conversation.session_id,
            "scope_display_name": h.conversation.title,
            "status": "uploaded",
        }
    ]
    selected = _resolve(h, "attachment", h.raw.source_id)
    assert selected.status_code == 200, selected.text
    assert selected.json()["source"] == h.raw.model_dump(mode="json")
    assert seen == [h.original_record.attachment_ref]
    _ready(h)
    ready = _choices(h, "attachment", status="ready")
    assert h.raw.source_id in {item["source_id"] for item in ready.json()["items"]}
    assert _choices(h, "attachment", status="uploaded").json()["items"] == []
    assert _resolve(h, "attachment", h.raw.source_id).json()["source"] == selected.json()["source"]


def test_original_pagination_uses_owned_catalog_and_detects_filter_mismatch(original):
    h = original
    extra = replace(h.original_record, attachment_ref="att_" + "d" * 32)
    h.original_store.save_original(extra, original=h.original_bytes, suffix=".txt")
    first = _choices(h, "attachment", status="uploaded", limit=1).json()
    assert len(first["items"]) == 1 and first["next_cursor"] == first["items"][0]["source_id"]
    second = _choices(h, "attachment", status="uploaded", limit=1, cursor=first["next_cursor"])
    assert second.status_code == 200 and second.json()["next_cursor"] is None
    assert {first["items"][0]["source_id"], second.json()["items"][0]["source_id"]} == {
        h.raw.source_id,
        f"original:{extra.attachment_ref}",
    }
    assert _choices(h, "attachment", status="ready", cursor=first["next_cursor"]).status_code == 422


def test_private_original_and_session_are_never_visible_to_other_admin(original):
    h = original
    with h.sessions() as db:
        db.add(SessionRow(session_id="foreign-private", session_type="qa", owner_actor_id="other"))
        db.commit()
    foreign = replace(
        h.original_record,
        attachment_ref="att_" + "c" * 32,
        actor_id="other",
        session_id="foreign-private",
    )
    h.original_store.save_original(foreign, original=h.original_bytes, suffix=".txt")
    source_id = f"original:{foreign.attachment_ref}"
    listed = _choices(h, "attachment", status="uploaded")
    assert source_id not in {item["source_id"] for item in listed.json()["items"]}
    assert _resolve(h, "attachment", source_id).status_code == 403
    assert (
        _choices(h, "attachment", status="uploaded", session_id="foreign-private").status_code
        == 403
    )
    assert _choices(h, "attachment", status="uploaded", cursor=source_id).status_code == 403


def test_raw_replacement_invalidates_selection_instead_of_trusting_catalog_hash(original):
    h = original
    assert _resolve(h, "attachment", h.raw.source_id).status_code == 200
    (h.original_root / h.original_record.attachment_ref / "original.txt").write_bytes(
        b"X" * len(h.original_bytes)
    )
    denied = _resolve(h, "attachment", h.raw.source_id)
    assert denied.status_code == 403
    assert _choices(h, "attachment", status="uploaded").json()["items"] == []


def test_recipients_are_published_connected_safe_projection_and_current_destination_is_checked(
    grants,
):
    h = grants
    response = h.client.get(f"{PATH}/recipients")
    assert response.status_code == 200, response.text
    data = response.json()
    assert data["model_access_release_id"] == h.models.freeze().release.release_id
    assert data["items"] == [
        {
            "destination_id": "approved-model",
            "destination_revision": 1,
            "display_name": "Synthetic provider",
            "service_host": "api.openai.com",
            "purposes": ["answer"],
        }
    ]
    for private in ("credential", "api_key", "base_url", "synthetic-api-provider-secret"):
        assert private not in response.text
    destination = h.service.destinations["approved-model"]
    h.service.destinations["approved-model"] = destination.model_copy(
        update={"destination_revision": 2}
    )
    changed = h.client.get(f"{PATH}/recipients")
    assert changed.status_code == 409
    assert len(h.probe.calls) == h.probe_count


@pytest.mark.parametrize(
    "path,params",
    [
        ("sources", {"source_kind": "document", "kb_id": "kb-1"}),
        ("source", {"source_kind": "document", "source_id": "doc-1"}),
        ("recipients", {}),
    ],
)
def test_every_read_requires_independent_manage_permission_and_current_actor(grants, path, params):
    h = grants
    h.current = replace(
        h.current, capability_keys=h.current.capability_keys - {"network.egress_grant.manage"}
    )
    response = h.client.get(f"{PATH}/{path}", params=params)
    assert response.status_code == 403
    h.current = h.actor
    h.api_network_enabled = False
    assert h.client.get(f"{PATH}/{path}", params=params).status_code == 503


@pytest.mark.parametrize(
    "params",
    [
        {"source_kind": "document"},
        {"source_kind": "document", "kb_id": "kb-1", "status": "ready"},
        {"source_kind": "document", "kb_id": "kb-1", "cursor": "not-in-current-manifest"},
        {"source_kind": "attachment"},
        {"source_kind": "attachment", "status": "uploaded", "kb_id": "kb-1"},
        {"source_kind": "attachment", "status": "unavailable"},
        {"source_kind": "attachment", "status": "uploaded", "limit": 101},
    ],
)
def test_choice_filters_are_bounded_and_unambiguous(grants, params):
    response = grants.client.get(f"{PATH}/sources", params=params)
    assert response.status_code == 422
    assert response.json()["detail"]["code"] == "network_request_invalid"
