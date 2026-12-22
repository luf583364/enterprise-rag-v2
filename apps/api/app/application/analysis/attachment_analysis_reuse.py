"""Actor-owned completed-turn reuse; no model calls or Evidence rebinding."""

from app.domain.agent_run.answer_view_model import AnswerViewModelV1
from app.domain.agent_run.attachment_document_template import (
    ATTACHMENT_TEMPLATE_VERSION,
    ATTACHMENT_OUTPUT_POLICY_VERSION,
    ATTACHMENT_OUTPUT_POLICY_REVISION,
)
from app.domain.agent_run.attachment_request_coverage import ATTACHMENT_REQUEST_COVERAGE_VERSION
from app.application.analysis.attachment_verification_alignment import ALIGNMENT_PROTOCOL_VERSION
from app.domain.context.chat_attachment import ChatAttachmentStore
from app.domain.context.session_store import StoredConversationMessage
from app.domain.query_routing.hashing import canonical_sha256
from app.domain.query_routing.query_envelope import QueryEnvelope
from app.schemas.events import (
    AnswerDeltaEvent,
    AnswerViewEvent,
    CitationsEvent,
    DoneEvent,
    StartEvent,
    WarningEvent,
)


def attachment_reuse_key(
    envelope: QueryEnvelope,
    attachments: ChatAttachmentStore,
    *,
    sales_specialist_enabled: bool = False,
) -> str:
    """Recheck ownership/existence and bind the current parser/source manifest."""
    versions = []
    for ref in sorted(envelope.requested_resources.attachment_refs):
        record, manifest = attachments.read_owned_analysis_manifest(
            ref,
            actor_id=envelope.actor_context.actor_id,
            session_id=envelope.conversation_context.conversation_session_id,
        )
        versions.append((ref, record.file_name, canonical_sha256(manifest)))
    return canonical_sha256(
        {
            "template": ATTACHMENT_TEMPLATE_VERSION,
            "sales_specialist_enabled": sales_specialist_enabled,
            "output_policy": ATTACHMENT_OUTPUT_POLICY_VERSION,
            "output_policy_revision": ATTACHMENT_OUTPUT_POLICY_REVISION,
            "request_coverage": ATTACHMENT_REQUEST_COVERAGE_VERSION,
            "semantic_alignment": ALIGNMENT_PROTOCOL_VERSION,
            "actor": envelope.actor_context.model_dump(mode="json"),
            "session": envelope.conversation_context.conversation_session_id,
            "query": envelope.query_input.model_dump(mode="json"),
            "resources": envelope.requested_resources.model_dump(mode="json"),
            "workspace": envelope.workspace_preference,
            "delivery": envelope.delivery_preference.model_dump(mode="json"),
            "runtime": envelope.runtime_snapshot.model_dump(mode="json"),
            "attachments": versions,
        }
    )


def reusable_attachment_view(
    value: dict | None, attachment_refs: list[str] | None = None
) -> AnswerViewModelV1 | None:
    try:
        view = AnswerViewModelV1.model_validate(value)
    except (ValueError, TypeError):
        return None
    if view.status not in {"ready", "partial"} or not view.citations:
        return None
    if any(c.source_type != "temporary_attachment" for c in view.citations):
        return None
    if attachment_refs is not None and not {c.file_id for c in view.citations} <= set(
        attachment_refs
    ):
        return None
    if not any(
        item.capability_id == ATTACHMENT_TEMPLATE_VERSION and item.enabled
        for item in view.capabilities
    ):
        return None
    # Transient provider/budget failures are never cached. Definitively rejected
    # candidates can be replayed with their unchanged limitations.
    if any(
        block.kind == "limitations"
        and any(
            item.code not in {"ANALYSIS_CANDIDATE_CLAIMS_REJECTED", "ANALYSIS_DATA_AS_OF_UNKNOWN"}
            for item in block.items
        )
        for block in view.blocks
    ):
        return None
    return view


async def replay_attachment_message(message: StoredConversationMessage):
    """Keep the original verified view, citation identity and request lineage."""
    view = reusable_attachment_view((message.structured_result or {}).get("answer_view_model"))
    if view is None or not message.request_id or view.request_id != message.request_id:
        raise ValueError("stored attachment result is not reusable")
    yield StartEvent(
        request_id=message.request_id, session_id=message.session_id, timestamp=message.created_at
    )
    yield AnswerDeltaEvent(content=message.content)
    yield CitationsEvent(items=message.citations or [])
    yield AnswerViewEvent(view_model=view)
    yield WarningEvent(
        code="attachment_analysis_reused", message="已复用上次附件分析；需要更新时请选择重新分析。"
    )
    yield DoneEvent(request_id=message.request_id, latency_ms=0, message_id=message.message_id)
