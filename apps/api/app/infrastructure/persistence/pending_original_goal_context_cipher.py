"""AES-GCM codec for one short-lived, pending-bound routing context."""

from __future__ import annotations

import base64
import hashlib
import json
import secrets
from datetime import datetime, timezone

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from pydantic import ValidationError

from app.domain.query_routing.original_goal_context import (
    ORIGINAL_GOAL_ROUTING_CONTEXT_V1,
    GoalSlotRoutingContextV1,
    GoalSlotRoutingContextV2,
    OriginalGoalRoutingContextV1,
)
from app.domain.query_routing.pending_state import (
    PendingRouteStateV2,
    PendingRouteStateV4,
    PendingRouteStateV5,
    PendingRouteStateV6,
)
from app.domain.query_routing.subject_continuation import SubjectRoutingContextV1
from app.domain.query_routing.hashing import canonical_sha256
from app.infrastructure.persistence.tables import PendingOriginalGoalContextRow
from app.infrastructure.secrets import SecretProvider

_KEY_NAME = "ROUTE_CONTINUATION_ENCRYPTION_KEY"
_KEY_VERSION = "aes256-gcm-v1"
MAX_CONTINUATION_PLAINTEXT_BYTES = 2 * 1024 * 1024


class OriginalGoalContextUnavailable(RuntimeError):
    """No plaintext may be returned when source, key or integrity is unavailable."""


def require_original_goal_context_key(provider: SecretProvider) -> None:
    """Fail startup of the opt-in runtime before it can open pending state."""

    load_continuation_encryption_key(provider)


def seal_original_goal_context(
    state: PendingRouteStateV2 | PendingRouteStateV4 | PendingRouteStateV5,
    context: OriginalGoalRoutingContextV1 | GoalSlotRoutingContextV1 | SubjectRoutingContextV1,
    secrets_provider: SecretProvider,
) -> PendingOriginalGoalContextRow:
    _require_binding(state, context)
    key = load_continuation_encryption_key(secrets_provider)
    payload = _canonical_json(context.model_dump(mode="json"))
    if len(payload) > MAX_CONTINUATION_PLAINTEXT_BYTES:
        raise OriginalGoalContextUnavailable("original routing context exceeds size budget")
    metadata = dict(
        context_id=f"pending-context:{secrets.token_hex(16)}",
        initial_pending_state_id=state.pending_state_id,
        original_request_id=state.original_request_id,
        route_plan_id=state.route_plan_id,
        actor_id=state.actor_id,
        conversation_session_id=state.conversation_session_id,
        query_envelope_hash=state.query_envelope_hash,
        scope_seal_hash=(
            state.authorization_scope_seal.stable_scope_hash
            if type(state) in {PendingRouteStateV4, PendingRouteStateV5}
            else context.scope_hash
        ),
        schema_version=context.schema_version,
        key_version=_KEY_VERSION,
        created_at=state.created_at.astimezone(timezone.utc).isoformat(),
        expires_at=state.expires_at.astimezone(timezone.utc).isoformat(),
    )
    nonce = secrets.token_bytes(12)
    ciphertext = AESGCM(key).encrypt(nonce, payload, _canonical_json(metadata))
    return PendingOriginalGoalContextRow(
        **metadata,
        content_hash=hashlib.sha256(nonce + ciphertext).hexdigest(),
        nonce=nonce,
        ciphertext=ciphertext,
    )


