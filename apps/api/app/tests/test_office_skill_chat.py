"""Real identity/session/catalog/issuer/five-layer integration; fake Agent executor."""

import asyncio
import json
from contextlib import asynccontextmanager
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from hashlib import sha256
from io import BytesIO
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

import pytest
from docx import Document
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api import managed_skills as api
from app.application.skills import managed_skill_setup as setup
from app.application.access.identity_service import IdentityService
from app.application.access.historical_analysis_access import (
    HistoricalAnalysisAccessService,
    HistoricalAnalysisAccessDenied,
)
from app.application.conversation.legacy_chat_ingress_adapter import LegacyChatIngressAdapter
from app.application.conversation.office_skill_chat import office_query_plan
from app.application.model_access.chat_model_sources import ChatModelSources
from app.application.access.network_source_service import NetworkSourceService
from app.application.conversation.server_memory_service import PreparedServerMemory
from app.api.office_trial_runtime import OfficeTrialContext
from app.application.orchestration.office_skill_primary import OfficeSkillPrimary
from app.application.query_routing.office_skill_routing import (
    register_office_capability,
    register_office_goal,
)
from app.application.query_routing.query_envelope_service import QueryEnvelopeService
from app.application.access.resource_authorization_runtime_service import (
    ResourceAuthorizationRuntimeService,
)
from app.application.observability.runtime_snapshot_provider import RuntimeSnapshotProvider
from app.application.conversation.session_message_service import SessionMessageService
from app.application.query_routing.temporary_attachment_scope_resolver import (
    TemporaryAttachmentScopeResolver,
)
from app.core.app_config import AppConfig
from app.domain.agent_run.models import AgentRunEnvelope
from app.domain.agent_run.registry import AgentRunRegistry, RolePolicy, SourceRegistration
from app.domain.context.tool import ConversationContextTool
from app.domain.network_policy.contracts import ResolvedNetworkContextV1
from app.domain.identity.models import UserRole
from app.domain.query_routing.goal_registry import GoalDefinition, GoalRegistry
from app.domain.skill_runtime.managed import ManagedSkillError
from app.infrastructure.office_document_executor import (
    OfficeOperationFile,
    OfficeOperationResult,
    OfficeDocumentExecutor,
)
from app.infrastructure.persistence.db import init_db, make_engine, make_session_factory
from app.infrastructure.persistence.identity_store import IdentityStore
from app.infrastructure.persistence.sqlite_resource_authorization_store import (
    SqliteResourceAuthorizationStore,
)
from app.infrastructure.persistence.sqlite_session_message_store import SqliteSessionMessageStore
from app.infrastructure.persistence.sqlite_historical_analysis_store import (
    SqliteHistoricalAnalysisStore,
)
from app.infrastructure.storage.chat_attachment_store import FileChatAttachmentStore
from app.schemas.chat import ChatRequest, OfficeSkillSelectionV1
from app.tests.test_temporary_attachment_scope_resolver import _entry
from app.tests.test_historical_analysis_artifacts import _artifact, _actor, _revalidator
from app.tests.test_office_document_executor import real_operations  # noqa: F401

ATTACHMENT_REF = "att_" + "1" * 32


