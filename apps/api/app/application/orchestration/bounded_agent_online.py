"""Owned observation and recovery around the normal chat application assembly."""

import asyncio
import codecs
from contextvars import ContextVar
from dataclasses import replace
from datetime import UTC, datetime
from hashlib import sha256
import json
import time
from uuid import uuid4

from fastapi import HTTPException
from fastapi.responses import StreamingResponse

from app.application.access.conversation_knowledge_access import (
    current_conversation_knowledge_access,
)
from app.application.conversation.session_message_service import SessionMessageService
from app.domain.context.chat_attachment import ChatAttachmentNotFound
from app.domain.context.query_plan import history_recall_plan
from app.domain.context.session_store import SessionNotFound
from app.domain.db.catalog import LF_ANALYTICS_EXECUTION_FAILURE_CODES
from app.domain.db.lf_order_detail import DETAIL_GOAL_RULES, SALES_DETAIL, SHIPMENT_DETAIL
from app.domain.observability.model_calls import start_model_request_scope, end_model_request_scope
from app.infrastructure.storage.bounded_agent_runs import (
    AgentRunStore,
    ACTIVE,
    LEGACY_RUNNER,
    SUPERVISOR_RUNNER,
    run_runner,
)

CURRENT_RUN = ContextVar("bounded_chat_run", default=None)
JOBS = {}
SUBMIT_LOCK = asyncio.Lock()


def store_for(settings):
    return AgentRunStore(settings.office_artifact_root.parent / "bounded-chat-runs")


def require_runner_execution(state, flags):
    if run_runner(state) == SUPERVISOR_RUNNER and getattr(
        flags, "bounded_supervisor_stop_v1", False
    ):
        raise HTTPException(503, "agent_supervisor_stopped")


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


def guard(store, run_id, principal, container, identities, knowledge=None, snapshot=None):
    try:
        return _guard(store, run_id, principal, container, identities, knowledge, snapshot)
    except PermissionError:
        raise HTTPException(403, "agent_current_scope_denied") from None
    except (SessionNotFound, ChatAttachmentNotFound):
        raise HTTPException(404, "agent_resource_unavailable") from None


def _guard(store, run_id, principal, container, identities, knowledge, snapshot=None):
    state = snapshot
    if state is None:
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
    bindings = state.get("supervisor_lf_bindings", {})
    protected_results = [
        item
        for item in state.get("supervisor_goal_execution", {}).get("results", {}).values()
        if item["status"] in {"ok", "empty"}
        and item["capability_id"] in {SALES_DETAIL, SHIPMENT_DETAIL}
    ]
    if set(bindings) != {item["capability_id"] for item in protected_results} or any(
        bindings.get(item["capability_id"]) != item["source_versions"] for item in protected_results
    ):
        raise PermissionError("agent_business_scope_unbound")
    if bindings:
        from app.application.orchestration.supervisor_task_plan import SupervisorTaskPlanV1

        plan = SupervisorTaskPlanV1.model_validate(state.get("supervisor_plan"))
        reader = getattr(container, "lf_order_detail_execution", None)
        handoff = plan.planning.multi_goal_handoff
        if (
            reader is None
            or plan.envelope.actor_context.actor_id != principal.user_id
            or handoff is None
            or not set(bindings)
            <= {DETAIL_GOAL_RULES.get(goal.goal_type) for goal in handoff.route.goals}
        ):
            raise PermissionError("agent_business_scope_unavailable")
        validation_id = f"supervisor-read:{uuid4()}"
        for rule_id, pinned_versions in bindings.items():
            versions = reader.current_rule_versions(
                plan.envelope,
                rule_id,
                validation_id,
                stage="supervisor_result_read",
            )
            if versions != pinned_versions:
                raise HTTPException(409, "agent_business_source_changed")
    if getattr(container, "resource_authorization_runtime_mode", None) == "enforce":
        documents = state.get("recalled_knowledge_documents")
        if documents is not None:
            access = current_conversation_knowledge_access(
                principal,
                identities=identities,
                registry_provider=getattr(container, "scope_registry_provider", None),
                documents=getattr(container, "knowledge_base_change_store", None),
            )
            if not access.permits_documents(set(documents)):
                raise PermissionError("agent_recalled_knowledge_source_denied")
        else:
            plan = history_recall_plan(state["payload"]["message"], [])
            if plan is not None and plan.memory_target.role == "assistant":
                if any(
                    event["type"] == "route" and event.get("reason") == "CHAT_HISTORY_RECALL"
                    for event in state["events"]
                ) and any(event["type"] == "answer_delta" for event in state["events"]):
                    raise PermissionError("agent_recalled_knowledge_source_unbound")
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
    rule_service = getattr(container, "data_query_rule_service", None)
    if state["rules"] and rule_service is None:
        raise PermissionError("agent_rule_scope_unavailable")
    for rule_id, pinned in state["rules"].items():
        current = rule_service.require_query(actor=actor, rule_id=rule_id)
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


