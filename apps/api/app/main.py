"""App wiring. Module-level `app` so both `python -m app.main` and
`uvicorn app.main:app` work (same convention as V1 main.py)."""

from __future__ import annotations

import asyncio
import logging
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from pathlib import Path

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app import __version__
from app.api.admin import router as admin_router
from app.api.auth import validate_auth_configuration
from app.api.chat import router as chat_router
from app.api.chat_attachments import router as chat_attachments_router
from app.api.chat_attachment_originals import router as chat_attachment_originals_router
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
from app.api.model_access import router as model_access_router
from app.api.network_grants import router as network_grants_router
from app.api.observability import router as observability_router
from app.api.operations import router as operations_router
from app.api.reports import router as reports_router
from app.api.report_notifications import router as report_notifications_router
from app.api.notifications import router as notifications_router
from app.api.report_definitions import router as report_definitions_router
from app.api.report_schedules import router as report_schedules_router
from app.api.resource_authorization import router as resource_authorization_router
from app.api.database_access import router as database_access_router
from app.api.data_platform import router as data_platform_router
from app.api.data_service_hub import router as data_service_hub_router
from app.api.foreign_trade import router as foreign_trade_router
from app.api.authorization_reviews import router as authorization_reviews_router
from app.api.roles import router as roles_router
from app.api.sessions import router as sessions_router
from app.api.skill_catalog import router as skill_catalog_router
from app.api.skill_catalog import chat_router as chat_skill_shortcuts_router
from app.api.managed_skills import (
    router as managed_skills_router,
    chat_router as managed_skills_chat_router,
)
from app.api.bounded_agent import router as bounded_agent_router
from app.api.workspace_routing import router as workspace_routing_router
from app.core.config import get_settings
from app.core.logging import setup_logging
from app.application.bootstrap.container import get_container
from app.domain.retrieval.rerank import WarmableReranker


_logger = logging.getLogger(__name__)


async def _purge_pending_original_contexts(
    store, *, feedback_store=None, interval_seconds: int = 60
) -> None:
    """Bound encrypted continuation retention even when no new chat arrives."""

    while True:
        try:
            if store is not None:
                await asyncio.to_thread(
                    store.purge_expired_original_contexts, now=datetime.now(UTC)
                )
        except Exception:
            _logger.exception("pending original context purge failed")
        if feedback_store is not None:
            try:
                await asyncio.to_thread(
                    feedback_store.purge_expired_feedback, now=datetime.now(UTC)
                )
            except Exception:
                _logger.error("feedback retention purge failed")
        await asyncio.sleep(interval_seconds)


def create_app(*, start_background_workers: bool = False) -> FastAPI:
    setup_logging()
    settings = get_settings()
    validate_auth_configuration(settings)

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        container_provider = _app.dependency_overrides.get(get_container, get_container)
        container = container_provider()
        skill_runs = getattr(container, "managed_skill_run_service", None)
        office_runtime = getattr(
            getattr(container, "office_skill_chat", None), "agent_runtime", None
        )
        if skill_runs is not None:
            try:
                if office_runtime is not None:
                    await asyncio.to_thread(office_runtime.cleanup_derivatives)
                await skill_runs.recover_interrupted()
            except Exception as exc:
                container.office_skill_recovery_error = True
                container.office_skill_chat.enabled = lambda: False
                logging.getLogger(__name__).error(
                    "office recovery unavailable error_type=%s", type(exc).__name__
                )
        reranker = getattr(container, "live_reranker", None)
        if isinstance(reranker, WarmableReranker):
            await asyncio.to_thread(reranker.warmup)
        task = None
        worker = None
        purge_task = None
        if start_background_workers:
            worker = getattr(container, "report_schedule_worker", None)
            if worker is not None:
                task = asyncio.create_task(worker.run())
        store = getattr(container, "pending_route_store", None)
        if settings.flags.multi_goal_route_entry_v1 and store is None:
            raise RuntimeError("multi-goal pending context store unavailable")
        if store is None and getattr(container, "state_sessions", None) is not None:
            from app.infrastructure.persistence.sqlite_pending_route_store import (
                SqlitePendingRouteStore,
            )

            store = SqlitePendingRouteStore(container.state_sessions)
        # Turning off execution stops new work, not expiry cleanup of retained ciphertext.
        feedback_store = getattr(container, "badcase_store", None)
        if not callable(getattr(feedback_store, "purge_expired_feedback", None)):
            feedback_store = None
        if store is not None or feedback_store is not None:
            purge_task = asyncio.create_task(
                _purge_pending_original_contexts(store, feedback_store=feedback_store)
            )
        try:
            yield
        finally:
            try:
                if skill_runs is not None:
                    await skill_runs.shutdown()
            except Exception as exc:
                _logger.error("office shutdown unavailable error_type=%s", type(exc).__name__)
            finally:
                if office_runtime is not None:
                    try:
                        await asyncio.to_thread(office_runtime.cleanup_derivatives)
                    except Exception as exc:
                        _logger.error(
                            "office derivative cleanup unavailable error_type=%s",
                            type(exc).__name__,
                        )
            if worker is not None:
                await worker.stop()
            if task is not None:
                task.cancel()
                await asyncio.gather(task, return_exceptions=True)
            if purge_task is not None:
                purge_task.cancel()
                await asyncio.gather(purge_task, return_exceptions=True)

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
    app.include_router(bounded_agent_router)
    app.include_router(chat_attachments_router)
    app.include_router(chat_attachment_originals_router)
    app.include_router(chat_attachment_assets_router)
    app.include_router(workspace_routing_router)
    app.include_router(sessions_router)
    app.include_router(knowledge_bases_router)
    app.include_router(knowledge_base_access_router)
    app.include_router(resource_authorization_router)
    app.include_router(database_access_router)
    app.include_router(data_platform_router)
    app.include_router(data_service_hub_router)
    app.include_router(foreign_trade_router)
    app.include_router(effective_access_explain_router)
    app.include_router(authorization_reviews_router)
    app.include_router(knowledge_base_releases_router)
    app.include_router(documents_router)
    app.include_router(entity_registry_router)
    app.include_router(mappings_router)
    app.include_router(model_access_router)
    app.include_router(network_grants_router)
    app.include_router(observability_router)
    app.include_router(operations_router)
    app.include_router(reports_router)
    app.include_router(report_schedules_router)
    app.include_router(report_definitions_router)
    app.include_router(report_notifications_router)
    app.include_router(notifications_router)
    app.include_router(admin_router)
    app.include_router(console_router)
    app.include_router(console_runtime_router)
    app.include_router(skill_catalog_router)
    app.include_router(chat_skill_shortcuts_router)
    app.include_router(managed_skills_router)
    app.include_router(managed_skills_chat_router)
    return app


app = create_app(start_background_workers=True)


def main() -> None:
    import argparse

    import uvicorn

    parser = argparse.ArgumentParser()
    parser.add_argument("--no-reload", action="store_true", help="Run a stable desktop API process")
    args = parser.parse_args()
    settings = get_settings()
    env_file = Path(__file__).resolve().parents[3] / ".env"
    uvicorn.run(
        "app.main:app",
        host=settings.api_host,
        port=settings.api_port,
        reload=not args.no_reload,
        env_file=str(env_file) if env_file.exists() else None,
    )


if __name__ == "__main__":
    main()
