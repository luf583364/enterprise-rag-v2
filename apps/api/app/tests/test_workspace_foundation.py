"""Batch 1 regression tests for the Workspace Dispatcher foundation."""

import asyncio
import sqlite3
import uuid
from pathlib import Path

from alembic import command
from alembic.config import Config

from app.application.chat_service import run_chat, run_chat_stream
from app.schemas.chat import ChatRequest
from app.schemas.events import AnswerDeltaEvent, DoneEvent, StartEvent, WarningEvent


def _collect(request: ChatRequest, *, generator=None):
    async def collect_events():
        return [event async for event in run_chat_stream(request, generator=generator)]

    return asyncio.run(collect_events())


def test_chat_request_defaults_to_knowledge_workspace():
    request = ChatRequest(message="hello")

    assert request.workspace_mode == "knowledge"


def test_implicit_and_explicit_knowledge_requests_have_identical_non_stream_results(monkeypatch):
    monkeypatch.setattr("app.application.chat_service.uuid.uuid4", lambda: uuid.UUID(int=1))
    generator = _Generator()

    implicit = asyncio.run(
        run_chat(ChatRequest(message="hello", stream=False), generator=generator)
    )
    explicit = asyncio.run(
        run_chat(
            ChatRequest(message="hello", stream=False, workspace_mode="knowledge"),
            generator=generator,
        )
    )

    assert implicit.model_dump() == explicit.model_dump()


def test_business_report_capability_still_warns_and_finishes_without_error():
    events = _collect(ChatRequest(message="生成本月销售月报", workspace_mode="business"))

    assert isinstance(events[0], StartEvent)
    assert isinstance(events[-1], DoneEvent)
    warning = next(event for event in events if isinstance(event, WarningEvent))
    answer = next(event for event in events if isinstance(event, AnswerDeltaEvent))
    assert warning.code == "capability_not_ready"
    assert "尚未开放" in warning.message
    assert answer.content == warning.message


def test_business_general_chat_uses_configured_generator():
    events = _collect(
        ChatRequest(message="你好，帮我润色一段沟通话术", workspace_mode="business"),
        generator=_Generator(),
    )

    assert isinstance(events[0], StartEvent)
    assert isinstance(events[-1], DoneEvent)
    assert not any(isinstance(event, WarningEvent) for event in events)
    assert "generator reply" in "".join(
        event.content for event in events if isinstance(event, AnswerDeltaEvent)
    )


def test_workspace_mode_migration_backfills_existing_session_and_message_rows(tmp_path: Path):
    db_path = tmp_path / "workspace.db"
    connection = sqlite3.connect(db_path)
    connection.executescript(
        """
        create table chat_sessions (
          session_id varchar(64) primary key,
          session_type varchar(16) not null,
          title varchar(256) not null,
          created_at varchar(64) not null,
          updated_at varchar(64) not null
        );
        create table chat_messages (
          message_id varchar(64) primary key,
          session_id varchar(64) not null,
          role varchar(16) not null,
          content text not null,
          citations_json json,
          request_id varchar(64),
          created_at varchar(64) not null
        );
        insert into chat_sessions values ('s1', 'qa', 'legacy', 't0', 't0');
        insert into chat_messages values ('m1', 's1', 'user', 'legacy message', null, null, 't0');
        """
    )
    connection.commit()
    connection.close()

    config = Config()
    config.set_main_option("script_location", str(Path(__file__).resolve().parents[2] / "alembic"))
    config.set_main_option("sqlalchemy.url", f"sqlite:///{db_path.as_posix()}")
    command.stamp(config, "20260706_0001")
    command.upgrade(config, "head")

    connection = sqlite3.connect(db_path)
    connection.execute(
        "insert into chat_sessions (session_id, session_type, workspace_mode, title, created_at, updated_at) "
        "values ('s2', 'qa', 'business', 'new', 't1', 't1')"
    )
    connection.execute(
        "insert into chat_messages (message_id, session_id, workspace_mode, role, content, created_at) "
        "values ('m2', 's2', 'business', 'user', 'new message', 't1')"
    )
    connection.commit()
    session_mode = connection.execute(
        "select workspace_mode from chat_sessions where session_id = 's1'"
    ).fetchone()
    message_mode = connection.execute(
        "select workspace_mode from chat_messages where message_id = 'm1'"
    ).fetchone()
    new_session_mode = connection.execute(
        "select workspace_mode from chat_sessions where session_id = 's2'"
    ).fetchone()
    new_message_mode = connection.execute(
        "select workspace_mode from chat_messages where message_id = 'm2'"
    ).fetchone()
    connection.close()

    assert session_mode == ("knowledge",)
    assert message_mode == ("knowledge",)
    assert new_session_mode == ("business",)
    assert new_message_mode == ("business",)


class _Generator:
    def generate(self, _prompt, _evidence):
        return "generator reply"
