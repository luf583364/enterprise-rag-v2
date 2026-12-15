from dataclasses import replace

from app.application.access.conversation_knowledge_access import ConversationKnowledgeAccess
from app.domain.context.session_store import StoredConversationMessage


def test_denied_history_never_replays_plain_text_or_structured_citations():
    public = StoredConversationMessage(
        message_id="message",
        session_id="session",
        role="assistant",
        content="ordinary answer",
        citations=[{"source_type": "public_web", "file_name": "Public"}],
        structured_result=None,
        request_id="original-request",
        ordinal=2,
        actor_id="actor-a",
        idempotency_key=None,
        delivery_status="complete",
        error_code=None,
        created_at="2026-11-13T00:00:00Z",
    )
    cited = replace(
        public,
        message_id="cited",
        content="protected quotation",
        citations=None,
        structured_result={
            "answer_view_model": {
                "citations": [
                    {
                        "source_type": "table_fact",
                        "file_id": "file-b",
                        "preview_text": "private source",
                    }
                ]
            }
        },
    )
    missing_locator = replace(
        public,
        message_id="old",
        content="legacy private quotation",
        citations=[{"citation_id": "old"}],
    )
    access = ConversationKnowledgeAccess(lambda ids: ids & {"file-a"})
    projected, denied = access.project([public, cited, missing_locator])
    assert denied == 2
    assert projected[0] is public
    assert projected[1].message_id == cited.message_id
    for message in projected[1:]:
        assert "quotation" not in message.content
        assert message.citations == []
        assert message.structured_result is None
    assert access.for_context([public, cited, missing_locator]) == (public,)
    assert ConversationKnowledgeAccess(lambda ids: ids).for_context([public, cited]) == (
        public,
        cited,
    )
