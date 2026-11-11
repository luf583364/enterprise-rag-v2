"""Upload -> real primary -> Chat/SSE -> owned history, with model I/O faked."""

import asyncio
import json
from types import SimpleNamespace

from app.application.analysis.attachment_full_text_analysis import (
    AttachmentFullTextAnalysisCoordinator,
)
from app.application.orchestration.attachment_primary_dispatcher import (
    AttachmentFullTextPrimaryProfile,
    AttachmentPrimaryDispatcher,
)
from app.application.analysis.attachment_semantic_analysis_strategy import (
    AttachmentSemanticAnalysisStrategy,
)
from app.application.analysis.attachment_semantic_entailment_verifier import (
    AttachmentSemanticEntailmentVerifier,
)
from app.application.conversation.chat_attachment_service import ChatAttachmentService
from app.application.conversation.chat_service import RETRIEVAL_PROGRESS_TEXT, run_chat_stream
from app.application.analysis.claim_verifier_v2 import ClaimVerifierV2
from app.application.delivery.delivery_view_stream_v1 import DeliveryViewCollectorV1
from app.application.query_routing.route_plan_service import RoutePlanningResult
from app.application.conversation.server_memory_service import ServerMemoryService
from app.core.config import get_settings
from app.domain.ingestion.parsers.router import ParserRouter
from app.infrastructure.storage.chat_attachment_store import FileChatAttachmentStore
from app.schemas.chat import ChatRequest
from app.schemas.events import AnswerDeltaEvent, AnswerViewEvent, CitationsEvent, DoneEvent
from app.tests.test_attachment_full_text_analysis import _CoverageQueueCompletion, _QueueCompletion
from app.tests.test_attachment_full_text_primary_runtime import (
    ATTACHMENT_REF,
    _envelope,
    _packet,
    _route_and_grant,
    _runtime,
)
from app.tests.test_owned_session_message_store import _service
from app.tests.test_route_plan_cutover import _FixedRoutePlanService, _ForbiddenTool


class _SemanticAnalysis:
    def analyze(self, handoff, *, produced_at):
        evidence_id = handoff.evidence.items[0].evidence_id
        claims = [
            {"role": role, "text": text, "evidence_ids": [evidence_id]}
            for role, text in (
                ("overview", "The attachment records a governed decision."),
                ("finding", "The decision is approved."),
                ("action", "Review the recorded decision."),
            )
        ]
        support = json.dumps({"outcome": "supported", "evidence_scope": "supplied_group"})
        return AttachmentFullTextAnalysisCoordinator(
            strategy=AttachmentSemanticAnalysisStrategy(
                _QueueCompletion(json.dumps({"claims": claims}))
            ),
            verifier=ClaimVerifierV2(
                semantic_verifier=AttachmentSemanticEntailmentVerifier(
                    _CoverageQueueCompletion(support, support, support),
                    max_output_tokens=4096,
                )
            ),
        ).analyze(handoff, produced_at=produced_at)


def test_uploaded_text_with_semantic_summary_reaches_sse_and_history(tmp_path, monkeypatch):
    for flag in (
        "CHAT_ATTACHMENT_FULL_TEXT_ANALYSIS_V1",
        "SERVER_SESSION_MEMORY",
        "SHARED_CONTEXT_TOOL",
        "CONVERSATION_MEMORY_ACTIONS",
    ):
        monkeypatch.setenv(f"FF_V2_{flag}", "true")
    monkeypatch.setenv("SERVER_SESSION_MEMORY_MODE", "primary")
    get_settings.cache_clear()
    # Routing is the adjacent fake; downstream scope/hash/lineage checks stay real.
    packet = _packet()
    monkeypatch.setattr(
        "app.application.conversation.chat_service.ConversationContextTool.build_packet",
        lambda *_args, **_kwargs: packet,
    )
    monkeypatch.setattr(
        "app.application.conversation.chat_attachment_service.uuid4",
        lambda: SimpleNamespace(hex=ATTACHMENT_REF[4:]),
    )
    sessions = _service(tmp_path, actor_id="user-1", owned_mode=True)
    sessions.create_session(
        session_type="dialogue", title="Upload regression", session_id="session-1"
    )
    store = FileChatAttachmentStore(tmp_path / "attachments")
    attachment = ChatAttachmentService(store=store, parser_router=ParserRouter()).upload(
        actor_id="user-1",
        session_id="session-1",
        file_name="decision.txt",
        content_type="text/plain",
        data=b"The attachment records a governed decision. The decision is approved. Review it.",
    )
    assert attachment.attachment_ref == ATTACHMENT_REF
    memory = ServerMemoryService(sessions, get_settings())
    prepared = memory.prepare(
        ChatRequest(
            message=packet.effective_query,
            session_id="session-1",
            attachment_refs=[ATTACHMENT_REF],
            client_correlation_id="nullable-summary-regression",
            expected_session_revision=0,
        )
    )
    route, grant = _route_and_grant()
    dispatcher = AttachmentPrimaryDispatcher(
        {
            route.goals[0].goal_type: AttachmentFullTextPrimaryProfile(
                _runtime(store, analysis=_SemanticAnalysis())
            )
        }
    )
    collector = DeliveryViewCollectorV1("req-attachment")

    async def collect():
        events = run_chat_stream(
            prepared.request,
            query_envelope=_envelope(),
            route_plan_service=_FixedRoutePlanService(
                RoutePlanningResult(status="planned", plan=route, grant=grant)
            ),
            attachment_primary_dispatcher=dispatcher,
            answer_service=_ForbiddenTool(),
            db_service=_ForbiddenTool(),
            business_service=_ForbiddenTool(),
            delivery_view_consumer=collector.accept,
            delivery_view_attempted=collector.mark_attempted,
        )
        return [
            event
            async for event in memory.wrap_stream(
                collector.wrap_stream(events),
                prepared,
                retrieval_progress_text=RETRIEVAL_PROGRESS_TEXT,
            )
        ]

    events = asyncio.run(collect())
    assert not any(event.type.value in {"error", "warning"} for event in events), events
    assert isinstance(events[-1], DoneEvent)
    assert isinstance(events[-2], AnswerViewEvent)
    view = events[-2].view_model
    assert any(block.kind == "summary" and block.headline is None for block in view.blocks)
    answer = "".join(event.content for event in events if isinstance(event, AnswerDeltaEvent))
    assert "The attachment records a governed decision." in answer
    assert "## " in answer
    assert "回退" not in answer
    # Attachment citations are owned by AnswerView, not the frozen legacy event.
    assert next(event.items for event in events if isinstance(event, CitationsEvent)) == []
    assert view.citations and all(item.file_id == ATTACHMENT_REF for item in view.citations)
    messages = sessions.list_messages("session-1")
    assert [message.role for message in messages] == ["user", "assistant"]
    assert messages[-1].content == answer
    assert messages[-1].error_code is None
    assert messages[-1].structured_result["answer_view_model"] == view.model_dump(mode="json")
