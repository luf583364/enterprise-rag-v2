"""Owned observation and recovery around the normal chat application assembly."""

import asyncio
from contextvars import ContextVar
from datetime import UTC, datetime
from hashlib import sha256
import json
import time

from fastapi import HTTPException
from fastapi.responses import StreamingResponse

from app.application.conversation.session_message_service import SessionMessageService
from app.domain.context.chat_attachment import ChatAttachmentNotFound
from app.domain.context.session_store import SessionNotFound
from app.domain.observability.model_calls import start_model_request_scope, end_model_request_scope
from app.infrastructure.storage.bounded_agent_runs import AgentRunStore, ACTIVE

CURRENT_RUN = ContextVar("bounded_chat_run", default=None)
JOBS = {}
SUBMIT_LOCK = asyncio.Lock()


def store_for(settings):
    return AgentRunStore(settings.office_artifact_root.parent / "bounded-chat-runs")


def sessions(container, principal):
    return SessionMessageService(
        container.session_message_store, owned_mode=True, actor_id=principal.user_id
    )


def artifact_file(store, state, artifact_id, expected_hash=None):
    artifact = next((item for item in state["files"] if item["artifact_id"] == artifact_id), None)
    if artifact is None:
        raise HTTPException(404, "agent_artifact_not_found")
    folder = store.path(state["run_id"]).resolve()
    path = (folder / artifact["filename"]).resolve()
    if path.parent != folder:
        raise HTTPException(409, "agent_artifact_changed")
    if (
        expected_hash is not None
        and artifact["sha256"] != expected_hash
        or not path.is_file()
        or sha256(path.read_bytes()).hexdigest() != artifact["sha256"]
    ):
        raise HTTPException(409, "agent_artifact_changed")
    return artifact, path


def guard(store, run_id, principal, container, identities, knowledge=None):
    try:
        return _guard(store, run_id, principal, container, identities, knowledge)
    except PermissionError:
        raise HTTPException(403, "agent_current_scope_denied") from None
    except (SessionNotFound, ChatAttachmentNotFound):
        raise HTTPException(404, "agent_resource_unavailable") from None


def _guard(store, run_id, principal, container, identities, knowledge):
    try:
        state = store.read(run_id)
    except (OSError, ValueError):
        raise HTTPException(404, "agent_run_not_found") from None
    if principal is None or state["actor_id"] != principal.user_id:
        raise HTTPException(404, "agent_run_not_found")
    auth = identities.store.get_session(principal.session_id)
    if auth is None or auth.revoked_at or auth.expires_at <= datetime.now(UTC):
        raise HTTPException(401, "session_expired")
    sessions(container, principal).current_revision(state["session_id"])
    actor = identities.authorization.resolve(principal)
    pinned = state.get("knowledge_scope")
    if state.get("delegation") == "knowledge" and not pinned:
        raise PermissionError("agent_knowledge_scope_unbound")
    if pinned:
        current = knowledge(actor) if knowledge is not None else None
        if (
            current is None
            or actor.authorization_revision != pinned["authorization_revision"]
            or not set(pinned["kb_ids"]) <= set(current["kb_ids"])
            or any(
                current.get("releases", {}).get(kb) != release
                for kb, release in pinned.get("releases", {}).items()
            )
            or pinned["expires_at"] is not None
            and time.time() >= pinned["expires_at"]
        ):
            raise PermissionError("agent_knowledge_scope_changed")
        for target in state.get("knowledge_documents", []):
            document = container.knowledge_base_change_store.get_document(
                target["kb_id"], target["document_id"]
            )
            if document is None or document.emergency_disabled or document.tombstoned_at:
                raise PermissionError("agent_knowledge_document_unavailable")
    for rule_id, pinned in state["rules"].items():
        current = container.data_query_rule_service.require_query(actor=actor, rule_id=rule_id)
        if current.definition_hash != pinned:
            raise HTTPException(409, "agent_rule_changed")
    for ref, pinned in state["sources"].items():
        record, data = container.chat_attachment_store.read_owned_original(
            ref, actor_id=principal.user_id, session_id=state["session_id"]
        )
        if (
            sha256(data).hexdigest() != pinned["content_sha256"]
            or record.created_at != pinned["source_version"]
        ):
            raise HTTPException(409, "agent_source_changed")
        if pinned.get("manifest_hash"):
            from app.domain.context.attachment_analysis import AttachmentAnalysisManifestV1

            _, raw = container.chat_attachment_store.read_owned_analysis_manifest(
                ref, actor_id=principal.user_id, session_id=state["session_id"]
            )
            if (
                AttachmentAnalysisManifestV1.model_validate_json(raw).manifest_hash
                != pinned["manifest_hash"]
            ):
                raise HTTPException(409, "agent_source_changed")
    for pinned in state.get("base_files", []):
        try:
            base = store.read(pinned["run_id"])
        except (OSError, ValueError):
            raise HTTPException(409, "agent_base_artifact_changed") from None
        if (
            base["actor_id"] != state["actor_id"]
            or base["session_id"] != state["session_id"]
            or base["status"] != "completed"
        ):
            raise HTTPException(409, "agent_base_artifact_changed")
        artifact_file(store, base, pinned["artifact_id"], pinned["sha256"])
    return state