@pytest.fixture
def rig(tmp_path, monkeypatch, reuse_synthetic=False):
    engine = make_engine(f"sqlite:///{(tmp_path / 'application.db').as_posix()}")
    init_db(engine)
    sessions = make_session_factory(engine)
    identity = IdentityService(IdentityStore(sessions))
    principals = {}
    for name, role in (
        ("admin", UserRole.ADMIN),
        ("employee", UserRole.ANALYST),
        ("other", UserRole.ANALYST),
    ):
        user = identity.store.get_user_by_username(name) if reuse_synthetic else None
        if reuse_synthetic and user is None:
            raise RuntimeError("probe_synthetic_identity_missing")
        if user is None:
            user = identity.store.create_user(
                username=name,
                display_name=name,
                password_hash="unused-test-hash",
                role=role,
                email=None,
                department=None,
                must_change_password=False,
                created_by=None,
            )
        token_hash = f"test-{name}-{uuid4().hex}" if reuse_synthetic else f"test-{name}"
        identity.store.create_session(
            user_id=user.user_id,
            token_hash=token_hash,
            expires_at=datetime.now(UTC) + timedelta(hours=1),
        )
        principals[name] = identity.store.get_principal_by_token_hash(token_hash)
    chat_store = SqliteSessionMessageStore(sessions)
    for name, principal in principals.items():
        if reuse_synthetic and any(
            item.session_id == f"chat-{name}"
            for item in chat_store.list_sessions(actor_id=principal.user_id)
        ):
            continue
        SessionMessageService(
            chat_store, owned_mode=True, actor_id=principal.user_id
        ).create_session(session_type="dialogue", title=name, session_id=f"chat-{name}")
    registry = register_office_capability(
        AgentRunRegistry(
            roles={
                name: RolePolicy(capabilities={"knowledge_search"}) for name in ("admin", "analyst")
            },
            sources=[
                SourceRegistration(
                    source_id="kb-fixture", source_type="knowledge", status="enabled"
                )
            ],
        ),
        enabled=True,
    )
    app_config = AppConfig(analytics={"source_profile": "office-fixture"})
    settings = SimpleNamespace(
        flags=SimpleNamespace(
            managed_skills_v1=True,
            office_skill_execution_v1=True,
            office_trial_acceptance_v1=False,
        ),
        office_python_executable="unused",
        office_resource_cache=tmp_path / "resources",
        office_artifact_root=tmp_path / "office",
        canonical_organization_id="organization-default",
    )
    attachment_store = FileChatAttachmentStore(tmp_path / "attachments")
    container = SimpleNamespace(
        state_sessions=sessions,
        session_message_store=chat_store,
        resource_authorization_runtime_mode="enforce",
        agent_run_registry=registry,
        scope_registry_provider=None,
        temporary_attachment_scope_resolver=TemporaryAttachmentScopeResolver(attachment_store),
        chat_attachment_store=attachment_store,
        historical_analysis_access_service=None,
        resource_authorization_runtime_service=ResourceAuthorizationRuntimeService(
            mode="enforce",
            authorization_store=SqliteResourceAuthorizationStore(
                sessions, canonical_organization_id="organization-default"
            ),
            authorization_context_reader=identity.store.roles,
        ),
        runtime_snapshot_provider=RuntimeSnapshotProvider(
            release_id="release-test", registry=registry, app_config=app_config
        ),
        query_envelope_service=QueryEnvelopeService(),
        legacy_chat_ingress_adapter=LegacyChatIngressAdapter(),
        goal_registry=register_office_goal(
            GoalRegistry(
                registry_version="goals-test",
                goals=(
                    GoalDefinition(goal_type="conversation.social_reply", domain="conversation"),
                ),
            ),
            enabled=True,
        ),
    )
    resource_path = tmp_path / "official-skill.md"
    resource_path.write_bytes(
        b"---\nname: office\ndescription: fixture official reference\n---\nOriginal bytes\n"
    )
    operations = SimpleNamespace(started=None, release=None, calls=0)

    async def generate(fmt, blocks, *, cancellation, run_id):
        operations.calls += 1
        if operations.started:
            operations.started.set()
        if operations.release:
            await operations.release.wait()
        document = Document()
        for block in blocks:
            document.add_paragraph(block.text)
        buffer = BytesIO()
        document.save(buffer)
        data = buffer.getvalue()
        return OfficeOperationResult(
            files=(
                OfficeOperationFile(
                    name="result.docx",
                    format="docx",
                    media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                    data=data,
                    sha256=sha256(data).hexdigest(),
                    backend="fixture",
                    missing_fonts=(),
                ),
            )
        )

    async def cleanup(_):
        pass

    operations.generate, operations.cleanup_interrupted = generate, cleanup
    operations.health = lambda: {"office/SKILL.md": sha256(resource_path.read_bytes()).hexdigest()}
    operations.official_skill_files = lambda: (("office/SKILL.md", resource_path.read_bytes()),)
    operations.resources = operations.health
    operations.resolved_resources = lambda _: operations.health()
    operations.cleanup_derivatives = lambda: None
    monkeypatch.setattr(setup, "DshOfficeRuntime", lambda _, **kwargs: operations)

    class FakeAgentExecutor(OfficeDocumentExecutor):
        def __init__(self, *, runtime, version, package_files, model_factory, **kwargs):
            self.model_factory = model_factory
            super().__init__(operations=operations, **kwargs)

        async def execute(self, invocation, *, binding, cancellation):
            self.model_factory(invocation)
            return await super().execute(invocation, binding=binding, cancellation=cancellation)

    monkeypatch.setattr(
        "app.infrastructure.office_dsh_executor.DshOfficeExecutor", FakeAgentExecutor
    )
    monkeypatch.setattr(setup, "get_settings", lambda: settings)
    setup.configure_managed_skills(container, settings, app_config)
    operations.errors = []
    original_guard = container.office_skill_chat.require_inputs

    def checked_guard(current, snapshot):
        try:
            return original_guard(current, snapshot)
        except Exception as exc:
            operations.errors.append(repr(exc))
            raise

    container.managed_skill_run_service._require_inputs = checked_guard
    primary_run = OfficeSkillPrimary.run

    async def checked_primary(primary, *args, **kwargs):
        try:
            return await primary_run(primary, *args, **kwargs)
        except Exception as exc:
            operations.errors.append(repr(exc))
            raise

    monkeypatch.setattr(OfficeSkillPrimary, "run", checked_primary)
    yield SimpleNamespace(
        container=container,
        catalog=container.managed_skill_catalog_service,
        runs=container.managed_skill_run_service,
        bridge=container.office_skill_chat,
        identity=identity,
        principals=principals,
        settings=settings,
        operations=operations,
        attachments=attachment_store,
    )
    engine.dispose()


