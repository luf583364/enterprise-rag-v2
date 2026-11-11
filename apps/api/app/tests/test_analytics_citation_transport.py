"""Canonical analytics citations survive SSE and server-owned history unchanged."""

import asyncio

import pytest
from pydantic import ValidationError

from app.core.config import Settings
from app.application.conversation.server_memory_service import ServerMemoryService
from app.schemas.chat import ChatRequest, ChatResponse
from app.schemas.events import AnswerDeltaEvent, CitationsEvent, DoneEvent, StartEvent
from app.domain.agent_run.answer_view_model import CitationItemV2
from app.schemas.sessions import MessageDTO


ANALYTICS = {
    "schema_version": "evidence-safe-citation.v2",
    "citation_id": "analytics-citation",
    "evidence_id": "analytics-evidence",
    "source_type": "analytics",
    "source_label_key": "sales_order_analytics",
}
LEGACY = {"citation_id": "document-citation", "source_type": "chunk", "file_id": "document"}
ATTACHMENT = CitationItemV2(
    citation_id="attachment-citation",
    evidence_id="attachment-evidence",
    source_type="temporary_attachment",
    file_id="attachment",
    file_name="material.docx",
    source_span="paragraph:1",
    preview_text="Verified source",
).model_dump(mode="json")
SNAPSHOT = CitationItemV2(
    citation_id="snapshot-citation",
    evidence_id="snapshot-evidence",
    source_type="analytics_snapshot",
    source_span="verified-snapshot:1",
).model_dump(mode="json")


def test_citation_transport_preserves_original_identity_and_legacy_shape():
    event = CitationsEvent(items=[LEGACY, ANALYTICS, ATTACHMENT, SNAPSHOT])
    wire = event.model_dump(mode="json")
    assert wire["items"][1] == ANALYTICS
    assert wire["items"][0]["file_id"] == "document"
    assert wire["items"][2:] == [ATTACHMENT, SNAPSHOT]
    assert isinstance(event.items[2], CitationItemV2)
    assert CitationsEvent.model_validate_json(event.model_dump_json()) == event
    assert ChatResponse(citations=event.items).model_dump(mode="json")["citations"] == wire["items"]
    assert CitationsEvent(items=[{"citation_id": "old-default"}]).items[0].source_type == "chunk"


@pytest.mark.parametrize(
    "patch",
    [
        {"schema_version": "evidence-safe-citation.v3"},
        {"evidence_id": ""},
        {"source_label_key": "private_table"},
        {"source_span": "/private/database"},
    ],
)
def test_analytics_transport_rejects_invalid_or_unrestricted_metadata(patch):
    with pytest.raises(ValidationError):
        CitationsEvent(items=[{**ANALYTICS, **patch}])


@pytest.mark.parametrize(
    "patch",
    [
        {"schema_version": "citation-item.v3"},
        {"evidence_id": ""},
        {"file_id": None},
        {"private_source_path": "/private"},
    ],
)
def test_versioned_attachment_cannot_fall_back_to_legacy_on_validation_failure(patch):
    with pytest.raises(ValidationError):
        CitationsEvent(items=[{**ATTACHMENT, **patch}])


def test_server_memory_history_retains_mixed_citations(tmp_path, monkeypatch):
    from app.tests.test_server_memory_primary import _enable_memory_flags, _service

    _enable_memory_flags(monkeypatch)
    service = _service(tmp_path)
    service.create_session(session_type="dialogue", title="Mixed", session_id="session-1")
    memory = ServerMemoryService(
        service, Settings(server_session_memory_mode="primary", _env_file=None)
    )
    prepared = memory.prepare(
        ChatRequest(
            message="查询并解释",
            session_id="session-1",
            client_correlation_id="mixed-citations",
            expected_session_revision=0,
        )
    )
    citation_event = CitationsEvent(items=[LEGACY, ANALYTICS, ATTACHMENT, SNAPSHOT])

    async def source():
        yield StartEvent(
            request_id="request", session_id="session-1", timestamp="2026-11-05T00:00:00Z"
        )
        yield AnswerDeltaEvent(content="已验证的结果和解释。")
        yield citation_event
        yield DoneEvent(request_id="request", latency_ms=1)

    async def collect():
        return [
            event
            async for event in memory.wrap_stream(
                source(), prepared, retrieval_progress_text="progress"
            )
        ]

    streamed = asyncio.run(collect())
    expected = citation_event.model_dump(mode="json")["items"]
    assert (
        next(event for event in streamed if event.type == "citations").model_dump(mode="json")[
            "items"
        ]
        == expected
    )
    history = service.list_messages("session-1")[-1]
    assert history.citations == expected
    dto = MessageDTO(
        message_id=history.message_id,
        session_id=history.session_id,
        role=history.role,
        content=history.content,
        citations=history.citations,
        created_at=history.created_at,
    )
    assert dto.model_dump(mode="json")["citations"] == expected
