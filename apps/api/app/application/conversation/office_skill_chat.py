"""Owned chat/trial ingress for the registered five-layer Office capability."""

from __future__ import annotations

from dataclasses import replace
from datetime import UTC, datetime
from hashlib import sha256

from app.application.access.authorized_scope_service import AuthorizedScopeService
from app.application.orchestration.office_skill_primary import OfficeSkillPrimary
from app.application.model_access.chat_model_sources import ChatModelSources
from app.application.model_access.model_request_runtime import ModelRequestRuntime
from app.application.query_routing.office_skill_routing import build_office_route
from app.application.conversation.session_message_service import SessionMessageService
from app.domain.context.query_plan import QueryPlan
from app.domain.context.tool import ConversationContextTool
from app.domain.agent_run.models import AgentRunEnvelope
from app.domain.agent_run.delivery_v1 import CitationCatalogV1
from app.domain.agent_run.evidence_v2 import EvidenceCitationCatalogV2
from app.domain.agent_run.evidence_v3 import EvidenceCitationCatalogV3
from app.domain.query_routing.hashing import canonical_json
from app.domain.query_routing.query_envelope import QueryEnvelopeV3
from app.domain.context.attachment_analysis import AttachmentAnalysisManifestV1
from app.domain.context.chat_attachment import ChatAttachmentNotFound
from app.domain.skill_runtime.managed import ManagedSkillError
from app.domain.skill_runtime.office import (
    OFFICE_MAX_SOURCES,
    OFFICE_MAX_SOURCE_CHARS,
    OFFICE_MAX_TOTAL_SOURCE_CHARS,
    OfficeSkillInvocationV1,
    OfficeSourceV1,
)
from app.schemas.chat import ChatRequest, OfficeSkillSelectionV1
from app.schemas.events import (
    AnswerDeltaEvent,
    DoneEvent,
    ErrorEvent,
    OfficeSkillRunEventV1,
    StartEvent,
)


def office_query_plan(message: str) -> QueryPlan:
    # Explicit tasks are self-contained; previous conversation cannot widen their input.
    return QueryPlan(
        raw_query=message,
        action="pass_through",
        effective_query=message,
        relation_type="standalone",
        history_scope="none",
        router_required=True,
    )


def verified_report_text(artifact) -> str:
    """Copy verified content and Evidence-owned references without recalculation."""
    output = artifact.analysis_output
    snapshot = output.verified_snapshot
    if snapshot is None:
        raise ManagedSkillError("skill_verified_analysis_required", status_code=409)
    lines = [claim.text for claim in (*snapshot.verified_claims, *output.findings)]
    for view in output.verified_data_views:
        columns = {column.column_id: column for column in view.columns}
        for row in view.rows:
            cells = []
            for cell in row.cells:
                column = columns[cell.column_id]
                value = str(cell.value) if cell.status == "supported" else "待确认"
                unit = getattr(column, "unit", None) or ""
                cells.append(f"{column.label_key}：{value}{unit}")
            lines.append("；".join(cells))
    for item in output.limitations:
        lines.append(item.message)
    # Export only the Evidence-owned safe citation DTOs, never embedded bundles.
    catalog = artifact.citation_catalog
    if isinstance(catalog, CitationCatalogV1):
        citations = catalog.items
    elif isinstance(catalog, (EvidenceCitationCatalogV2, EvidenceCitationCatalogV3)):
        citations = catalog.citations
    else:
        raise ManagedSkillError("skill_citation_catalog_unsupported", status_code=409)
    for item in citations:
        lines.append(f"来源引用：{canonical_json(item.model_dump(mode='json', exclude_none=True))}")
    if not lines:
        raise ManagedSkillError("skill_verified_analysis_empty", status_code=409)
    return "\n".join(lines)


