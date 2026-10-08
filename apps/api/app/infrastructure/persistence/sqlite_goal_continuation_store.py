"""Audited, encrypted and pending-bound Execution result storage."""

from __future__ import annotations

import json
import secrets
from datetime import datetime, timezone

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from sqlalchemy import delete, select, text

from app.domain.agent_run.goal_continuation import (
    GoalContinuationCheckpointV1,
    GoalContinuationCheckpointV2,
    continuation_authority_hash,
    parse_goal_continuation_checkpoint,
)
from app.domain.query_routing.pending_state import (
    PendingRouteStateV2,
    PendingRouteStateV4,
    PendingRouteStateV5,
)
from app.domain.query_routing.scope_grant import AuthorizedScopeGrantV3
from app.infrastructure.persistence.db import SessionFactory
from app.infrastructure.persistence.pending_original_goal_context_cipher import (
    MAX_CONTINUATION_PLAINTEXT_BYTES,
    OriginalGoalContextUnavailable,
    load_continuation_encryption_key,
)
from app.infrastructure.persistence.tables import (
    GoalContinuationAuditRow,
    GoalContinuationCheckpointRow,
    PendingOriginalGoalContextRow,
    PendingRouteStateRow,
)
from app.infrastructure.secrets import SecretProvider


class GoalContinuationUnavailable(RuntimeError):
    pass


class SqliteGoalContinuationStore:
    def __init__(
        self, sessions: SessionFactory, secrets_provider: SecretProvider, *, enabled=False
    ):
        self._sessions = sessions
        self._secrets = secrets_provider
        self._enabled = enabled

    def save(
        self,
        checkpoint: GoalContinuationCheckpointV1 | GoalContinuationCheckpointV2,
        *,
        pending: PendingRouteStateV2 | PendingRouteStateV4 | PendingRouteStateV5,
        now: datetime,
    ) -> str:
        """No overwrite; persist only while this exact pending revision is open."""
        self._require_enabled(now)
        checkpoint = parse_goal_continuation_checkpoint(checkpoint.model_dump(mode="json"))
        if (
            checkpoint.original_request_id != pending.original_request_id
            or checkpoint.route_plan_id != pending.route_plan_id
            or checkpoint.actor_id != pending.actor_id
            or checkpoint.conversation_session_id != pending.conversation_session_id
            or not checkpoint.created_at <= now < checkpoint.expires_at <= pending.expires_at
        ):
            raise GoalContinuationUnavailable("GOAL_CHECKPOINT_PENDING_MISMATCH")
        payload = checkpoint.model_dump_json().encode("utf-8")
        if len(payload) > MAX_CONTINUATION_PLAINTEXT_BYTES:
            raise GoalContinuationUnavailable("GOAL_CHECKPOINT_SIZE_EXCEEDED")
        metadata = _checkpoint_metadata(checkpoint)
        nonce = secrets.token_bytes(12)
        ciphertext = AESGCM(self._key()).encrypt(nonce, payload, _aad(metadata))
        with self._sessions() as session:
            if session.bind.dialect.name == "sqlite":
                session.execute(text("BEGIN IMMEDIATE"))
            current = session.get(PendingRouteStateRow, pending.pending_state_id)
            if (
                current is None
                or current.status != "open"
                or current.state_hash != pending.state_hash
            ):
                raise GoalContinuationUnavailable("GOAL_CHECKPOINT_PENDING_STALE")
            # Bound ALL retained ciphertext in this chain, not each record independently.
            retained = 0
            for model in (GoalContinuationCheckpointRow, PendingOriginalGoalContextRow):
                retained += sum(
                    len(value)
                    for value in session.scalars(
                        select(model.ciphertext).where(
                            model.original_request_id == pending.original_request_id,
                            model.route_plan_id == pending.route_plan_id,
                            model.actor_id == pending.actor_id,
                            model.conversation_session_id == pending.conversation_session_id,
                        )
                    )
                )
            if retained + len(ciphertext) > MAX_CONTINUATION_PLAINTEXT_BYTES:
                raise GoalContinuationUnavailable("GOAL_CHECKPOINT_SIZE_EXCEEDED")
            session.add(
                GoalContinuationCheckpointRow(**metadata, nonce=nonce, ciphertext=ciphertext)
            )
            session.add(_audit(checkpoint.checkpoint_id, checkpoint.actor_id, "saved", now))
            try:
                session.commit()
            except Exception as exc:
                raise GoalContinuationUnavailable("GOAL_CHECKPOINT_WRITE_FAILED") from exc
        return checkpoint.checkpoint_id

    def read_for_execution(
        self,
        checkpoint_id: str,
        *,
        grant: AuthorizedScopeGrantV3,
        original_request_id: str,
        route_plan_id: str,
        conversation_session_id: str,
        now: datetime,
    ) -> GoalContinuationCheckpointV1 | GoalContinuationCheckpointV2:
        """Internal Execution-only read after current routing authorization; audit before return."""
        self._require_enabled(now)
        grant = AuthorizedScopeGrantV3.model_validate(grant.model_dump(mode="json"))
        active = grant.scope_outcome == "full" and grant.issued_at <= now < min(
            filter(
                None,
                (
                    grant.expires_at,
                    grant.authorization_revalidate_at,
                ),
            )
        )
        result = None
        with self._sessions() as session:
            row = session.get(GoalContinuationCheckpointRow, checkpoint_id)
            if (
                row is not None
                and active
                and (
                    row.actor_id == grant.actor_id
                    and row.conversation_session_id == conversation_session_id
                    and row.original_request_id == original_request_id
                    and row.route_plan_id == route_plan_id
                    and row.authority_hash == continuation_authority_hash(grant)
                )
            ):
                try:
                    metadata = {name: getattr(row, name) for name in _METADATA_FIELDS}
                    plaintext = AESGCM(self._key()).decrypt(
                        row.nonce,
                        row.ciphertext,
                        _aad(metadata),
                    )
                    candidate = parse_goal_continuation_checkpoint(json.loads(plaintext))
                    if (
                        candidate.created_at <= now < candidate.expires_at
                        and _checkpoint_metadata(candidate) == metadata
                    ):
                        result = candidate
                except (InvalidTag, ValueError, GoalContinuationUnavailable):
                    result = None
            session.add(_audit(checkpoint_id, grant.actor_id, "read" if result else "denied", now))
            try:
                session.commit()
            except Exception as exc:
                raise GoalContinuationUnavailable("GOAL_CHECKPOINT_AUDIT_FAILED") from exc
        if result is None:
            raise GoalContinuationUnavailable("GOAL_CHECKPOINT_UNAVAILABLE")
        return result

    def purge_expired(self, *, now: datetime) -> int:
        # Cleanup must remain available with the execution switch off.
        _aware(now)
        with self._sessions() as session, session.begin():
            result = session.execute(
                delete(GoalContinuationCheckpointRow).where(
                    GoalContinuationCheckpointRow.expires_at <= _iso(now),
                )
            )
            return result.rowcount

    def reference_for_pending(self, pending, *, now: datetime) -> str | None:
        self._require_enabled(now)
        with self._sessions() as session:
            current = session.get(PendingRouteStateRow, pending.pending_state_id)
            if (
                current is None
                or current.state_hash != pending.state_hash
                or current.status != "open"
            ):
                raise GoalContinuationUnavailable("GOAL_CHECKPOINT_PENDING_STALE")
            # Keep expired references visible: Execution must reject, never silently rerun.
            rows = session.execute(
                select(
                    GoalContinuationCheckpointRow.checkpoint_id,
                    GoalContinuationCheckpointRow.created_at,
                )
                .where(*_chain_conditions(pending))
                .order_by(
                    GoalContinuationCheckpointRow.created_at.desc(),
                )
                .limit(2)
            ).all()
            if len(rows) == 2 and rows[0].created_at == rows[1].created_at:
                raise GoalContinuationUnavailable("GOAL_CHECKPOINT_AMBIGUOUS")
            return rows[0].checkpoint_id if rows else None

    def delete_chain(self, pending, *, now: datetime) -> None:
        _aware(now)
        with self._sessions() as session, session.begin():
            ids = session.scalars(
                select(GoalContinuationCheckpointRow.checkpoint_id).where(
                    *_chain_conditions(pending),
                )
            ).all()
            session.execute(
                delete(GoalContinuationCheckpointRow).where(*_chain_conditions(pending))
            )
            session.add_all(_audit(value, pending.actor_id, "deleted", now) for value in ids)

    def _key(self) -> bytes:
        try:
            return load_continuation_encryption_key(self._secrets)
        except OriginalGoalContextUnavailable as exc:
            raise GoalContinuationUnavailable("GOAL_CHECKPOINT_KEY_UNAVAILABLE") from exc

    def _require_enabled(self, now: datetime) -> None:
        _aware(now)
        if not self._enabled:
            raise GoalContinuationUnavailable("MULTI_GOAL_EXECUTION_DISABLED")