def view(state):
    return {
        k: state[k]
        for k in (
            "schema_version",
            "run_id",
            "session_id",
            "status",
            "created_at",
            "updated_at",
            "deadline",
            "attempt",
            "model_calls",
            "error",
        )
    } | {
        "sequence": len(state["events"]),
        "file_count": len(state["files"]),
        "request_id": next(
            (e["request_id"] for e in state["events"] if e["type"] == "start"), None
        ),
        "status": "interrupted"
        if state["status"] in ACTIVE and state["run_id"] not in JOBS
        else state["status"],
    }


async def observe(store, run_id, authorize, after=0):
    while True:
        writer_active = run_id in JOBS
        try:
            state = authorize()
        except Exception:
            yield (
                "event: error\ndata: "
                + json.dumps(
                    {
                        "type": "error",
                        "code": "agent_scope_changed",
                        "message": "当前权限或资料状态不允许继续查看。",
                    }
                )
                + "\n\n"
            )
            return
        for number, event in enumerate(state["events"][after:], start=after + 1):
            yield f"id: {number}\nevent: {event['type']}\ndata: {json.dumps(event, ensure_ascii=False)}\n\n"
            after = number
        # Only a snapshot taken after the writer exited includes its final tail.
        if not writer_active:
            return
        await asyncio.sleep(0.15)


def response(store, run_id, authorize, after=0):
    return StreamingResponse(
        observe(store, run_id, authorize, after),
        media_type="text/event-stream",
        headers={"X-Agent-Run-ID": run_id, "Cache-Control": "no-store"},
    )


def record_model_measurement(store, run_id, value):
    def retain(state):
        records = state.setdefault("total_model_measurements", [])
        existing = next((item for item in records if item["call_id"] == value["call_id"]), None)
        if existing is None:
            records.append(dict(value))
        else:
            existing.update(value)

    store.change(run_id, retain)


async def _renew_agent_turn_lease(session_service, state, stop, lease_seconds):
    while not stop.is_set():
        try:
            await asyncio.wait_for(stop.wait(), timeout=lease_seconds / 3)
            return
        except TimeoutError:
            pass
        if not await asyncio.to_thread(
            session_service._renew_agent_turn_lease,
            state["session_id"],
            correlation_id=state["correlation_id"],
        ):
            # Completion clears the active turn before the final SSE is consumed.
            # The store's completion CAS remains the authority on lost ownership.
            return


async def execute(store, run_id, invoke, authorize, session_service, resume, *, lease_seconds=300):
    state = store.read(run_id)
    token = CURRENT_RUN.set((store, run_id))
    stream = None
    lease_stop = asyncio.Event()
    lease_task = None
    model_token = start_model_request_scope(
        record=lambda value: record_model_measurement(store, run_id, value),
        check_live=lambda: store.require_live(store.read(run_id)),
        deadline=state["deadline"],
    )
    try:
        authorize()
        store.update(
            run_id,
            status="recovering" if resume else "running",
            attempt=state["attempt"] + 1,
            attempt_start=len(state["events"]),
            resume=resume,
            error=None,
        )
        async with asyncio.timeout(
            None if state["deadline"] is None else max(0.001, state["deadline"] - time.time())
        ):
            if resume:
                if (
                    session_service.current_revision(state["session_id"])
                    != state["memory_revision"]
                ):
                    raise HTTPException(409, "agent_stale_resume")
                session_service.fail_turn(
                    state["session_id"],
                    correlation_id=state["correlation_id"],
                    error_code="agent_interrupted",
                )
            stream = await invoke()
            store.update(
                run_id, memory_revision=session_service.current_revision(state["session_id"])
            )
            if not hasattr(stream, "body_iterator"):
                raise ValueError("agent_stream_required")
            lease_task = asyncio.create_task(
                _renew_agent_turn_lease(session_service, state, lease_stop, lease_seconds)
            )
            buffer = ""
            failed = False
            error_emitted = False
            async for raw in stream.body_iterator:
                store.require_live(store.read(run_id))
                if lease_task.done():
                    await lease_task
                buffer += raw.decode() if isinstance(raw, bytes) else raw
                while "\n\n" in buffer:
                    block, buffer = buffer.split("\n\n", 1)
                    data = "\n".join(
                        line[6:] for line in block.splitlines() if line.startswith("data: ")
                    )
                    if not data:
                        continue
                    event = json.loads(data)
                    if event["type"] == "error":
                        failed = error_emitted = True
                        store.update(run_id, error=event["code"])
                    if (
                        event["type"] == "task_progress"
                        and event["progress"]["status"] in {"failed", "refused"}
                    ) or (
                        event["type"] == "answer_view"
                        and event["view_model"]["status"] in {"failed", "refused"}
                    ):
                        failed = True
                        store.update(run_id, error="AGENT_DELIVERY_NOT_COMPLETED")
                    if event["type"] == "done" and failed and not error_emitted:
                        store.append(
                            run_id,
                            {
                                "type": "error",
                                "code": store.read(run_id)["error"],
                                "message": "本次任务未完整交付，请查看已返回的原因和限制。",
                            },
                        )
                        error_emitted = True
                    store.append(run_id, event)
            store.update(run_id, status="failed" if failed else "completed")
    except asyncio.CancelledError:
        store.update(run_id, status="cancelled", error="agent_cancelled")
    except Exception as exc:
        detail = exc.detail if isinstance(exc, HTTPException) else None
        code = detail.get("code") if isinstance(detail, dict) else detail
        store.update(
            run_id,
            status="failed",
            error="agent_deadline"
            if isinstance(exc, TimeoutError)
            else code or getattr(exc, "code", type(exc).__name__),
        )
    finally:
        end_model_request_scope(model_token)
        try:
            lease_stop.set()
            try:
                # Join any in-flight renewal before a resumed generation may start.
                if lease_task is not None:
                    await lease_task
            finally:
                await finalize(store, run_id, state, stream, session_service)
        finally:
            CURRENT_RUN.reset(token)
            JOBS.pop(run_id, None)


