"""Session-authenticated data queries and canonical per-rule administration."""

import logging
import re
import traceback
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException, Response
from datetime import UTC, datetime
import anyio
from app.domain.db.driver_contact import DRIVER_CONTACT, driver_contact_query
from app.domain.db.catalog import LF_LOGISTICS_SOURCE_ID
from app.domain.query_routing.hashing import canonical_sha256
from app.domain.query_routing.query_envelope import PeriodDataQueryV1
from app.schemas.data_platform import PeriodDataResultV1
from app.domain.analytics.period_dataset import PeriodOutsideCoverage
from app.application.execution.period_snapshot_query import PeriodVerificationFailed
from app.application.data_services.lf_runtime_closure import LfAnalyticsPeriodOutsideCoverageError
from app.application.delivery.goal_delivery_projection import (
    LF_ANALYTICS_FAILURE_MESSAGES,
    lf_period_coverage_message,
)
from app.domain.db.catalog import (
    LF_ANALYTICS_EXECUTION_FAILURE_CODES,
    LF_RUNTIME_SCOPE_FAILURE_CODES,
)
from app.schemas.driver_contact import DriverContactRequestV1, DriverContactResponseV1

from app.api.auth import (
    get_identity_service,
    require_authenticated,
    require_session_capability,
)
from app.application.bootstrap.container import Container, get_container
from app.application.query_routing.controlled_data_query_service import require_query_definition
from app.application.access.effective_capability_service import AuthorizationContext
from app.application.access.identity_service import IdentityService
from app.core.flags import require_flag
from app.core.config import Settings, get_settings
from app.domain.analytics.sales_provider import QUERY_ID as SALES_AMOUNT_QUERY, SalesProviderError
from app.domain.identity.models import IdentityPrincipal
from app.domain.observability.sink import observation_scope, observe_stage
from app.domain.knowledge_base.access_grants import KnowledgeBaseGovernanceError
from app.domain.query_routing.scope_registry_provider import ScopeRegistryContext
from app.schemas.data_platform import (
    SalesDataQueryRequestV1,
    SalesDataQueryResponseV1,
    SalesPublicationStatusV1,
    LogisticsDataQueryRequestV1,
    LogisticsDataQueryResponseV1,
)
from app.schemas.data_query_rules import (
    DataQueryRuleGrantResponse,
    DataQueryRuleResponse,
    SetDataQueryRuleStateRequest,
    UpsertDataQueryRuleGrantRequest,
)
from app.schemas.knowledge_base_access import UpdateQueryGrantStatusRequest

router = APIRouter(tags=["data-platform"])
logger = logging.getLogger(__name__)
query_enabled = require_flag("controlled_data_api_v1")
rules_enabled = require_flag("data_query_rule_access_v1")
query_actor = require_session_capability("business.analytics.execute")
read_actor = require_session_capability("authorization.grant.read")
manage_actor = require_session_capability("authorization.grant.manage")
publication_actor = require_session_capability("system.platform.manage")


def _rules(container):
    service = getattr(container, "data_query_rule_service", None)
    if service is None:
        raise HTTPException(503, detail="data_query_rules_unavailable")
    return service


def _error(exc: Exception) -> HTTPException:
    if isinstance(exc, PermissionError):
        return HTTPException(403, detail="data_query_forbidden")
    code = str(getattr(exc, "code", "data_query_unavailable"))
    if "conflict" in code:
        return HTTPException(409, detail=code)
    if isinstance(exc, KnowledgeBaseGovernanceError):
        return HTTPException(422, detail=code)
    return HTTPException(503, detail="data_query_unavailable")


@router.get(
    "/api/data/query-rules",
    response_model=tuple[DataQueryRuleResponse, ...],
    dependencies=[Depends(query_enabled)],
)
def available_rules(
    actor: AuthorizationContext = Depends(query_actor),
    container: Container = Depends(get_container),
):
    try:
        return _rules(container).list_rules(actor=actor)
    except (PermissionError, KnowledgeBaseGovernanceError) as exc:
        raise _error(exc) from None


