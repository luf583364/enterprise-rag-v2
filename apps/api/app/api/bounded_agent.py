"""Thin HTTP/composition adapter for existing controlled queries and owned files."""

import asyncio
from decimal import Decimal
from hashlib import sha256
import time

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import FileResponse

from app.api.auth import require_authenticated, get_identity_service
from app.api.authorization_audit import stream_authorization_audit
from app.application.bootstrap.container import get_container
from app.application.orchestration.bounded_agent_online import (
    JOBS,
    SUBMIT_LOCK,
    artifact_file,
    execute,
    guard,
    response,
    sessions,
    store_for,
    view,
    require_runner_execution,
    knowledge_execution_receipt,
)
from app.core.config import get_settings
from app.core.app_config import get_app_config
from app.core.flags import require_flag
from app.schemas.chat import ChatRequest
from app.schemas.bounded_agent import BoundedAgentRunViewV1
from app.domain.context.query_plan import EXPLICIT_CONDITION_EDIT, QueryPlan
from app.domain.context.session_store import SessionNotFound
from app.schemas.data_platform import SalesDataQueryRequestV1, LogisticsDataQueryRequestV1
from app.infrastructure.storage.bounded_agent_runs import run_runner

router = APIRouter(
    prefix="/api/chat/agent-runs",
    tags=["chat-agent"],
    dependencies=[Depends(require_flag("bounded_chat_agent_v1"))],
)


def resolved_monthly_export_query(request: ChatRequest, plan: QueryPlan | None) -> str | None:
    from app.domain.agent_run.understanding import requested_export_formats
    from app.domain.query_routing.intent_taxonomy import requests_requirement_explanation
    from app.domain.query_routing.lf_metric_intent import (
        LfAnalyticsRequestRejected,
        select_lf_metric_intent,
    )

    if (
        plan is None
        or plan.rule_hit != EXPLICIT_CONDITION_EDIT
        or plan.action != "rewrite"
        or plan.raw_query != request.message.strip()
        or not plan.effective_query
        or request.attachment_refs
        or request.kb_id
        or request.collection_name
        or request.resource_ids
        or request.workspace_mode == "knowledge"
        or request.resource_scope_mode in {"scoped", "all_authorized"}
        or request.skill_selection
        or request.instruction_skill_selection
        or request.requested_analysis_output_ref
    ):
        return None
    query = plan.effective_query
    if requested_export_formats(query) != ("xlsx",) or requests_requirement_explanation(query):
        return None
    try:
        return query if select_lf_metric_intent(query) is not None else None
    except LfAnalyticsRequestRejected:
        return None


def knowledge_scope(settings, actor):
    if not actor.has_capability("knowledge.query.execute"):
        return {
            "kb_ids": [],
            "authorization_revision": actor.authorization_revision,
            "expires_at": None,
        }
    from app.api.knowledge_bases import get_readable_knowledge_base_service

    catalog = get_readable_knowledge_base_service(settings).list_accessible(actor=actor)
    return {
        "kb_ids": [kb.kb_id for kb in catalog.knowledge_bases],
        "releases": {kb.kb_id: kb.active_release_id for kb in catalog.knowledge_bases},
        "authorization_revision": catalog.authorization_revision,
        "expires_at": catalog.authorization_revalidate_at.timestamp()
        if catalog.authorization_revalidate_at
        else None,
    }