async def finalize(store, run_id, state, stream, session_service):
    try:
        if stream is not None and hasattr(stream, "body_iterator"):
            await stream.body_iterator.aclose()
    finally:
        final = store.read(run_id)
        if final.get("execution_progress"):
            from app.application.orchestration.bounded_agent_progress import publish_progress

            progress_status = (
                "limited"
                if final["status"] == "completed"
                and final["execution_progress"]["status"] == "limited"
                else final["status"]
            )
            publish_progress(
                store,
                run_id,
                final["execution_progress"]["request_id"],
                "delivery" if final["status"] == "completed" else "execution",
                progress_status,
            )
            final = store.read(run_id)
        if final["status"] != "completed":
            session_service.fail_turn(
                state["session_id"],
                correlation_id=state["correlation_id"],
                error_code=final["error"] or "agent_failed",
                execution_progress=final.get("execution_progress"),
            )
            current_events = final["events"][final["attempt_start"] :]
            start = next((e for e in current_events if e["type"] == "start"), None)
            if start is None:
                start = {
                    "type": "start",
                    "request_id": run_id,
                    "session_id": state["session_id"],
                    "timestamp": datetime.now(UTC).isoformat(),
                }
                store.append(run_id, start)
            if not any(e["type"] == "error" for e in current_events):
                store.append(
                    run_id,
                    {
                        "type": "error",
                        "code": final["error"] or "agent_failed",
                        "message": "任务未完成；已完成的操作保留。",
                    },
                )
            if not current_events or current_events[-1]["type"] != "done":
                store.append(
                    run_id,
                    {
                        "type": "done",
                        "request_id": start["request_id"],
                        "latency_ms": max(0, int((time.time() - state["created_at"]) * 1000)),
                    },
                )
        store.update(run_id, memory_revision=session_service.current_revision(state["session_id"]))


async def submit(request, principal, container, settings, identities, invoke, knowledge=None):
    if principal is None:
        raise HTTPException(401)
    if not request.stream:
        raise HTTPException(422, "bounded_agent_requires_stream")
    store = store_for(settings)
    service = sessions(container, principal)
    service.current_revision(request.session_id)
    async with SUBMIT_LOCK:
        # A crashed lease must not block every subsequent turn forever.
        for prior in store.list(principal.user_id, request.session_id):
            if (
                prior["status"] in ACTIVE
                and prior["run_id"] not in JOBS
                and prior["deadline"] is not None
                and time.time() >= prior["deadline"]
            ):
                store.update(prior["run_id"], status="failed", error="agent_deadline")
                service.fail_turn(
                    request.session_id,
                    correlation_id=prior["correlation_id"],
                    error_code="agent_deadline",
                )
        try:
            state, fresh = store.bind(
                principal.user_id, request, settings.session_memory_turn_lease_seconds
            )
        except ValueError as exc:
            raise HTTPException(409, str(exc)) from None
        run_id = state["run_id"]

        def authorize():
            return guard(store, run_id, principal, container, identities, knowledge)

        authorize()
        if fresh:
            JOBS[run_id] = asyncio.create_task(
                execute(
                    store,
                    run_id,
                    invoke,
                    authorize,
                    service,
                    False,
                    lease_seconds=settings.session_memory_turn_lease_seconds,
                )
            )
    return response(store, run_id, authorize, state["attempt_start"])
