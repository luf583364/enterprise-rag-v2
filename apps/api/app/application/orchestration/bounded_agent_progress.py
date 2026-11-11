"""Execution journal projection; labels describe actions, never verified findings."""

from datetime import UTC, datetime
import time

from app.domain.agent_run.task_progress_v2 import ExecutionTaskProgressV2, MAX_OPERATION_SNAPSHOT
from app.schemas.events import TaskProgressEvent


def publish_progress(store, run_id, request_id, phase, status="running", operation=None):
    def update(state):
        now = time.time()
        prior = state.get("execution_progress", {})
        if (
            prior.get("status") in {"completed", "limited", "failed", "cancelled", "refused"}
            and (status in {"running", prior["status"]} or prior["status"] == "cancelled")
            and state.get("progress_attempt") == state.get("attempt", 0)
        ):
            return
        operations = [dict(item) for item in prior.get("operations", [])]
        # Identity-only index; prior event snapshots remain the operation journal.
        operation_ids = state.get("progress_operation_ids")
        if operation_ids is None:
            operation_ids = list(
                dict.fromkeys(
                    item["operation_id"]
                    for snapshot in [event.get("progress", {}) for event in state["events"]]
                    + [prior]
                    for item in snapshot.get("operations", [])
                )
            )
        if operation is not None:
            existing = next(
                (item for item in operations if item["operation_id"] == operation["operation_id"]),
                None,
            )
            if existing is None:
                if operation["operation_id"] in operation_ids:
                    existing = next(
                        dict(item)
                        for event in reversed(state["events"])
                        for item in event.get("progress", {}).get("operations", [])
                        if item["operation_id"] == operation["operation_id"]
                    )
                    existing.update(operation)
                    operations.append(existing)
                else:
                    operation_ids.append(operation["operation_id"])
                    operations.append(dict(operation))
            else:
                existing.update(operation)
        state["progress_operation_ids"] = operation_ids
        if status in {"completed", "limited", "failed", "cancelled", "refused"}:
            for item in operations:
                if item["status"] in {"pending", "running"}:
                    item.update(
                        status="cancelled" if status == "cancelled" else "failed",
                        finished_at=datetime.fromtimestamp(now, UTC).isoformat(),
                    )
                    if item.get("started_at") is not None:
                        item["elapsed_ms"] = max(
                            0,
                            int(
                                (now - datetime.fromisoformat(item["started_at"]).timestamp())
                                * 1000
                            ),
                        )
        positions = {identity: index for index, identity in enumerate(operation_ids)}
        operations.sort(key=lambda item: positions[item["operation_id"]])
        if len(operations) > MAX_OPERATION_SNAPSHOT:
            selected = sorted(
                operations,
                key=lambda item: (
                    item["status"] in {"pending", "running"},
                    operation is not None and item["operation_id"] == operation["operation_id"],
                    positions[item["operation_id"]],
                ),
                reverse=True,
            )[:MAX_OPERATION_SNAPSHOT]
            operations = sorted(selected, key=lambda item: positions[item["operation_id"]])
        operations = [item | {"ordinal": index + 1} for index, item in enumerate(operations)]
        progress = ExecutionTaskProgressV2(
            request_id=request_id,
            agent_run_id=run_id,
            sequence=len(state["events"]) + 1,
            plan_revision=0,
            phase=phase,
            status=status,
            started_at=datetime.fromtimestamp(state["created_at"], UTC),
            elapsed_ms=max(0, int((now - state["created_at"]) * 1000)),
            operations=operations,
            omitted_operation_count=len(operation_ids) - len(operations),
        )
        state["execution_progress"] = progress.model_dump(mode="json")
        state["progress_attempt"] = state.get("attempt", 0)
        state["events"].append(TaskProgressEvent(progress=progress).model_dump(mode="json"))

    state = store.change(run_id, update)
    return TaskProgressEvent(
        progress=ExecutionTaskProgressV2.model_validate(state["execution_progress"])
    )