def is_interrupted(state):
    return state["status"] in ACTIVE and state["run_id"] not in JOBS


def project_interrupted_turns(messages, principal, settings):
    store = store_for(settings)
    projected = []
    for message in messages:
        key = message.idempotency_key or ""
        if (
            message.delivery_status == "pending"
            and message.actor_id == principal.user_id
            and key.startswith("turn:")
            and key.endswith(":user")
        ):
            correlation = key.removeprefix("turn:").removesuffix(":user")
            state = store.find_for_turn(principal.user_id, message.session_id, correlation)
            if state is not None and is_interrupted(state):
                message = replace(message, delivery_status="failed", error_code="agent_interrupted")
        projected.append(message)
    return projected


def view(state):
    current_events = state["events"][state["attempt_start"] :]
    interrupted = is_interrupted(state)
    request_id = next((e["request_id"] for e in current_events if e["type"] == "start"), None)
    progress = state.get("execution_progress")
    supervisor_plan = None
    supervisor_state = None
    if progress is not None:
        from app.domain.agent_run.task_progress_v2 import ExecutionTaskProgressV2

        progress = ExecutionTaskProgressV2.model_validate(progress)
        supervisor_plan = progress.supervisor_plan
        supervisor_state = progress.supervisor_state
    if state.get("supervisor_plan") is not None and (progress is None or interrupted):
        from app.application.orchestration.supervisor_task_plan import (
            SupervisorTaskPlanV1,
            build_supervisor_state,
        )

        plan = SupervisorTaskPlanV1.model_validate(state["supervisor_plan"])
        supervisor_plan = plan.public_projection()
        supervisor_state = build_supervisor_state(
            state | {"events": current_events},
            request_id=request_id or state["run_id"],
        )
        if progress is not None:
            # A crash can leave the last progress snapshot behind the committed Run journal.
            progress = (
                progress.model_copy(
                    update={
                        "supervisor_plan": supervisor_plan,
                        "supervisor_state": supervisor_state,
                    }
                )
                if progress.request_id == request_id and progress.agent_run_id == state["run_id"]
                else None
            )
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
        "request_id": request_id,
        "status": "interrupted" if interrupted else state["status"],
        "supervisor_plan": supervisor_plan,
        "supervisor_state": supervisor_state,
        "execution_progress": progress,
    }


