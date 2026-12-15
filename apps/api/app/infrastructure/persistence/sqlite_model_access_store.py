"""Workspace/profile-isolated model configuration with transactional CAS and audit."""

from __future__ import annotations

from copy import deepcopy
from dataclasses import dataclass
from datetime import UTC, datetime
import json
from uuid import uuid4

from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.domain.model_access.embedding_snapshots import intranet_embedding_candidate
from app.infrastructure.model_access_secrets import ModelAccessCipher, ModelAccessSecretUnavailable
from app.infrastructure.persistence.db import SessionFactory
from app.infrastructure.persistence.tables import (
    ModelAccessAuditRow,
    ModelAccessCredentialRow,
    ModelAccessObservationRow,
    ModelAccessReleaseRow,
    ModelAccessWorkspaceRow,
)


@dataclass(frozen=True)
class ModelAccessScope:
    workspace_id: str
    data_profile_id: str

    def __post_init__(self) -> None:
        if not self.workspace_id.strip() or not self.data_profile_id.strip():
            raise ValueError("model access scope must be explicit")


class ModelAccessStoreError(RuntimeError):
    def __init__(self, code: str) -> None:
        self.code = code
        super().__init__(code)


def _now() -> str:
    return datetime.now(UTC).isoformat()


def _initial_state() -> dict:
    return {
        "active_release_id": None,
        "activation_revision": 0,
        "disabled_connection_ids": [],
        "last_activation_at": None,
    }


def _scope_filter(row, scope: ModelAccessScope):
    return (row.workspace_id == scope.workspace_id, row.data_profile_id == scope.data_profile_id)


