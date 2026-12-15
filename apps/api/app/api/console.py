"""Console data endpoints (/api/admin/...) — P0/P3/P4 skeletons.

Contract owner: Claude (docs/decisions/p0_p4_alignment_plan.md).
Implementation: Codex, phase by phase. Every endpoint below currently
returns 501 with a `phase` marker; the gate tests in tests/test_gate_p*.py
pin this contract and are flipped from "expect 501" to real assertions as
each phase lands. Response models are already declared — filling a body
that doesn't match the schema fails loudly, which is the point.

Gating mirrors api/admin.py: FF_V2_UI + X-API-Key. The frontend console
client (apps/web/src/modules/console/api/) already calls every path here
when VITE_AI_CONSOLE_MOCK=false.
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Response, Request

from app.api.auth import get_identity_service, require_admin, require_api_key, require_capability
from app.api.auth import optional_authorization_context_or_api_key, require_trusted_origin
from app.application.access.effective_capability_service import AuthorizationContext
from app.application.observability.operation_snapshot_service import OperationSnapshotNotFound
from app.domain.observability.operation_diagnostic_export import OperationDiagnosticExportV1
from app.application.data_services import governance_service
from app.application.observability import release_service
from app.application.bootstrap.container import Container, get_container
from app.application.access.identity_service import IdentityService
from app.application.knowledge_base.knowledge_base_runtime_service import (
    KnowledgeBaseRuntimeService,
)
from app.application.observability.overview_service import OverviewService
from app.core.app_config import AppConfig, get_app_config
from app.core.config import Settings, get_settings
from app.core.flags import require_flag
from app.domain.identity.models import IdentityPrincipal
from app.schemas.console import (
    PoliciesPayload,
    DatasetInfo,
    DatasourceInfo,
    ExportRequest,
    KnowledgeBaseRuntimeSnapshot,
    OverviewPayload,
    QueryCatalogEntry,
    ReleaseInfo,
)

router = APIRouter(
    prefix="/api/admin",
    tags=["console"],
    dependencies=[Depends(require_flag("ui")), Depends(require_api_key)],
)

# The knowledge-runtime view is an interactive governance surface.  It keeps
# the legacy deployment-key compatibility seam through require_capability,
# while session users are authorized by the formal runtime-read capability.
runtime_router = APIRouter(
    prefix="/api/admin",
    tags=["console"],
    dependencies=[Depends(require_flag("ui"))],
)
require_knowledge_runtime_actor = require_capability("system.runtime.read")


def _not_implemented(phase: str) -> HTTPException:
    return HTTPException(
        status_code=501,
        detail={
            "code": "not_implemented",
            "phase": phase,
            "message": f"{phase} pending (plan doc)",
        },
    )


# --- P0-3 ---------------------------------------------------------------------


@router.get("/overview", response_model=OverviewPayload)
def overview(
    container: Container = Depends(get_container),
    settings: Settings = Depends(get_settings),
) -> OverviewPayload:
    """Aggregate the workbench landing page from real data:
    - metrics/trend/route_share: derived from observability sink queries
      (application/observability/overview_service.py owns the aggregation rules);
    - anomalies: refused or slow (>2s) recent queries;
    - pending_bad_cases: badcase_store.list(status="pending");
    - kb_health: kb_registry.list() + per-KB file/vector counts."""
    return OverviewService(
        container.observability_sink,
        container.badcase_store,
        container.kb_registry,
        container.jobs,
        container.vector_store,
        kb_runtime_service=KnowledgeBaseRuntimeService(
            kb_registry=container.kb_registry,
            job_store=container.jobs,
            vector_store=container.vector_store,
            index_registry=container.index_registry,
            default_collection=container.collection,
            persistence_backend=settings.persistence_backend,
            embedding_model=settings.embedding_zhipu_model,
            embedding_fingerprint=container.embedding_fingerprint,
        ),
    ).build()


@runtime_router.get(
    "/knowledge-bases/runtime",
    response_model=KnowledgeBaseRuntimeSnapshot,
    dependencies=[
        Depends(require_flag("kb_runtime_console")),
        Depends(require_knowledge_runtime_actor),
    ],
)
def knowledge_base_runtime(
    container: Container = Depends(get_container),
    settings: Settings = Depends(get_settings),
) -> KnowledgeBaseRuntimeSnapshot:
    """One backend-owned snapshot; the frontend must not re-derive health."""

    return KnowledgeBaseRuntimeService(
        kb_registry=container.kb_registry,
        job_store=container.jobs,
        vector_store=container.vector_store,
        index_registry=container.index_registry,
        default_collection=container.collection,
        persistence_backend=settings.persistence_backend,
        embedding_model=settings.embedding_zhipu_model,
        embedding_fingerprint=container.embedding_fingerprint,
    ).build()


# --- P3-3 ---------------------------------------------------------------------


@router.get("/releases", response_model=list[ReleaseInfo])
def list_releases(settings: Settings = Depends(get_settings)) -> list[ReleaseInfo]:
    """Read-only light-snapshot Release list (owner-ratified model). Creation
    is NOT exposed over HTTP in P3 — snapshots come from scripts/release/
    snapshot.py; this only reads and hash-verifies its output."""
    return release_service.list_releases(settings.release_manifest_dir)


@router.get("/datasets", response_model=list[DatasetInfo])
def list_datasets() -> list[DatasetInfo]:
    return []


# --- P4 -----------------------------------------------------------------------


@router.get("/query-catalog", response_model=list[QueryCatalogEntry])
def query_catalog(container: Container = Depends(get_container)) -> list[QueryCatalogEntry]:
    """Read-only projection of container.query_catalog — no mutation endpoint;
    catalog changes stay config-reviewed (iron law #3 territory)."""
    return governance_service.query_catalog_entries(container.query_catalog)


@router.get("/policies", response_model=PoliciesPayload)
def policies(
    container: Container = Depends(get_container),
    app_config: AppConfig = Depends(get_app_config),
    identity_service: IdentityService = Depends(get_identity_service),
    principal: IdentityPrincipal = Depends(require_admin),
) -> PoliciesPayload:
    """Read-only projection of the enforced governance policies. Admin-only:
    it enumerates row-filter expressions and restricted field names, which is
    exactly the map an attacker would want. No mutation endpoint — catalog
    changes stay config-reviewed."""

    return governance_service.policies_payload(
        container.query_catalog,
        app_config,
        users=identity_service.list_users(actor=principal),
        audit_records=_read_audit(container),
    )


def _read_audit(container: Container) -> list[Any]:
    reader = getattr(container.observability_sink, "read_audit", None)
    if not callable(reader):
        return []
    try:
        return list(reader(limit=2000))
    except Exception:  # pragma: no cover - sink-dependent
        return []


@router.get("/datasources", response_model=list[DatasourceInfo])
def datasources(app_config: AppConfig = Depends(get_app_config)) -> list[DatasourceInfo]:
    """From app_config governed-query datasources. Hosts masked, no secrets."""
    return governance_service.datasource_infos(app_config)


@router.post("/exports")
def export_data(
    req: ExportRequest,
    request: Request,
    container: Container = Depends(get_container),
    settings: Settings = Depends(get_settings),
    actor: AuthorizationContext | None = Depends(optional_authorization_context_or_api_key),
    identity: IdentityService = Depends(get_identity_service),
) -> Response:
    """Bundle badcases/queries/audit into a downloadable artifact. Sanitized:
    answer previews only, no raw slot values (same rules as the JSONL sink) —
    inherited for free since the export sources are already-sanitized records
    (application/data_services/governance_service.py)."""
    if req.kind == "operation_snapshot":
        if not settings.flags.operation_snapshot_export_v1:
            raise HTTPException(503, detail={"code": "diagnostic_export_disabled"})
        if (
            actor is None
            or actor.credential_kind != "auth_session"
            or not actor.has_capability("system.audit.read")
        ):
            raise HTTPException(403, detail={"code": "diagnostic_export_forbidden"})
        require_trusted_origin(request, settings)
        try:
            snapshot = container.operation_snapshot_service.detail(req.request_id)
            content = OperationDiagnosticExportV1.from_snapshot(snapshot).model_dump_json()
            # IdentityService's convenience logger swallows failures; the durable store must not.
            identity.store.record_activity(
                user_id=actor.actor_id,
                username=actor.actor_username,
                actor_user_id=actor.actor_id,
                action="diagnostic_export",
                module="observability",
                outcome="ok",
                metadata={
                    "request_id": req.request_id,
                    "schema_version": "operation-diagnostic-export.v1",
                },
            )
        except OperationSnapshotNotFound:
            raise HTTPException(404, detail={"code": "diagnostic_export_not_found"}) from None
        except Exception:
            raise HTTPException(503, detail={"code": "diagnostic_export_unavailable"}) from None
        return Response(
            content=content,
            media_type="application/json",
            headers={
                "Content-Disposition": 'attachment; filename="operation-diagnostic.json"',
                "Cache-Control": "no-store",
                "Vary": "Cookie",
            },
        )
    content, media_type, filename = governance_service.build_export(
        req, badcase_store=container.badcase_store, observability_sink=container.observability_sink
    )
    return Response(
        content=content,
        media_type=media_type,
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )
