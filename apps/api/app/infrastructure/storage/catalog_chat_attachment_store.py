"""One catalog guard for legacy HTTP and all temporary attachment tools."""

from __future__ import annotations

from hashlib import sha256
from dataclasses import asdict
import json
from pathlib import Path

from app.domain.context.chat_attachment import ChatAttachmentNotFound, ChatAttachmentRecord
from app.domain.context.chat_attachment_catalog import AttachmentCatalogRepository
from app.infrastructure.storage.chat_attachment_store import FileChatAttachmentStore


class CatalogChatAttachmentStore(FileChatAttachmentStore):
    def __init__(
        self,
        catalog: AttachmentCatalogRepository,
        root=None,
        *,
        allow_legacy: bool = False,
        blobs=None,
        indexes=None,
    ) -> None:
        super().__init__(root, blobs=blobs, indexes=indexes)
        self.catalog = catalog
        self.allow_legacy = allow_legacy

    def _before_write(self, record: ChatAttachmentRecord) -> None:
        self.catalog.require_writable(record.attachment_ref, record.actor_id)

    def save_original(self, record: ChatAttachmentRecord, *, original: bytes, suffix: str) -> None:
        if (
            not original
            or len(original) != record.size_bytes
            or record.content_truncated
            or suffix != Path(record.file_name).suffix.lower()
        ):
            raise ValueError("attachment original metadata mismatch")
        ref = record.attachment_ref
        self.catalog.reserve(record, sha256(original).hexdigest(), None)
        try:
            self._before_write(record)
            self.blobs.create(ref)
            for name, data in {
                f"original{suffix}": original,
                "metadata.json": _metadata(record),
            }.items():
                self._before_write(record)
                self.blobs.write(ref, name, data)
            # The writer lease is over. Waiting for permission is a stable state.
            self.catalog.original_uploaded(ref, record.actor_id)
        except Exception:
            self.catalog.revoke_candidate(ref, record.actor_id)
            self.catalog.writer_finished(ref)
            self.cleanup(ref)
            raise

    def read_owned_uploaded_original(self, attachment_ref: str, *, actor_id: str, session_id: str):
        item = self._original_entry(attachment_ref, actor_id, session_id)
        try:
            original = self.blobs.read(
                attachment_ref, f"original{Path(item.record.file_name).suffix.lower()}"
            )
        except FileNotFoundError:
            self.catalog.unavailable(attachment_ref, actor_id)
            raise ChatAttachmentNotFound(attachment_ref) from None
        if (
            len(original) != item.record.size_bytes
            or sha256(original).hexdigest() != item.content_sha256
        ):
            self.catalog.unavailable(attachment_ref, actor_id)
            raise ChatAttachmentNotFound(attachment_ref)
        current = self._original_entry(attachment_ref, actor_id, session_id)
        if (current.content_sha256, current.record.size_bytes, current.record.file_name) != (
            item.content_sha256,
            item.record.size_bytes,
            item.record.file_name,
        ):
            raise ChatAttachmentNotFound(attachment_ref)
        return current.record, original

    def _original_entry(self, ref: str, actor_id: str, session_id: str):
        self.catalog.require_session(actor_id, session_id)
        item = self.catalog.get(ref, actor_id)
        if (
            item is None
            or item.state not in {"uploaded", "ready"}
            or item.record.session_id != session_id
        ):
            raise ChatAttachmentNotFound(ref)
        return item

    def complete_uploaded(
        self,
        record: ChatAttachmentRecord,
        *,
        extracted_text: str,
        analysis_manifest_json: str,
        source_job_id: str | None = None,
    ) -> None:
        # Reading also verifies original integrity; derived output cannot replace it.
        self.read_owned_uploaded_original(
            record.attachment_ref, actor_id=record.actor_id, session_id=record.session_id
        )
        self.catalog.begin_completion(record, source_job_id)
        try:
            objects = {
                "content.txt": extracted_text.encode("utf-8"),
                "analysis_manifest.json": analysis_manifest_json.encode("utf-8"),
                "metadata.json": _metadata(record),
            }
            for name, data in objects.items():
                self._before_write(record)
                self.blobs.write(record.attachment_ref, name, data)
            if source_job_id is None:
                self.catalog.publish(record.attachment_ref, record.actor_id)
        except Exception:
            # Preserve a valid uploaded original for retry. A concurrent deletion
            # stays revoked and uses the existing delayed-writer cleanup path.
            self.abort_uploaded_completion(
                record.attachment_ref,
                actor_id=record.actor_id,
                session_id=record.session_id,
                source_job_id=source_job_id,
            )
            raise

    def abort_uploaded_completion(
        self,
        attachment_ref: str,
        *,
        actor_id: str,
        session_id: str,
        source_job_id: str | None,
    ) -> bool:
        item = self.catalog.get(attachment_ref, actor_id, live=False)
        if item is None or item.record.session_id != session_id:
            raise ChatAttachmentNotFound(attachment_ref)
        released = self.catalog.completion_failed(
            attachment_ref,
            actor_id,
            source_job_id=source_job_id,
        )
        if released:
            self.cleanup(attachment_ref)
        return released

    def save(
        self,
        record: ChatAttachmentRecord,
        *,
        original: bytes,
        suffix: str,
        extracted_text: str,
        analysis_manifest_json: str,
        source_job_id: str | None = None,
    ) -> None:
        ref = record.attachment_ref
        self.catalog.reserve(record, sha256(original).hexdigest(), source_job_id)
        try:
            super().save(
                record,
                original=original,
                suffix=suffix,
                extracted_text=extracted_text,
                analysis_manifest_json=analysis_manifest_json,
            )
            if source_job_id is None:
                self.catalog.publish(ref, record.actor_id)
        except Exception:
            # A deleted session can revoke while the file writer is outside its transaction.
            self.catalog.revoke_candidate(ref, record.actor_id)
            self.catalog.writer_finished(ref)
            self.cleanup(ref)
            raise

    def _record_owned(self, ref: str, *, actor_id: str, session_id: str) -> ChatAttachmentRecord:
        self.catalog.require_session(actor_id, session_id)
        item = self.catalog.get(ref, actor_id)
        if item is None and self.allow_legacy:
            return super()._record_owned(ref, actor_id=actor_id, session_id=session_id)
        if item is None or item.state != "ready" or item.record.session_id != session_id:
            raise ChatAttachmentNotFound(ref)
        return item.record

    def read_owned_original(self, attachment_ref: str, *, actor_id: str, session_id: str):
        self._record_owned(attachment_ref, actor_id=actor_id, session_id=session_id)
        try:
            record, value = super().read_owned_original(
                attachment_ref, actor_id=actor_id, session_id=session_id
            )
        except ChatAttachmentNotFound:
            self.catalog.unavailable(attachment_ref, actor_id)
            raise
        item = self.catalog.get(attachment_ref, actor_id)
        if item and sha256(value).hexdigest() != item.content_sha256:
            self.catalog.unavailable(attachment_ref, actor_id)
            raise ChatAttachmentNotFound(attachment_ref)
        # Recheck after I/O: a concurrent deletion cannot authorize a fresh response.
        self._record_owned(attachment_ref, actor_id=actor_id, session_id=session_id)
        return record, value

    def list_owned(self, *, actor_id: str, session_id: str) -> list[ChatAttachmentRecord]:
        records = [
            e.record
            for e in self.catalog.list_entries(
                actor_id, session_id=session_id, status="ready", limit=None
            )
        ]
        if self.allow_legacy:
            # Compatibility only; the new user catalog never scans files online.
            known = {r.attachment_ref for r in records}
            records.extend(
                r
                for r in super().list_owned(actor_id=actor_id, session_id=session_id)
                if r.attachment_ref not in known
            )
        return sorted(records, key=lambda r: (r.created_at, r.attachment_ref), reverse=True)

    def prepare_session_delete(self, *, actor_id: str, session_id: str) -> None:
        self.catalog.require_session(actor_id, session_id)
        if not self.allow_legacy:
            return
        legacy = FileChatAttachmentStore(blobs=self.blobs, indexes=self.indexes)
        for record in legacy.list_owned(actor_id=actor_id, session_id=session_id):
            if self.catalog.get(record.attachment_ref, actor_id) is None:
                self.catalog.import_legacy(record, "", unavailable=True)

    def delete_owned(self, attachment_ref: str, *, actor_id: str, session_id: str) -> None:
        item = self.catalog.get(attachment_ref, actor_id, live=False)
        if item is None and self.allow_legacy:
            self.prepare_session_delete(actor_id=actor_id, session_id=session_id)
            item = self.catalog.get(attachment_ref, actor_id, live=False)
        if item is None or item.record.session_id != session_id:
            raise ChatAttachmentNotFound(attachment_ref)
        self.catalog.revoke(attachment_ref, actor_id)
        self.cleanup(attachment_ref)

    def delete_session_owned(self, *, actor_id: str, session_id: str) -> int:
        # Session deletion already revoked in its DB transaction. No live-session lookup here.
        refs = self.catalog.pending_for_session(actor_id, session_id)
        return sum(self.cleanup(ref) for ref in refs)

    def cleanup(self, ref: str) -> bool:
        if not self.catalog.can_clean(ref):
            return False
        try:
            self.indexes.delete(ref)
            self.blobs.delete(ref)
        except (OSError, ChatAttachmentNotFound):
            self.catalog.cleaned(ref, error=True)
            return False
        self.catalog.cleaned(ref)
        return True


def _metadata(record: ChatAttachmentRecord) -> bytes:
    return json.dumps(
        asdict(record), ensure_ascii=False, sort_keys=True, separators=(",", ":")
    ).encode("utf-8")