@router.get("/api/admin/sales/publication", response_model=SalesPublicationStatusV1)
def sales_publication_status(
    actor: AuthorizationContext = Depends(publication_actor),
    settings: Settings = Depends(get_settings),
    container: Container = Depends(get_container),
):
    if not settings.flags.sales_publication_refresh_v1:
        return SalesPublicationStatusV1(enabled=False)
    client = container.sales_provider_client
    if client is None:
        raise HTTPException(503, detail="SALES_PROVIDER_SERVICE_UNAVAILABLE")
    try:
        _rules(container).require_query(actor=actor, rule_id="sales_amount_total")
        active = client.active_publication()
    except (PermissionError, KnowledgeBaseGovernanceError) as exc:
        raise _error(exc) from None
    except SalesProviderError as exc:
        raise HTTPException(exc.status, detail=exc.code) from None
    return SalesPublicationStatusV1(
        enabled=True,
        data_version=active.data_version if active else client.binding.data_version,
        refreshed_at=active.refreshed_at if active else None,
    )


@router.post(
    "/api/admin/sales/publication/refresh",
    response_model=SalesPublicationStatusV1,
    dependencies=[Depends(require_flag("sales_publication_refresh_v1"))],
)
def refresh_sales_publication(
    actor: AuthorizationContext = Depends(publication_actor),
    principal: IdentityPrincipal = Depends(require_authenticated),
    identities: IdentityService = Depends(get_identity_service),
    container: Container = Depends(get_container),
):
    client, closure, audit = (
        container.sales_provider_client,
        container.governed_analytics_closure,
        container.data_query_audit,
    )
    if client is None or closure is None or audit is None:
        raise HTTPException(503, detail="SALES_PROVIDER_SERVICE_UNAVAILABLE")
    request_id = str(uuid4())
    fields = dict(
        actor_id=actor.actor_id,
        rule_id="sales_amount_total",
        request_id=request_id,
        authorization_revision=actor.authorization_revision,
        stage="publication_refresh",
    )
    try:
        audit(**fields, outcome="started")
        rule = _rules(container).require_query(actor=actor, rule_id="sales_amount_total")
        profile = closure.published_profile(SALES_AMOUNT_QUERY)

        def authorize():
            session = identities.store.get_session(principal.session_id)
            current = identities.authorization.resolve(principal)
            if (
                not session
                or session.user_id != actor.actor_id
                or session.revoked_at is not None
                or session.expires_at <= datetime.now(UTC)
                or current.authorization_revision != actor.authorization_revision
                or not current.has_capability("system.platform.manage")
            ):
                raise PermissionError("publication_authority_changed")
            checked = _rules(container).require_query(
                actor=current, rule_id=rule.rule_id, expected_revision=rule.revision
            )
            if checked.definition_hash != rule.definition_hash:
                raise PermissionError("publication_rule_changed")

        version = client.refresh(
            actor_id=actor.actor_id,
            request_id=request_id,
            source_id=rule.source_id,
            binding_version=profile.source_binding_version,
            definition_hash=rule.definition_hash,
            authorize=authorize,
        )
    except (PermissionError, KnowledgeBaseGovernanceError) as exc:
        audit(**fields, outcome="denied")
        raise _error(exc) from None
    except SalesProviderError as exc:
        audit(**fields, outcome=exc.code)
        raise HTTPException(exc.status, detail=exc.code) from None
    except OSError:
        audit(**fields, outcome="state_unavailable")
        raise HTTPException(503, detail="SALES_PUBLICATION_STATE_UNAVAILABLE") from None
    audit(**fields, outcome="activated", subject_ref=version.data_version)
    return SalesPublicationStatusV1(
        enabled=True, data_version=version.data_version, refreshed_at=version.refreshed_at
    )


@router.post(
    "/api/data/sales/query",
    response_model=SalesDataQueryResponseV1,
    dependencies=[Depends(query_enabled)],
)
async def sales_query(
    request: SalesDataQueryRequestV1,
    actor: AuthorizationContext = Depends(query_actor),
    principal: IdentityPrincipal = Depends(require_authenticated),
    container: Container = Depends(get_container),
    identities: IdentityService = Depends(get_identity_service),
):
    return await _query(request, actor, principal, container, identities)


