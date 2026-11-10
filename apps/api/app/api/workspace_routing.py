"""Legacy workspace suggestion API; /api/chat owns authoritative RoutePlan routing."""

from __future__ import annotations

from fastapi import APIRouter, BackgroundTasks, Depends

from app.api.auth import require_session_capability
from app.application.bootstrap.container import Container, get_container
from app.application.access.effective_capability_service import AuthorizationContext
from app.core.flags import require_flag
from app.domain.authorization.capabilities import KNOWLEDGE_QUERY_CAPABILITY
from app.schemas.workspace_routing import WorkspaceRouteRequest, WorkspaceRouteResponse

router = APIRouter(
    prefix="/api/workspace",
    tags=["workspace-routing"],
    dependencies=[Depends(require_flag("chat_api"))],
)

require_workspace_query = require_session_capability(KNOWLEDGE_QUERY_CAPABILITY)


@router.post("/route", response_model=WorkspaceRouteResponse)
async def route_workspace_turn(
    request: WorkspaceRouteRequest,
    background_tasks: BackgroundTasks,
    _actor: AuthorizationContext = Depends(require_workspace_query),
    container: Container = Depends(get_container),
) -> WorkspaceRouteResponse:
    outcome = await container.workspace_routing_service.decide(
        request.message,
        preference=request.routing_preference,
    )
    background_tasks.add_task(
        container.workspace_routing_service.record,
        outcome.telemetry,
    )
    return WorkspaceRouteResponse(trace_id=outcome.trace_id, decision=outcome.decision)
