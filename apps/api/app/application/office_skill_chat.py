"""Owned chat/trial ingress for the registered five-layer Office capability."""

from __future__ import annotations

from dataclasses import replace
from datetime import UTC, datetime
from hashlib import sha256

from app.application.authorized_scope_service import AuthorizedScopeService
from app.application.office_skill_primary import OfficeSkillPrimary
from app.application.chat_model_sources import ChatModelSources
from app.application.model_request_runtime import ModelRequestRuntime
from app.application.office_skill_routing import build_office_route
from app.application.session_message_service import SessionMessageService
from app.domain.context.query_plan import QueryPlan
from app.domain.context.tool import ConversationContextTool
from app.domain.agent_run.models import AgentRunEnvelope
from app.domain.agent_run.delivery_v1 import CitationCatalogV1
from app.domain.agent_run.evidence_v2 import EvidenceCitationCatalogV2
from app.domain.agent_run.evidence_v3 import EvidenceCitationCatalogV3
from app.domain.query_routing.hashing import canonical_json
from app.domain.query_routing.query_envelope import QueryEnvelopeV3
from app.domain.context.attachment_analysis import AttachmentAnalysisManifestV1
from app.domain.skill_runtime.managed import ManagedSkillError
from app.domain.skill_runtime.office import OfficeSkillInvocationV1, OfficeSourceV1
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

    def materialize(self, actor, request: ChatRequest):
        self.sessions(actor.actor_id).current_revision(request.session_id)
        sources = []
        if request.requested_analysis_output_ref is not None:
            service = self.container.historical_analysis_access_service
            if service is None:
                raise ManagedSkillError("skill_verified_analysis_unavailable", status_code=409)
            artifact = service.require_exact(
                actor=actor, analysis_output_ref=request.requested_analysis_output_ref
            )
            text = verified_report_text(artifact)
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
            record, manifest_json = store.read_owned_analysis_manifest(
                ref, actor_id=actor.actor_id, session_id=request.session_id
            )
            manifest = AttachmentAnalysisManifestV1.model_validate_json(manifest_json)
            text = "\n".join(segment.text for segment in manifest.segments)
            _, original = store.read_owned_original(
                ref, actor_id=actor.actor_id, session_id=request.session_id
            )
            if (record.content_truncated or manifest.source_truncated or not text.strip()
                    or manifest.attachment_ref != ref
                    or sha256(text.encode()).hexdigest() != manifest.content_hash):
                raise ManagedSkillError("skill_attachment_incomplete", status_code=409)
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
        if not sources:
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
        return tuple(sources)

    def require_inputs(self, actor, snapshot):
        request = ChatRequest.model_validate(snapshot["request"])
        invocation = OfficeSkillInvocationV1.model_validate(snapshot["invocation"])
        if self.materialize(actor, request) != invocation.sources:
            raise ManagedSkillError("skill_input_changed", status_code=403)

    async def start(self, request, envelope, packet, *, mode="employee", idempotency_key=None,
                    model_runtime: ModelRequestRuntime | None = None,
                    model_sources: ChatModelSources | None = None):
        if not self.enabled() or request.skill_selection is None:
            raise ManagedSkillError("skill_execution_unavailable", status_code=503)
        if request.kb_id or request.resource_ids:
            raise ManagedSkillError("skill_input_scope_unsupported")
        if (not isinstance(envelope, QueryEnvelopeV3) or model_runtime is None
                or model_sources is None or model_runtime.context != envelope.network_context
                or model_sources.context != envelope.network_context or not model_sources.office):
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
        invocation = OfficeSkillInvocationV1(
            pin=pin,
            publication_revision=skill.revision,
            kind=version.adapter_kind,
            output_format=request.skill_selection.output_format,
            title=request.skill_selection.title,
            sources=self.materialize(actor, request),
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
            current = self.current_actor(envelope)
            if not self.enabled():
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

            executor = DshOfficeExecutor(
                runtime=self.agent_runtime,
                version=version,
                artifacts=self.artifacts,
                package_files=self.catalog.store.read_package(pin.skill_id, pin.revision).files,
                model_factory=model_factory,
                require_access=require_access,
                on_verifying=on_verifying,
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
            record = await self.start(request, envelope, packet,
                                      model_runtime=model_runtime, model_sources=model_sources)
            yield OfficeSkillRunEventV1(
                request_id=request_id,
                run_id=record.run_id,
                session_id=record.session_id,
                status=record.status,
                skill_pin=record.skill_pin,
                artifacts=record.artifacts,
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
                pin=version.skill_pin, output_format=formats[0], title=version.display_name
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
                context.request, envelope, packet, mode="trial",
                idempotency_key=values["idempotency_key"],
                model_runtime=context.model_runtime, model_sources=context.model_sources,
            )
            return context.run
