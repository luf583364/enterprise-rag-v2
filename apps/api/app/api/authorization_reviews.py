"""Read-only Authorization Operations APIs for Batch 6."""

from __future__ import annotations

from functools import lru_cache

from fastapi import APIRouter, Depends, HTTPException, Query, status

from app.api.auth import require_session_capability
from app.application.access.access_review_service import AccessReviewForbidden, AccessReviewService
from app.application.access.effective_capability_service import AuthorizationContext
from app.core.config import Settings, get_settings
from app.core.flags import require_flag
from app.domain.authorization.access_review import AccessReviewReport
from app.infrastructure.persistence.db import make_engine, make_session_factory
from app.infrastructure.persistence.sqlite_access_review_reader import SqliteAccessReviewReader
from app.schemas.resource_authorization import AccessReviewResponse, CutoverReadinessResponse

router = APIRouter(
    prefix="/api/admin/authorization",
    tags=["authorization-operations"],
    dependencies=[Depends(require_flag("resource_authorization_v2"))],
)


def get_access_review_service(settings: Settings = Depends(get_settings)) -> AccessReviewService:
    return _access_review_service(
        settings.database_url,
        settings.canonical_organization_id,
        settings.flags.resource_authorization_runtime_mode,
        settings.flags.enterprise_resource_authorization_v1,
    )


@lru_cache
def _access_review_service(
    database_url: str,
    canonical_organization_id: str,
    runtime_mode: str,
    enterprise_resource_authorization_enabled: bool = False,
) -> AccessReviewService:
    engine = make_engine(database_url)
    return AccessReviewService(
        SqliteAccessReviewReader(make_session_factory(engine)),
        canonical_organization_id=canonical_organization_id,
        runtime_mode=runtime_mode,
        enterprise_resource_authorization_enabled=enterprise_resource_authorization_enabled,
    )


@router.get("/reviews", response_model=AccessReviewResponse)
def list_access_reviews(
    severity: str | None = Query(default=None, pattern=r"^(INFO|WARNING|HIGH|BLOCKER)$"),
    category: str | None = Query(
        default=None,
        pattern=r"^(SECURITY|DATA_GOVERNANCE|LEGACY_COMPATIBILITY|EXPIRY|OPERATIONAL)$",
    ),
    code: str | None = Query(default=None, min_length=1, max_length=96),
    user_id: str | None = Query(default=None, min_length=1, max_length=64),
    actor: AuthorizationContext = Depends(require_session_capability("authorization.grant.read")),
    service: AccessReviewService = Depends(get_access_review_service),
) -> AccessReviewResponse:
    try:
        report = service.review(actor=actor)
    except AccessReviewForbidden:
        raise _forbidden() from None
    return AccessReviewResponse.from_domain(
        _filter_report(report, severity=severity, category=category, code=code, user_id=user_id)
    )


@router.get("/cutover-readiness", response_model=CutoverReadinessResponse)
def get_cutover_readiness(
    actor: AuthorizationContext = Depends(require_session_capability("authorization.grant.read")),
    service: AccessReviewService = Depends(get_access_review_service),
) -> CutoverReadinessResponse:
    try:
        return CutoverReadinessResponse.from_domain(service.cutover_readiness(actor=actor))
    except AccessReviewForbidden:
        raise _forbidden() from None


def _filter_report(
    report: AccessReviewReport,
    *,
    severity: str | None,
    category: str | None,
    code: str | None,
    user_id: str | None,
) -> AccessReviewReport:
    return AccessReviewReport(
        evaluated_at=report.evaluated_at,
        evaluated_revision=report.evaluated_revision,
        findings=tuple(
            finding
            for finding in report.findings
            if (severity is None or finding.severity.value == severity)
            and (category is None or finding.category.value == category)
            and (code is None or finding.code == code)
            and (user_id is None or finding.subject_id == user_id)
        ),
    )


def _forbidden() -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_403_FORBIDDEN, detail="session capability required"
    )