class OfficeSkillChat:
    def __init__(
        self,
        container,
        settings,
        *,
        identity,
        catalog,
        operations,
        artifacts,
        enabled,
        runtime_data_profile_id,
    ):
        self.container, self.settings, self.identity = container, settings, identity
        self.catalog, self.operations, self.artifacts, self.enabled = (
            catalog,
            operations,
            artifacts,
            enabled,
        )
        self.runtime_data_profile_id = runtime_data_profile_id
        self.runs = None
        self.scope = AuthorizedScopeService(
            container.agent_run_registry,
            registry_provider=container.scope_registry_provider,
            temporary_attachment_scope_resolver=container.temporary_attachment_scope_resolver,
        )

    def sessions(self, actor_id):
        return SessionMessageService(
            self.container.session_message_store, owned_mode=True, actor_id=actor_id
        )

    def current_actor(self, envelope):
        context = envelope.actor_context
        session = self.identity.store.get_session(context.auth_session_id)
        actor = self.identity.authorization.resolve_actor(context.actor_id)
        if (
            session is None
            or session.user_id != context.actor_id
            or session.revoked_at is not None
            or session.expires_at <= datetime.now(UTC)
            or actor.authorization_revision != context.authorization_revision
        ):
            raise ManagedSkillError("skill_identity_changed", status_code=403)
        return replace(actor, credential_kind="auth_session")

    def materialize(self, actor, request: ChatRequest, *, include_current_text=True):
        self.sessions(actor.actor_id).current_revision(request.session_id)
        has_material = bool(request.attachment_refs or request.requested_analysis_output_ref)
        include_text = bool(request.message.strip()) and (include_current_text or not has_material)
        if len(request.attachment_refs) + bool(
            request.requested_analysis_output_ref
        ) + include_text > OFFICE_MAX_SOURCES or (
            include_text and len(request.message) > OFFICE_MAX_SOURCE_CHARS
        ):
            raise ManagedSkillError("skill_input_limit_exceeded")
        sources = []
        if request.requested_analysis_output_ref is not None:
            service = self.container.historical_analysis_access_service
            if service is None:
                raise ManagedSkillError("skill_verified_analysis_unavailable", status_code=409)
            artifact = service.require_exact(
                actor=actor, analysis_output_ref=request.requested_analysis_output_ref
            )
            text = verified_report_text(artifact)
            if len(text) > OFFICE_MAX_SOURCE_CHARS:
                raise ManagedSkillError("skill_input_limit_exceeded")
            sources.append(
                OfficeSourceV1(
                    source_id=artifact.analysis_output.analysis_output_id,
                    source_kind="verified_analysis",
                    source_version=str(artifact.analysis_output.revision),
                    content_sha256=artifact.content_hash,
                    text=text,
                    text_sha256=sha256(text.encode()).hexdigest(),
                    actor_id=actor.actor_id,
                    session_id=request.session_id,
                    locator=f"analysis:{artifact.analysis_output.analysis_output_id}",
                    verified_analysis_id=artifact.analysis_output.analysis_output_id,
                )
            )
        for ref in request.attachment_refs:
            store = self.container.chat_attachment_store
            try:
                record, manifest_json = store.read_owned_analysis_manifest(
                    ref, actor_id=actor.actor_id, session_id=request.session_id
                )
                _, original = store.read_owned_original(
                    ref, actor_id=actor.actor_id, session_id=request.session_id
                )
            except ChatAttachmentNotFound as exc:
                # Missing, revoked and changed originals share the same non-disclosing refusal.
                raise ManagedSkillError("skill_input_unavailable", status_code=404) from exc
            manifest = AttachmentAnalysisManifestV1.model_validate_json(manifest_json)
            text = "\n".join(segment.text for segment in manifest.segments)
            if len(text) > OFFICE_MAX_SOURCE_CHARS:
                raise ManagedSkillError("skill_input_limit_exceeded")
            if (
                record.content_truncated
                or manifest.source_truncated
                or not text.strip()
                or manifest.attachment_ref != ref
                or sha256(text.encode()).hexdigest() != manifest.content_hash
            ):
                raise ManagedSkillError("skill_attachment_incomplete", status_code=409)
            workbook_plan = (
                request.skill_selection.workbook_plan if request.skill_selection else None
            )
            if workbook_plan is not None:
                from app.infrastructure.office_workbook_execution import project_workbook_source

                selection = next((i for i in workbook_plan.inputs if i.source_id == ref), None)
                if selection is None or {i.source_id for i in workbook_plan.inputs} != set(
                    request.attachment_refs
                ):
                    raise ManagedSkillError("skill_workbook_scope_invalid", status_code=403)
                try:
                    text = project_workbook_source(
                        original, source_ref=ref, selection=selection, plan=workbook_plan
                    )
                except ValueError as exc:
                    raise ManagedSkillError(
                        "skill_workbook_input_invalid", status_code=409
                    ) from exc
                if len(text) > OFFICE_MAX_SOURCE_CHARS:
                    raise ManagedSkillError("skill_input_limit_exceeded")
            sources.append(
                OfficeSourceV1(
                    source_id=ref,
                    source_kind="owned_attachment",
                    source_version=record.created_at,
                    content_sha256=sha256(original).hexdigest(),
                    text=text,
                    text_sha256=sha256(text.encode()).hexdigest(),
                    actor_id=actor.actor_id,
                    session_id=request.session_id,
                    locator=f"attachment:{ref}",
                    attachment_ref=ref,
                )
            )
        if include_text:
            text = request.message
            digest = sha256(text.encode()).hexdigest()
            sources.append(
                OfficeSourceV1(
                    source_id=f"office-text:{digest}",
                    source_kind="owned_text",
                    source_version="owned-office-input.v1",
                    content_sha256=digest,
                    text=text,
                    text_sha256=digest,
                    actor_id=actor.actor_id,
                    session_id=request.session_id,
                    locator="user-input",
                )
            )
        if (
            not sources
            or sum(len(source.text) for source in sources) > OFFICE_MAX_TOTAL_SOURCE_CHARS
        ):
            raise ManagedSkillError("skill_input_limit_exceeded")
        return tuple(sources)

    def require_inputs(self, actor, snapshot):
        request = ChatRequest.model_validate(snapshot["request"])
        invocation = OfficeSkillInvocationV1.model_validate(snapshot["invocation"])
        # Existing persisted runs predate current-message inclusion alongside files.
        include_text = any(source.source_kind == "owned_text" for source in invocation.sources)
        if (
            self.materialize(actor, request, include_current_text=include_text)
            != invocation.sources
        ):
            raise ManagedSkillError("skill_input_changed", status_code=403)
        if invocation.workbook_plan is not None:
            from app.infrastructure.office_workbook_execution import bind_workbook

            if (
                bind_workbook(invocation.workbook_plan, invocation.sources)
                != invocation.workbook_binding
            ):
                raise ManagedSkillError("skill_input_changed", status_code=403)

    async def start(
        self,
        request,
        envelope,
        packet,
        *,
        mode="employee",
        idempotency_key=None,
        model_runtime: ModelRequestRuntime | None = None,
        model_sources: ChatModelSources | None = None,
    ):
        if not self.enabled() or request.skill_selection is None:
            raise ManagedSkillError("skill_execution_unavailable", status_code=503)
        if request.kb_id or request.resource_ids:
            raise ManagedSkillError("skill_input_scope_unsupported")
        if (
            not isinstance(envelope, QueryEnvelopeV3)
            or model_runtime is None
            or model_sources is None
            or model_runtime.context != envelope.network_context
            or model_sources.context != envelope.network_context
            or not model_sources.office
        ):
            raise ManagedSkillError("network_context_required", status_code=409)
        if request.requested_analysis_output_ref is not None:
            raise ManagedSkillError("skill_analysis_egress_unavailable", status_code=409)
        actor = self.current_actor(envelope)
        pin = request.skill_selection.pin
        if mode == "trial":
            self.catalog._actor(actor, "system.platform.manage")
            version, state = self.catalog.store.get_version(pin.skill_id, pin.revision)
            if (
                version.skill_pin != pin
                or state.status == "disabled"
                or state.compatibility != "ready"
            ):
                raise ManagedSkillError("skill_trial_unavailable", status_code=409)
        else:
            version = self.catalog.authorize(actor, pin)
        if version.origin != "dsh_official":
            raise ManagedSkillError("skill_package_model_scope_unavailable", status_code=409)
        if self.catalog.health_reasons(version):
            raise ManagedSkillError("skill_execution_unavailable", status_code=503)
        skill = self.catalog.store.get_skill(pin.skill_id)
        workbook_plan = request.skill_selection.workbook_plan
        from app.application.query_routing.office_workbook_planning import confirm_workbook_proposal

        proposal = confirm_workbook_proposal(self, request, envelope)
        if version.adapter_kind == "table_processing":
            if not getattr(self.settings.flags, "office_table_processing_v1", False):
                raise ManagedSkillError("skill_table_processing_disabled", status_code=503)
            if workbook_plan is None:
                raise ManagedSkillError("skill_workbook_plan_required", status_code=409)
            if request.skill_selection.output_format != "xlsx":
                raise ManagedSkillError("skill_workbook_format_unsupported")
        elif workbook_plan is not None:
            raise ManagedSkillError("skill_workbook_plan_not_applicable")
        sources = self.materialize(actor, request)
        if workbook_plan is not None and workbook_plan.output_mode == "baseline_copy":
            if not getattr(self.settings.flags, "office_workbook_copy_v1", False):
                raise ManagedSkillError("skill_workbook_copy_disabled", status_code=409)
            if "office-copy-core.py" not in version.resource_hashes:
                raise ManagedSkillError("skill_workbook_copy_disabled", status_code=409)
            baseline = next(i for i in workbook_plan.inputs if i.role == "baseline")
            record, _ = self.container.chat_attachment_store.read_owned_original(
                baseline.source_id, actor_id=actor.actor_id, session_id=request.session_id
            )
            if not record.file_name.lower().endswith(".xlsx"):
                raise ManagedSkillError("skill_workbook_copy_xlsx_required", status_code=409)
        workbook_binding = None
        if workbook_plan is not None:
            from app.infrastructure.office_workbook_execution import (
                bind_workbook,
                workbook_projections,
                expected_workbook,
            )

            try:
                workbook_binding = bind_workbook(workbook_plan, sources)
                # Invalid mappings must fail before task creation or model calls.
                expected_workbook(workbook_plan, workbook_projections(workbook_plan, sources))
            except ValueError as exc:
                raise ManagedSkillError("skill_workbook_plan_invalid", status_code=409) from exc
        invocation = OfficeSkillInvocationV1(
            pin=pin,
            publication_revision=skill.revision,
            kind=version.adapter_kind,
            output_format=request.skill_selection.output_format,
            title=request.skill_selection.title,
            sources=sources,
            parameters={"verification": "structured_meeting.v1"}
            if version.adapter_kind == "meeting_minutes"
            and getattr(self.settings.flags, "office_structured_meeting_v1", False)
            else {},
            workbook_plan=workbook_plan,
            workbook_binding=workbook_binding,
        )
        if proposal is not None:
            invocation = invocation.model_copy(
                update={
                    "parameters": {
                        **invocation.parameters,
                        "preparation_model_calls": str(proposal.model_calls_used),
                        "preparation_elapsed_ms": str(proposal.elapsed_ms),
                    }
                }
            )
        model_sources.require_office_inputs(invocation)
        snapshot = {
            "request": request.model_dump(
                mode="json",
                include={
                    "message",
                    "session_id",
                    "attachment_refs",
                    "requested_analysis_output_ref",
                    "delivery_preference",
                    "skill_selection",
                },
            ),
            "invocation": invocation.model_dump(mode="json"),
        }

        def require_access(*_):
            from app.domain.observability.sink import require_recording_available

            require_recording_available()
            current = self.current_actor(envelope)
            if not self.enabled():
                raise ManagedSkillError("skill_execution_unavailable", status_code=503)
            if (
                invocation.workbook_plan is not None
                and not self.settings.flags.office_table_processing_v1
            ):
                raise ManagedSkillError("skill_table_processing_disabled", status_code=503)
            if (
                invocation.workbook_plan is not None
                and invocation.workbook_plan.output_mode == "baseline_copy"
                and not getattr(self.settings.flags, "office_workbook_copy_v1", False)
            ):
                raise ManagedSkillError("skill_workbook_copy_disabled", status_code=503)
            if invocation.parameters.get("verification") == "structured_meeting.v1" and not getattr(
                self.settings.flags, "office_structured_meeting_v1", False
            ):
                raise ManagedSkillError("skill_execution_unavailable", status_code=503)
            if mode == "trial":
                self.catalog._actor(current, "system.platform.manage")
                current_version, current_state = self.catalog.store.get_version(
                    pin.skill_id, pin.revision
                )
                if current_version.skill_pin != pin or current_state.status == "disabled":
                    raise ManagedSkillError("skill_not_available", status_code=404)
            else:
                self.catalog.authorize(current, pin, require_active_version=False)
            # The request retains its exact pin and original publication provenance.
            # A newer head or another user's grant must not retarget this job.
            # Current enabled/version/grant checks above still revoke access.
            self.require_inputs(current, snapshot)

        compiled = build_office_route(
            envelope=envelope,
            packet=packet,
            invocation=invocation,
            scope_service=self.scope,
            resource_authorization=self.container.resource_authorization_runtime_service,
            goal_registry=self.container.goal_registry,
            require_authorized_inputs=require_access,
            workspace_id=self.settings.canonical_organization_id,
            runtime_data_profile_id=self.runtime_data_profile_id,
            policy_snapshot_version=envelope.runtime_snapshot.configuration_version,
            enabled=self.enabled(),
        )
        if proposal is not None:
            from app.domain.skill_runtime.office import OFFICE_MAX_ELAPSED_MS

            compiled = compiled.model_copy(
                update={"max_elapsed_ms": OFFICE_MAX_ELAPSED_MS - proposal.elapsed_ms}
            )

        def model_factory(current_invocation):
            if current_invocation != invocation:
                raise ManagedSkillError("skill_input_changed", status_code=403)
            require_access()
            model_sources.require_office_inputs(current_invocation)
            return model_runtime.resolve("answer", None)

        from app.infrastructure.llm.generator import LLMGenerationError

        try:
            # Metadata validation does not read credentials or send model input.
            model_factory(invocation).office_binding_metadata()
        except LLMGenerationError:
            raise ManagedSkillError("skill_model_unavailable", status_code=503) from None

        def primary_factory(on_verifying):
            from app.infrastructure.office_dsh_executor import DshOfficeExecutor

            def copy_source_reader(source_ref):
                require_access()
                selected = next(i for i in invocation.workbook_plan.inputs if i.role == "baseline")
                if (
                    invocation.workbook_plan.output_mode != "baseline_copy"
                    or selected.source_id != source_ref
                ):
                    raise ManagedSkillError("skill_workbook_scope_invalid", status_code=403)
                # Existing owner-scoped whole-original read also governs whole-copy delivery.
                return self.container.chat_attachment_store.read_owned_original(
                    source_ref, actor_id=actor.actor_id, session_id=request.session_id
                )[1]

            executor = DshOfficeExecutor(
                runtime=self.agent_runtime,
                version=version,
                artifacts=self.artifacts,
                package_files=self.catalog.store.read_package(pin.skill_id, pin.revision).files,
                model_factory=model_factory,
                require_access=require_access,
                on_verifying=on_verifying,
                **(
                    {"copy_source_reader": copy_source_reader}
                    if invocation.workbook_plan is not None
                    and invocation.workbook_plan.output_mode == "baseline_copy"
                    else {}
                ),
            )
            return OfficeSkillPrimary(executor, require_access=require_access, enabled=self.enabled)

        return await self.runs.start(
            actor,
            compiled,
            mode=mode,
            idempotency_key=idempotency_key
            or request.client_correlation_id
            or envelope.request_context.request_id,
            input_snapshot=snapshot,
            primary_factory=primary_factory,
        )

    async def stream(self, request, envelope, packet, *, model_runtime=None, model_sources=None):
        request_id = envelope.request_context.request_id
        yield StartEvent(
            request_id=request_id,
            session_id=request.session_id,
            timestamp=datetime.now(UTC).isoformat(),
        )
        try:
            record = await self.start(
                request, envelope, packet, model_runtime=model_runtime, model_sources=model_sources
            )
            yield OfficeSkillRunEventV1(
                request_id=request_id,
                run_id=record.run_id,
                session_id=record.session_id,
                status=record.status,
                skill_pin=record.skill_pin,
                artifacts=record.artifacts,
                workbook_summary=record.workbook_summary,
                error_code=record.error_code,
            )
            yield AnswerDeltaEvent(content="已创建办公任务，可在任务卡查看进度和验证后的文件。")
        except Exception as exc:
            code = getattr(exc, "code", "skill_execution_unavailable")
            yield ErrorEvent(
                code=code, message="办公任务未能启动，请检查技能授权、材料和执行环境。"
            )
        yield DoneEvent(request_id=request_id, latency_ms=0)

    async def trial(self, actor, version, values):
        request_context = values.get("_request_context")
        if not callable(request_context):
            raise ManagedSkillError("skill_session_required", status_code=403)
        formats = values["output_formats"]
        if len(formats) != 1 or formats[0] not in {"docx", "pptx", "xlsx"}:
            raise ManagedSkillError("skill_trial_format_unsupported")
        reference = values.get("requested_analysis_output_ref")
        request = ChatRequest(
            message=values["message"],
            session_id=values["session_id"],
            attachment_refs=list(values["attachment_refs"]),
            workspace_mode="auto",
            requested_analysis_output_ref=reference,
            delivery_preference="report" if reference else "answer",
            skill_selection=OfficeSkillSelectionV1(
                pin=version.skill_pin,
                output_format=formats[0],
                title=version.display_name,
                workbook_plan=values.get("workbook_plan"),
                workbook_proposal_ref=values.get("workbook_proposal_ref"),
                workbook_proposal_revision=values.get("workbook_proposal_revision"),
            ),
        )
        async with request_context(request) as context:
            envelope = context.envelope
            if envelope.actor_context.actor_id != actor.actor_id:
                raise ManagedSkillError("skill_session_required", status_code=403)
            packet = ConversationContextTool().build_packet(
                envelope=AgentRunEnvelope(
                    request_id=envelope.request_context.request_id,
                    session_id=request.session_id,
                    workspace_mode=request.workspace_mode,
                    raw_query=request.message,
                    release_id=envelope.runtime_snapshot.release_id,
                ),
                full_history=[],
                query_plan=office_query_plan(request.message),
            )
            context.run = await self.start(
                context.request,
                envelope,
                packet,
                mode="trial",
                idempotency_key=values["idempotency_key"],
                model_runtime=context.model_runtime,
                model_sources=context.model_sources,
            )
            return context.run
