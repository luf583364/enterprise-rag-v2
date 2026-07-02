"""Server-side session/message persistence (P1-2 skeleton).

Contract owner: Claude (docs/decisions/p0_p4_alignment_plan.md §P1-2).
Implementation: Codex. Closes docs/migration/frontend_session_type_backend_gap.md:
sessions get a persisted session_type (dialogue|qa) and message history so the
web app survives refresh (today both pools live in Pinia memory only).

Design decisions already made — do not relitigate in implementation:
- The chat pipeline stays stateless: /api/chat continues to receive history[]
  from the client. These endpoints are a durable mirror, written by the
  frontend after each exchange — NOT a second source of truth injected into
  the pipeline. (Single-writer rule keeps SSE replay/debugging deterministic.)
- No user accounts yet: sessions are global to the deployment (single-operator
  MVP; multi-user lands with real auth, explicitly out of scope).
- Gated by FF_V2_CHAT_API — same surface as the chat these sessions belong to.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException

from app.application.container import Container, get_container
from app.core.flags import require_flag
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


def _not_implemented() -> HTTPException:
    return HTTPException(
        status_code=501,
        detail={"code": "not_implemented", "phase": "P1-2", "message": "P1-2 pending (plan doc)"},
    )


@router.get("", response_model=list[SessionDTO])
def list_sessions(
    session_type: SessionType | None = None, container: Container = Depends(get_container)
) -> list[SessionDTO]:
    """Newest-updated first; optional type filter (the two rails query their
    own pool: /dialogue lists dialogue, /qa lists qa)."""
    raise _not_implemented()


@router.post("", response_model=SessionDTO, status_code=201)
def create_session(
    req: CreateSessionRequest, container: Container = Depends(get_container)
) -> SessionDTO:
    raise _not_implemented()


@router.patch("/{session_id}", response_model=SessionDTO)
def rename_session(
    session_id: str, req: RenameSessionRequest, container: Container = Depends(get_container)
) -> SessionDTO:
    raise _not_implemented()


@router.delete("/{session_id}", status_code=204)
def delete_session(session_id: str, container: Container = Depends(get_container)) -> None:
    """Hard-delete session + its messages (local-tool scale; soft-delete is
    not warranted until there are users to protect from each other)."""
    raise _not_implemented()


@router.get("/{session_id}/messages", response_model=list[MessageDTO])
def list_messages(
    session_id: str, limit: int = 200, container: Container = Depends(get_container)
) -> list[MessageDTO]:
    """Oldest→newest (render order). 404 when the session is unknown."""
    raise _not_implemented()


@router.post("/{session_id}/messages", response_model=MessageDTO, status_code=201)
def append_message(
    session_id: str, req: AppendMessageRequest, container: Container = Depends(get_container)
) -> MessageDTO:
    """Also bumps the session's updated_at (drives list ordering)."""
    raise _not_implemented()
