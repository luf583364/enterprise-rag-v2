"""The opt-in continuation record has a bounded physical-retention worker."""

from __future__ import annotations

import asyncio
from types import SimpleNamespace

import pytest

from app.core.config import FeatureFlags
from app.main import _purge_pending_original_contexts


def test_purge_worker_calls_store_with_aware_time_and_stops() -> None:
    async def run() -> None:
        loop = asyncio.get_running_loop()
        called = asyncio.Event()
        seen = []

        class _Store:
            def purge_expired_original_contexts(self, *, now):
                seen.append(now)
                loop.call_soon_threadsafe(called.set)
                return 0

        task = asyncio.create_task(_purge_pending_original_contexts(_Store(), interval_seconds=60))
        await asyncio.wait_for(called.wait(), timeout=5)
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)
        assert len(seen) == 1
        assert seen[0].utcoffset() is not None

    asyncio.run(run())


@pytest.mark.parametrize("pending_enabled", [True, False])
def test_disabling_entry_and_pending_does_not_stop_retention_cleanup(monkeypatch, pending_enabled):
    import app.main as main
    import app.infrastructure.persistence.sqlite_pending_route_store as persistence

    async def run():
        called = asyncio.Event()
        stopped = asyncio.Event()
        store = object()

        async def purge(value, *, feedback_store=None):
            assert value is store
            assert feedback_store is None
            called.set()
            try:
                await asyncio.Event().wait()
            finally:
                stopped.set()

        monkeypatch.setattr(
            main,
            "get_settings",
            lambda: SimpleNamespace(
                app_env="test",
                flags=FeatureFlags(
                    _env_file=None, multi_goal_route_entry_v1=False, observability=False
                ),
                cors_origin_list=[],
            ),
        )
        monkeypatch.setattr(main, "_purge_pending_original_contexts", purge)
        monkeypatch.setattr(persistence, "SqlitePendingRouteStore", lambda _sessions: store)
        app = main.create_app()
        app.dependency_overrides[main.get_container] = lambda: SimpleNamespace(
            pending_route_store=store if pending_enabled else None,
            state_sessions=object(),
        )
        async with app.router.lifespan_context(app):
            await asyncio.wait_for(called.wait(), timeout=5)
        assert stopped.is_set()

    asyncio.run(run())