def actor(rig, name):
    return rig.identity.authorization.resolve(rig.principals[name])


async def publish(rig, *, grant=True, kind="meeting_minutes"):
    catalog = rig.catalog
    admin = actor(rig, "admin")
    version = catalog.register_official(admin, kind)
    catalog.check(admin, version.skill_pin, expected_revision=1)
    trial = await catalog.trial(
        admin,
        version.skill_pin,
        {
            "_request_context": lambda request: model_context(rig, request, "admin"),
            "output_formats": ["docx"],
            "message": "会议决定：本周完成验收。",
            "session_id": "chat-admin",
            "attachment_refs": [],
            "idempotency_key": f"trial-{version.skill_pin.revision}",
        },
    )
    trial = await rig.runs.wait(trial.run_id)
    assert trial.status == "succeeded", (trial.error_code, rig.operations.errors)
    state = catalog.store.get_version(version.skill_pin.skill_id, version.skill_pin.revision)[1]
    skill = catalog.publish(
        admin,
        version.skill_pin,
        expected_revision=catalog.store.get_skill(version.skill_pin.skill_id).revision,
        expected_state_revision=state.revision,
    )
    if grant:
        catalog.replace_grants(
            admin,
            skill.skill_id,
            ({"subject_type": "USER", "subject_id": rig.principals["employee"].user_id},),
            expected_revision=skill.revision,
        )
    return version


