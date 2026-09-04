"""Resolve actor/session-owned attachment manifests into an execution-safe scope."""

from __future__ import annotations

from collections.abc import Sequence

from pydantic import ValidationError

from app.domain.context.attachment_analysis import AttachmentAnalysisManifestV1
from app.domain.context.chat_attachment import ChatAttachmentNotFound, ChatAttachmentStore
from app.domain.context.temporary_attachment_scope import (
    TemporaryAttachmentManifestBindingV1,
    TemporaryAttachmentScopeReasonCode,
    TemporaryAttachmentScopeResolutionV1,
    owner_session_binding_hash,
)


class TemporaryAttachmentScopeResolutionError(ValueError):
    """Only a stable reason code is safe for callers at this authorization boundary."""

    def __init__(self, reason_code: TemporaryAttachmentScopeReasonCode) -> None:
        self.reason_code = reason_code
        super().__init__(reason_code)


class TemporaryAttachmentScopeResolver:
    """Bind temporary attachment manifests only after actor/session ownership checks."""

    def __init__(self, store: ChatAttachmentStore) -> None:
        self._store = store

    def resolve(
        self,
        *,
        actor_id: str,
        session_id: str,
        attachment_refs: Sequence[str],
    ) -> TemporaryAttachmentScopeResolutionV1:
        actor_id = _required_identifier(actor_id)
        session_id = _required_identifier(session_id)
        normalized_refs = _normalized_attachment_refs(attachment_refs)
        owner_hash = owner_session_binding_hash(actor_id=actor_id, session_id=session_id)
        bindings: list[TemporaryAttachmentManifestBindingV1] = []

        for attachment_ref in normalized_refs:
            try:
                record, manifest_json = self._store.read_owned_analysis_manifest(
                    attachment_ref,
                    actor_id=actor_id,
                    session_id=session_id,
                )
            except ChatAttachmentNotFound as exc:
                raise TemporaryAttachmentScopeResolutionError(
                    "TEMPORARY_ATTACHMENT_SCOPE_UNAVAILABLE"
                ) from exc
            except Exception as exc:
                raise TemporaryAttachmentScopeResolutionError(
                    "TEMPORARY_ATTACHMENT_SCOPE_UNAVAILABLE"
                ) from exc

            try:
                manifest = AttachmentAnalysisManifestV1.model_validate_json(manifest_json)
            except (TypeError, ValueError, ValidationError) as exc:
                raise TemporaryAttachmentScopeResolutionError(
                    "TEMPORARY_ATTACHMENT_MANIFEST_INVALID"
                ) from exc

            if (
                record.attachment_ref != attachment_ref
                or record.actor_id != actor_id
                or record.session_id != session_id
                or manifest.attachment_ref != attachment_ref
            ):
                raise TemporaryAttachmentScopeResolutionError(
                    "TEMPORARY_ATTACHMENT_MANIFEST_INVALID"
                )

            bindings.append(
                TemporaryAttachmentManifestBindingV1(
                    attachment_ref=attachment_ref,
                    content_hash=manifest.content_hash,
                    manifest_hash=manifest.manifest_hash,
                    source_truncated=bool(manifest.source_truncated or record.content_truncated),
                    owner_session_binding_hash=owner_hash,
                )
            )

        return TemporaryAttachmentScopeResolutionV1.create(
            manifest_bindings=tuple(bindings),
        )


def _required_identifier(value: object) -> str:
    if not isinstance(value, str) or not value.strip():
        raise TemporaryAttachmentScopeResolutionError("TEMPORARY_ATTACHMENT_SCOPE_INVALID")
    return value.strip()


def _normalized_attachment_refs(attachment_refs: Sequence[str]) -> tuple[str, ...]:
    if isinstance(attachment_refs, (str, bytes)):
        raise TemporaryAttachmentScopeResolutionError("TEMPORARY_ATTACHMENT_SCOPE_INVALID")
    normalized: list[str] = []
    try:
        values = tuple(attachment_refs)
    except TypeError as exc:
        raise TemporaryAttachmentScopeResolutionError("TEMPORARY_ATTACHMENT_SCOPE_INVALID") from exc
    if not values:
        raise TemporaryAttachmentScopeResolutionError("TEMPORARY_ATTACHMENT_SCOPE_INVALID")
    for value in values:
        if not isinstance(value, str) or not value.strip():
            raise TemporaryAttachmentScopeResolutionError("TEMPORARY_ATTACHMENT_SCOPE_INVALID")
        normalized.append(value.strip())
    if len(normalized) != len(set(normalized)):
        raise TemporaryAttachmentScopeResolutionError("TEMPORARY_ATTACHMENT_SCOPE_INVALID")
    return tuple(sorted(normalized))