@router.post(
    "/api/data/logistics/query",
    response_model=LogisticsDataQueryResponseV1,
    dependencies=[Depends(query_enabled), Depends(require_flag("controlled_logistics_data_v1"))],
)
async def logistics_query(
    request: LogisticsDataQueryRequestV1,
    actor: AuthorizationContext = Depends(query_actor),
    principal: IdentityPrincipal = Depends(require_authenticated),
    container: Container = Depends(get_container),
    identities: IdentityService = Depends(get_identity_service),
):
    return await _query(request, actor, principal, container, identities)


@router.post(
    "/api/data/period/query",
    response_model=PeriodDataResultV1,
    dependencies=[Depends(query_enabled), Depends(require_flag("period_data_snapshots_v1"))],
)
async def period_query(
    request: PeriodDataQueryV1,
    response: Response,
    actor: AuthorizationContext = Depends(query_actor),
    principal: IdentityPrincipal = Depends(require_authenticated),
    container: Container = Depends(get_container),
    identities: IdentityService = Depends(get_identity_service),
):
    response.headers["Cache-Control"] = "no-store, private"
    return await _query(request, actor, principal, container, identities)


@router.post(
    "/api/data/logistics/driver-contact",
    response_model=DriverContactResponseV1,
    dependencies=[Depends(query_enabled), Depends(require_flag("product_linkage_v1"))],
)
async def driver_contact(
    request: DriverContactRequestV1,
    response: Response,
    actor: AuthorizationContext = Depends(query_actor),
    principal: IdentityPrincipal = Depends(require_authenticated),
    container: Container = Depends(get_container),
    identities: IdentityService = Depends(get_identity_service),
):
    response.headers["Cache-Control"] = "no-store, private"
    executor = getattr(container, "driver_contact_executor", None)
    closure = getattr(container, "driver_contact_closure", None)
    audit = getattr(container, "data_query_audit", None)
    if executor is None or closure is None or audit is None:
        raise HTTPException(503, detail="driver_contact_unavailable")
    request_id = str(uuid4())
    fields = dict(
        rule_id=DRIVER_CONTACT,
        actor_id=actor.actor_id,
        request_id=request_id,
        authorization_revision=actor.authorization_revision,
        subject_ref=canonical_sha256({"shipment": request.shipment_number}),
    )
    outcome = "failed"

    def authority():
        session = identities.store.get_session(principal.session_id)
        if (
            session is None
            or session.user_id != actor.actor_id
            or session.revoked_at is not None
            or session.expires_at <= datetime.now(UTC)
        ):
            raise PermissionError("driver_contact_session_changed")
        current = identities.authorization.resolve(principal)
        if current.authorization_revision != actor.authorization_revision:
            raise PermissionError("driver_contact_authority_changed")
        rule = _rules(container).require_query(actor=current, rule_id=DRIVER_CONTACT)
        if rule.source_id != LF_LOGISTICS_SOURCE_ID:
            raise PermissionError("driver_contact_source_changed")
        return (
            rule.definition_hash,
            rule.revision,
            closure.detail_source_versions(LF_LOGISTICS_SOURCE_ID, request_id),
        )

    try:
        audit(**fields, stage="contact", outcome="started")
        before = await anyio.to_thread.run_sync(authority)
        rows = await anyio.to_thread.run_sync(
            lambda: executor.execute(driver_contact_query(request.shipment_number))
        )
        if before != await anyio.to_thread.run_sync(authority):
            raise PermissionError("driver_contact_authority_changed")
        if len(rows) > 1 or any(len(row) != 3 or row[0] != request.shipment_number for row in rows):
            raise HTTPException(409, detail="driver_contact_conflicting_records")
        name, phone = rows[0][1:] if rows else (None, None)
        if any(
            value is not None and (not isinstance(value, str) or len(value) > 100)
            for value in (name, phone)
        ):
            raise HTTPException(503, detail="driver_contact_invalid_result")
        outcome = "delivered"
        return DriverContactResponseV1(
            request_id=request_id,
            shipment_number=request.shipment_number,
            outcome="not_found" if not rows else "found" if name or phone else "not_registered",
            driver_name=name,
            driver_phone=phone,
        )
    except PermissionError:
        outcome = "denied"
        raise HTTPException(403, detail="driver_contact_forbidden") from None
    except HTTPException:
        raise
    except Exception:
        raise HTTPException(503, detail="driver_contact_unavailable") from None
    finally:
        try:
            audit(**fields, stage="contact", outcome=outcome)
        except Exception:
            raise HTTPException(503, detail="data_query_audit_unavailable") from None