@asynccontextmanager
async def model_context(rig, request, name):
    """Model/source doubles only; the HTTP network-policy tests use real publication."""
    current = actor(rig, name)
    runtime = rig.container.runtime_snapshot_provider.freeze()
    request_id = str(uuid4())
    request = request.model_copy(
        update={
            "network_contract_version": "network-policy.v1",
            "answer_method": "cloud",
            "expected_network_binding_revision": 1,
        }
    )
    network = ResolvedNetworkContextV1(
        schema_version="resolved-network-context.v1",
        request_id=request_id,
        trace_id=request_id,
        actor_id=current.actor_id,
        auth_session_id=rig.principals[name].session_id,
        workspace_id=rig.settings.canonical_organization_id,
        conversation_session_id=request.session_id,
        network_binding_revision=1,
        answer_method="cloud",
        recipient_set_hash="a" * 64,
        release_id=runtime.release_id,
        data_profile_version=runtime.data_profile_version,
        source_binding_version=runtime.source_binding_version,
        model_access_release_id="model-test",
        authorization_revision=current.authorization_revision,
        network_policy_revision=1,
    )
    envelope = rig.container.query_envelope_service.build(
        rig.container.legacy_chat_ingress_adapter.to_ingress(request),
        principal=rig.principals[name],
        authorization_context=current,
        session_revisions=rig.bridge.sessions(current.actor_id),
        runtime_snapshot=runtime,
        request_id=request_id,
        root_span_id="span-test",
        restricted_snapshot_enabled=False,
        network_context=network,
    )
    sessions = rig.bridge.sessions(current.actor_id)
    correlation = uuid4().hex
    started = sessions.begin_turn(
        request.session_id,
        correlation_id=correlation,
        role="user",
        content=request.message,
        expected_revision=sessions.current_revision(request.session_id),
        lease_seconds=60,
    )
    prepared = PreparedServerMemory(
        mode="primary",
        request=request,
        correlation_id=correlation,
        user_revision=started.session_revision,
        user_message=started.user_message,
        history_messages=started.history_messages,
    )
    source_service = NetworkSourceService(
        None,
        None,
        rig.container.temporary_attachment_scope_resolver,
        current_actor=rig.identity.authorization.resolve_actor,
        readable_kb_ids=lambda _: (),
        document_readable=lambda *_: False,
        original_scope_contains=lambda *_: True,
        current_destination_bindings=lambda: (),
        read_attachment_original=lambda ref, owner, session: rig.attachments.read_owned_original(
            ref, actor_id=owner, session_id=session
        ),
    )
    bindings = (
        rig.container.temporary_attachment_scope_resolver.resolve(
            actor_id=current.actor_id,
            session_id=request.session_id,
            attachment_refs=request.attachment_refs,
        ).manifest_bindings
        if request.attachment_refs
        else ()
    )
    sources = ChatModelSources(
        network,
        prepared,
        source_service,
        require_owned=lambda: sessions.current_revision(request.session_id),
        attachments=bindings,
    )
    context = OfficeTrialContext(
        request,
        envelope,
        SimpleNamespace(
            context=network,
            resolve=lambda *_: SimpleNamespace(
                office_binding_metadata=lambda: {
                    "model": "synthetic",
                    "context_tokens": 32768,
                    "max_output_tokens": 4096,
                }
            ),
        ),
        sources,
    )
    try:
        yield context
    finally:
        if context.run is not None:
            sessions.complete_turn(
                request.session_id,
                correlation_id=correlation,
                content="queued",
                citations=None,
                request_id=request_id,
                expected_revision=prepared.user_revision,
            )
        else:
            sessions.fail_turn(
                request.session_id, correlation_id=correlation, error_code="test-denied"
            )


async def start(rig, version, *, name="employee", attachment=False):
    request = ChatRequest(
        message="会议决定：本周完成验收。",
        session_id=f"chat-{name}",
        workspace_mode="auto",
        attachment_refs=[ATTACHMENT_REF] if attachment else [],
        skill_selection=OfficeSkillSelectionV1(
            pin=version.skill_pin, output_format="docx", title="会议纪要"
        ),
    )
    async with model_context(rig, request, name) as context:
        context.run = await start_context(rig, context)
        return context.run


async def start_context(rig, context):
    request, envelope = context.request, context.envelope
    packet = ConversationContextTool().build_packet(
        envelope=AgentRunEnvelope(
            request_id=envelope.request_context.request_id,
            session_id=request.session_id,
            workspace_mode="auto",
            raw_query=request.message,
            release_id=envelope.runtime_snapshot.release_id,
        ),
        full_history=[],
        query_plan=office_query_plan(request.message),
    )
    return await rig.bridge.start(
        request,
        envelope,
        packet,
        model_runtime=context.model_runtime,
        model_sources=context.model_sources,
    )


