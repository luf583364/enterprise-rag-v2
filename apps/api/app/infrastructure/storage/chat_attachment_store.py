"""Private filesystem store for actor/session-bound temporary chat attachments."""

from __future__ import annotations

import json
import os
import re
import shutil
import tempfile
from dataclasses import asdict
from pathlib import Path

from app.domain.context.chat_attachment import (
    ChatAttachmentDerivedIndexStale,
    ChatAttachmentNotFound,
    ChatAttachmentRecord,
)
from app.domain.context.attachment_analysis import AttachmentAnalysisManifestV1
from app.domain.context.attachment_retrieval_index import (
    AttachmentEmbeddingFingerprintV1,
    AttachmentRetrievalIndexV1,
)
from app.domain.context.temporary_attachment_scope import owner_session_binding_hash

_DEFAULT_ROOT = Path(__file__).resolve().parents[5] / "data" / "chat_attachments"
_REF_RE = re.compile(r"^att_[0-9a-f]{32}$")


class FileChatAttachmentStore:
    """Stores payload and extracted text outside all answer-facing DTOs."""

    def __init__(self, root: Path | str | None = None) -> None:
        self._root = (Path(root) if root is not None else _DEFAULT_ROOT).resolve(strict=False)

    def save(
        self,
        record: ChatAttachmentRecord,
        *,
        original: bytes,
        suffix: str,
        extracted_text: str,
        analysis_manifest_json: str,
    ) -> None:
        directory = self._directory(record.attachment_ref)
        directory.mkdir(parents=True, exist_ok=False)
        try:
            _atomic_write(directory / f"original{suffix}", original)
            _atomic_write(directory / "content.txt", extracted_text.encode("utf-8"))
            _atomic_write(
                directory / "analysis_manifest.json",
                analysis_manifest_json.encode("utf-8"),
            )
            _atomic_write(
                directory / "metadata.json",
                json.dumps(
                    asdict(record),
                    ensure_ascii=False,
                    sort_keys=True,
                    separators=(",", ":"),
                ).encode("utf-8"),
            )
        except Exception:
            for item in directory.iterdir():
                if item.is_file():
                    item.unlink(missing_ok=True)
            directory.rmdir()
            raise

    def read_owned(
        self,
        attachment_ref: str,
        *,
        actor_id: str,
        session_id: str,
    ) -> tuple[ChatAttachmentRecord, str]:
        try:
            directory = self._directory(attachment_ref)
            payload = json.loads((directory / "metadata.json").read_text(encoding="utf-8"))
            record = ChatAttachmentRecord(**payload)
            if (
                record.attachment_ref != attachment_ref
                or record.actor_id != actor_id
                or record.session_id != session_id
            ):
                raise ChatAttachmentNotFound(attachment_ref)
            text = (directory / "content.txt").read_text(encoding="utf-8")
        except ChatAttachmentNotFound:
            raise
        except (FileNotFoundError, OSError, TypeError, ValueError, json.JSONDecodeError) as exc:
            raise ChatAttachmentNotFound(attachment_ref) from exc
        return record, text

    def read_owned_analysis_manifest(
        self,
        attachment_ref: str,
        *,
        actor_id: str,
        session_id: str,
    ) -> tuple[ChatAttachmentRecord, str]:
        record, _ = self.read_owned(
            attachment_ref,
            actor_id=actor_id,
            session_id=session_id,
        )
        try:
            manifest = (self._directory(attachment_ref) / "analysis_manifest.json").read_text(
                encoding="utf-8"
            )
        except (FileNotFoundError, OSError) as exc:
            raise ChatAttachmentNotFound(attachment_ref) from exc
        return record, manifest

    def write_owned_retrieval_index(
        self,
        attachment_ref: str,
        *,
        actor_id: str,
        session_id: str,
        index: AttachmentRetrievalIndexV1,
    ) -> None:
        record, manifest_json = self.read_owned_analysis_manifest(
            attachment_ref,
            actor_id=actor_id,
            session_id=session_id,
        )
        self._validate_retrieval_index_binding(
            index,
            record=record,
            manifest_json=manifest_json,
            expected_chunk_manifest_hash=index.chunk_manifest_hash,
            expected_chunker_version=index.chunker_version,
            expected_embedding_fingerprint=index.embedding_fingerprint,
        )
        _atomic_write(
            self._directory(attachment_ref) / "retrieval_index.json",
            index.model_dump_json(by_alias=False, exclude_none=False).encode("utf-8"),
        )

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
        record, manifest_json = self.read_owned_analysis_manifest(
            attachment_ref,
            actor_id=actor_id,
            session_id=session_id,
        )
        try:
            index = AttachmentRetrievalIndexV1.model_validate_json(
                (self._directory(attachment_ref) / "retrieval_index.json").read_text(encoding="utf-8")
            )
        except (FileNotFoundError, OSError, ValueError, json.JSONDecodeError) as exc:
            raise ChatAttachmentDerivedIndexStale("ATTACHMENT_RETRIEVAL_INDEX_STALE_OR_CORRUPT") from exc
        if index.manifest_hash != expected_manifest_hash:
            raise ChatAttachmentDerivedIndexStale("ATTACHMENT_RETRIEVAL_INDEX_MANIFEST_MISMATCH")
        self._validate_retrieval_index_binding(
            index,
            record=record,
            manifest_json=manifest_json,
            expected_chunk_manifest_hash=expected_chunk_manifest_hash,
            expected_chunker_version=expected_chunker_version,
            expected_embedding_fingerprint=expected_embedding_fingerprint,
        )
        return record, index

    def list_owned(
        self,
        *,
        actor_id: str,
        session_id: str,
    ) -> list[ChatAttachmentRecord]:
        if not self._root.exists():
            return []
        records: list[ChatAttachmentRecord] = []
        try:
            directories = tuple(self._root.iterdir())
        except OSError:
            return []
        for directory in directories:
            if not directory.is_dir() or _REF_RE.fullmatch(directory.name) is None:
                continue
            try:
                payload = json.loads((directory / "metadata.json").read_text(encoding="utf-8"))
                record = ChatAttachmentRecord(**payload)
            except (FileNotFoundError, OSError, TypeError, ValueError, json.JSONDecodeError):
                continue
            if (
                record.attachment_ref == directory.name
                and record.actor_id == actor_id
                and record.session_id == session_id
            ):
                records.append(record)
        return sorted(
            records,
            key=lambda item: (item.created_at, item.attachment_ref),
            reverse=True,
        )

    def read_owned_original(
        self,
        attachment_ref: str,
        *,
        actor_id: str,
        session_id: str,
    ) -> tuple[ChatAttachmentRecord, bytes]:
        record, _ = self.read_owned(
            attachment_ref,
            actor_id=actor_id,
            session_id=session_id,
        )
        suffix = Path(record.file_name).suffix.lower()
        try:
            original = (self._directory(attachment_ref) / f"original{suffix}").read_bytes()
        except (FileNotFoundError, OSError) as exc:
            raise ChatAttachmentNotFound(attachment_ref) from exc
        return record, original

    def delete_owned(
        self,
        attachment_ref: str,
        *,
        actor_id: str,
        session_id: str,
    ) -> None:
        self.read_owned(
            attachment_ref,
            actor_id=actor_id,
            session_id=session_id,
        )
        directory = self._directory(attachment_ref)
        try:
            shutil.rmtree(directory)
        except (FileNotFoundError, OSError) as exc:
            raise ChatAttachmentNotFound(attachment_ref) from exc

    def delete_session_owned(self, *, actor_id: str, session_id: str) -> int:
        records = self.list_owned(actor_id=actor_id, session_id=session_id)
        deleted = 0
        for record in records:
            self.delete_owned(
                record.attachment_ref,
                actor_id=actor_id,
                session_id=session_id,
            )
            deleted += 1
        return deleted

    def _directory(self, attachment_ref: str) -> Path:
        if _REF_RE.fullmatch(str(attachment_ref or "")) is None:
            raise ChatAttachmentNotFound(str(attachment_ref or ""))
        candidate = (self._root / attachment_ref).resolve(strict=False)
        if self._root not in candidate.parents:
            raise ChatAttachmentNotFound(attachment_ref)
        return candidate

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
            raise ChatAttachmentDerivedIndexStale("ATTACHMENT_RETRIEVAL_INDEX_MANIFEST_INVALID") from exc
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


def _atomic_write(path: Path, data: bytes) -> None:
    descriptor, temporary_name = tempfile.mkstemp(prefix=".attachment-", dir=path.parent)
    temporary = Path(temporary_name)
    try:
        with os.fdopen(descriptor, "wb") as stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)