def open_original_goal_context(
    row: PendingOriginalGoalContextRow,
    state: PendingRouteStateV2 | PendingRouteStateV4 | PendingRouteStateV5,
    secrets_provider: SecretProvider,
    *,
    now: datetime,
) -> OriginalGoalRoutingContextV1 | GoalSlotRoutingContextV1 | SubjectRoutingContextV1:
    if type(state) not in {
        PendingRouteStateV2,
        PendingRouteStateV4,
        PendingRouteStateV5,
        PendingRouteStateV6,
    }:
        raise OriginalGoalContextUnavailable("routing context state version unavailable")
    if now.tzinfo is None or now.utcoffset() is None:
        raise OriginalGoalContextUnavailable("context read time is invalid")
    metadata = _metadata(row)
    if (
        metadata["original_request_id"] != state.original_request_id
        or metadata["route_plan_id"] != state.route_plan_id
        or metadata["actor_id"] != state.actor_id
        or metadata["conversation_session_id"] != state.conversation_session_id
        or metadata["query_envelope_hash"] != state.query_envelope_hash
        or (
            type(state) in {PendingRouteStateV4, PendingRouteStateV5}
            and (
                metadata["scope_seal_hash"] != state.authorization_scope_seal.stable_scope_hash
                or metadata["schema_version"] != ORIGINAL_GOAL_ROUTING_CONTEXT_V1
            )
        )
        or (
            type(state) is PendingRouteStateV2
            and (
                metadata["schema_version"]
                not in {
                    "goal-slot-routing-context.v1",
                    "goal-slot-routing-context.v2",
                }
            )
        )
        or (
            type(state) is PendingRouteStateV6
            and metadata["schema_version"] != "subject-routing-context.v1"
        )
        or metadata["key_version"] != _KEY_VERSION
    ):
        raise OriginalGoalContextUnavailable("original routing context binding changed")
    try:
        created = datetime.fromisoformat(metadata["created_at"])
        expires = datetime.fromisoformat(metadata["expires_at"])
    except ValueError as exc:
        raise OriginalGoalContextUnavailable("original routing context time changed") from exc
    if (
        created.tzinfo is None
        or expires.tzinfo is None
        or now < created
        or now >= expires
        or expires > state.expires_at
    ):
        raise OriginalGoalContextUnavailable("original routing context expired")
    nonce, ciphertext = bytes(row.nonce), bytes(row.ciphertext)
    if not secrets.compare_digest(
        str(row.content_hash),
        hashlib.sha256(nonce + ciphertext).hexdigest(),
    ):
        raise OriginalGoalContextUnavailable("original routing context ciphertext changed")
    key = load_continuation_encryption_key(secrets_provider)
    try:
        plaintext = AESGCM(key).decrypt(nonce, ciphertext, _canonical_json(metadata))
        model = (
            SubjectRoutingContextV1
            if type(state) is PendingRouteStateV6
            else OriginalGoalRoutingContextV1
            if type(state) in {PendingRouteStateV4, PendingRouteStateV5}
            else GoalSlotRoutingContextV2
            if row.schema_version == "goal-slot-routing-context.v2"
            else GoalSlotRoutingContextV1
        )
        context = model.model_validate_json(plaintext)
    except (InvalidTag, ValidationError, ValueError) as exc:
        raise OriginalGoalContextUnavailable("original routing context integrity failed") from exc
    _require_binding(state, context)
    if (
        isinstance(context, (GoalSlotRoutingContextV1, SubjectRoutingContextV1))
        and context.scope_hash != row.scope_seal_hash
    ):
        raise OriginalGoalContextUnavailable("slot scope ceiling changed")
    return context


