"""Session-authenticated data queries and canonical per-rule administration."""

import logging
import re
import traceback
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException

from app.api.auth import (
    get_identity_service,
    require_authenticated,
    require_session_capability,
)
from app.application.container import Container, get_container
from app.application.controlled_data_query_service import require_query_definition
from app.application.effective_capability_service import AuthorizationContext
from app.application.identity_service import IdentityService
from app.core.flags import require_flag
from app.domain.identity.models import IdentityPrincipal
from app.domain.observability.sink import observation_scope, observe_stage
from app.domain.knowledge_base.access_grants import KnowledgeBaseGovernanceError
from app.domain.query_routing.scope_registry_provider import ScopeRegistryContext
from app.schemas.data_platform import (
    SalesDataQueryRequestV1,
    SalesDataQueryResponseV1,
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