@pytest.mark.anyio
@pytest.mark.parametrize(
    "enabled,code",
    [(False, "skill_table_processing_disabled"), (True, "skill_workbook_plan_required")],
)
async def test_workbook_trial_gate_runs_before_task_or_model(rig, enabled, code):
    admin = actor(rig, "admin")
    version = rig.catalog.register_official(admin, "table_processing")
    rig.catalog.check(admin, version.skill_pin, expected_revision=1)
    rig.settings.flags.office_table_processing_v1 = enabled
    with pytest.raises(ManagedSkillError, match=code):
        await rig.catalog.trial(
            admin,
            version.skill_pin,
            {
                "_request_context": lambda request: model_context(rig, request, "admin"),
                "output_formats": ["xlsx"],
                "message": "按明确字段补列",
                "session_id": "chat-admin",
                "attachment_refs": [],
                "idempotency_key": "table-preflight",
            },
        )
    assert rig.operations.calls == 0


@pytest.mark.anyio
@pytest.mark.parametrize("kind", ["meeting_minutes", "source_report"])
async def test_full_trial_publish_user_grant_employee_delivery_and_api_isolation(rig, kind):
    version = await publish(rig, kind=kind)
    # Platform administration alone does not grant employee execution.
    with pytest.raises(ManagedSkillError, match="skill_not_available"):
        await start(rig, version, name="admin")
    queued = await start(rig, version)
    result = await rig.runs.wait(queued.run_id)
    assert result.status == "succeeded", result.model_dump()
    assert [event.status for event in result.events] == [
        "queued",
        "running",
        "verifying",
        "succeeded",
    ]
    app = FastAPI()
    app.include_router(api.chat_router)
    app.dependency_overrides[api.get_container] = lambda: rig.container
    app.dependency_overrides[api.get_authorization_context] = lambda: actor(rig, "employee")
    path = (
        f"/api/chat/managed-skills/runs/{result.run_id}/artifacts/{result.artifacts[0].artifact_id}"
    )
    with TestClient(app) as client:
        response = client.get(path, params={"sessionId": "chat-employee"})
        assert response.status_code == 200 and response.content[:2] == b"PK"
        assert response.headers["cache-control"] == "no-store"
        assert client.get(path, params={"sessionId": "chat-other"}).status_code == 404
        app.dependency_overrides[api.get_authorization_context] = lambda: actor(rig, "other")
        assert client.get(path, params={"sessionId": "chat-employee"}).status_code == 404
    skill = rig.catalog.store.get_skill(version.skill_pin.skill_id)
    rig.catalog.replace_grants(
        actor(rig, "admin"), skill.skill_id, (), expected_revision=skill.revision
    )
    with pytest.raises(ManagedSkillError, match="skill_not_available"):
        rig.runs.download(
            actor(rig, "employee"), result.run_id, "chat-employee", result.artifacts[0].artifact_id
        )


@pytest.mark.anyio
async def test_existing_run_retains_old_pin_after_new_publication(rig):
    first = await publish(rig)
    started, release = asyncio.Event(), asyncio.Event()
    rig.operations.started, rig.operations.release = started, release
    pending = await start(rig, first)
    await asyncio.wait_for(started.wait(), 2)
    rig.operations.started, rig.operations.release = None, None
    newer = await publish(rig, grant=False)
    assert newer.skill_pin.revision == first.skill_pin.revision + 1
    release.set()
    result = await rig.runs.wait(pending.run_id)
    assert result.status == "succeeded", result.model_dump()
    assert result.skill_pin == first.skill_pin
    assert rig.runs.download(
        actor(rig, "employee"), result.run_id, "chat-employee", result.artifacts[0].artifact_id
    )[1]
    with pytest.raises(ManagedSkillError, match="skill_not_available"):
        await start(rig, first)


