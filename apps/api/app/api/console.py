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

from fastapi import APIRouter, Depends, HTTPException

from app.api.auth import require_api_key
from app.application.container import Container, get_container
from app.application.overview_service import OverviewService
from app.core.flags import require_flag
from app.schemas.console import (
    DatasetInfo,
    DatasourceInfo,
    ExportRequest,
    ModelExperimentRunRequest,
    ModelExperimentsPayload,
    OverviewPayload,
    QueryCatalogEntry,
    ReleaseInfo,
    RetrievalAnalysisPayload,
    RetrievalFilters,
)

router = APIRouter(
    prefix="/api/admin",
    tags=["console"],
    dependencies=[Depends(require_flag("ui")), Depends(require_api_key)],
)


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
def overview(container: Container = Depends(get_container)) -> OverviewPayload:
    """Aggregate the workbench landing page from real data:
    - metrics/trend/route_share: derived from observability sink queries
      (application/overview_service.py owns the aggregation rules);
    - anomalies: refused or slow (>2s) recent queries;
    - pending_bad_cases: badcase_store.list(status="pending");
    - kb_health: kb_registry.list() + per-KB file/vector counts."""
    return OverviewService(
        container.observability_sink,
        container.badcase_store,
        container.kb_registry,
        container.jobs,
        container.vector_store,
    ).build()


# --- P3-1 ---------------------------------------------------------------------


@router.get("/model-experiments", response_model=ModelExperimentsPayload)
def model_experiments(container: Container = Depends(get_container)) -> ModelExperimentsPayload:
    raise _not_implemented("P3-1")


@router.post("/model-experiments/run", response_model=ModelExperimentsPayload)
def run_model_experiment(
    req: ModelExperimentRunRequest, container: Container = Depends(get_container)
) -> ModelExperimentsPayload:
    """Run candidates against a frozen dataset + config. MUST NOT mutate any
    live path (iron law #5: offline flywheel never touches serving)."""
    raise _not_implemented("P3-1")


# --- P3-2 ---------------------------------------------------------------------


@router.get("/retrieval-analysis", response_model=RetrievalAnalysisPayload)
def retrieval_analysis(container: Container = Depends(get_container)) -> RetrievalAnalysisPayload:
    raise _not_implemented("P3-2")


@router.post("/retrieval-analysis/generate", response_model=RetrievalAnalysisPayload)
def generate_retrieval_analysis(
    filters: RetrievalFilters, container: Container = Depends(get_container)
) -> RetrievalAnalysisPayload:
    raise _not_implemented("P3-2")


# --- P3-3 ---------------------------------------------------------------------


@router.get("/releases", response_model=list[ReleaseInfo])
def list_releases(container: Container = Depends(get_container)) -> list[ReleaseInfo]:
    """Read-only light-snapshot Release list (owner-ratified model). Creation
    is NOT exposed over HTTP in P3 — snapshots come from the release script."""
    raise _not_implemented("P3-3")


@router.get("/datasets", response_model=list[DatasetInfo])
def list_datasets(container: Container = Depends(get_container)) -> list[DatasetInfo]:
    raise _not_implemented("P3-3")


# --- P4 -----------------------------------------------------------------------


@router.get("/query-catalog", response_model=list[QueryCatalogEntry])
def query_catalog(container: Container = Depends(get_container)) -> list[QueryCatalogEntry]:
    """Read-only projection of container.query_catalog — no mutation endpoint;
    catalog changes stay config-reviewed (iron law #3 territory)."""
    raise _not_implemented("P4-1")


@router.get("/datasources", response_model=list[DatasourceInfo])
def datasources(container: Container = Depends(get_container)) -> list[DatasourceInfo]:
    """From app_config governed-query datasources. Hosts masked, no secrets."""
    raise _not_implemented("P4-1")


@router.post("/exports")
def export_data(req: ExportRequest, container: Container = Depends(get_container)) -> dict:
    """Bundle badcases/queries/audit into a downloadable artifact. Sanitized:
    answer previews only, no raw slot values (same rules as the JSONL sink)."""
    raise _not_implemented("P4-2")
