"""POST /api/chat — single contract for streaming and non-streaming chat
(fix package 六). `request.stream` picks the transport; both branches run the
same orchestration in app.application.chat_service, so there is no second
hand-rolled non-stream path to drift out of sync (risk F5)."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel

from app.api.auth import require_api_key, require_authenticated_or_api_key, resolve_role
from app.application.business_service import (
    AnalysisDetailPage,
    AnalyticsCapabilitiesResponse,
    BusinessAnalyticsRequest,
    BusinessAnalyticsResponse,
    BusinessService,
)
from app.application.chat_service import run_chat, run_chat_stream
from app.application.container import Container, get_container
from app.application.sse import chat_event_stream
from app.core.config import Settings, get_settings
from app.core.flags import require_flag
from app.schemas.chat import ChatRequest, ChatResponse
from app.domain.reporting.snapshot import ReportSnapshot
from app.domain.identity.models import IdentityPrincipal

router = APIRouter(tags=["chat"], dependencies=[Depends(require_flag("chat_api"))])


class FreezeAnalysisRequest(BaseModel):
    created_by: str = "api-user"


@router.post("/api/chat", response_model=None)
async def chat(
    request: ChatRequest,
    container: Container = Depends(get_container),
    role: str = Depends(resolve_role),
    settings: Settings = Depends(get_settings),
) -> ChatResponse:
    if request.workspace_mode == "business":
        service = _business_service(container)
        if _should_stream_response(request.stream, settings):
            return chat_event_stream(service.stream(request, role=role))
        return await service.chat_response(request, role=role)
    if _should_stream_response(request.stream, settings):
        return chat_event_stream(
            run_chat_stream(
                request,
                answer_service=container.answer_service,
                db_service=container.db_service,
                observability_sink=container.observability_sink,
                role=role,
                generator=container.generator,
                question_decomposer=getattr(container, "question_decomposer", None),
                query_rewriter=getattr(container, "query_rewriter", None),
                release_id=container.release_id,
                evidence_store=getattr(container, "evidence_store", None),
                badcase_store=getattr(container, "badcase_store", None),
                emit_retrieval_progress=True,
            )
        )
    return await run_chat(
        request,
        answer_service=container.answer_service,
        db_service=container.db_service,
        observability_sink=container.observability_sink,
        role=role,
        generator=container.generator,
        question_decomposer=getattr(container, "question_decomposer", None),
        query_rewriter=getattr(container, "query_rewriter", None),
        release_id=container.release_id,
        evidence_store=getattr(container, "evidence_store", None),
        badcase_store=getattr(container, "badcase_store", None),
    )


@router.post("/api/business/analytics", response_model=BusinessAnalyticsResponse)
async def business_analytics(
    request: BusinessAnalyticsRequest,
    container: Container = Depends(get_container),
    role: str = Depends(resolve_role),
) -> BusinessAnalyticsResponse:
    return await _business_service(container).analyze(request, role=role)


@router.get(
    "/api/business/analytics/capabilities",
    response_model=AnalyticsCapabilitiesResponse,
)
async def business_analytics_capabilities(
    container: Container = Depends(get_container),
    role: str = Depends(resolve_role),
) -> AnalyticsCapabilitiesResponse:
    return _business_service(container).capabilities(role=role)


@router.get(
    "/api/business/analytics/{detail_id}/details",
    response_model=AnalysisDetailPage,
    dependencies=[Depends(require_api_key)],
)
async def business_analytics_details(
    detail_id: str,
    offset: int = Query(default=0, ge=0),
    limit: int = Query(default=50, ge=1, le=100),
    container: Container = Depends(get_container),
    role: str = Depends(resolve_role),
) -> AnalysisDetailPage:
    try:
        return _business_service(container).get_details(
            detail_id,
            role=role,
            offset=offset,
            limit=limit,
        )
    except KeyError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="detail not found"
        ) from exc
    except PermissionError as exc:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN, detail="detail access denied"
        ) from exc


@router.post(
    "/api/business/analytics/{detail_id}/report",
    response_model=ReportSnapshot,
)
async def freeze_business_analysis_report(
    detail_id: str,
    request: FreezeAnalysisRequest,
    container: Container = Depends(get_container),
    principal: IdentityPrincipal = Depends(require_authenticated_or_api_key),
) -> ReportSnapshot:
    role = principal.role.value
    try:
        payload = _business_service(container).get_frozen_analysis(detail_id, role=role)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="detail not found") from exc
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail="detail access denied") from exc
    del request  # accepted for backward compatibility; identity always comes from the server
    return container.report_service.freeze_analysis(payload, created_by=principal.user_id)


def _should_stream_response(requested_stream: bool, settings: Settings) -> bool:
    mode = settings.normalized_chat_response_mode
    if mode == "stream":
        return True
    if mode == "non_stream":
        return False
    return requested_stream


def _business_service(container: Container) -> BusinessService:
    return container.business_service