def knowledge_execution_receipt(state, supervisor):
    """Project only completed, ownership-checked attempts. Never export private lineage."""
    from app.domain.agent_run.execution_result import DocumentExcerptsPayload
    from app.domain.agent_run.goal_execution_result import GoalToolResultV1
    from app.domain.agent_run.knowledge_revision_full_text import KnowledgeRevisionFullTextPayloadV1

    if (
        state["status"] != "completed"
        or not supervisor
        or supervisor.agent_run_id != state["run_id"]
        or supervisor.attempt != state["attempt"]
    ):
        return None
    events = state["events"][state["attempt_start"] :]
    if not events or events[0].get("request_id") != supervisor.request_id:
        return None
    scope = state.get("knowledge_scope") or {}
    releases = scope.get("releases", {})
    execution = state.get("supervisor_goal_execution") or {}
    hashes = {g.goal_id: g.result_hash for g in supervisor.goals if g.status == "completed"}
    selected = set()
    documents = set()
    for node, raw in execution.get("results", {}).items():
        if raw["capability_id"] not in {"knowledge_search", "knowledge_document_full_text"}:
            continue
        try:
            result = GoalToolResultV1.model_validate(raw)
        except ValueError:
            return None
        if (
            result.node_id != node
            or result.request_id != supervisor.request_id
            or result.actor_id != state["actor_id"]
            or result.parent_grant_hash != execution.get("grant_hash")
            or result.content_hash != hashes.get(result.goal_id)
            or result.status != "ok"
        ):
            return None
        # Both tools stamp their exact selected snapshot, including KBs with no cited hit.
        targets = {key[3:] for key in result.source_versions if key.startswith("kb:")}
        if (
            not targets
            or not targets <= set(scope.get("kb_ids", ()))
            or not targets <= releases.keys()
        ):
            return None
        selected.update(targets)
        payload = result.typed_payload
        if result.capability_id == "knowledge_search" and isinstance(
            payload, DocumentExcerptsPayload
        ):
            for excerpt in payload.excerpts:
                lineage = excerpt.knowledge_base_lineage
                if (
                    not lineage
                    or lineage.kb_id not in targets
                    or releases[lineage.kb_id] != lineage.kb_release_id
                ):
                    return None
                documents.add((lineage.kb_id, lineage.document_id))
        elif result.capability_id == "knowledge_document_full_text" and isinstance(
            payload, KnowledgeRevisionFullTextPayloadV1
        ):
            for doc in payload.documents:
                kb = doc.identity.kb_id
                if kb not in targets or releases[kb] != doc.identity.release_id:
                    return None
                documents.add((kb, doc.identity.document_id))
        else:
            return None
    if not selected:
        return None
    pinned = {(d["kb_id"], d["document_id"]) for d in state.get("knowledge_documents", ())}
    citations = []
    for event in events:
        if event["type"] != "citations":
            continue
        for item in event["items"]:
            if item["source_type"] not in {"chunk", "table_fact"}:
                continue
            matches = [kb for kb, fid in pinned if fid == item.get("file_id")]
            if len(matches) != 1 or (matches[0], item["file_id"]) not in documents:
                return None
            citations.append(
                dict(citation_id=item["citation_id"], file_id=item["file_id"], kb_id=matches[0])
            )
    return {"selected_kb_ids": sorted(selected), "citations": citations}


async def _wait_for_events(store, run_id, hint, last_sent):
    # Limit full checks during silence, including when a journal hint is stale.
    deadline = min(time.monotonic() + 1, last_sent + 15)
    while run_id in JOBS:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            return
        await asyncio.sleep(min(remaining, 0.1 if hint is not None else 0.15))
        if hint is None or run_id not in JOBS or time.monotonic() >= deadline:
            return
        if await asyncio.to_thread(store.event_journal_hint, run_id) != hint:
            return