def build_agent(active, request, principal, container, settings, sources):
    if sources is None:
        raise HTTPException(status_code=409, detail={"code": "network_context_required"})
    from app.application.orchestration.bounded_chat_agent import BoundedChatAgent
    from app.api.data_platform import _query, _rules

    store, run_id = active
    identities = get_identity_service(settings)

    def current():
        state = guard(
            store,
            run_id,
            principal,
            container,
            identities,
            lambda actor: knowledge_scope(settings, actor),
        )
        require_runner_execution(state, getattr(get_settings(), "flags", None))

    def rule_catalog():
        actor = identities.authorization.resolve(principal)
        rules = getattr(container, "data_query_rule_service", None)
        if rules is None or not actor.has_capability("business.analytics.execute"):
            return []
        return [
            {"rule_id": r.rule_id, "display_name": r.display_name, "metric_id": r.metric_id}
            for r in rules.list_rules(actor=actor)
            if r.can_execute and r.metric_id
        ]

    async def query(rule_id, start, end):
        current()
        actor = identities.authorization.resolve(principal)
        rule = _rules(container).require_query(actor=actor, rule_id=rule_id)
        request_type = (
            LogisticsDataQueryRequestV1
            if rule.source_id.startswith("logistics_")
            else SalesDataQueryRequestV1
        )
        payload = request_type(
            rule_id=rule_id,
            rule_version=rule.rule_version,
            definition_hash=rule.definition_hash,
            period_start=start,
            period_end_exclusive=end,
            granularity="month",
        )
        store.change(run_id, lambda s: s["rules"].update({rule_id: rule.definition_hash}))
        try:
            result = await _query(payload, actor, principal, container, identities)
        except HTTPException as exc:
            # Audit, authorization and version failures must still terminate the run.
            if exc.status_code == 503 and exc.detail == "data_query_unavailable":
                raise ConnectionError("data_query_unavailable") from None
            raise
        view = result.answer_view.model_dump(mode="json")
        tables = [b for b in view["blocks"] if b["kind"] == "data_table"]
        rows = (
            [{c["column_id"]: c["value"] for c in r["cells"]} for r in tables[0]["rows"]]
            if len(tables) == 1
            else []
        )
        columns = [c["column_id"] for c in tables[0]["columns"]] if len(tables) == 1 else []
        # Preserve the verified view's values and order; never calculate business figures here.
        values = [
            [
                int(Decimal(r[c])) if c.endswith("_count") and r[c] is not None else r[c]
                for c in columns
            ]
            for r in rows
        ]
        return {
            "columns": columns,
            "rows": values,
            "answer_view": view,
            "request_id": result.request_id,
            "definition_hash": rule.definition_hash,
            "source_id": rule.source_id,
            "source_profile": get_app_config().analytics.get("source_profile", "smoke"),
            "period_start": start,
            "period_end_exclusive": end,
        }

    def read_manifest(ref, *, require_complete=False):
        from app.domain.context.attachment_analysis import AttachmentAnalysisManifestV1
        from app.domain.agent_run.attachment_read import AttachmentReadSource

        current()
        if ref not in request.attachment_refs:
            raise PermissionError("AGENT_ATTACHMENT_OUT_OF_SCOPE")
        attachments = container.chat_attachment_store
        actor = identities.authorization.resolve(principal)
        record, raw = attachments.read_owned_analysis_manifest(
            ref, actor_id=actor.actor_id, session_id=request.session_id
        )
        _, original = attachments.read_owned_original(
            ref, actor_id=actor.actor_id, session_id=request.session_id
        )
        manifest = AttachmentAnalysisManifestV1.model_validate_json(raw)
        if require_complete and (record.content_truncated or manifest.source_truncated):
            raise ValueError("AGENT_ATTACHMENT_INCOMPLETE")
        if (
            manifest.attachment_ref != ref
            or sha256("\n".join(s.text for s in manifest.segments).encode()).hexdigest()
            != manifest.content_hash
        ):
            raise ValueError("AGENT_ATTACHMENT_MANIFEST_CHANGED")
        return AttachmentReadSource(
            manifest, record.created_at, sha256(original).hexdigest(), original
        )

    def read_sources():
        from types import SimpleNamespace

        current()
        if len(request.attachment_refs) > 16:
            raise ValueError("AGENT_ATTACHMENT_INPUT_LIMIT")
        result = []
        for ref in request.attachment_refs:
            source = read_manifest(ref, require_complete=True)
            text = "\n".join(segment.text for segment in source.manifest.segments)
            if not text.strip():
                raise ValueError("AGENT_ATTACHMENT_INCOMPLETE")
            if len(text) > 500_000:
                raise ValueError("AGENT_ATTACHMENT_INPUT_LIMIT")
            result.append(
                SimpleNamespace(
                    source_id=ref,
                    source_version=source.source_version,
                    text=text,
                    text_sha256=source.manifest.content_hash,
                    content_sha256=source.content_sha256,
                )
            )
        return tuple(result)

    def pin_citations(items):
        allowed = (store.read(run_id).get("knowledge_scope") or {}).get("kb_ids", [])
        targets = []
        for item in items:
            if (
                item.source_type not in {"chunk", "table_fact"}
                or not getattr(item, "file_id", None)
                or not allowed
            ):
                continue
            matches = [
                kb
                for kb in allowed
                if container.knowledge_base_change_store.get_document(kb, item.file_id) is not None
            ]
            if len(matches) != 1:
                raise PermissionError("agent_citation_scope_unavailable")
            targets.append({"kb_id": matches[0], "document_id": item.file_id})

        def retain(state):
            pinned = state.setdefault("knowledge_documents", [])
            for target in targets:
                if target not in pinned:
                    pinned.append(target)

        store.change(run_id, retain)

    def capabilities():
        actor = identities.authorization.resolve(principal)
        return {
            "order_details": {"entry": "existing_runtime", "scope": "rechecked_per_goal"}
            if getattr(container, "lf_order_detail_execution", None)
            else None,
            "knowledge": {
                "status": "available_on_call"
                if actor.has_capability("knowledge.query.execute")
                else "unavailable"
            },
            "attachments": {"status": "available" if request.attachment_refs else "missing_input"},
            "reports": {
                "standard_sales": bool(
                    getattr(getattr(settings, "flags", None), "governed_standard_reports_v1", False)
                ),
                "standard_logistics": bool(
                    getattr(
                        getattr(settings, "flags", None), "governed_logistics_reports_v1", False
                    )
                ),
            },
        }

    from app.application.orchestration.knowledge_agent_exchange import KnowledgeAgentExchange

    flags = getattr(settings, "flags", None)
    return BoundedChatAgent(
        store=store,
        run_id=run_id,
        guard=current,
        query=query,
        capabilities=capabilities,
        rule_catalog=rule_catalog,
        runner_id=run_runner(store.read(run_id)),
        knowledge_exchange_factory=KnowledgeAgentExchange,
        knowledge_orchestration_runtime=getattr(container, "goal_orchestration_runtime", None),
        knowledge_selection_enabled=getattr(flags, "bounded_goal_selection_v1", False),
        attachment_draft_enabled=getattr(flags, "chat_attachment_full_text_analysis_v1", False),
        relative_time_enabled=getattr(flags, "relative_time_v1", False),
        compact_date_range_enabled=getattr(flags, "compact_date_range_v1", False),
        read_sources=read_sources,
        read_manifest=read_manifest,
        bind_sources=sources.bind_agent_attachment,
        pin_citations=pin_citations,
        pin_knowledge=lambda: store.update(
            run_id,
            knowledge_scope=knowledge_scope(settings, identities.authorization.resolve(principal)),
        ),
    )


