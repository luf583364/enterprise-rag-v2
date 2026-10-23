"""Authenticated managed Skills control plane; execution stays in the main chain."""

from __future__ import annotations

import anyio
from typing import Literal
from fastapi import APIRouter, Depends, File, HTTPException, Query, Request, Response, UploadFile
from urllib.parse import quote

from app.api.auth import get_authorization_context, optional_principal, require_session_capability
from app.domain.identity.models import IdentityPrincipal
from app.core.config import Settings, get_settings
from app.application.network_policy_service import NetworkPolicyError
from app.application.container import Container, get_container
from app.application.effective_capability_service import AuthorizationContext
from app.application.managed_skill_catalog_service import ManagedSkillCatalogService
from app.application.managed_skill_import import import_github_skill, inspect_zip_skill
from app.domain.skill_runtime.ingress import MAX_PACKAGE_BYTES
from app.domain.skill_runtime.managed import (
    ManagedSkillError,
    ManagedSkillRunV1,
    ManagedSkillV1,
    ManagedSkillVersionStateV1,
    ManagedSkillVersionV1,
)
from app.schemas.managed_skills import (
    AvailableManagedSkillRead,
    AvailableManagedSkillsRead,
    BindSkillAdapterRequest,
    CheckSkillRequest,
    ImportGithubSkillRequest,
    ManagedSkillRead,
    ManagedSkillRunsRead,
    ManagedSkillsRead,
    ManagedSkillVersionRead,
    PublishSkillRequest,
    RegisterOfficialSkillRequest,
    ReplaceSkillGrantsRequest,
    SkillRevisionRequest,
    SkillTrialRequest,
)

router = APIRouter(prefix="/api/admin/managed-skills", tags=["managed-skills"])
chat_router = APIRouter(prefix="/api/chat/managed-skills", tags=["managed-skills"])
_read = require_session_capability("system.runtime.read")
_write = require_session_capability("system.platform.manage")
_grant = require_session_capability("authorization.grant.manage")


def get_managed_skill_service(
    container: Container = Depends(get_container),
) -> ManagedSkillCatalogService:
    service = getattr(container, "managed_skill_catalog_service", None)
    if service is None:
        raise HTTPException(404, detail={"code": "managed_skills_disabled"})
    return service


def _read_model(value) -> ManagedSkillRead:
    skill, versions, grants = value
    return ManagedSkillRead(
        skill=skill,
        versions=tuple(
            ManagedSkillVersionRead(version=version, state=state) for version, state in versions
        ),
        grants=grants,
    )


def _call(action):
    try:
        return action()
    except ManagedSkillError as exc:
        raise HTTPException(exc.status_code, detail={"code": exc.code}) from exc


@router.get("", response_model=ManagedSkillsRead, dependencies=[Depends(_read)])
def list_skills(
    response: Response,
    actor: AuthorizationContext = Depends(get_authorization_context),
    service: ManagedSkillCatalogService = Depends(get_managed_skill_service),
):
    response.headers["Cache-Control"] = "no-store"
    return _call(
        lambda: ManagedSkillsRead(
            entries=tuple(_read_model(value) for value in service.list_admin(actor))
        )
    )


@router.get("/runs", response_model=ManagedSkillRunsRead, dependencies=[Depends(_read)])
def list_skill_runs(
    skill_id: str | None = Query(default=None, alias="skillId"),
    actor: AuthorizationContext = Depends(get_authorization_context),
    service: ManagedSkillCatalogService = Depends(get_managed_skill_service),
):
    return _call(lambda: ManagedSkillRunsRead(entries=service.admin_runs(actor, skill_id=skill_id)))


@router.post(
    "/register-official", response_model=ManagedSkillVersionV1, dependencies=[Depends(_write)]
)
def register_official(
    request: RegisterOfficialSkillRequest,
    actor: AuthorizationContext = Depends(get_authorization_context),
    service: ManagedSkillCatalogService = Depends(get_managed_skill_service),
):
    return _call(lambda: service.register_official(actor, request.kind))