async def observe(store, run_id, authorize, after=0, *, record_denial=None):
    def authorized_snapshot(snapshot=None):
        try:
            return authorize() if snapshot is None else authorize(snapshot)
        except Exception:
            return None

    last_sent = time.monotonic()
    while True:
        writer_active = run_id in JOBS
        # Probe before reading so an append racing the snapshot wakes the next read.
        hint = (
            await asyncio.to_thread(store.event_journal_hint, run_id)
            if writer_active and isinstance(store, AgentRunStore)
            else None
        )
        state = await asyncio.to_thread(authorized_snapshot)
        if state is None:
            break
        first_frame = after + 1
        for number, event in enumerate(state["events"][after:], start=after + 1):
            # A slow client can suspend delivery while a session or bound source changes.
            if number > first_frame and await asyncio.to_thread(authorized_snapshot, state) is None:
                break
            yield f"id: {number}\nevent: {event['type']}\ndata: {json.dumps(event, ensure_ascii=False)}\n\n"
            after = number
            last_sent = time.monotonic()
        else:
            # Only a snapshot taken after the writer exited includes its final tail.
            if not writer_active:
                return
            if time.monotonic() - last_sent >= 15:
                # Transport liveness is not task progress and never enters the journal.
                yield ": keep-alive\n\n"
                last_sent = time.monotonic()
            await _wait_for_events(store, run_id, hint, last_sent)
            continue
        break
    if record_denial is not None:
        await asyncio.to_thread(record_denial)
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