async def _query(request, actor, principal, container, identities):
    service = getattr(container, "controlled_data_query_service", None)
    audit = getattr(container, "data_query_audit", None)
    if service is None or audit is None:
        raise HTTPException(503, detail="data_query_unavailable")
    request_id = str(uuid4())
    audit_fields = dict(
        rule_id=request.rule_id,
        actor_id=actor.actor_id,
        request_id=request_id,
        authorization_revision=actor.authorization_revision,
    )
    outcome = "failed"
    try:
        audit(**audit_fields, stage="http", outcome="started")
        before = _rules(container).require_query(actor=actor, rule_id=request.rule_id)
        require_query_definition(request, before)
        snapshot = container.runtime_snapshot_provider.freeze(
            ScopeRegistryContext(
                actor_id=actor.actor_id,
                role=principal.role.value,
                workspace_preference="business",
                authorization_revision=actor.authorization_revision,
                auth_session_id=principal.session_id,
                identity_version="identity.v1",
                primary_department_id=principal.primary_department_id,
            )
        )
        # Structured envelopes and the existing span reader share this server-owned ID.
        with observation_scope(container.observability_sink, request_id, snapshot.release_id):
            with observe_stage("data.query"):
                response = await service.query(
                    request,
                    principal=principal,
                    authorization_context=actor,
                    runtime_snapshot=snapshot,
                    request_id=request_id,
                    root_span_id=request_id,
                )
        current = identities.authorization.resolve(principal)
        if isinstance(request, PeriodDataQueryV1):
            session = identities.store.get_session(principal.session_id)
            if (
                session is None
                or session.user_id != actor.actor_id
                or session.revoked_at is not None
                or session.expires_at <= datetime.now(UTC)
            ):
                raise PermissionError("period_query_session_changed")
        after = _rules(container).require_query(
            actor=current,
            rule_id=request.rule_id,
            expected_revision=before.revision,
        )
        require_query_definition(request, after)
        if current.authorization_revision != actor.authorization_revision:
            raise PermissionError("data_query_authority_changed")
        outcome = "delivered"
        return response
    except PeriodOutsideCoverage:
        raise HTTPException(
            422, detail="所选日期超出业务数据覆盖范围或当前获批查询期间，请调整日期或联系管理员。"
        ) from None
    except PeriodVerificationFailed as exc:
        logger.warning(
            "Period query failed: rule=%s request_id=%s code=%s",
            request.rule_id,
            request_id,
            exc.code,
        )
        message = {
            "period_source_unavailable": "周期数据服务不可用，请检查业务服务是否运行以及内网连接。",
            "period_source_timeout": "等待周期数据超时，请检查业务服务到数据库的连接后重试。",
        }.get(exc.code, "本次数据回执未通过核验，请联系管理员检查业务来源。")
        if exc.verified_at is not None:
            message += f" 上次核验时间 {exc.verified_at.isoformat()}。"
        raise HTTPException(503, detail=f"{message}（请求编号 {request_id}）") from None
    except HTTPException:
        raise
    except Exception as exc:
        # Keep SQL, credentials and result rows out of diagnostic logs.
        logger.warning(
            "Controlled data query failed: rule=%s request_id=%s type=%s code=%s locations=%s outcomes=%s",
            request.rule_id,
            request_id,
            type(exc).__name__,
            getattr(exc, "code", None),
            [(frame.name, frame.lineno) for frame in traceback.extract_tb(exc.__traceback__)],
            [
                note
                for note in getattr(exc, "__notes__", ())
                if re.fullmatch(r"internal_(?:state|execution)=[A-Za-z0-9_.:/,;=-]{1,1024}", note)
            ],
        )
        code = getattr(exc, "code", None)
        if code in LF_ANALYTICS_EXECUTION_FAILURE_CODES and code in LF_ANALYTICS_FAILURE_MESSAGES:
            message = LF_ANALYTICS_FAILURE_MESSAGES[code]
            status = 503
            if isinstance(exc, LfAnalyticsPeriodOutsideCoverageError):
                message = lf_period_coverage_message(exc.period_coverage)
                status = 422
            elif code in LF_RUNTIME_SCOPE_FAILURE_CODES or code in {
                "SALES_PROVIDER_ACCESS_DENIED",
                "SALES_PROVIDER_SCOPE_UNSUPPORTED",
            }:
                status = 403
            elif code.endswith("_TIMEOUT"):
                status = 504
            elif code in {
                "SALES_PROVIDER_DEFINITION_CHANGED",
                "SALES_PROVIDER_DATA_VERSION_UNAVAILABLE",
                "SALES_PROVIDER_MONTHS_UNAVAILABLE",
                "SALES_PROVIDER_SNAPSHOT_NOT_READY",
            }:
                status = 409
            elif code == "SALES_PROVIDER_PERIOD_OUTSIDE_COVERAGE":
                status = 422
            raise HTTPException(
                status,
                detail={
                    "code": code,
                    "message": f"{message}（请求编号 {request_id}）",
                    "request_id": request_id,
                },
            ) from None
        raise _error(exc) from None
    finally:
        try:
            audit(**audit_fields, stage="http", outcome=outcome)
        except Exception:
            raise HTTPException(503, detail="data_query_audit_unavailable") from None


