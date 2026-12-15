"""Delivery-only reuse of a completed conversation AnswerView.

Presentation follow-ups may select a previously delivered, current-access
AnswerView and project it again without entering Query Routing, Execution,
Evidence, or Analysis.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from pydantic import ValidationError

from app.application.delivery.bounded_agent_delivery import operation_delivery
from app.domain.agent_run.answer_view_model import AnswerViewModelV1
from app.domain.agent_run.answer_view_model_v2 import (
    AnswerViewModelV2,
    _AnswerViewModelPayloadV2,
)
from app.domain.context.resolver import is_presentation_followup
from app.domain.context.session_store import StoredConversationMessage
from app.domain.query_routing.hashing import canonical_sha256
from app.domain.query_routing.query_envelope import (
    ActorContext,
    QueryEnvelope,
    RuntimeSnapshot,
)

PRESENTATION_ACCESS_BINDING_V1 = "presentation-access-binding.v1"


@dataclass(frozen=True, slots=True)
class PresentationReuseSource:
    message: StoredConversationMessage
    view: AnswerViewModelV1 | AnswerViewModelV2


@dataclass(frozen=True, slots=True)
class PresentationReuseProjection:
    source_message_id: str
    source_view_hash: str
    view: AnswerViewModelV1 | AnswerViewModelV2
    text: str


def build_presentation_access_binding(envelope: QueryEnvelope) -> dict:
    """Retain only the server-owned identity and runtime lineage needed for reuse."""

    payload = {
        "schema_version": PRESENTATION_ACCESS_BINDING_V1,
        "actor_context": envelope.actor_context.model_dump(mode="json"),
        "session_id": envelope.conversation_context.conversation_session_id,
        "runtime_snapshot": envelope.runtime_snapshot.model_dump(mode="json"),
    }
    return {**payload, "content_hash": canonical_sha256(payload)}


def revalidate_presentation_access_binding(
    raw: object,
    envelope: QueryEnvelope | None,
    *,
    session_id: str,
    actor_id: str | None,
) -> bool:
    if envelope is None or not isinstance(raw, dict):
        return False
    try:
        if raw.get("schema_version") != PRESENTATION_ACCESS_BINDING_V1:
            return False
        content_hash = raw.get("content_hash")
        payload = {key: value for key, value in raw.items() if key != "content_hash"}
        if content_hash != canonical_sha256(payload):
            return False
        actor = ActorContext.model_validate(raw.get("actor_context"))
        snapshot = RuntimeSnapshot.model_validate(raw.get("runtime_snapshot"))
        retained_session_id = raw.get("session_id")
    except (TypeError, ValueError):
        return False
    current_actor = envelope.actor_context
    current_snapshot = envelope.runtime_snapshot
    return (
        retained_session_id == session_id == envelope.conversation_context.conversation_session_id
        and actor_id == current_actor.actor_id == actor.actor_id
        and actor == current_actor
        and snapshot.release_id == current_snapshot.release_id
        and snapshot.data_profile_version == current_snapshot.data_profile_version
        and snapshot.capability_registry_version == current_snapshot.capability_registry_version
        and snapshot.source_binding_version == current_snapshot.source_binding_version
    )


def select_presentation_reuse_source(
    history: tuple[StoredConversationMessage, ...],
    *,
    session_id: str,
    actor_id: str | None,
    query: str,
    source_revalidator: Callable[[PresentationReuseSource], bool] | None = None,
) -> PresentationReuseSource | None:
    """Select only a complete, current-session AnswerView for a display edit."""

    if not is_presentation_followup(query):
        return None
    for message in reversed(history):
        if (
            message.role != "assistant"
            or message.delivery_status != "complete"
            or message.session_id != session_id
            or (actor_id is not None and message.actor_id != actor_id)
        ):
            continue
        raw = (message.structured_result or {}).get("answer_view_model")
        view = _parse_reusable_view(raw)
        if view is None:
            continue
        source = PresentationReuseSource(message=message, view=view)
        if source_revalidator is not None and not source_revalidator(source):
            continue
        return source
    return None


def project_presentation_reuse(
    source: PresentationReuseSource,
    *,
    query: str,
    request_id: str,
) -> PresentationReuseProjection:
    """Rebind transport identity while keeping Evidence and Analysis lineage."""

    text, _, status = operation_delivery(
        {"answer_view": source.view.model_dump(mode="python")},
        query,
    )
    if status not in {"ready", "partial"} or not text.strip():
        raise ValueError("presentation reuse projection is not deliverable")
    view = _rebind_view(source.view, request_id)
    return PresentationReuseProjection(
        source_message_id=source.message.message_id,
        source_view_hash=source.view.content_hash,
        view=view,
        text=text,
    )


def _parse_reusable_view(raw: object) -> AnswerViewModelV1 | AnswerViewModelV2 | None:
    if not isinstance(raw, dict) or raw.get("status") not in {"ready", "partial"}:
        return None
    schema_version = raw.get("schema_version")
    model = (
        AnswerViewModelV1
        if schema_version == "answer-view-model.v1"
        else (AnswerViewModelV2 if schema_version == "answer-view-model.v2" else None)
    )
    if model is None:
        return None
    try:
        return model.model_validate(raw)
    except ValidationError:
        return None


def _rebind_view(
    view: AnswerViewModelV1 | AnswerViewModelV2,
    request_id: str,
) -> AnswerViewModelV1 | AnswerViewModelV2:
    values = view.model_dump(exclude={"schema_version", "content_hash"})
    values.update(
        request_id=request_id,
        trace_id=request_id,
        reason_codes=tuple(dict.fromkeys((*view.reason_codes, "DELIVERY_REUSED"))),
    )
    if isinstance(view, AnswerViewModelV1):
        return AnswerViewModelV1.create(**values)
    payload = _AnswerViewModelPayloadV2.model_validate(values)
    return AnswerViewModelV2(
        **payload.model_dump(),
        content_hash=canonical_sha256(payload),
    )
