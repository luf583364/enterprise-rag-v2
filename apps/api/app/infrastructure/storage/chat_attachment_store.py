"""Attachment bundle compatibility facade with independently injectable providers."""

from __future__ import annotations

import json
from dataclasses import asdict
from pathlib import Path

from app.domain.context.chat_attachment import (
    ChatAttachmentDerivedIndexStale,
    ChatAttachmentNotFound,
    ChatAttachmentRecord,
)
from app.domain.context.chat_attachment_catalog import AttachmentBlobStore, AttachmentIndexStore
from app.domain.context.attachment_analysis import AttachmentAnalysisManifestV1
from app.domain.context.attachment_retrieval_index import (
    AttachmentEmbeddingFingerprintV1,
    AttachmentRetrievalIndexV1,
)
from app.domain.context.temporary_attachment_scope import owner_session_binding_hash
from app.infrastructure.storage.chat_attachment_providers import (
    FileAttachmentBlobStore,
    FileAttachmentIndexStore,
)


class FileChatAttachmentStore:
    def __init__(
        self,
        root: Path | str | None = None,
        *,
        blobs: AttachmentBlobStore | None = None,
        indexes: AttachmentIndexStore | None = None,
    ) -> None:
        self.blobs = blobs if blobs is not None else FileAttachmentBlobStore(root)
        self.indexes = indexes if indexes is not None else FileAttachmentIndexStore(root)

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
        self._before_write(record)
        self.blobs.create(ref)
        try:
            objects = {
                f"original{suffix}": original,
                "content.txt": extracted_text.encode("utf-8"),
                "analysis_manifest.json": analysis_manifest_json.encode("utf-8"),
                "metadata.json": json.dumps(
                    asdict(record), ensure_ascii=False, sort_keys=True, separators=(",", ":")
                ).encode("utf-8"),
            }
            for name, data in objects.items():
                self._before_write(record)
                self.blobs.write(ref, name, data)
        except Exception:
            self.blobs.delete(ref)
            raise

    def _before_write(self, record: ChatAttachmentRecord) -> None:
        """Catalog-backed instances revalidate the writer lease between objects."""

    def _record_owned(self, ref: str, *, actor_id: str, session_id: str) -> ChatAttachmentRecord:
        try:
            record = ChatAttachmentRecord(**json.loads(self.blobs.read(ref, "metadata.json")))
        except (FileNotFoundError, TypeError, ValueError) as exc:
            raise ChatAttachmentNotFound(ref) from exc
        if (record.attachment_ref, record.actor_id, record.session_id) != (
            ref,
            actor_id,
            session_id,
        ):
            raise ChatAttachmentNotFound(ref)
        return record

    def read_owned(
        self, attachment_ref: str, *, actor_id: str, session_id: str
    ) -> tuple[ChatAttachmentRecord, str]:
        record = self._record_owned(attachment_ref, actor_id=actor_id, session_id=session_id)
        try:
            text = self.blobs.read(attachment_ref, "content.txt").decode("utf-8")
        except (FileNotFoundError, UnicodeError) as exc:
            raise ChatAttachmentNotFound(attachment_ref) from exc
        return record, text

    def read_owned_analysis_manifest(
        self, attachment_ref: str, *, actor_id: str, session_id: str
    ) -> tuple[ChatAttachmentRecord, str]:
        record = self._record_owned(attachment_ref, actor_id=actor_id, session_id=session_id)
        try:
            value = self.blobs.read(attachment_ref, "analysis_manifest.json").decode("utf-8")
        except (FileNotFoundError, UnicodeError) as exc:
            raise ChatAttachmentNotFound(attachment_ref) from exc
        return record, value

    def read_owned_original(
        self, attachment_ref: str, *, actor_id: str, session_id: str
    ) -> tuple[ChatAttachmentRecord, bytes]:
        record = self._record_owned(attachment_ref, actor_id=actor_id, session_id=session_id)
        try:
            value = self.blobs.read(
                attachment_ref, f"original{Path(record.file_name).suffix.lower()}"
            )
        except FileNotFoundError as exc:
            raise ChatAttachmentNotFound(attachment_ref) from exc
        return record, value

    def list_owned(self, *, actor_id: str, session_id: str) -> list[ChatAttachmentRecord]:
        records = []
        for ref in self.blobs.refs():
            try:
                records.append(self._record_owned(ref, actor_id=actor_id, session_id=session_id))
            except ChatAttachmentNotFound:
                continue
        return sorted(records, key=lambda r: (r.created_at, r.attachment_ref), reverse=True)

    def delete_owned(self, attachment_ref: str, *, actor_id: str, session_id: str) -> None:
        self._record_owned(attachment_ref, actor_id=actor_id, session_id=session_id)
        self.indexes.delete(attachment_ref)
        self.blobs.delete(attachment_ref)

    def delete_session_owned(self, *, actor_id: str, session_id: str) -> int:
        records = self.list_owned(actor_id=actor_id, session_id=session_id)
        for record in records:
            self.delete_owned(record.attachment_ref, actor_id=actor_id, session_id=session_id)
        return len(records)

    def write_owned_retrieval_index(
        self,
        attachment_ref: str,
        *,
        actor_id: str,
        session_id: str,
        index: AttachmentRetrievalIndexV1,
    ) -> None:
        record, manifest = self.read_owned_analysis_manifest(
            attachment_ref, actor_id=actor_id, session_id=session_id
        )
        self._validate_retrieval_index_binding(
            index,
            record=record,
            manifest_json=manifest,
            expected_chunk_manifest_hash=index.chunk_manifest_hash,
            expected_chunker_version=index.chunker_version,
            expected_embedding_fingerprint=index.embedding_fingerprint,
        )
        self.indexes.write(attachment_ref, index.model_dump_json().encode("utf-8"))

    def read_owned_retrieval_index(
        self,
        attachment_ref: str,
        *,
        actor_id: str,
        session_id: str,
        expected_manifest_hash: str,
        expected_chunk_manifest_hash: str,
        expected_chunker_version: str,
        expected_embedding_fingerprint: AttachmentEmbeddingFingerprintV1,
    ) -> tuple[ChatAttachmentRecord, AttachmentRetrievalIndexV1]:
        record, manifest = self.read_owned_analysis_manifest(
            attachment_ref, actor_id=actor_id, session_id=session_id
        )
        try:
            index = AttachmentRetrievalIndexV1.model_validate_json(
                self.indexes.read(attachment_ref)
            )
        except (FileNotFoundError, ValueError) as exc:
            raise ChatAttachmentDerivedIndexStale(
                "ATTACHMENT_RETRIEVAL_INDEX_STALE_OR_CORRUPT"
            ) from exc
        if index.manifest_hash != expected_manifest_hash:
            raise ChatAttachmentDerivedIndexStale("ATTACHMENT_RETRIEVAL_INDEX_MANIFEST_MISMATCH")
        self._validate_retrieval_index_binding(
            index,
            record=record,
            manifest_json=manifest,
            expected_chunk_manifest_hash=expected_chunk_manifest_hash,
            expected_chunker_version=expected_chunker_version,
            expected_embedding_fingerprint=expected_embedding_fingerprint,
        )
        return record, index

    @staticmethod
    def _validate_retrieval_index_binding(
        index: AttachmentRetrievalIndexV1,
        *,
        record: ChatAttachmentRecord,
        manifest_json: str,
        expected_chunk_manifest_hash: str,
        expected_chunker_version: str,
        expected_embedding_fingerprint: AttachmentEmbeddingFingerprintV1,
    ) -> None:
        try:
            manifest = AttachmentAnalysisManifestV1.model_validate_json(manifest_json)
        except ValueError as exc:
            raise ChatAttachmentDerivedIndexStale(
                "ATTACHMENT_RETRIEVAL_INDEX_MANIFEST_INVALID"
            ) from exc
        if (
            index.attachment_ref != record.attachment_ref
            or index.owner_session_binding_hash
            != owner_session_binding_hash(actor_id=record.actor_id, session_id=record.session_id)
            or index.manifest_hash != manifest.manifest_hash
            or index.chunk_manifest_hash != expected_chunk_manifest_hash
            or index.chunker_version != expected_chunker_version
            or index.embedding_fingerprint != expected_embedding_fingerprint
        ):
            raise ChatAttachmentDerivedIndexStale("ATTACHMENT_RETRIEVAL_INDEX_BINDING_MISMATCH")
