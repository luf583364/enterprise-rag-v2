"""Server-side session/message persistence (P1-2).

Design decisions already made — do not relitigate in implementation:
- The chat pipeline stays stateless: /api/chat continues to receive history[]
  from the client. These endpoints are a durable mirror, written by the
  frontend after each exchange — NOT a second source of truth injected into
  the pipeline. (Single-writer rule keeps SSE replay/debugging deterministic.)
- No user accounts yet: sessions are global to the deployment (single-operator
  MVP; multi-user lands with real auth, explicitly out of scope).
- Gated by FF_V2_CHAT_API — same surface as the chat these sessions belong to.
- Durable only under PERSISTENCE_BACKEND=sqlite (container.state_sessions is
  the shared SessionFactory set up in P0-1). Under the default in-memory
  backend there is nothing durable to mirror into, so these routes 501 and
  the frontend falls back to local-only sessions (P1-2 plan doc).
"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import delete, select

from app.application.container import Container, get_container
from app.core.flags import require_flag
from app.infrastructure.persistence.db import SessionFactory
from app.infrastructure.persistence.tables import MessageRow, SessionRow
from app.schemas.sessions import (
    AppendMessageRequest,
    CreateSessionRequest,
    MessageDTO,
    RenameSessionRequest,
    SessionDTO,
    SessionType,
)

router = APIRouter(
    prefix="/api/sessions",
    tags=["sessions"],
    dependencies=[Depends(require_flag("chat_api"))],
)


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _sessions_or_501(container: Container) -> SessionFactory:
    if container.state_sessions is None:
        raise HTTPException(
            status_code=501,
            detail={
                "code": "persistence_unavailable",
                "phase": "P1-2",
                "message": "server-side sessions require PERSISTENCE_BACKEND=sqlite",
            },
        )
    return container.state_sessions


def _to_session_dto(row: SessionRow) -> SessionDTO:
    return SessionDTO(
        session_id=row.session_id,
        session_type=row.session_type,  # type: ignore[arg-type]
        title=row.title,
        created_at=row.created_at,
        updated_at=row.updated_at,
    )


def _to_message_dto(row: MessageRow) -> MessageDTO:
    return MessageDTO(
        message_id=row.message_id,
        session_id=row.session_id,
        role=row.role,  # type: ignore[arg-type]
        content=row.content,
        citations=row.citations_json,
        request_id=row.request_id,
        created_at=row.created_at,
    )


@router.get("", response_model=list[SessionDTO])
def list_sessions(
    session_type: SessionType | None = None, container: Container = Depends(get_container)
) -> list[SessionDTO]:
    """Newest-updated first; optional type filter (the two rails query their
    own pool: /dialogue lists dialogue, /qa lists qa)."""
    sessions = _sessions_or_501(container)
    with sessions() as session:
        stmt = select(SessionRow).order_by(SessionRow.updated_at.desc())
        if session_type is not None:
            stmt = stmt.where(SessionRow.session_type == session_type)
        rows = session.scalars(stmt).all()
        return [_to_session_dto(row) for row in rows]


@router.post("", response_model=SessionDTO, status_code=201)
def create_session(
    req: CreateSessionRequest, container: Container = Depends(get_container)
) -> SessionDTO:
    sessions = _sessions_or_501(container)
    with sessions() as session:
        now = _now_iso()
        row = SessionRow(
            session_id=req.session_id or uuid.uuid4().hex,
            session_type=req.session_type,
            title=req.title,
            created_at=now,
            updated_at=now,
        )
        session.add(row)
        session.commit()
        return _to_session_dto(row)


@router.patch("/{session_id}", response_model=SessionDTO)
def rename_session(
    session_id: str, req: RenameSessionRequest, container: Container = Depends(get_container)
) -> SessionDTO:
    sessions = _sessions_or_501(container)
    with sessions() as session:
        row = session.get(SessionRow, session_id)
        if row is None:
            raise HTTPException(status_code=404, detail="session not found")
        row.title = req.title
        row.updated_at = _now_iso()
        session.commit()
        return _to_session_dto(row)


@router.delete("/{session_id}", status_code=204)
def delete_session(session_id: str, container: Container = Depends(get_container)) -> None:
    """Hard-delete session + its messages (local-tool scale; soft-delete is
    not warranted until there are users to protect from each other)."""
    sessions = _sessions_or_501(container)
    with sessions() as session:
        row = session.get(SessionRow, session_id)
        if row is None:
            raise HTTPException(status_code=404, detail="session not found")
        session.execute(delete(MessageRow).where(MessageRow.session_id == session_id))
        session.delete(row)
        session.commit()


@router.get("/{session_id}/messages", response_model=list[MessageDTO])
def list_messages(
    session_id: str, limit: int = 200, container: Container = Depends(get_container)
) -> list[MessageDTO]:
    """Oldest→newest (render order). 404 when the session is unknown."""
    sessions = _sessions_or_501(container)
    with sessions() as session:
        if session.get(SessionRow, session_id) is None:
            raise HTTPException(status_code=404, detail="session not found")
        rows = session.scalars(
            select(MessageRow)
            .where(MessageRow.session_id == session_id)
            .order_by(MessageRow.created_at, MessageRow.message_id)
            .limit(limit)
        ).all()
        return [_to_message_dto(row) for row in rows]


@router.post("/{session_id}/messages", response_model=MessageDTO, status_code=201)
def append_message(
    session_id: str, req: AppendMessageRequest, container: Container = Depends(get_container)
) -> MessageDTO:
    """Also bumps the session's updated_at (drives list ordering)."""
    sessions = _sessions_or_501(container)
    with sessions() as session:
        session_row = session.get(SessionRow, session_id)
        if session_row is None:
            raise HTTPException(status_code=404, detail="session not found")
        now = _now_iso()
        row = MessageRow(
            message_id=uuid.uuid4().hex,
            session_id=session_id,
            role=req.role,
            content=req.content,
            citations_json=req.citations,
            request_id=req.request_id,
            created_at=now,
        )
        session.add(row)
        session_row.updated_at = now
        session.commit()
        return _to_message_dto(row)