_METADATA_FIELDS = (
    "checkpoint_id",
    "original_request_id",
    "route_plan_id",
    "actor_id",
    "conversation_session_id",
    "authority_hash",
    "content_hash",
    "created_at",
    "expires_at",
)


def _chain_conditions(pending):
    row = GoalContinuationCheckpointRow
    return (
        row.original_request_id == pending.original_request_id,
        row.route_plan_id == pending.route_plan_id,
        row.actor_id == pending.actor_id,
        row.conversation_session_id == pending.conversation_session_id,
    )


def _checkpoint_metadata(
    checkpoint: GoalContinuationCheckpointV1 | GoalContinuationCheckpointV2,
) -> dict[str, str]:
    return {
        name: _iso(value) if isinstance(value := getattr(checkpoint, name), datetime) else value
        for name in _METADATA_FIELDS
    }


def _aad(metadata: dict[str, str]) -> bytes:
    # The encryption envelope remains v1 for compatibility. content_hash in
    # this AAD seals the exact plaintext schema (V1 or V2) and its original proof.
    return json.dumps(
        {"schema_version": "goal-continuation-checkpoint.v1", **metadata},
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
    ).encode("utf-8")


def _audit(checkpoint_id: str, actor_id: str, outcome: str, now: datetime):
    return GoalContinuationAuditRow(
        audit_id=secrets.token_hex(16),
        checkpoint_id=checkpoint_id,
        actor_id=actor_id,
        outcome=outcome,
        created_at=_iso(now),
    )


def _iso(value: datetime) -> str:
    return value.astimezone(timezone.utc).isoformat()


def _aware(value: datetime) -> None:
    if value.tzinfo is None or value.utcoffset() is None:
        raise GoalContinuationUnavailable("GOAL_CHECKPOINT_CLOCK_INVALID")