def owned(run_id, principal):
    settings = get_settings()
    container = get_container()
    store = store_for(settings)

    def authorize(snapshot=None):
        return guard(
            store,
            run_id,
            principal,
            container,
            get_identity_service(settings),
            lambda actor: knowledge_scope(settings, actor),
            snapshot,
        )

    return store, authorize, authorize()


@router.get("", response_model=list[BoundedAgentRunViewV1])
def list_runs(session_id: str, principal=Depends(require_authenticated)):
    container = get_container()
    settings = get_settings()
    store = store_for(settings)
    try:
        sessions(container, principal).current_revision(session_id)
    except SessionNotFound:
        raise HTTPException(404, "agent_session_not_found") from None
    visible = []
    identities = get_identity_service(settings)
    for candidate in store.list(principal.user_id, session_id):
        try:
            state = guard(
                store,
                candidate["run_id"],
                principal,
                container,
                identities,
                lambda actor: knowledge_scope(settings, actor),
            )
        except HTTPException as exc:
            # One inaccessible historical task must not hide unrelated available tasks.
            if exc.status_code not in {403, 404, 409}:
                raise
            continue
        visible.append(view(state))
    return visible


@router.get("/{run_id}", response_model=BoundedAgentRunViewV1)
def get_run(run_id: str, principal=Depends(require_authenticated)):
    state = owned(run_id, principal)[2]
    summary = view(state)
    summary["knowledge_receipt"] = knowledge_execution_receipt(state, summary["supervisor_state"])
    return summary


