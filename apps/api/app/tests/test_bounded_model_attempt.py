from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from threading import Event

import pytest

from app.application.orchestration.bounded_agent_progress import publish_progress
from app.infrastructure.storage.bounded_agent_runs import AgentRunStore
from app.schemas.chat import ChatRequest


@pytest.fixture
def bound(tmp_path):
    store = AgentRunStore(tmp_path / "runs")
    state, _ = store.bind(
        "owner",
        ChatRequest(
            message="synthetic request",
            session_id="session",
            client_correlation_id="attempt-test",
            expected_session_revision=0,
        ),
        300,
    )
    return store, state["run_id"]


def operation(identity, status="running"):
    return {
        "operation_id": "op-" + identity * 16,
        "kind": "analyze",
        "label": "模型调用",
        "status": status,
        "started_at": datetime.now(UTC).isoformat(),
    }


def test_default_model_reservation_remains_compatible_and_persists(bound):
    store, run_id = bound
    assert store.reserve_model(run_id) is None
    assert store.reserve_model(run_id, expected_attempt=None) is None
    restarted = AgentRunStore(store.root)
    assert restarted.read(run_id)["model_calls"] == 2
    store.update(run_id, attempt=1, status="recovering")
    assert restarted.reserve_model(run_id) is None
    assert store.read(run_id)["model_calls"] == 3


@pytest.mark.parametrize("expected_attempt", [0, 2])
def test_noncurrent_model_attempt_cannot_reserve_or_change_state(bound, expected_attempt):
    store, run_id = bound
    store.reserve_model(run_id, expected_attempt=0)
    store.update(run_id, attempt=1, status="recovering")
    before = store.read(run_id)
    with pytest.raises(RuntimeError, match="^AGENT_ATTEMPT_CHANGED$"):
        store.reserve_model(run_id, expected_attempt=expected_attempt)
    assert store.read(run_id) == before
    assert store.reserve_model(run_id, expected_attempt=1) is None
    assert store.read(run_id)["model_calls"] == before["model_calls"] + 1


@pytest.mark.parametrize("expected_attempt", [None, 0])
def test_model_reservation_keeps_cancellation_guard(bound, expected_attempt):
    store, run_id = bound
    store.update(run_id, status="cancelled")
    before = store.read(run_id)
    with pytest.raises(RuntimeError, match="^AGENT_CANCELLED$"):
        store.reserve_model(run_id, expected_attempt=expected_attempt)
    assert store.read(run_id) == before


def test_stale_progress_before_any_snapshot_is_ignored(bound):
    store, run_id = bound
    store.update(run_id, attempt=1, status="recovering")
    before = store.read(run_id)
    assert (
        publish_progress(
            store,
            run_id,
            "old-request",
            "analysis",
            operation=operation("a"),
            expected_attempt=0,
        )
        is None
    )
    after = store.read(run_id)
    assert "execution_progress" not in after and "progress_attempt" not in after
    assert "progress_operation_ids" not in after
    assert after["events"] == before["events"]


def test_late_old_operation_cannot_change_new_attempt_progress_or_events(bound):
    store, run_id = bound
    publish_progress(
        store,
        run_id,
        "old-request",
        "analysis",
        operation=operation("a"),
        expected_attempt=0,
    )
    store.update(run_id, attempt=1, status="recovering")
    current = publish_progress(
        store,
        run_id,
        "new-request",
        "analysis",
        operation=operation("b"),
        expected_attempt=1,
    )
    before = store.read(run_id)
    assert (
        publish_progress(
            store,
            run_id,
            "old-request",
            "analysis",
            operation=operation("a", "completed"),
            expected_attempt=0,
        )
        is None
    )
    after = store.read(run_id)
    for key in ("execution_progress", "events", "progress_attempt", "progress_operation_ids"):
        assert after[key] == before[key]
    assert current.progress.request_id == "new-request"
    assert current.progress.operations[-1].status == "running"


@pytest.mark.parametrize("expected_attempt", [None, 0])
def test_cancelled_terminal_progress_rejects_late_operation_without_new_event(
    bound, expected_attempt
):
    store, run_id = bound
    publish_progress(
        store,
        run_id,
        "request",
        "analysis",
        operation=operation("a"),
        expected_attempt=expected_attempt,
    )
    store.update(run_id, status="cancelled")
    terminal = publish_progress(
        store,
        run_id,
        "request",
        "execution",
        "cancelled",
        expected_attempt=expected_attempt,
    )
    before = store.read(run_id)
    assert (
        publish_progress(
            store,
            run_id,
            "request",
            "analysis",
            operation=operation("a", "completed"),
            expected_attempt=expected_attempt,
        )
        == terminal
    )
    after = store.read(run_id)
    assert after["events"] == before["events"]
    assert after["execution_progress"] == before["execution_progress"]
    assert after["execution_progress"]["status"] == "cancelled"
    assert after["execution_progress"]["operations"][0]["status"] == "cancelled"


def test_real_old_worker_callback_cannot_publish_into_resumed_attempt(bound):
    store, run_id = bound
    waiting, release = Event(), Event()

    def old_worker():
        store.reserve_model(run_id, expected_attempt=0)
        waiting.set()
        if not release.wait(timeout=5):
            raise TimeoutError("old callback was not released")
        result = publish_progress(
            store,
            run_id,
            "old-request",
            "analysis",
            operation=operation("a", "completed"),
            expected_attempt=0,
        )
        with pytest.raises(RuntimeError, match="^AGENT_ATTEMPT_CHANGED$"):
            store.reserve_model(run_id, expected_attempt=0)
        return result

    with ThreadPoolExecutor(max_workers=1) as workers:
        pending = workers.submit(old_worker)
        try:
            assert waiting.wait(timeout=5)
            store.update(run_id, attempt=1, status="recovering")
            store.reserve_model(run_id, expected_attempt=1)
            publish_progress(
                store,
                run_id,
                "new-request",
                "analysis",
                operation=operation("b"),
                expected_attempt=1,
            )
            before = store.read(run_id)
        finally:
            release.set()
        assert pending.result(timeout=5) is None
    after = store.read(run_id)
    assert after["model_calls"] == before["model_calls"] == 2
    assert after["events"] == before["events"]
    assert after["execution_progress"] == before["execution_progress"]
    assert after["execution_progress"]["operations"][-1]["operation_id"] == "op-" + "b" * 16
