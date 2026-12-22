from datetime import UTC, datetime, timedelta
from hashlib import sha256
from types import SimpleNamespace as NS

import pytest
from fastapi import HTTPException

from app.application.orchestration import bounded_agent_online as online
from app.application.orchestration.bounded_agent_progress import publish_progress
from app.tests.test_bounded_chat_agent import setup, request, run_agent
from app.tests.test_bounded_attachment_read import source


@pytest.mark.anyio
async def test_knowledge_delegation_projects_actual_route_and_retrieval_before_delivery(tmp_path):
    from app.schemas.events import RouteEvent, RetrievalEvent, DoneEvent, AnswerDeltaEvent

    async def legacy(*args, **kwargs):
        yield RouteEvent(route="doc", reason="synthetic")
        yield RetrievalEvent(planner="synthetic", vector_hits=2)
        yield AnswerDeltaEvent(content="合成回答")
        yield DoneEvent(request_id="test-request", latency_ms=1)

    state, _, events, _ = await run_agent(
        tmp_path, [("search_enterprise_knowledge", {})], delegate=legacy
    )
    snapshots = [event.progress for event in events if event.type == "task_progress"]
    assert any(
        p.phase == "execution"
        and any(op.label == "检索已授权知识" and op.status == "running" for op in p.operations)
        for p in snapshots
    )
    assert any(
        p.phase == "evidence"
        and any(
            op.label == "核对检索资料与问题的对应关系" and op.status == "running"
            for op in p.operations
        )
        for p in snapshots
    )
    assert any(op["label"] == "转交知识库处理" for op in state["execution_progress"]["operations"])
    assert not any(event.type == "error" for event in events)


def test_cancel_freezes_progress_and_new_attempt_retains_operation_history(tmp_path):
    store, run = setup(tmp_path)
    op = dict(
        operation_id="op-" + "a" * 16,
        kind="read",
        label="读取",
        status="running",
        started_at=datetime.now(UTC).isoformat(),
    )
    publish_progress(store, run, "request", "execution", operation=op)
    final = publish_progress(store, run, "request", "execution", "cancelled")
    late = publish_progress(
        store, run, "request", "execution", operation=op | {"status": "completed"}
    )
    assert late == final
    assert late.progress.operations[0].status == "cancelled"
    assert late.progress.elapsed_ms == final.progress.elapsed_ms
    assert publish_progress(store, run, "request", "execution", "cancelled") == final
    store.update(run, attempt=1, status="recovering")
    resumed = publish_progress(
        store, run, "request", "execution", operation=op | {"operation_id": "op-" + "b" * 16}
    )
    assert [item.status for item in resumed.progress.operations] == ["cancelled", "running"]


def test_manifest_change_blocks_same_original_hash_replay(tmp_path, monkeypatch):
    store, run = setup(tmp_path)
    manifest = source().manifest
    store.update(
        run,
        sources={
            "attachment": {
                "content_sha256": sha256(b"original").hexdigest(),
                "source_version": "version-1",
                "manifest_hash": manifest.manifest_hash,
            }
        },
    )
    changed = manifest.model_copy(update={"parser_version": "changed-parser"})
    identity = NS(
        store=NS(
            get_session=lambda _: NS(
                revoked_at=None, expires_at=datetime.now(UTC) + timedelta(hours=1)
            )
        ),
        authorization=NS(resolve=lambda _: NS(actor_id="owner")),
    )
    container = NS(
        chat_attachment_store=NS(
            read_owned_original=lambda *a, **k: (NS(created_at="version-1"), b"original"),
            read_owned_analysis_manifest=lambda *a, **k: (None, changed.model_dump_json()),
        )
    )
    monkeypatch.setattr(online, "sessions", lambda *a: NS(current_revision=lambda _: 0))
    with pytest.raises(HTTPException) as error:
        online._guard(store, run, NS(user_id="owner", session_id="auth"), container, identity, None)
    assert error.value.status_code == 409 and error.value.detail == "agent_source_changed"


@pytest.mark.parametrize("change", ["content", "hash", "actor", "session", "status", "path"])
def test_derived_file_guard_rejects_changed_base(tmp_path, monkeypatch, change):
    store, base_run = setup(tmp_path)
    folder = store.path(base_run)
    file = folder / "analysis.xlsx"
    file.write_bytes(b"original file")
    artifact = {
        "artifact_id": "analysis",
        "filename": "analysis.xlsx",
        "sha256": sha256(file.read_bytes()).hexdigest(),
    }
    store.update(base_run, status="completed", files=[artifact])
    current, _ = store.bind(
        "owner", request().model_copy(update={"client_correlation_id": "next-request"}), 300
    )
    run = current["run_id"]
    store.update(
        run,
        base_files=[{"run_id": base_run, "artifact_id": "analysis", "sha256": artifact["sha256"]}],
    )
    identity = NS(
        store=NS(
            get_session=lambda _: NS(
                revoked_at=None, expires_at=datetime.now(UTC) + timedelta(hours=1)
            )
        ),
        authorization=NS(resolve=lambda _: NS(actor_id="owner")),
    )
    monkeypatch.setattr(online, "sessions", lambda *a: NS(current_revision=lambda _: 0))
    principal = NS(user_id="owner", session_id="auth")
    assert online._guard(store, run, principal, NS(), identity, None)["run_id"] == run
    if change == "content":
        file.write_bytes(b"changed")
    elif change == "hash":
        store.update(base_run, files=[artifact | {"sha256": "a" * 64}])
    elif change == "actor":
        store.update(base_run, actor_id="other")
    elif change == "session":
        store.update(base_run, session_id="other-session")
    elif change == "status":
        store.update(base_run, status="failed")
    else:
        outside = tmp_path / "outside.xlsx"
        outside.write_bytes(b"original file")
        store.update(base_run, files=[artifact | {"filename": str(outside)}])
    with pytest.raises(HTTPException) as error:
        online._guard(store, run, principal, NS(), identity, None)
    assert error.value.status_code == 409