@router.post("/import-zip", response_model=ManagedSkillVersionV1, dependencies=[Depends(_write)])
async def import_zip(
    file: UploadFile = File(...),
    actor: AuthorizationContext = Depends(get_authorization_context),
    service: ManagedSkillCatalogService = Depends(get_managed_skill_service),
):
    _call(lambda: service._actor(actor, "system.platform.manage"))
    data = await file.read(MAX_PACKAGE_BYTES + 1)
    try:
        package = await anyio.to_thread.run_sync(lambda: inspect_zip_skill(data))
        return service.import_package(actor, package, origin="zip")
    except ManagedSkillError as exc:
        raise HTTPException(exc.status_code, detail={"code": exc.code}) from exc


@router.post("/import-github", response_model=ManagedSkillVersionV1, dependencies=[Depends(_write)])
async def import_github(
    request: ImportGithubSkillRequest,
    actor: AuthorizationContext = Depends(get_authorization_context),
    service: ManagedSkillCatalogService = Depends(get_managed_skill_service),
):
    _call(lambda: service._actor(actor, "system.platform.manage"))
    try:
        package = await import_github_skill(
            request.repository,
            request.ref,
            request.directory,
            authorize=lambda: service._actor(actor, "system.platform.manage"),
        )
        return service.import_package(
            actor, package, origin="github", source_directory=request.directory
        )
    except ManagedSkillError as exc:
        raise HTTPException(exc.status_code, detail={"code": exc.code}) from exc


@router.post("/bind-adapter", response_model=ManagedSkillVersionV1, dependencies=[Depends(_write)])
def bind_adapter(
    request: BindSkillAdapterRequest,
    actor: AuthorizationContext = Depends(get_authorization_context),
    service: ManagedSkillCatalogService = Depends(get_managed_skill_service),
):
    return _call(lambda: service.bind_adapter(actor, request.skill_pin, request.kind))


@router.post("/check", response_model=ManagedSkillVersionStateV1, dependencies=[Depends(_write)])
def check_skill(
    request: CheckSkillRequest,
    actor: AuthorizationContext = Depends(get_authorization_context),
    service: ManagedSkillCatalogService = Depends(get_managed_skill_service),
):
    return _call(
        lambda: service.check(actor, request.skill_pin, expected_revision=request.expected_revision)
    )


@router.post("/publish", response_model=ManagedSkillV1, dependencies=[Depends(_write)])
def publish_skill(
    request: PublishSkillRequest,
    actor: AuthorizationContext = Depends(get_authorization_context),
    service: ManagedSkillCatalogService = Depends(get_managed_skill_service),
):
    return _call(
        lambda: service.publish(
            actor,
            request.skill_pin,
            expected_revision=request.expected_revision,
            expected_state_revision=request.expected_state_revision,
        )
    )


@router.post("/trial", response_model=ManagedSkillRunV1, dependencies=[Depends(_write)])
async def trial_skill(
    request: SkillTrialRequest,
    http_request: Request,
    actor: AuthorizationContext = Depends(get_authorization_context),
    service: ManagedSkillCatalogService = Depends(get_managed_skill_service),
    principal: IdentityPrincipal | None = Depends(optional_principal),
    container: Container = Depends(get_container),
    settings: Settings = Depends(get_settings),
):
    from app.api.office_trial_runtime import prepare_office_trial_context

    def request_context(chat_request):
        return prepare_office_trial_context(
            chat_request, http_request=http_request, settings=settings, container=container,
            principal=principal, actor=actor, idempotency_key=request.idempotency_key,
        )

    try:
        return await service.trial(
            actor, request.skill_pin,
            {**request.model_dump(exclude={"skill_pin"}), "_request_context": request_context},
        )
    except ManagedSkillError as exc:
        raise HTTPException(exc.status_code, detail={"code": exc.code}) from exc
    except NetworkPolicyError as exc:
        raise HTTPException(exc.status, detail={"code": exc.code}) from exc


@router.get("/{skill_id}", response_model=ManagedSkillRead, dependencies=[Depends(_read)])
def skill_detail(
    skill_id: str,
    actor: AuthorizationContext = Depends(get_authorization_context),
    service: ManagedSkillCatalogService = Depends(get_managed_skill_service),
):
    return _call(lambda: _read_model(service.detail(actor, skill_id)))


