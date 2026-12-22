"""Restart-safe, server-only descriptors for the shared ProfileIndex artifact."""

from __future__ import annotations

import hashlib
import json
import math
import os
import re
import tempfile
from pathlib import Path
from typing import Any

from app.application.ingestion.index_rebuild_service import (
    default_knowledge_base_candidate_artifact_root,
)
from app.application.knowledge_base.knowledge_base_profile_index_builder import (
    OpenedProfileIndexArtifact,
    ProfileIndexArtifactMember,
    ProfileIndexSemanticRecord,
    PublishedProfileIndexArtifact,
)
from app.domain.knowledge_base.profile_routing import (
    KnowledgeBaseProfileRoutingDocument,
    build_profile_routing_document,
)
from app.domain.knowledge_base.releases import KnowledgeBaseProfileVersion


_MEMBER_SCHEMA = "knowledge-base-profile-index-artifact.v1"
_SEMANTIC_SCHEMA = "knowledge-base-profile-semantic-index-artifact.v1"
_SAFE_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,255}$")
_SHA256 = re.compile(r"^[0-9a-f]{64}$")
_MAX_DESCRIPTOR_BYTES = 4 * 1024 * 1024


class ProfileIndexArtifactError(ValueError):
    """Stable payload-free failure; paths and descriptor content stay server-side."""

    _SAFE_CODES = frozenset(
        {
            "PROFILE_INDEX_ARTIFACT_ID_INVALID",
            "PROFILE_INDEX_ARTIFACT_CONFLICT",
            "PROFILE_INDEX_ARTIFACT_INVALID",
            "PROFILE_INDEX_ARTIFACT_SEMANTIC_UNAVAILABLE",
            "PROFILE_INDEX_ARTIFACT_UNAVAILABLE",
        }
    )

    def __init__(self, code: str) -> None:
        self.code = code if code in self._SAFE_CODES else "PROFILE_INDEX_ARTIFACT_UNAVAILABLE"
        super().__init__(self.code)


def default_profile_index_artifact_root() -> Path:
    """Reuse the candidate-artifact SSOT; the adapter owns its `profile/` child."""

    return default_knowledge_base_candidate_artifact_root()


