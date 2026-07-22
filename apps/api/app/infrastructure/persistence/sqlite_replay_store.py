"""AES-256-GCM encrypted SQLite persistence for restricted replay snapshots."""

from __future__ import annotations

import base64
import hashlib
import json
import secrets
from collections.abc import Callable
from datetime import UTC, datetime, timedelta

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from pydantic import ValidationError
from sqlalchemy import delete

from app.domain.observability.replay import (
    REPLAY_KEY_VERSION,
    AuthorizedReplayPayload,
    ReplayAccessAuditRecord,
    ReplayExpired,
    ReplayIntegrityError,
    ReplayKeyUnavailable,
    ReplayNotFound,
    ReplaySnapshot,
    ReplaySnapshotMetadata,
    ReplayWriteRequest,
)
from app.infrastructure.persistence.db import SessionFactory
from app.infrastructure.persistence.tables import (
    RestrictedReplayAccessAuditRow,
    RestrictedReplaySnapshotRow,
)
from app.infrastructure.secrets import SecretProvider

_KEY_NAME = "REPLAY_ENCRYPTION_KEY"


class SqliteReplayStore:
    def __init__(
        self,
        sessions: SessionFactory,
        secret_provider: SecretProvider,
        *,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        self._sessions = sessions
        self._secrets = secret_provider
        self._clock = clock or (lambda: datetime.now(UTC))

    def write(self, request: ReplayWriteRequest) -> ReplaySnapshotMetadata:
        key = _load_key(self._secrets)
        created = _as_utc(self._clock())
        expires = created + timedelta(days=request.retention_days)
        snapshot_ref = f"replay:{secrets.token_hex(16)}"
        metadata = ReplaySnapshotMetadata(
            snapshot_ref=snapshot_ref,
            request_id=request.request_id,
            trace_id=request.trace_id,
            actor_id=request.actor_id,
            workspace_id=request.workspace_id,
            key_version=REPLAY_KEY_VERSION,
            content_hash="sha256:" + "0" * 64,
            release_id=request.payload.release_id,
            created_at=created.isoformat(),
            expires_at=expires.isoformat(),
        )
        plaintext = _canonical_json(request.payload.model_dump(mode="json"))
        nonce = secrets.token_bytes(12)
        ciphertext = AESGCM(key).encrypt(nonce, plaintext, _aad(metadata))
        content_hash = _ciphertext_hash(nonce, ciphertext)
        metadata = metadata.model_copy(update={"content_hash": content_hash})

        with self._sessions.begin() as session:
            session.add(
                RestrictedReplaySnapshotRow(
                    **metadata.model_dump(),
                    nonce=nonce,
                    ciphertext=ciphertext,
                )
            )
        return metadata

    def read(self, snapshot_ref: str) -> ReplaySnapshot:
        key = _load_key(self._secrets)
        with self._sessions() as session:
            row = session.get(RestrictedReplaySnapshotRow, snapshot_ref)
            if row is None:
                raise ReplayNotFound("replay snapshot was not found")
            try:
                metadata = _metadata(row)
            except ValidationError as exc:
                raise ReplayIntegrityError("replay metadata contract mismatch") from exc
            nonce = bytes(row.nonce)
            ciphertext = bytes(row.ciphertext)

        if not secrets.compare_digest(metadata.content_hash, _ciphertext_hash(nonce, ciphertext)):
            raise ReplayIntegrityError("replay ciphertext hash mismatch")
        try:
            plaintext = AESGCM(key).decrypt(nonce, ciphertext, _aad(metadata))
        except InvalidTag as exc:
            raise ReplayIntegrityError("replay authentication tag mismatch") from exc
        try:
            expires_at = datetime.fromisoformat(metadata.expires_at)
        except ValueError as exc:
            raise ReplayIntegrityError("replay retention timestamp is invalid") from exc
        if _as_utc(self._clock()) >= expires_at:
            raise ReplayExpired("replay snapshot has expired")
        try:
            payload = AuthorizedReplayPayload.model_validate_json(plaintext)
        except ValidationError as exc:
            raise ReplayIntegrityError("replay plaintext contract mismatch") from exc
        return ReplaySnapshot(metadata=metadata, payload=payload)

    def purge_expired(self) -> int:
        now = _as_utc(self._clock()).isoformat()
        with self._sessions.begin() as session:
            result = session.execute(
                delete(RestrictedReplaySnapshotRow).where(
                    RestrictedReplaySnapshotRow.expires_at <= now
                )
            )
            return int(result.rowcount or 0)

    def record_access(self, record: ReplayAccessAuditRecord) -> None:
        """Commit before a caller may receive plaintext from a read attempt."""

        with self._sessions.begin() as session:
            session.add(RestrictedReplayAccessAuditRow(**record.model_dump()))


def _load_key(provider: SecretProvider) -> bytes:
    encoded = provider.get(_KEY_NAME)
    if encoded is None:
        raise ReplayKeyUnavailable(f"{_KEY_NAME} is not configured")
    try:
        key = base64.b64decode(encoded, validate=True)
    except (ValueError, TypeError) as exc:
        raise ReplayKeyUnavailable(f"{_KEY_NAME} must be valid base64") from exc
    if len(key) != 32:
        raise ReplayKeyUnavailable(f"{_KEY_NAME} must decode to exactly 32 bytes")
    return key


def _metadata(row: RestrictedReplaySnapshotRow) -> ReplaySnapshotMetadata:
    return ReplaySnapshotMetadata(
        snapshot_ref=row.snapshot_ref,
        request_id=row.request_id,
        trace_id=row.trace_id,
        actor_id=row.actor_id,
        workspace_id=row.workspace_id,
        schema_version=row.schema_version,
        classification=row.classification,
        key_version=row.key_version,
        content_hash=row.content_hash,
        release_id=row.release_id,
        created_at=row.created_at,
        expires_at=row.expires_at,
    )


def _aad(metadata: ReplaySnapshotMetadata) -> bytes:
    return _canonical_json(
        metadata.model_dump(
            mode="json",
            exclude={"content_hash"},
        )
    )


def _canonical_json(value: object) -> bytes:
    return json.dumps(
        value,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")


def _ciphertext_hash(nonce: bytes, ciphertext: bytes) -> str:
    return "sha256:" + hashlib.sha256(nonce + ciphertext).hexdigest()


def _as_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)