@router.post("/{skill_id}/disable", response_model=ManagedSkillV1, dependencies=[Depends(_write)])
def disable_skill(
    skill_id: str,
    request: SkillRevisionRequest,
    actor: AuthorizationContext = Depends(get_authorization_context),
    service: ManagedSkillCatalogService = Depends(get_managed_skill_service),
):
    return _call(
        lambda: service.disable(actor, skill_id, expected_revision=request.expected_revision)
    )


@router.put("/{skill_id}/grants", response_model=ManagedSkillV1, dependencies=[Depends(_grant)])
def update_skill_grants(
    skill_id: str,
    request: ReplaceSkillGrantsRequest,
    actor: AuthorizationContext = Depends(get_authorization_context),
    service: ManagedSkillCatalogService = Depends(get_managed_skill_service),
):
    return _call(
        lambda: service.replace_grants(
            actor,
            skill_id,
            tuple(item.model_dump() for item in request.subjects),
            expected_revision=request.expected_revision,
        )
    )


@chat_router.get("", response_model=AvailableManagedSkillsRead)
def available_skills(
    response: Response,
    actor: AuthorizationContext = Depends(get_authorization_context),
    service: ManagedSkillCatalogService = Depends(get_managed_skill_service),
):
    response.headers["Cache-Control"] = "no-store"
    return _call(
        lambda: AvailableManagedSkillsRead(
            entries=tuple(
                AvailableManagedSkillRead(
                    skill_pin=version.skill_pin,
                    display_name=version.display_name,
                    safe_description=version.description,
                    adapter_kind=version.adapter_kind,
                    available=not reasons,
                    reason_codes=reasons,
                )
                for version, reasons in service.available(actor)
            )
        )
    )


@chat_router.get("/runs/{run_id}", response_model=ManagedSkillRunV1)
def owned_run(
    run_id: str,
    session_id: str = Query(alias="sessionId", min_length=1, max_length=128),
    actor: AuthorizationContext = Depends(get_authorization_context),
    service: ManagedSkillCatalogService = Depends(get_managed_skill_service),
):
    return _call(lambda: service.owned_run(actor, run_id, session_id=session_id))


@chat_router.post("/runs/{run_id}/cancel", response_model=ManagedSkillRunV1)
async def cancel_run(
    run_id: str,
    session_id: str = Query(alias="sessionId", min_length=1, max_length=128),
    actor: AuthorizationContext = Depends(get_authorization_context),
    service: ManagedSkillCatalogService = Depends(get_managed_skill_service),
):
    try:
        return await service.cancel_owned(actor, run_id, session_id=session_id)
    except ManagedSkillError as exc:
        raise HTTPException(exc.status_code, detail={"code": exc.code}) from exc


@chat_router.get("/runs/{run_id}/artifacts/{artifact_id}")
async def download_skill_artifact(
    run_id: str, artifact_id: str,
    session_id: str = Query(alias="sessionId", min_length=1, max_length=128),
    actor: AuthorizationContext = Depends(get_authorization_context),
    container: Container = Depends(get_container),
    output: Literal["original", "pdf", "png"] = "original",
):
    service = getattr(container, "managed_skill_run_service", None)
    if service is None:
        raise HTTPException(404, detail={"code": "skill_execution_unavailable"})
    missing_fonts = ()
    if output == "original":
        artifact, data = _call(lambda: service.download(actor, run_id, session_id, artifact_id))
        filename, media_type = artifact.filename, artifact.media_type
    else:
        from app.application.office_skill_delivery import derive_office_artifact
        from app.infrastructure.office_document_executor import OfficeDocumentError
        from app.application.office_skill_primary import OfficeSkillError
        try:
            artifact = await derive_office_artifact(container.office_skill_chat, actor,
                run_id, session_id, artifact_id, output)
        except (ManagedSkillError, OfficeDocumentError, OfficeSkillError) as exc:
            raise HTTPException(getattr(exc, "status_code", 409), detail={"code": exc.code}) from exc
        filename, media_type, data = artifact.name, artifact.media_type, artifact.data
        missing_fonts = artifact.missing_fonts
    return Response(content=data, media_type=media_type,
        headers={"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff",
                 "X-Office-Missing-Fonts": quote(", ".join(missing_fonts)),
                 "Content-Disposition": f"attachment; filename*=UTF-8''{quote(filename)}"})