def _require_binding(
    state: PendingRouteStateV2 | PendingRouteStateV4 | PendingRouteStateV5,
    context: OriginalGoalRoutingContextV1 | GoalSlotRoutingContextV1 | SubjectRoutingContextV1,
) -> None:
    if type(state) is PendingRouteStateV6:
        if not isinstance(context, SubjectRoutingContextV1):
            raise OriginalGoalContextUnavailable("subject context version unavailable")
        envelope = context.original.query_envelope
        if (
            state.subject_context_hash != canonical_sha256(context)
            or state.subject_proof_hash != context.evidence.proof_hash
            or state.query_envelope_hash != context.original.query_envelope_hash
            or state.original_request_id != envelope.request_context.request_id
            or state.actor_id != envelope.actor_context.actor_id
            or state.conversation_session_id
            != envelope.conversation_context.conversation_session_id
            or state.route_plan_id != context.route.route_plan_id
            or state.original_trace_id != envelope.request_context.trace_id
            or tuple(
                (i.candidate_id, i.goal_id, i.requirement_id) for i in context.original.identities
            )
            != tuple((i.candidate_id, i.goal_id, i.requirement_id) for i in state.goal_states)
            or state.authorization_grant_hash != context.ceiling.grant_hash
            or state.clarification_target_goal_id != context.evidence.goal_id
            or state.clarification_target_subject_id != context.evidence.subject_id
            or state.expires_at > context.evidence.expires_at
        ):
            raise OriginalGoalContextUnavailable("subject context binding changed")
        return
    if type(state) is PendingRouteStateV2:
        if not isinstance(context, GoalSlotRoutingContextV1):
            raise OriginalGoalContextUnavailable("slot context version unavailable")
        current = context.current
        if (
            state.original_request_id != context.original.query_envelope.request_context.request_id
            or state.current_request_id != current.query_envelope.request_context.request_id
            or state.query_envelope_hash != current.query_envelope_hash
            or state.proposal_binding_hash
            != (
                current.resolved_goals.analysis_proposal.binding_hash
                if current.resolved_goals.analysis_proposal
                else None
            )
            or tuple(item.analysis_version for item in state.goal_states)
            != tuple(local.analysis_version for local in current.resolved_goals.goal_resolutions)
            or state.actor_id != current.query_envelope.actor_context.actor_id
            or state.conversation_session_id
            != current.query_envelope.conversation_context.conversation_session_id
            or tuple(
                (item.candidate_id, item.goal_id, item.requirement_id)
                for item in current.identities
            )
            != tuple(
                (item.candidate_id, item.goal_id, item.requirement_id) for item in state.goal_states
            )
        ):
            raise OriginalGoalContextUnavailable("slot context does not match state")
        return
    if not isinstance(context, OriginalGoalRoutingContextV1):
        raise OriginalGoalContextUnavailable("original context version unavailable")
    envelope = context.query_envelope
    if (
        type(state) not in {PendingRouteStateV4, PendingRouteStateV5}
        or state.original_request_id != envelope.request_context.request_id
        or state.original_trace_id != envelope.request_context.trace_id
        or state.actor_id != envelope.actor_context.actor_id
        or state.conversation_session_id != envelope.conversation_context.conversation_session_id
        or state.query_envelope_hash != context.query_envelope_hash
        or tuple(
            (item.candidate_id, item.goal_id, item.requirement_id) for item in context.identities
        )
        != tuple(
            (item.candidate_id, item.goal_id, item.requirement_id) for item in state.goal_states
        )
        or (
            type(state) is PendingRouteStateV5
            and tuple(
                (state.goal_states[goal_index].goal_id, subject.subject_id, subject_ordinal)
                for goal_index, goal in enumerate(context.resolved_goals.candidate.goal_candidates)
                if goal.goal_type == "knowledge.question_answer"
                for subject_ordinal, subject in enumerate(goal.subject_mentions, start=1)
            )
            != tuple(
                (item.goal_id, item.subject_id, item.subject_ordinal)
                for item in state.document_subject_states
            )
        )
    ):
        raise OriginalGoalContextUnavailable("original routing context does not match state")


def load_continuation_encryption_key(provider: SecretProvider) -> bytes:
    encoded = provider.get(_KEY_NAME)
    try:
        key = base64.b64decode(encoded or "", validate=True)
    except (ValueError, TypeError) as exc:
        raise OriginalGoalContextUnavailable("routing context key unavailable") from exc
    if len(key) != 32:
        raise OriginalGoalContextUnavailable("routing context key unavailable")
    return key


def _metadata(row: PendingOriginalGoalContextRow) -> dict[str, str]:
    return {
        name: str(getattr(row, name))
        for name in (
            "context_id",
            "initial_pending_state_id",
            "original_request_id",
            "route_plan_id",
            "actor_id",
            "conversation_session_id",
            "query_envelope_hash",
            "scope_seal_hash",
            "schema_version",
            "key_version",
            "created_at",
            "expires_at",
        )
    }


def _canonical_json(value: object) -> bytes:
    return json.dumps(
        value,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")
