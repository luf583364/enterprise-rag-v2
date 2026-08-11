"""App wiring. Module-level `app` so both `python -m app.main` and
`uvicorn app.main:app` work (same convention as V1 main.py)."""

from __future__ import annotations

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app import __version__
from app.api.admin import router as admin_router
from app.api.chat import router as chat_router
from app.api.console import router as console_router
from app.api.documents import router as documents_router
from app.api.execution_evidence_comparison import (
    router as execution_evidence_comparison_router,
)
from app.api.analysis_shadow_comparison import (
    router as analysis_shadow_comparison_router,
)
from app.api.analysis_shadow_evaluation import (
    router as analysis_shadow_evaluation_router,
)
from app.api.health import router as health_router
from app.api.identity import admin_router as identity_admin_router
from app.api.identity import router as identity_router
from app.api.knowledge_bases import router as knowledge_bases_router
from app.api.mappings import router as mappings_router
from app.api.observability import router as observability_router
from app.api.operations import router as operations_router
from app.api.reports import router as reports_router
from app.api.sessions import router as sessions_router
from app.api.workspace_routing import router as workspace_routing_router
from app.core.config import get_settings
from app.core.logging import setup_logging


def create_app() -> FastAPI:
    setup_logging()
    settings = get_settings()
    app = FastAPI(title="enterprise-rag-v2", version=__version__)

    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origin_list,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    app.include_router(health_router)
    app.include_router(identity_router)
    app.include_router(identity_admin_router)
    app.include_router(chat_router)
    app.include_router(workspace_routing_router)
    app.include_router(sessions_router)
    app.include_router(knowledge_bases_router)
    app.include_router(documents_router)
    app.include_router(execution_evidence_comparison_router)
    app.include_router(analysis_shadow_comparison_router)
    app.include_router(analysis_shadow_evaluation_router)
    app.include_router(mappings_router)
    app.include_router(observability_router)
    app.include_router(operations_router)
    app.include_router(reports_router)
    app.include_router(admin_router)
    app.include_router(console_router)
    return app


app = create_app()


def main() -> None:
    import uvicorn

    settings = get_settings()
    uvicorn.run("app.main:app", host=settings.api_host, port=settings.api_port, reload=True)


if __name__ == "__main__":
    main()
