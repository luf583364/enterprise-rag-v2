from datetime import UTC, datetime

import pytest

from app.application.orchestration.bounded_agent_progress import publish_progress
from app.domain.agent_run.task_progress_v2 import ExecutionTaskProgressV2
from app.tests.test_bounded_chat_agent import request, run_agent, setup


@pytest.fixture
def anyio_backend():
    return "asyncio"


def operation(index, status="completed"):
    return dict(
        operation_id=f"op-{index:016x}",
        kind="read",
        label=f"读取第 {index} 段",
        status=status,
        started_at=datetime.now(UTC).isoformat(),
    )


def test_window_retains_active_operations_and_full_journal_without_execution_limit(tmp_path):
    store, run = setup(tmp_path)
    active = operation(0, "running")
    publish_progress(store, run, "request", "execution", operation=active)
    for index in range(1, 141):
        event = publish_progress(store, run, "request", "execution", operation=operation(index))
        assert len(event.progress.operations) <= 128
    assert event.progress.omitted_operation_count == 13
    assert event.progress.operations[0].operation_id == active["operation_id"]
    assert event.progress.operations[0].status == "running"
    assert [item.ordinal for item in event.progress.operations] == list(range(1, 129))
    state = store.read(run)
    recorded = {
        item["operation_id"]
        for event in state["events"]
        for item in event["progress"]["operations"]
    }
    assert recorded == {operation(index)["operation_id"] for index in range(141)}
    # A late update of a folded operation restores its details without counting a new operation.
    late = publish_progress(
        store,
        run,
        "request",
        "execution",
        operation={
            "operation_id": operation(1)["operation_id"],
            "status": "failed",
            "reason_code": "source_changed",
        },
    )
    restored = next(
        item
        for item in late.progress.operations
        if item.operation_id == operation(1)["operation_id"]
    )
    assert restored.label == operation(1)["label"] and restored.reason_code == "source_changed"
    assert late.progress.omitted_operation_count == 13


def test_window_survives_cancel_and_resume_without_losing_old_history(tmp_path):
    store, run = setup(tmp_path)
    for index in range(130):
        publish_progress(store, run, "request", "execution", operation=operation(index))
    pending = operation(130, "pending")
    pending.pop("started_at")
    publish_progress(store, run, "request", "execution", operation=pending)
    running = operation(131, "running")
    publish_progress(store, run, "request", "execution", operation=running)
    final = publish_progress(store, run, "request", "execution", "cancelled")
    assert final.progress.omitted_operation_count == 4
    assert not any(item.status in {"pending", "running"} for item in final.progress.operations)
    assert all(
        next(
            item for item in final.progress.operations if item.operation_id == op["operation_id"]
        ).status
        == "cancelled"
        for op in (pending, running)
    )
    assert (
        publish_progress(
            store, run, "request", "execution", operation=running | {"status": "completed"}
        )
        == final
    )
    store.update(run, attempt=1, status="recovering")
    resumed = publish_progress(
        store, run, "request", "execution", operation=operation(132, "running")
    )
    assert resumed.progress.status == "running" and resumed.progress.omitted_operation_count == 5
    history = final.progress.model_dump(mode="json")
    assert ExecutionTaskProgressV2.model_validate(history) == final.progress
    assert store.read(run)["events"][-2]["progress"] == history


def test_old_snapshot_and_journal_rebuild_remain_compatible(tmp_path):
    store, run = setup(tmp_path)
    first = publish_progress(store, run, "request", "execution", operation=operation(1))
    legacy = first.progress.model_dump(mode="json", exclude={"omitted_operation_count"})
    assert ExecutionTaskProgressV2.model_validate(legacy).omitted_operation_count == 0
    store.change(run, lambda state: state.pop("progress_operation_ids"))
    second = publish_progress(store, run, "request", "execution", operation=operation(2))
    assert second.progress.omitted_operation_count == 0
    assert len(second.progress.operations) == 2


@pytest.mark.anyio
async def test_sixty_five_distinct_query_steps_finish_with_bounded_progress(tmp_path):
    periods = [
        (
            f"{2020 + index // 12:04d}-{1 + index % 12:02d}-01",
            f"{2020 + (index + 1) // 12:04d}-{1 + (index + 1) % 12:02d}-01",
        )
        for index in range(65)
    ]
    calls = []

    async def query(rule, start, end):
        calls.append(start)
        return {
            "columns": ["month", "count"],
            "rows": [[start[:7], len(calls)]],
            "source_id": "synthetic_sales",
            "source_profile": "validation_snapshot",
            "period_start": start,
            "period_end_exclusive": end,
        }

    turns = [
        (
            "fixed_monthly_query",
            {
                "rule_id": "sales_order_count",
                "period_start": start,
                "period_end_exclusive": end,
                "excel": False,
            },
        )
        for start, end in periods
    ]
    state, inputs, events, _ = await run_agent(
        tmp_path,
        turns + [(None, {"content": "查询完成。"})],
        query=query,
        chat_request=request().model_copy(
            update={"message": "逐月查询2020年1月至2025年5月的订单数，不生成文件。"}
        ),
    )
    assert calls == [start for start, _ in periods]
    assert len(inputs) == 66 and len(state["operations"]) == 65
    assert state["error"] is None and not any(event.type == "error" for event in events)
    assert state["execution_progress"]["status"] == "completed"
    assert len(state["execution_progress"]["operations"]) == 128
    assert state["execution_progress"]["omitted_operation_count"] == 3