class FileSystemProfileIndexArtifactStore:
    """Publish immutable semantic descriptors and revalidate them after restart."""

    def __init__(self, root: Path | str | None = None) -> None:
        self._root = Path(root or default_profile_index_artifact_root()).resolve()

    def publish(
        self,
        *,
        profile_index_version_id: str,
        embedding_fingerprint: str,
        profiles: tuple[KnowledgeBaseProfileVersion, ...],
        semantic_records: tuple[ProfileIndexSemanticRecord, ...] | None = None,
    ) -> PublishedProfileIndexArtifact:
        artifact_id = _safe_artifact_id(profile_index_version_id)
        if (
            not isinstance(embedding_fingerprint, str)
            or not embedding_fingerprint.strip()
            or len(embedding_fingerprint) > 256
        ):
            raise ProfileIndexArtifactError("PROFILE_INDEX_ARTIFACT_INVALID")
        members = tuple(
            ProfileIndexArtifactMember(
                kb_id=profile.kb_id,
                profile_version_id=profile.profile_version_id,
                profile_hash=profile.profile_hash,
            )
            for profile in profiles
        )
        _validate_members(members)
        if semantic_records is not None:
            _validate_semantic_records(semantic_records, profiles=profiles)
        semantic = {
            "schema_version": (
                _SEMANTIC_SCHEMA if semantic_records is not None else _MEMBER_SCHEMA
            ),
            "profile_index_version_id": artifact_id,
            "embedding_fingerprint": embedding_fingerprint,
            "embedded_member_count": len(members),
            "members": [
                {
                    "kb_id": member.kb_id,
                    "profile_version_id": member.profile_version_id,
                    "profile_hash": member.profile_hash,
                }
                for member in members
            ],
        }
        if semantic_records is not None:
            semantic["records"] = [
                {
                    "document": record.document.model_dump(mode="json"),
                    "embedding": list(record.embedding),
                }
                for record in semantic_records
            ]
        artifact_hash = _sha256(semantic)
        payload = {**semantic, "artifact_hash": artifact_hash}
        path = self._artifact_path(artifact_id)
        _publish_if_absent(path, _canonical_json(payload))
        inspected = self.inspect(profile_index_version_id=artifact_id)
        expected = PublishedProfileIndexArtifact(
            artifact_hash=artifact_hash,
            embedded_member_count=len(members),
            members=members,
            embedding_fingerprint=embedding_fingerprint,
            backend_ref=str(path),
        )
        if inspected != expected:
            raise ProfileIndexArtifactError("PROFILE_INDEX_ARTIFACT_CONFLICT")
        return inspected

    def inspect(self, *, profile_index_version_id: str) -> PublishedProfileIndexArtifact:
        receipt, _records = self._read_artifact(profile_index_version_id=profile_index_version_id)
        return receipt

    def open_semantic(
        self,
        *,
        profile_index_version_id: str,
    ) -> OpenedProfileIndexArtifact:
        receipt, records = self._read_artifact(profile_index_version_id=profile_index_version_id)
        if records is None:
            raise ProfileIndexArtifactError("PROFILE_INDEX_ARTIFACT_SEMANTIC_UNAVAILABLE")
        return OpenedProfileIndexArtifact(
            artifact_hash=receipt.artifact_hash,
            embedding_fingerprint=receipt.embedding_fingerprint,
            records=records,
        )

    def _read_artifact(
        self,
        *,
        profile_index_version_id: str,
    ) -> tuple[PublishedProfileIndexArtifact, tuple[ProfileIndexSemanticRecord, ...] | None]:
        artifact_id = _safe_artifact_id(profile_index_version_id)
        path = self._artifact_path(artifact_id)
        payload = _read_payload(path)
        schema_version = payload.get("schema_version")
        expected_keys = {
            "schema_version",
            "profile_index_version_id",
            "embedding_fingerprint",
            "embedded_member_count",
            "members",
            "artifact_hash",
        }
        if schema_version == _SEMANTIC_SCHEMA:
            expected_keys.add("records")
        elif schema_version != _MEMBER_SCHEMA:
            raise ProfileIndexArtifactError("PROFILE_INDEX_ARTIFACT_INVALID")
        if set(payload) != expected_keys:
            raise ProfileIndexArtifactError("PROFILE_INDEX_ARTIFACT_INVALID")
        if (
            payload["profile_index_version_id"] != artifact_id
            or not isinstance(payload["embedding_fingerprint"], str)
            or not payload["embedding_fingerprint"].strip()
            or len(payload["embedding_fingerprint"]) > 256
            or not isinstance(payload["embedded_member_count"], int)
            or not isinstance(payload["members"], list)
            or payload["embedded_member_count"] != len(payload["members"])
            or not 1 <= len(payload["members"]) <= 10_000
        ):
            raise ProfileIndexArtifactError("PROFILE_INDEX_ARTIFACT_INVALID")
        members = tuple(_member(item) for item in payload["members"])
        _validate_members(members)
        records: tuple[ProfileIndexSemanticRecord, ...] | None = None
        if schema_version == _SEMANTIC_SCHEMA:
            raw_records = payload["records"]
            if not isinstance(raw_records, list) or len(raw_records) != len(members):
                raise ProfileIndexArtifactError("PROFILE_INDEX_ARTIFACT_INVALID")
            records = tuple(_semantic_record(item) for item in raw_records)
            _validate_semantic_records_against_members(records, members=members)
        artifact_hash = payload["artifact_hash"]
        semantic = {key: value for key, value in payload.items() if key != "artifact_hash"}
        if (
            not isinstance(artifact_hash, str)
            or _SHA256.fullmatch(artifact_hash) is None
            or artifact_hash != _sha256(semantic)
        ):
            raise ProfileIndexArtifactError("PROFILE_INDEX_ARTIFACT_INVALID")
        return (
            PublishedProfileIndexArtifact(
                artifact_hash=artifact_hash,
                embedded_member_count=payload["embedded_member_count"],
                members=members,
                embedding_fingerprint=payload["embedding_fingerprint"],
                backend_ref=str(path),
            ),
            records,
        )

    def archive_artifact(self, version_id: str) -> Path:
        return self._root / "profile" / f"{_safe_artifact_id(version_id)}.json"

    def _artifact_path(self, artifact_id: str) -> Path:
        parent = (self._root / "profile").resolve()
        candidate = (parent / f"{artifact_id}.json").resolve()
        if candidate.parent != parent:
            raise ProfileIndexArtifactError("PROFILE_INDEX_ARTIFACT_ID_INVALID")
        return candidate