class SQLiteModelAccessStore:
    def __init__(self, session_factory: SessionFactory, cipher: ModelAccessCipher | None = None):
        self._sessions = session_factory
        self._cipher = cipher

    def get_draft(self, scope: ModelAccessScope) -> dict | None:
        with self._sessions() as session:
            row = session.get(ModelAccessWorkspaceRow, (scope.workspace_id, scope.data_profile_id))
            return deepcopy(row.draft_payload) if row else None

    def get_state(self, scope: ModelAccessScope) -> dict:
        with self._sessions() as session:
            row = session.get(ModelAccessWorkspaceRow, (scope.workspace_id, scope.data_profile_id))
            return deepcopy(row.state_payload) if row else _initial_state()

    def save_draft(
        self,
        scope: ModelAccessScope,
        expected_revision: int,
        payload: dict,
        *,
        actor_id: str,
        request_id: str,
        trace_id: str,
        credentials: dict[str, str] | None = None,
    ) -> dict:
        result = deepcopy(payload)
        result.update(revision=expected_revision + 1, updated_at=_now())
        try:
            with self._sessions.begin() as session:
                # Acquire the write/CAS before reading or encrypting credentials.
                if expected_revision == 0:
                    row = ModelAccessWorkspaceRow(
                        workspace_id=scope.workspace_id,
                        data_profile_id=scope.data_profile_id,
                        draft_revision=1,
                        activation_revision=0,
                        state_payload=_initial_state(),
                    )
                    session.add(row)
                    session.flush()
                else:
                    changed = session.execute(
                        update(ModelAccessWorkspaceRow)
                        .where(
                            *_scope_filter(ModelAccessWorkspaceRow, scope),
                            ModelAccessWorkspaceRow.draft_revision == expected_revision,
                        )
                        .values(draft_revision=expected_revision + 1)
                    ).rowcount
                    if changed != 1:
                        raise ModelAccessStoreError("MODEL_DRAFT_CONFLICT")
                    row = session.get(
                        ModelAccessWorkspaceRow, (scope.workspace_id, scope.data_profile_id)
                    )
                result.setdefault(
                    "draft_id", (row.draft_payload or {}).get("draft_id", uuid4().hex)
                )
                connection_ids = {item["connection_id"] for item in result.get("connections", [])}
                if set(credentials or {}) - connection_ids:
                    raise ModelAccessStoreError("MODEL_CONFIG_INVALID")
                for connection in result.get("connections", []):
                    connection_id = connection["connection_id"]
                    if connection_id in (credentials or {}):
                        reference, revision = self._write_secret(
                            session, scope, connection_id, credentials[connection_id]
                        )
                        connection.update(
                            credential_ref=reference,
                            credential_revision=revision,
                            credential_source="encrypted",
                            credential_configured=True,
                        )
                    reference = connection.get("credential_ref")
                    if reference:
                        record = self._credential_row(session, scope, connection_id, reference)
                        connection["credential_revision"] = record.revision
                row.draft_payload = result
                self._audit(
                    session,
                    scope,
                    actor_id,
                    request_id,
                    trace_id,
                    "save_draft",
                    result["draft_id"],
                    result["revision"],
                    "",
                )
            return result
        except IntegrityError as exc:
            # Only competing first saves are CAS conflicts. Other storage/audit
            # failures must not be reported as another user's successful edit.
            if exc.statement and exc.statement.startswith("INSERT INTO model_access_workspaces "):
                raise ModelAccessStoreError("MODEL_DRAFT_CONFLICT") from None
            raise

    def get_release(self, scope: ModelAccessScope, release_id: str) -> dict | None:
        with self._sessions() as session:
            return self._release(session, scope, release_id)

    @staticmethod
    def _release(session: Session, scope: ModelAccessScope, release_id: str) -> dict | None:
        row = session.scalar(
            select(ModelAccessReleaseRow).where(
                *_scope_filter(ModelAccessReleaseRow, scope),
                ModelAccessReleaseRow.release_id == release_id,
            )
        )
        return deepcopy(row.payload) if row else None

    def list_releases(
        self, scope: ModelAccessScope, limit: int = 50, cursor: str | None = None
    ) -> dict:
        limit = max(1, min(100, limit))
        with self._sessions() as session:
            query = select(ModelAccessReleaseRow).where(
                *_scope_filter(ModelAccessReleaseRow, scope)
            )
            if cursor:
                anchor = self._release(session, scope, cursor)
                if anchor is None:
                    raise ModelAccessStoreError("MODEL_ACCESS_NOT_FOUND")
                query = query.where(
                    (ModelAccessReleaseRow.created_at < anchor["created_at"])
                    | (
                        (ModelAccessReleaseRow.created_at == anchor["created_at"])
                        & (ModelAccessReleaseRow.release_id < cursor)
                    )
                )
            rows = list(
                session.scalars(
                    query.order_by(
                        ModelAccessReleaseRow.created_at.desc(),
                        ModelAccessReleaseRow.release_id.desc(),
                    ).limit(limit + 1)
                )
            )
            return {
                "items": [deepcopy(row.payload) for row in rows[:limit]],
                "next_cursor": rows[limit - 1].release_id if len(rows) > limit else None,
            }

    def publish(
        self,
        scope: ModelAccessScope,
        expected_draft_revision: int,
        expected_activation_revision: int,
        *,
        actor_id: str,
        request_id: str,
        trace_id: str,
        change_reason: str,
    ) -> tuple[dict, dict]:
        with self._sessions.begin() as session:
            row = self._activate_cas(
                session, scope, expected_activation_revision, expected_draft_revision
            )
            if not row.draft_payload:
                raise ModelAccessStoreError("MODEL_NOT_CONFIGURED")
            return self._new_release(
                session,
                scope,
                row,
                row.draft_payload,
                actor_id,
                request_id,
                trace_id,
                change_reason,
                "publish",
            )

    def freeze_draft(
        self,
        scope: ModelAccessScope,
        expected_draft_revision: int,
        *,
        actor_id: str,
        request_id: str,
        trace_id: str,
        change_reason: str,
        intranet_embedding_only: bool = False,
    ) -> dict:
        """Persist an immutable release snapshot without changing the active pointer."""

        with self._sessions.begin() as session:
            changed = session.execute(
                update(ModelAccessWorkspaceRow)
                .where(
                    *_scope_filter(ModelAccessWorkspaceRow, scope),
                    ModelAccessWorkspaceRow.draft_revision == expected_draft_revision,
                )
                .values(draft_revision=expected_draft_revision)
            ).rowcount
            if changed != 1:
                raise ModelAccessStoreError("MODEL_DRAFT_CONFLICT")
            row = session.get(ModelAccessWorkspaceRow, (scope.workspace_id, scope.data_profile_id))
            if row is None or not row.draft_payload:
                raise ModelAccessStoreError("MODEL_NOT_CONFIGURED")
            snapshot = (
                intranet_embedding_candidate(row.draft_payload)
                if intranet_embedding_only
                else row.draft_payload
            )
            return self._insert_release(
                session,
                scope,
                row,
                snapshot,
                actor_id,
                request_id,
                trace_id,
                change_reason,
                "freeze",
                expected_draft_revision,
            )

    def activate_frozen_release(
        self,
        scope: ModelAccessScope,
        release_id: str,
        expected_activation_revision: int,
        *,
        actor_id: str,
        request_id: str,
        trace_id: str,
        change_reason: str,
    ) -> tuple[dict, dict]:
        """Activate one already-frozen snapshot after external readiness checks."""

        with self._sessions.begin() as session:
            row = self._activate_cas(session, scope, expected_activation_revision)
            release = self._release(session, scope, release_id)
            if release is None:
                raise ModelAccessStoreError("MODEL_ACCESS_NOT_FOUND")
            state = deepcopy(row.state_payload)
            if state.get("active_release_id") == release_id:
                raise ModelAccessStoreError("MODEL_RELEASE_CONFLICT")
            timestamp = _now()
            state.update(
                active_release_id=release_id,
                activation_revision=row.activation_revision,
                last_activation_at=timestamp,
            )
            row.state_payload = state
            self._audit(
                session,
                scope,
                actor_id,
                request_id,
                trace_id,
                "activate_frozen",
                release_id,
                row.activation_revision,
                change_reason,
            )
            return release, state

    def rollback(
        self,
        scope: ModelAccessScope,
        target_release_id: str,
        expected_activation_revision: int,
        *,
        actor_id: str,
        request_id: str,
        trace_id: str,
        change_reason: str,
    ) -> tuple[dict, dict]:
        with self._sessions.begin() as session:
            row = self._activate_cas(session, scope, expected_activation_revision)
            source = self._release(session, scope, target_release_id)
            if source is None:
                raise ModelAccessStoreError("MODEL_ACCESS_NOT_FOUND")
            return self._new_release(
                session,
                scope,
                row,
                source,
                actor_id,
                request_id,
                trace_id,
                change_reason,
                "rollback",
            )

    @staticmethod
    def _activate_cas(
        session: Session,
        scope: ModelAccessScope,
        expected_activation_revision: int,
        expected_draft_revision: int | None = None,
    ) -> ModelAccessWorkspaceRow:
        predicates = [
            *_scope_filter(ModelAccessWorkspaceRow, scope),
            ModelAccessWorkspaceRow.activation_revision == expected_activation_revision,
        ]
        if expected_draft_revision is not None:
            predicates.append(ModelAccessWorkspaceRow.draft_revision == expected_draft_revision)
        changed = session.execute(
            update(ModelAccessWorkspaceRow)
            .where(*predicates)
            .values(
                activation_revision=expected_activation_revision + 1,
            )
        ).rowcount
        if changed != 1:
            raise ModelAccessStoreError("MODEL_RELEASE_CONFLICT")
        return session.get(ModelAccessWorkspaceRow, (scope.workspace_id, scope.data_profile_id))

    def _new_release(
        self,
        session: Session,
        scope: ModelAccessScope,
        row: ModelAccessWorkspaceRow,
        source: dict,
        actor_id: str,
        request_id: str,
        trace_id: str,
        reason: str,
        operation: str,
    ) -> tuple[dict, dict]:
        release = self._insert_release(
            session,
            scope,
            row,
            source,
            actor_id,
            request_id,
            trace_id,
            reason,
            operation,
            row.activation_revision,
        )
        timestamp = release["created_at"]
        state = deepcopy(row.state_payload)
        state.update(
            active_release_id=release["release_id"],
            activation_revision=row.activation_revision,
            last_activation_at=timestamp,
        )
        # Rollback/publication cannot undo a connection's emergency disable.
        row.state_payload = state
        return release, state

    def _insert_release(
        self,
        session: Session,
        scope: ModelAccessScope,
        row: ModelAccessWorkspaceRow,
        source: dict,
        actor_id: str,
        request_id: str,
        trace_id: str,
        reason: str,
        operation: str,
        audit_revision: int,
    ) -> dict:
        release = {
            key: deepcopy(source[key])
            for key in ("connections", "models", "purpose_bindings", "search_service")
            if key in source
        }
        timestamp = _now()
        release.update(
            release_id=uuid4().hex,
            created_at=timestamp,
            created_by=actor_id,
            source_draft_revision=source.get("source_draft_revision", source.get("revision")),
            previous_release_id=row.state_payload.get("active_release_id"),
            change_reason=reason,
        )
        session.add(
            ModelAccessReleaseRow(
                release_id=release["release_id"],
                workspace_id=scope.workspace_id,
                data_profile_id=scope.data_profile_id,
                payload=release,
                created_at=timestamp,
            )
        )
        self._audit(
            session,
            scope,
            actor_id,
            request_id,
            trace_id,
            operation,
            release["release_id"],
            audit_revision,
            reason,
        )
        return release

    def set_connection_disabled(
        self,
        scope: ModelAccessScope,
        connection_id: str,
        disabled: bool,
        expected_activation_revision: int,
        *,
        actor_id: str,
        request_id: str,
        trace_id: str,
        reason: str,
    ) -> dict:
        with self._sessions.begin() as session:
            row = self._activate_cas(session, scope, expected_activation_revision)
            releases = session.scalars(
                select(ModelAccessReleaseRow).where(*_scope_filter(ModelAccessReleaseRow, scope))
            )
            # A connection pinned by an old task remains disableable after a new release.
            known = any(
                item.get("connection_id") == connection_id
                for release in releases
                for item in release.payload.get("connections", [])
            ) or any(
                item.get("connection_id") == connection_id
                for item in (row.draft_payload or {}).get("connections", [])
            )
            if not known:
                raise ModelAccessStoreError("MODEL_ACCESS_NOT_FOUND")
            state = deepcopy(row.state_payload)
            ids = set(state["disabled_connection_ids"])
            ids.add(connection_id) if disabled else ids.discard(connection_id)
            state.update(
                disabled_connection_ids=sorted(ids), activation_revision=row.activation_revision
            )
            row.state_payload = state
            self._audit(
                session,
                scope,
                actor_id,
                request_id,
                trace_id,
                "disable" if disabled else "restore",
                connection_id,
                row.activation_revision,
                reason,
            )
            return state

    def _write_secret(
        self, session: Session, scope: ModelAccessScope, connection_id: str, value: str
    ) -> tuple[str, int]:
        if self._cipher is None:
            raise ModelAccessSecretUnavailable()
        if not value or not value.strip() or len(value) > 16384:
            raise ModelAccessStoreError("MODEL_CONFIG_INVALID")
        revision = (
            session.scalar(
                select(func.max(ModelAccessCredentialRow.revision)).where(
                    *_scope_filter(ModelAccessCredentialRow, scope),
                    ModelAccessCredentialRow.connection_id == connection_id,
                )
            )
            or 0
        ) + 1
        nonce, ciphertext = self._cipher.encrypt(scope, connection_id, revision, value)
        reference = f"model-credential:{uuid4().hex}"
        session.add(
            ModelAccessCredentialRow(
                credential_ref=reference,
                workspace_id=scope.workspace_id,
                data_profile_id=scope.data_profile_id,
                connection_id=connection_id,
                revision=revision,
                key_id=self._cipher.key_id,
                nonce=nonce,
                ciphertext=ciphertext,
            )
        )
        session.flush()
        return reference, revision

    @staticmethod
    def _credential_row(
        session: Session, scope: ModelAccessScope, connection_id: str, reference: str
    ) -> ModelAccessCredentialRow:
        row = session.scalar(
            select(ModelAccessCredentialRow).where(
                *_scope_filter(ModelAccessCredentialRow, scope),
                ModelAccessCredentialRow.connection_id == connection_id,
                ModelAccessCredentialRow.credential_ref == reference,
            )
        )
        if row is None:
            raise ModelAccessSecretUnavailable()
        return row

    def read_secret(self, scope: ModelAccessScope, connection_id: str, reference: str) -> str:
        with self._sessions() as session:
            workspace = session.get(
                ModelAccessWorkspaceRow, (scope.workspace_id, scope.data_profile_id)
            )
            if workspace and connection_id in workspace.state_payload["disabled_connection_ids"]:
                raise ModelAccessStoreError("MODEL_CONNECTION_DISABLED")
            return self._decrypt_credential(session, scope, connection_id, reference)

    def read_secret_for_administration(
        self, scope: ModelAccessScope, connection_id: str, reference: str
    ) -> str:
        """Restore probes only: caller must enforce current administrative/network permissions.

        This does not change disable state and is never used by SecretProvider.get.
        """
        with self._sessions() as session:
            return self._decrypt_credential(session, scope, connection_id, reference)

    def _decrypt_credential(
        self, session: Session, scope: ModelAccessScope, connection_id: str, reference: str
    ) -> str:
        row = self._credential_row(session, scope, connection_id, reference)
        if self._cipher is None:
            raise ModelAccessSecretUnavailable()
        return self._cipher.decrypt(
            scope, connection_id, row.revision, row.key_id, row.nonce, row.ciphertext
        )

    def find_connection_test(self, scope: ModelAccessScope, fingerprint: str) -> dict | None:
        return self._observation(scope, "test", fingerprint)

    def record_connection_test(
        self,
        scope: ModelAccessScope,
        fingerprint: str,
        result: dict,
        *,
        actor_id: str,
        request_id: str,
        trace_id: str,
    ) -> None:
        with self._sessions.begin() as session:
            session.merge(
                ModelAccessObservationRow(
                    workspace_id=scope.workspace_id,
                    data_profile_id=scope.data_profile_id,
                    kind="test",
                    observation_key=fingerprint,
                    payload=deepcopy(result),
                )
            )
            self._audit(
                session,
                scope,
                actor_id,
                request_id,
                trace_id,
                "connection_test",
                result.get("test_id", ""),
                0,
                "",
                result.get("status", "failed"),
            )

    def get_catalog(
        self,
        scope: ModelAccessScope,
        provider_key: str,
        connection_id: str | None = None,
    ) -> dict | None:
        return self._observation(scope, "catalog", json.dumps([provider_key, connection_id]))

    def save_catalog(
        self,
        scope: ModelAccessScope,
        provider_key: str,
        connection_id: str | None,
        payload: dict,
        *,
        actor_id: str,
        request_id: str,
        trace_id: str,
    ) -> None:
        with self._sessions.begin() as session:
            session.merge(
                ModelAccessObservationRow(
                    workspace_id=scope.workspace_id,
                    data_profile_id=scope.data_profile_id,
                    kind="catalog",
                    observation_key=json.dumps([provider_key, connection_id]),
                    payload=deepcopy(payload),
                )
            )
            self._audit(
                session,
                scope,
                actor_id,
                request_id,
                trace_id,
                "catalog_refresh",
                connection_id or provider_key,
                0,
                "",
                payload.get("refresh_state", "failed"),
            )

    def _observation(self, scope: ModelAccessScope, kind: str, key: str) -> dict | None:
        with self._sessions() as session:
            row = session.get(
                ModelAccessObservationRow, (scope.workspace_id, scope.data_profile_id, kind, key)
            )
            return deepcopy(row.payload) if row else None

    def record_operation(
        self,
        scope: ModelAccessScope,
        operation: str,
        object_id: str,
        outcome: str,
        *,
        actor_id: str,
        request_id: str,
        trace_id: str,
    ) -> None:
        with self._sessions.begin() as session:
            self._audit(
                session, scope, actor_id, request_id, trace_id, operation, object_id, 0, "", outcome
            )

    @staticmethod
    def _audit(
        session: Session,
        scope: ModelAccessScope,
        actor_id: str,
        request_id: str,
        trace_id: str,
        operation: str,
        object_id: str,
        revision: int,
        reason: str,
        outcome: str = "succeeded",
    ) -> None:
        session.add(
            ModelAccessAuditRow(
                audit_id=uuid4().hex,
                workspace_id=scope.workspace_id,
                data_profile_id=scope.data_profile_id,
                actor_id=actor_id,
                request_id=request_id,
                trace_id=trace_id,
                operation=operation,
                object_id=object_id,
                revision=revision,
                reason=reason,
                outcome=outcome,
                created_at=_now(),
            )
        )