def response(store, run_id, authorize, after=0, *, request_id=None, record_denial=None):
    headers = {"X-Agent-Run-ID": run_id, "Cache-Control": "no-store", "X-Accel-Buffering": "no"}
    if request_id is not None:
        headers["X-Request-ID"] = request_id
    return StreamingResponse(
        observe(store, run_id, authorize, after, record_denial=record_denial),
        media_type="text/event-stream",
        headers=headers,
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
    attempt = state["attempt"] + 1
    attempt_started = False
    lease_stop = asyncio.Event()
    lease_task = None
    done = None
    error_event = None
    status = "failed"
    error = None
    model_token = start_model_request_scope(
        record=lambda value: record_model_measurement(store, run_id, value),
        check_live=lambda: store.require_live(store.read(run_id)),
        deadline=state["deadline"],
    )
    try:
        try:
            authorize()
            store.update(
                run_id,
                status="recovering" if resume else "running",
                attempt=attempt,
                attempt_start=len(state["events"]),
                resume=resume,
                error=None,
            )
            attempt_started = True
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
                decoder = codecs.getincrementaldecoder("utf8")()
                failed = False
                error_emitted = False
                async for raw in stream.body_iterator:
                    current = store.read(run_id)
                    store.require_live(current)
                    if lease_task.done():
                        await lease_task
                    buffer += decoder.decode(raw) if isinstance(raw, bytes) else raw
                    while "\n\n" in buffer:
                        block, buffer = buffer.split("\n\n", 1)
                        data = "\n".join(
                            line[6:] for line in block.splitlines() if line.startswith("data: ")
                        )
                        if not data:
                            continue
                        if done is not None:
                            raise ValueError("agent_event_after_done")
                        event = json.loads(data)
                        if event["type"] == "done":
                            # Only the outer task can publish completion after its own cleanup/commit.
                            done = event
                            continue
                        if error_event is not None:
                            raise ValueError("agent_event_after_error")
                        if event["type"] == "error":
                            failed = error_emitted = True
                            store.update(run_id, error=event["code"])
                            error_event = event
                            continue
                        delivery_status = (
                            event["progress"]["status"]
                            if event["type"] == "task_progress"
                            else event["view_model"]["status"]
                            if event["type"] == "answer_view"
                            else None
                        )
                        if delivery_status in {"failed", "refused"}:
                            if not failed or delivery_status == "failed" and not error_emitted:
                                store.update(
                                    run_id,
                                    error="AGENT_DELIVERY_REFUSED"
                                    if delivery_status == "refused"
                                    else "AGENT_DELIVERY_NOT_COMPLETED",
                                )
                            failed = True
                        if event["type"] == "task_progress":
                            # The agent may have journaled this exact frame before yielding it upstream.
                            if any(candidate == event for candidate in current["events"]):
                                continue
                        current = store.append(run_id, event)
                buffer += decoder.decode(b"", final=True)
                if done is None or buffer.strip():
                    raise ValueError("agent_stream_incomplete")
        finally:
            lease_stop.set()
            try:
                # Join renewal and close upstream before any terminal outcome is committed.
                if lease_task is not None:
                    await lease_task
            finally:
                if stream is not None and hasattr(stream, "body_iterator"):
                    await stream.body_iterator.aclose()
        status = "failed" if failed else "completed"
    except asyncio.CancelledError:
        status = "cancelled"
        error = "agent_cancelled"
    except Exception as exc:
        error = execution_error_code(exc)
    finally:
        end_model_request_scope(model_token)
        try:
            expected_attempt = attempt if attempt_started else None
            try:
                finalize(
                    store,
                    run_id,
                    state,
                    session_service,
                    status=status,
                    done=done,
                    error=error,
                    error_event=error_event,
                    expected_attempt=expected_attempt,
                )
            except Exception as exc:
                if isinstance(exc, RuntimeError) and str(exc) == "AGENT_ATTEMPT_CHANGED":
                    return
                # One failure-recording attempt, never a replay of model/tool work.
                # Persistent storage failure leaves the attempt unconfirmed, without done.
                try:
                    finalize(
                        store,
                        run_id,
                        state,
                        session_service,
                        status="failed",
                        done=done,
                        error=execution_error_code(exc),
                        error_event=error_event,
                        expected_attempt=expected_attempt,
                    )
                except RuntimeError as retry_exc:
                    if str(retry_exc) != "AGENT_ATTEMPT_CHANGED":
                        raise
        finally:
            CURRENT_RUN.reset(token)
            if JOBS.get(run_id) is asyncio.current_task():
                JOBS.pop(run_id, None)


def execution_error_code(exc):
    detail = exc.detail if isinstance(exc, HTTPException) else None
    code = detail.get("code") if isinstance(detail, dict) else detail
    return (
        "agent_deadline"
        if isinstance(exc, TimeoutError)
        else code or getattr(exc, "code", type(exc).__name__)
    )


def finalize(
    store,
    run_id,
    state,
    session_service,
    *,
    status,
    done,
    error=None,
    error_event=None,
    expected_attempt=None,
):
    final = store.read(run_id)
    if expected_attempt is not None and final.get("attempt", 0) != expected_attempt:
        raise RuntimeError("AGENT_ATTEMPT_CHANGED")
    current_events = final["events"][final["attempt_start"] :]
    if current_events and current_events[-1]["type"] == "done":
        # A write may have committed before reporting an error. Never amend that terminal attempt.
        return
    if any(e["type"] == "done" for e in current_events):
        raise ValueError("agent_event_after_done")
    if final["status"] == "cancelled":
        status = "cancelled"
        error = "agent_cancelled"
    error = error or final["error"]
    if error == "AGENT_DELIVERY_NOT_COMPLETED":
        route = next((e for e in reversed(current_events) if e["type"] == "route"), {})
        if (
            route.get("terminal_stage") == "execution"
            and route.get("flags", {}).get("route_plan_disposition") == "reject"
            and route.get("reason") in LF_ANALYTICS_EXECUTION_FAILURE_CODES
        ):
            error = route["reason"]
    start = next((e for e in current_events if e["type"] == "start"), None)
    if start is None:
        start = {
            "type": "start",
            "request_id": run_id,
            "session_id": state["session_id"],
            "timestamp": datetime.now(UTC).isoformat(),
        }

        def retain_start(current):
            if expected_attempt is not None and current.get("attempt", 0) != expected_attempt:
                raise RuntimeError("AGENT_ATTEMPT_CHANGED")
            current["events"].append(start)

        store.change(run_id, retain_start)
    if final.get("execution_progress"):
        from app.application.orchestration.bounded_agent_progress import publish_progress

        progress_status = status
        final_answer_view = next(
            (
                event.get("view_model")
                for event in reversed(final.get("events", ()))
                if event.get("type") == "answer_view" and isinstance(event.get("view_model"), dict)
            ),
            None,
        )
        if progress_status == "completed" and (
            (final_answer_view is not None and final_answer_view.get("status") == "partial")
            or final["execution_progress"]["status"] == "limited"
        ):
            progress_status = "limited"
        elif progress_status == "failed" and error == "AGENT_DELIVERY_REFUSED":
            progress_status = "refused"
        publish_progress(
            store,
            run_id,
            final["execution_progress"]["request_id"],
            "delivery" if progress_status in {"completed", "limited", "refused"} else "execution",
            progress_status,
            expected_attempt=expected_attempt,
        )
        final = store.read(run_id)
    if status != "completed":
        session_service.fail_turn(
            state["session_id"],
            correlation_id=state["correlation_id"],
            error_code=error or "agent_failed",
            execution_progress=final.get("execution_progress"),
        )
    revision = session_service.current_revision(state["session_id"])

    def commit(current):
        if expected_attempt is not None and current.get("attempt", 0) != expected_attempt:
            raise RuntimeError("AGENT_ATTEMPT_CHANGED")
        current.update(status=status, error=error, memory_revision=revision)
        if status != "completed" and not any(
            e["type"] == "error" for e in current["events"][current["attempt_start"] :]
        ):
            current["events"].append(
                error_event
                or {
                    "type": "error",
                    "code": error or "agent_failed",
                    "message": (
                        "当前附件不可用，无法核对文件内容。请重新上传或选择可读取的附件。"
                        if error == "attachment_delivery_source_unavailable"
                        else "任务未完成；已完成的操作保留。"
                    ),
                }
            )
        current["events"].append(
            done
            or {
                "type": "done",
                "request_id": start["request_id"],
                "latency_ms": max(0, int((time.time() - state["created_at"]) * 1000)),
            }
        )

    # Reuse the store's journal/manifest commit: outcome and terminal event become visible together.
    store.change(run_id, commit)


async def submit(
    request,
    principal,
    container,
    settings,
    identities,
    invoke,
    knowledge=None,
    *,
    request_id=None,
    record_denial=None,
):
    if principal is None:
        raise HTTPException(401)
    if not request.stream:
        raise HTTPException(422, "bounded_agent_requires_stream")
    store = store_for(settings)
    service = sessions(container, principal)
    service.current_revision(request.session_id)
    async with SUBMIT_LOCK:

        def recover_active(active):
            # A process restart leaves no writer to close the old turn.
            for prior in active:
                if is_interrupted(prior):
                    expired = prior["deadline"] is not None and time.time() >= prior["deadline"]
                    finalize(
                        store,
                        prior["run_id"],
                        prior,
                        service,
                        status="failed",
                        done=None,
                        error="agent_deadline" if expired else "agent_interrupted",
                    )

        flags = getattr(settings, "flags", None)
        runner_id = (
            SUPERVISOR_RUNNER if getattr(flags, "bounded_supervisor_v1", False) else LEGACY_RUNNER
        )
        try:
            state, fresh = store.bind(
                principal.user_id,
                request,
                settings.session_memory_turn_lease_seconds,
                runner_id=runner_id,
                recover_active=recover_active,
                require_new=lambda: require_runner_execution({"runner_id": runner_id}, flags),
            )
        except ValueError as exc:
            # Parsing and recovery may raise private diagnostics. Only expose known conflicts.
            code = str(exc)
            if code not in {
                "agent_request_identity_required",
                "agent_request_input_conflict",
                "agent_session_run_in_progress",
                "agent_runner_version_unsupported",
                "agent_event_journal_changed",
                "agent_store_version_unsupported",
            }:
                raise
            raise HTTPException(409, code) from None
        run_id = state["run_id"]

        def authorize(snapshot=None):
            return guard(store, run_id, principal, container, identities, knowledge, snapshot)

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
    return response(
        store,
        run_id,
        authorize,
        state["attempt_start"],
        request_id=request_id,
        record_denial=record_denial,
    )