def _safe_artifact_id(value: object) -> str:
    if not isinstance(value, str) or _SAFE_ID.fullmatch(value) is None:
        raise ProfileIndexArtifactError("PROFILE_INDEX_ARTIFACT_ID_INVALID")
    return value


def _opaque_contract_id(value: object) -> str:
    """Validate an embedded contract ID without treating it as a path segment."""

    if not isinstance(value, str) or not 1 <= len(value) <= 256 or value != value.strip():
        raise ProfileIndexArtifactError("PROFILE_INDEX_ARTIFACT_INVALID")
    return value


def _member(value: object) -> ProfileIndexArtifactMember:
    if not isinstance(value, dict) or set(value) != {
        "kb_id",
        "profile_version_id",
        "profile_hash",
    }:
        raise ProfileIndexArtifactError("PROFILE_INDEX_ARTIFACT_INVALID")
    kb_id = _opaque_contract_id(value["kb_id"])
    profile_version_id = _opaque_contract_id(value["profile_version_id"])
    profile_hash = value["profile_hash"]
    if not isinstance(profile_hash, str) or _SHA256.fullmatch(profile_hash) is None:
        raise ProfileIndexArtifactError("PROFILE_INDEX_ARTIFACT_INVALID")
    return ProfileIndexArtifactMember(
        kb_id=kb_id,
        profile_version_id=profile_version_id,
        profile_hash=profile_hash,
    )


def _validate_members(members: tuple[ProfileIndexArtifactMember, ...]) -> None:
    if not 1 <= len(members) <= 10_000:
        raise ProfileIndexArtifactError("PROFILE_INDEX_ARTIFACT_INVALID")
    keys = tuple((member.kb_id, member.profile_version_id) for member in members)
    if keys != tuple(sorted(set(keys))):
        raise ProfileIndexArtifactError("PROFILE_INDEX_ARTIFACT_INVALID")
    for member in members:
        _opaque_contract_id(member.kb_id)
        _opaque_contract_id(member.profile_version_id)
        if _SHA256.fullmatch(member.profile_hash) is None:
            raise ProfileIndexArtifactError("PROFILE_INDEX_ARTIFACT_INVALID")


def _validate_semantic_records(
    records: tuple[ProfileIndexSemanticRecord, ...],
    *,
    profiles: tuple[KnowledgeBaseProfileVersion, ...],
) -> None:
    if len(records) != len(profiles):
        raise ProfileIndexArtifactError("PROFILE_INDEX_ARTIFACT_INVALID")
    expected_documents = tuple(build_profile_routing_document(profile) for profile in profiles)
    if tuple(record.document for record in records) != expected_documents:
        raise ProfileIndexArtifactError("PROFILE_INDEX_ARTIFACT_INVALID")
    _validate_unique_semantic_kbs(records)
    _validate_semantic_vectors(records)


def _validate_semantic_records_against_members(
    records: tuple[ProfileIndexSemanticRecord, ...],
    *,
    members: tuple[ProfileIndexArtifactMember, ...],
) -> None:
    bindings = tuple(
        (record.document.kb_id, record.document.profile_version_id, record.document.profile_hash)
        for record in records
    )
    expected = tuple(
        (member.kb_id, member.profile_version_id, member.profile_hash) for member in members
    )
    if bindings != expected:
        raise ProfileIndexArtifactError("PROFILE_INDEX_ARTIFACT_INVALID")
    _validate_unique_semantic_kbs(records)
    _validate_semantic_vectors(records)


def _validate_unique_semantic_kbs(records: tuple[ProfileIndexSemanticRecord, ...]) -> None:
    kb_ids = tuple(record.document.kb_id for record in records)
    if len(kb_ids) != len(set(kb_ids)):
        raise ProfileIndexArtifactError("PROFILE_INDEX_ARTIFACT_INVALID")