@pytest.mark.anyio
async def test_owned_attachment_hash_change_blocks_download_and_disabling_blocks_execution(rig):
    version = await publish(rig)
    raw = "会议决定：采购 10 台设备。".encode()
    record, manifest = _entry(
        ATTACHMENT_REF,
        actor_id=rig.principals["employee"].user_id,
        session_id="chat-employee",
        content_hash=sha256(raw).hexdigest(),
    )
    record = replace(record, size_bytes=len(raw))
    manifest = json.loads(manifest)
    manifest["segments"] = [
        {"segment_id": "s1", "kind": "text", "text": raw.decode(), "locator": {}}
    ]
    manifest = json.dumps(manifest)
    rig.attachments.save(
        record,
        original=raw,
        suffix=".txt",
        extracted_text=raw.decode(),
        analysis_manifest_json=manifest,
    )
    request = ChatRequest(
        message="只保留设备采购行动项。",
        session_id="chat-employee",
        attachment_refs=[ATTACHMENT_REF],
    )
    sources = rig.bridge.materialize(actor(rig, "employee"), request)
    assert [source.source_kind for source in sources] == ["owned_attachment", "owned_text"]
    assert sources[-1].text == request.message
    # Legacy persisted tasks retain their original source set for authorized downloads.
    from app.domain.skill_runtime.office import OfficeSkillInvocationV1

    legacy = OfficeSkillInvocationV1(
        pin=version.skill_pin,
        publication_revision=1,
        kind="meeting_minutes",
        title="会议纪要",
        sources=(sources[0],),
    )
    rig.bridge.require_inputs(
        actor(rig, "employee"), {"request": request.model_dump(), "invocation": legacy.model_dump()}
    )
    pending = await start(rig, version, attachment=True)
    result = await rig.runs.wait(pending.run_id)
    assert result.status == "succeeded", result.model_dump()
    rig.attachments.blobs.write(ATTACHMENT_REF, "original.txt", "修改后的材料".encode())
    with pytest.raises(ManagedSkillError, match="skill_input_changed"):
        rig.runs.download(
            actor(rig, "employee"), result.run_id, "chat-employee", result.artifacts[0].artifact_id
        )
    rig.settings.flags.office_skill_execution_v1 = False
    with pytest.raises(ManagedSkillError, match="skill_execution_unavailable"):
        await start(rig, version)
    with pytest.raises(ManagedSkillError, match="managed_skills_disabled"):
        rig.runs.download(
            actor(rig, "employee"), result.run_id, "chat-employee", result.artifacts[0].artifact_id
        )


@pytest.mark.parametrize("method", ["read_owned_analysis_manifest", "read_owned_original"])
def test_missing_or_changed_owned_input_is_non_disclosing_refusal(rig, monkeypatch, method):
    from app.domain.context.chat_attachment import ChatAttachmentNotFound

    record, manifest = _entry(
        ATTACHMENT_REF, actor_id=rig.principals["employee"].user_id, session_id="chat-employee"
    )
    monkeypatch.setattr(
        rig.attachments, "read_owned_analysis_manifest", lambda *a, **k: (record, manifest)
    )

    def unavailable(*args, **kwargs):
        raise ChatAttachmentNotFound(ATTACHMENT_REF)

    monkeypatch.setattr(rig.attachments, method, unavailable)
    request = ChatRequest(
        message="synthetic", session_id="chat-employee", attachment_refs=[ATTACHMENT_REF]
    )
    with pytest.raises(ManagedSkillError, match="skill_input_unavailable") as error:
        rig.bridge.materialize(actor(rig, "employee"), request)
    assert error.value.status_code == 404


@pytest.mark.anyio
async def test_auth_session_revocation_during_execution_never_delivers(rig):
    version = await publish(rig)
    started, release = asyncio.Event(), asyncio.Event()
    rig.operations.started, rig.operations.release = started, release
    pending = await start(rig, version)
    await asyncio.wait_for(started.wait(), 2)
    rig.identity.store.revoke_session(rig.principals["employee"].session_id)
    release.set()
    result = await rig.runs.wait(pending.run_id)
    assert result.status == "failed" and not result.artifacts