@router.get(
    "/api/admin/data-query-rules",
    response_model=tuple[DataQueryRuleResponse, ...],
    dependencies=[Depends(rules_enabled)],
)
def manage_rules(
    actor: AuthorizationContext = Depends(read_actor), container: Container = Depends(get_container)
):
    try:
        return _rules(container).list_rules(actor=actor, management=True)
    except (PermissionError, KnowledgeBaseGovernanceError) as exc:
        raise _error(exc) from None


@router.patch(
    "/api/admin/data-query-rules/{rule_id}",
    response_model=DataQueryRuleResponse,
    dependencies=[Depends(rules_enabled)],
)
def change_rule(
    rule_id: str,
    request: SetDataQueryRuleStateRequest,
    actor: AuthorizationContext = Depends(manage_actor),
    container: Container = Depends(get_container),
):
    try:
        return _rules(container).set_state(actor=actor, rule_id=rule_id, **request.model_dump())
    except (PermissionError, KnowledgeBaseGovernanceError) as exc:
        raise _error(exc) from None


@router.get(
    "/api/admin/data-query-rules/{rule_id}/grants",
    response_model=tuple[DataQueryRuleGrantResponse, ...],
    dependencies=[Depends(rules_enabled)],
)
def rule_grants(
    rule_id: str,
    actor: AuthorizationContext = Depends(read_actor),
    container: Container = Depends(get_container),
):
    try:
        return tuple(
            DataQueryRuleGrantResponse.model_validate(item)
            for item in _rules(container).list_grants(actor=actor, rule_id=rule_id)
        )
    except (PermissionError, KnowledgeBaseGovernanceError) as exc:
        raise _error(exc) from None


@router.post(
    "/api/admin/data-query-rules/{rule_id}/grants",
    response_model=DataQueryRuleGrantResponse,
    dependencies=[Depends(rules_enabled)],
)
def grant_rule(
    rule_id: str,
    request: UpsertDataQueryRuleGrantRequest,
    actor: AuthorizationContext = Depends(manage_actor),
    container: Container = Depends(get_container),
):
    try:
        return DataQueryRuleGrantResponse.model_validate(
            _rules(container).upsert_grant(
                actor=actor,
                rule_id=rule_id,
                **request.model_dump(),
            )
        )
    except (PermissionError, KnowledgeBaseGovernanceError) as exc:
        raise _error(exc) from None


@router.patch(
    "/api/admin/data-query-rules/{rule_id}/grants/{grant_id}",
    response_model=DataQueryRuleGrantResponse,
    dependencies=[Depends(rules_enabled)],
)
def change_rule_grant(
    rule_id: str,
    grant_id: str,
    request: UpdateQueryGrantStatusRequest,
    actor: AuthorizationContext = Depends(manage_actor),
    container: Container = Depends(get_container),
):
    try:
        return DataQueryRuleGrantResponse.model_validate(
            _rules(container).set_grant_status(
                actor=actor,
                rule_id=rule_id,
                grant_id=grant_id,
                **request.model_dump(),
            )
        )
    except (PermissionError, KnowledgeBaseGovernanceError) as exc:
        raise _error(exc) from None
