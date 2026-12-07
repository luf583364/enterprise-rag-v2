import json
from datetime import UTC, datetime

import pytest

from app.application.query_routing.temporary_attachment_scope_resolver import (
    TemporaryAttachmentScopeResolutionError,
    TemporaryAttachmentScopeResolver,
)
from app.domain.context.attachment_analysis import AttachmentAnalysisManifestV1
from app.domain.context.chat_attachment import ChatAttachmentNotFound, ChatAttachmentRecord
from app.domain.context.temporary_attachment_scope import (
    owner_session_binding_hash,
    temporary_attachment_manifest_set_hash,
)


class _OwnedManifestStore:
    def __init__(self, manifests: dict[str, tuple[ChatAttachmentRecord, str]]) -> None:
        self._manifests = manifests
        self.calls: list[tuple[str, str, str]] = []

    def read_owned_analysis_manifest(
        self,
        attachment_ref: str,
        *,
        actor_id: str,
        session_id: str,
    ) -> tuple[ChatAttachmentRecord, str]:
        self.calls.append((attachment_ref, actor_id, session_id))
        record, manifest_json = self._manifests.get(attachment_ref, (None, None))
        if record is None or record.actor_id != actor_id or record.session_id != session_id:
            raise ChatAttachmentNotFound(attachment_ref)
        return record, manifest_json


def _entry(
    attachment_ref: str,
    *,
    actor_id: str = "actor-a",
    session_id: str = "session-a",
    content_hash: str = "a" * 64,
    source_truncated: bool = False,
) -> tuple[ChatAttachmentRecord, str]:
    record = ChatAttachmentRecord(
        attachment_ref=attachment_ref,
        actor_id=actor_id,
        session_id=session_id,
        file_name=f"{attachment_ref}.txt",
        content_type="text/plain",
        size_bytes=1,
        source_type="document",
        content_truncated=source_truncated,
        created_at=datetime(2026, 9, 2, tzinfo=UTC).isoformat(),
    )
    manifest = AttachmentAnalysisManifestV1(
        attachment_ref=attachment_ref,
        file_name=record.file_name,
        content_type=record.content_type,
        content_hash=content_hash,
        source_truncated=source_truncated,
        segments=(),
    )
    return record, manifest.model_dump_json()


def test_resolver_sorts_owned_manifests_and_returns_opaque_stable_hashes() -> None:
    store = _OwnedManifestStore(
        {
            "att-b": _entry("att-b", content_hash="b" * 64, source_truncated=True),
            "att-a": _entry("att-a", content_hash="a" * 64),
        }
    )

    resolved = TemporaryAttachmentScopeResolver(store).resolve(
        actor_id="actor-a",
        session_id="session-a",
        attachment_refs=("att-b", "att-a"),
    )

    assert tuple(item.attachment_ref for item in resolved.manifest_bindings) == (
        "att-a",
        "att-b",
    )
    assert resolved.manifest_bindings[1].source_truncated is True
    assert all(len(item.manifest_hash) == 64 for item in resolved.manifest_bindings)
    assert all(
        item.owner_session_binding_hash
        == owner_session_binding_hash(actor_id="actor-a", session_id="session-a")
        for item in resolved.manifest_bindings
    )
    assert resolved.manifest_set_hash == temporary_attachment_manifest_set_hash(
        resolved.manifest_bindings
    )
    serialized = resolved.model_dump_json()
    assert "actor-a" not in serialized
    assert "session-a" not in serialized
    assert store.calls == [
        ("att-a", "actor-a", "session-a"),
        ("att-b", "actor-a", "session-a"),
    ]


@pytest.mark.parametrize("attachment_refs", [("att-a", "att-a"), ("",), ()])
def test_resolver_rejects_duplicate_or_empty_attachment_refs(
    attachment_refs: tuple[str, ...],
) -> None:
    resolver = TemporaryAttachmentScopeResolver(_OwnedManifestStore({}))

    with pytest.raises(TemporaryAttachmentScopeResolutionError) as exc_info:
        resolver.resolve(
            actor_id="actor-a",
            session_id="session-a",
            attachment_refs=attachment_refs,
        )

    assert exc_info.value.reason_code == "TEMPORARY_ATTACHMENT_SCOPE_INVALID"
    assert str(exc_info.value) == "TEMPORARY_ATTACHMENT_SCOPE_INVALID"


def test_resolver_hides_missing_or_foreign_attachment_identity() -> None:
    store = _OwnedManifestStore({"att-a": _entry("att-a", actor_id="actor-b")})

    with pytest.raises(TemporaryAttachmentScopeResolutionError) as exc_info:
        TemporaryAttachmentScopeResolver(store).resolve(
            actor_id="actor-a",
            session_id="session-a",
            attachment_refs=("att-a",),
        )

    assert exc_info.value.reason_code == "TEMPORARY_ATTACHMENT_SCOPE_UNAVAILABLE"
    assert str(exc_info.value) == "TEMPORARY_ATTACHMENT_SCOPE_UNAVAILABLE"


def test_resolver_rejects_invalid_or_mismatched_manifest_with_reason_code_only() -> None:
    record, _ = _entry("att-a")
    store = _OwnedManifestStore({"att-a": (record, json.dumps({"attachment_ref": "att-b"}))})

    with pytest.raises(TemporaryAttachmentScopeResolutionError) as exc_info:
        TemporaryAttachmentScopeResolver(store).resolve(
            actor_id="actor-a",
            session_id="session-a",
            attachment_refs=("att-a",),
        )

    assert exc_info.value.reason_code == "TEMPORARY_ATTACHMENT_MANIFEST_INVALID"
    assert str(exc_info.value) == "TEMPORARY_ATTACHMENT_MANIFEST_INVALID"