@router.get("/{run_id}/events")
def events(
    run_id: str,
    after: int | None = None,
    principal=Depends(require_authenticated),
    http_request: Request = None,
):
    if after is not None and after < 0:
        raise HTTPException(422)
    store, authorize, state = owned(run_id, principal)
    return response(
        store,
        run_id,
        authorize,
        state["attempt_start"] if after is None else after,
        **stream_authorization_audit(http_request, get_container(), principal.user_id),
    )


@router.post("/{run_id}/cancel", response_model=BoundedAgentRunViewV1)
async def cancel(run_id: str, principal=Depends(require_authenticated)):
    store, authorize, state = owned(run_id, principal)
    async with SUBMIT_LOCK:
        if state["status"] == "completed":
            raise HTTPException(409, "agent_already_completed")
        store.update(run_id, status="cancelled", error="agent_cancelled")
        task = JOBS.get(run_id)
        if task is not None:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
    return view(store.read(run_id))


@router.post("/{run_id}/resume", response_model=BoundedAgentRunViewV1)
async def resume(run_id: str, http_request: Request, principal=Depends(require_authenticated)):
    from app.api.chat import _chat

    store, authorize, state = owned(run_id, principal)
    container = get_container()
    settings = get_settings()
    service = sessions(container, principal)
    async with SUBMIT_LOCK:
        if state["status"] == "cancelled" or (
            state["deadline"] is not None and time.time() >= state["deadline"]
        ):
            raise HTTPException(409, "agent_resume_unavailable")
        if state["status"] == "completed" or run_id in JOBS:
            return view(state)
        require_runner_execution(state, getattr(settings, "flags", None))
        if (
            state.get("table_edit")
            or state.get("excel_sheet_name")
            or any(
                call.get("name")
                in {"write_extracted_excel", "read_generated_table", "revise_generated_table"}
                for call in state.get("tool_calls", ())
            )
        ):
            raise HTTPException(410, "agent_office_task_retired")
        if service.current_revision(state["session_id"]) != state["memory_revision"]:
            raise HTTPException(409, "agent_stale_resume")
        payload = {
            k: v
            for k, v in state["payload"].items()
            if k in state.get("payload_fields", state["payload"])
        }
        request = ChatRequest.model_validate(payload).model_copy(
            update={"expected_session_revision": state["memory_revision"]}
        )

        async def invoke():
            return await _chat(
                request, principal.role.value, container, settings, principal, http_request
            )

        JOBS[run_id] = asyncio.create_task(
            execute(
                store,
                run_id,
                invoke,
                authorize,
                service,
                True,
                lease_seconds=settings.session_memory_turn_lease_seconds,
            )
        )
    return view(store.read(run_id))


@router.get("/{run_id}/files/{artifact_id}")
def download(run_id: str, artifact_id: str, principal=Depends(require_authenticated)):
    store, authorize, state = owned(run_id, principal)
    artifact, path = artifact_file(store, state, artifact_id)
    return FileResponse(
        path,
        filename=artifact["filename"],
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    )
