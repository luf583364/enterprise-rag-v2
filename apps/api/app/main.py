"""App wiring. Module-level `app` so both `python -m app.main` and
`uvicorn app.main:app` work (same convention as V1 main.py)."""

from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app import __version__
from app.api.admin import router as admin_router
from app.api.chat import router as chat_router
from app.api.chat_attachments import router as chat_attachments_router
from app.api.chat_attachment_assets import router as chat_attachment_assets_router
from app.api.console import router as console_router
from app.api.console import runtime_router as console_runtime_router
from app.api.documents import router as documents_router
from app.api.departments import router as departments_router
from app.api.effective_access_explain import router as effective_access_explain_router
from app.api.entity_registry import router as entity_registry_router
from app.api.health import router as health_router
from app.api.identity import admin_router as identity_admin_router
from app.api.identity import router as identity_router
from app.api.knowledge_bases import router as knowledge_bases_router
from app.api.knowledge_base_access import router as knowledge_base_access_router
from app.api.knowledge_base_releases import router as knowledge_base_releases_router
from app.api.mappings import router as mappings_router
from app.api.observability import router as observability_router
from app.api.operations import router as operations_router
from app.api.reports import router as reports_router
from app.api.report_notifications import router as report_notifications_router
from app.api.report_definitions import router as report_definitions_router
from app.api.report_schedules import router as report_schedules_router
from app.api.resource_authorization import router as resource_authorization_router
from app.api.authorization_reviews import router as authorization_reviews_router
from app.api.roles import router as roles_router
from app.api.sessions import router as sessions_router
from app.api.skill_catalog import router as skill_catalog_router
from app.api.workspace_routing import router as workspace_routing_router
from app.core.config import get_settings
from app.core.logging import setup_logging
from app.application.container import get_container


def create_app(*, start_background_workers: bool = False) -> FastAPI:
    setup_logging()
    settings = get_settings()

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        task = None
        worker = None
        if start_background_workers:
            container = get_container()
            worker = getattr(container, "report_schedule_worker", None)
            if worker is not None:
                task = asyncio.create_task(worker.run())
        try:
            yield
        finally:
            if worker is not None:
                await worker.stop()
            if task is not None:
                task.cancel()
                await asyncio.gather(task, return_exceptions=True)

    app = FastAPI(title="enterprise-rag-v2", version=__version__, lifespan=lifespan)
    # Resolve the feature-gated service only when an operations request arrives.
    # This keeps app import read-only and lets flag-off/missing dependencies fail closed.
    app.state.knowledge_base_operations_service = None
    app.state.knowledge_base_operations_service_provider = get_container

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
    app.include_router(roles_router)
    app.include_router(departments_router)
    app.include_router(chat_router)
    app.include_router(chat_attachments_router)
    app.include_router(chat_attachment_assets_router)
    app.include_router(workspace_routing_router)
    app.include_router(sessions_router)
    app.include_router(knowledge_bases_router)
    app.include_router(knowledge_base_access_router)
    app.include_router(resource_authorization_router)
    app.include_router(effective_access_explain_router)
    app.include_router(authorization_reviews_router)
    app.include_router(knowledge_base_releases_router)
    app.include_router(documents_router)
    app.include_router(entity_registry_router)
    app.include_router(mappings_router)
    app.include_router(observability_router)
    app.include_router(operations_router)
    app.include_router(reports_router)
    app.include_router(report_schedules_router)
    app.include_router(report_definitions_router)
    app.include_router(report_notifications_router)
    app.include_router(admin_router)
    app.include_router(console_router)
    app.include_router(console_runtime_router)
    app.include_router(skill_catalog_router)
    return app


app = create_app(start_background_workers=True)


def main() -> None:
    import uvicorn

    settings = get_settings()
    uvicorn.run("app.main:app", host=settings.api_host, port=settings.api_port, reload=True)


if __name__ == "__main__":
    main()