@pytest.mark.anyio
async def test_model_without_tool_support_is_rejected_before_run_creation(rig):
    from app.infrastructure.llm.generator import LLMGenerationError

    version = await publish(rig)
    request = ChatRequest(
        message="synthetic",
        session_id="chat-employee",
        skill_selection=OfficeSkillSelectionV1(pin=version.skill_pin),
    )
    before = rig.catalog.store.list_runs()
    async with model_context(rig, request, "employee") as context:

        def unsupported():
            raise LLMGenerationError("MODEL_CAPABILITY_MISSING")

        context.model_runtime.resolve = lambda *_: SimpleNamespace(
            office_binding_metadata=unsupported
        )
        with pytest.raises(ManagedSkillError, match="skill_model_unavailable"):
            await start_context(rig, context)
    assert rig.catalog.store.list_runs() == before


@pytest.mark.anyio
async def test_trial_repeat_key_returns_same_run_without_another_worker(rig):
    version = rig.catalog.register_official(actor(rig, "admin"), "meeting_minutes")
    rig.catalog.check(actor(rig, "admin"), version.skill_pin, expected_revision=1)
    values = {
        "_request_context": lambda request: model_context(rig, request, "admin"),
        "output_formats": ["docx"],
        "message": "synthetic",
        "session_id": "chat-admin",
        "attachment_refs": [],
        "idempotency_key": "repeat",
    }
    first = await rig.catalog.trial(actor(rig, "admin"), version.skill_pin, values)
    await rig.runs.wait(first.run_id)
    second = await rig.catalog.trial(actor(rig, "admin"), version.skill_pin, values)
    assert first.run_id == second.run_id and rig.operations.calls == 1


def test_real_historical_analysis_materialization_preserves_values_units_and_citation_dtos(rig):
    artifact = _artifact()
    store = SqliteHistoricalAnalysisStore(rig.container.state_sessions)
    store.put(artifact)
    revalidator, _, capabilities = _revalidator(artifact)
    service = HistoricalAnalysisAccessService(
        organization_id=artifact.organization_id, store=store, revalidator=revalidator
    )
    rig.container.historical_analysis_access_service = service
    current = _actor(artifact, "report.generate", "report.read", "report.export")
    SessionMessageService(
        rig.container.session_message_store, owned_mode=True, actor_id=current.actor_id
    ).create_session(session_type="dialogue", title="report", session_id="report-session")
    request = ChatRequest(
        message="生成报告",
        session_id="report-session",
        delivery_preference="report",
        requested_analysis_output_ref=artifact.analysis_output.to_ref().model_dump(
            exclude={"schema_version"}
        ),
    )
    sources = rig.bridge.materialize(current, request)
    assert len(sources) == 2 and sources[0].source_kind == "verified_analysis"
    assert sources[1].text == request.message
    text = sources[0].text
    for claim in artifact.analysis_output.verified_snapshot.verified_claims:
        assert claim.text in text
    for view in artifact.analysis_output.verified_data_views:
        for row in view.rows:
            for cell in row.cells:
                if cell.status == "supported":
                    column = next(item for item in view.columns if item.column_id == cell.column_id)
                    assert f"{cell.value}{column.unit or ''}" in text
    for citation in artifact.citation_catalog.citations:
        assert citation.citation_id in text and citation.source_label_key in text
        assert citation.evidence_id in text
    assert '"bundle"' not in text and '"execution_batch"' not in text
    capabilities.current = _actor(artifact)
    with pytest.raises(HistoricalAnalysisAccessDenied):
        rig.bridge.materialize(current, request)


@pytest.mark.parametrize(
    "message,refs",
    [
        ("Process files", [f"att_{index:032x}" for index in range(16)]),
        ("x" * 500_001, []),
    ],
    ids=["too-many-sources", "text-too-long"],
)
def test_office_input_limit_fails_before_file_access_or_task_creation(rig, message, refs):
    request = ChatRequest(message=message, session_id="chat-employee", attachment_refs=refs)
    before = rig.catalog.store.list_runs()
    with pytest.raises(ManagedSkillError, match="skill_input_limit_exceeded"):
        rig.bridge.materialize(actor(rig, "employee"), request)
    assert rig.catalog.store.list_runs() == before