def _validate_semantic_vectors(records: tuple[ProfileIndexSemanticRecord, ...]) -> None:
    dimensions: set[int] = set()
    for record in records:
        vector = record.embedding
        if not 1 <= len(vector) <= 8192 or any(not math.isfinite(value) for value in vector):
            raise ProfileIndexArtifactError("PROFILE_INDEX_ARTIFACT_INVALID")
        dimensions.add(len(vector))
    if len(dimensions) != 1:
        raise ProfileIndexArtifactError("PROFILE_INDEX_ARTIFACT_INVALID")


def _semantic_record(value: object) -> ProfileIndexSemanticRecord:
    if not isinstance(value, dict) or set(value) != {"document", "embedding"}:
        raise ProfileIndexArtifactError("PROFILE_INDEX_ARTIFACT_INVALID")
    try:
        document = KnowledgeBaseProfileRoutingDocument.model_validate(value["document"])
    except Exception as exc:
        raise ProfileIndexArtifactError("PROFILE_INDEX_ARTIFACT_INVALID") from exc
    raw_embedding = value["embedding"]
    if not isinstance(raw_embedding, list) or not 1 <= len(raw_embedding) <= 8192:
        raise ProfileIndexArtifactError("PROFILE_INDEX_ARTIFACT_INVALID")
    embedding: list[float] = []
    for component in raw_embedding:
        if isinstance(component, bool) or not isinstance(component, (int, float)):
            raise ProfileIndexArtifactError("PROFILE_INDEX_ARTIFACT_INVALID")
        number = float(component)
        if not math.isfinite(number):
            raise ProfileIndexArtifactError("PROFILE_INDEX_ARTIFACT_INVALID")
        embedding.append(number)
    return ProfileIndexSemanticRecord(document=document, embedding=tuple(embedding))


def _read_payload(path: Path) -> dict[str, Any]:
    try:
        if not path.is_file() or path.stat().st_size > _MAX_DESCRIPTOR_BYTES:
            raise ProfileIndexArtifactError("PROFILE_INDEX_ARTIFACT_UNAVAILABLE")
        payload = json.loads(path.read_text(encoding="utf-8"))
    except ProfileIndexArtifactError:
        raise
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise ProfileIndexArtifactError("PROFILE_INDEX_ARTIFACT_UNAVAILABLE") from exc
    if not isinstance(payload, dict):
        raise ProfileIndexArtifactError("PROFILE_INDEX_ARTIFACT_INVALID")
    return payload


def _publish_if_absent(path: Path, encoded: bytes) -> None:
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        if path.exists():
            if path.read_bytes() == encoded:
                return
            raise ProfileIndexArtifactError("PROFILE_INDEX_ARTIFACT_CONFLICT")
        descriptor, temporary_name = tempfile.mkstemp(
            prefix=".profile-index-",
            suffix=".tmp",
            dir=path.parent,
        )
        temporary = Path(temporary_name)
        try:
            with os.fdopen(descriptor, "wb") as stream:
                stream.write(encoded)
                stream.flush()
                os.fsync(stream.fileno())
            try:
                os.link(temporary, path)
            except FileExistsError:
                if path.read_bytes() != encoded:
                    raise ProfileIndexArtifactError("PROFILE_INDEX_ARTIFACT_CONFLICT")
            except OSError as exc:
                if not path.exists() or path.read_bytes() != encoded:
                    raise ProfileIndexArtifactError("PROFILE_INDEX_ARTIFACT_UNAVAILABLE") from exc
        finally:
            temporary.unlink(missing_ok=True)
    except ProfileIndexArtifactError:
        raise
    except OSError as exc:
        raise ProfileIndexArtifactError("PROFILE_INDEX_ARTIFACT_UNAVAILABLE") from exc


def _canonical_json(payload: object) -> bytes:
    return json.dumps(
        payload,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
        allow_nan=False,
    ).encode("utf-8")


def _sha256(payload: object) -> str:
    return hashlib.sha256(_canonical_json(payload)).hexdigest()