def test_setup_does_not_require_host_office_python_and_missing_image_blocks_execution(
    rig, monkeypatch
):
    def unavailable(**_):
        raise FileNotFoundError("synthetic unavailable interpreter")

    monkeypatch.setattr(
        "app.infrastructure.office_document_executor.OfficeDocumentOperations", unavailable
    )
    setup.configure_managed_skills(
        rig.container, rig.settings, AppConfig(analytics={"source_profile": "office-fixture"})
    )
    assert rig.container.managed_skill_catalog_service is not None
    # Missing host conversion tools do not disable the separately pinned Agent.
    assert rig.container.office_skill_chat.operations is None
    assert rig.container.office_skill_chat.enabled() is True
    rig.container.office_skill_chat.agent_runtime.resolved_resources = lambda _: None
    catalog = rig.container.managed_skill_catalog_service
    version = catalog.register_official(actor(rig, "admin"), "meeting_minutes")
    assert (
        catalog.check(actor(rig, "admin"), version.skill_pin, expected_revision=1).compatibility
        == "unavailable"
    )


@pytest.mark.anyio
async def test_recovery_failure_disables_office_but_keeps_catalog(rig):
    version = await publish(rig)
    rig.container.office_skill_recovery_error = True
    assert rig.catalog._health(version) == ("skill_cleanup_unavailable",)
    with pytest.raises(ManagedSkillError, match="skill_execution_unavailable"):
        await start(rig, version)


@pytest.mark.anyio
@pytest.mark.skip(
    reason="fixed renderer retained only as Delivery; real Agent acceptance is separate"
)
async def test_real_worker_full_flow_and_http_pdf_png(rig, real_operations):  # noqa: F811
    rig.bridge.operations = real_operations
    rig.catalog._official_resources = real_operations.health
    rig.catalog._official_skill_files = real_operations.official_skill_files
    rig.catalog._health = lambda _: (
        () if real_operations.health() else ("skill_office_resources_unavailable",)
    )
    version = await publish(rig)
    pending = await start(rig, version)
    result = await rig.runs.wait(pending.run_id)
    assert result.status == "succeeded", (result.error_code, rig.operations.errors)
    app = FastAPI()
    app.include_router(api.chat_router)
    app.dependency_overrides[api.get_container] = lambda: rig.container
    app.dependency_overrides[api.get_authorization_context] = lambda: actor(rig, "employee")
    path = (
        f"/api/chat/managed-skills/runs/{result.run_id}/artifacts/{result.artifacts[0].artifact_id}"
    )
    output_dir = (
        Path(__file__).resolve().parents[4] / "docs/reports/skills-v1-synthetic/managed-real-flow"
    )
    output_dir.mkdir(parents=True, exist_ok=True)
    outputs = {}
    with TestClient(app) as client:
        for kind, suffix in (("original", "docx"), ("pdf", "pdf"), ("png", "png")):
            response = client.get(path, params={"sessionId": "chat-employee", "output": kind})
            assert response.status_code == 200, (
                response.text[:200] if response.status_code != 200 else ""
            )
            data = response.content
            if kind == "pdf":
                import fitz

                with fitz.open(stream=data, filetype="pdf") as document:
                    assert "本周完成验收" in "".join(page.get_text() for page in document)
            elif kind == "png":
                from PIL import Image

                with Image.open(BytesIO(data)) as picture:
                    assert picture.format == "PNG" and min(picture.size) > 100
                    picture.verify()
            else:
                assert data[:2] == b"PK"
            (output_dir / f"result.{suffix}").write_bytes(data)
            outputs[suffix] = {
                "sha256": sha256(data).hexdigest(),
                "bytes": len(data),
                "media_type": response.headers["content-type"],
            }
    (output_dir / "verification.json").write_text(
        json.dumps(
            {
                "synthetic_only": True,
                "agent_or_model_called": False,
                "run_id": result.run_id,
                "pin": result.skill_pin.model_dump(),
                "states": [item.status for item in result.events],
                "outputs": outputs,
            },
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )
