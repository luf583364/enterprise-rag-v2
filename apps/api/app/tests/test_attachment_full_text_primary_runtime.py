from __future__ import annotations

import asyncio
import threading
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from app.application.orchestration.attachment_full_text_primary_runtime import (
    AttachmentFullTextPrimaryError,
    AttachmentFullTextPrimaryRuntime,
    _safe_reason_codes,
)
from app.application.orchestration.current_orchestration_runtime import CurrentOrchestrationRuntime
from app.application.evidence.evidence_assembler import EvidenceAssembler
from app.application.orchestration.execution_evidence_orchestrator import (
    ExecutionEvidenceOrchestrator,
)
from app.application.execution.plan_executor import PlanExecutor
from app.application.execution.temporary_attachment_execution_plan_compiler import (
    AttachmentFullTextExecutionPlanCompiler,
)
from app.application.execution.temporary_attachment_full_text_tool import (
    TemporaryAttachmentFullTextTool,
)
from app.application.query_routing.temporary_attachment_scope_resolver import (
    TemporaryAttachmentScopeResolver,
)
from app.domain.agent_run.execution_result import RuntimeRef
from app.domain.agent_run.models import AgentRunEnvelope, ContextPacket
from app.domain.agent_run.plan_validator import PlanValidator
from app.domain.context.chat_attachment import ChatAttachmentRecord
from app.domain.context.query_plan import QueryPlan
from app.domain.context.temporary_attachment_scope import (
    TEMPORARY_ATTACHMENT_FULL_TEXT_CAPABILITY_ID,
    TEMPORARY_ATTACHMENT_SOURCE_ID,
)
from app.domain.evidence.decisions import default_admission_policy
from app.domain.evidence.ingestion import EvidenceAdmissionGate
from app.domain.evidence.normalizers import default_normalizer_registry
from app.domain.ingestion.parsers.base import ParsedBlock, ParsedDocument
from app.domain.query_routing.query_envelope import (
    ActorContext,
    ConversationContext,
    DeliveryPreference,
    QueryEnvelope,
    QueryInput,
    ReplayPolicy,
    RequestContext,
    RequestedResources,
    RuntimeSnapshot,
)
from app.domain.query_routing.hashing import canonical_sha256
from app.infrastructure.storage.chat_attachment_store import FileChatAttachmentStore
from app.tests.test_temporary_attachment_execution_plan import _grant, _route_plan


NOW = datetime(2026, 9, 3, 9, 0, tzinfo=UTC)
ATTACHMENT_REF = "att_" + "a" * 32


def _store(tmp_path: Path) -> FileChatAttachmentStore:
    store = FileChatAttachmentStore(tmp_path / "attachments")
    document = ParsedDocument(
        file_id=ATTACHMENT_REF,
        file_name="full-text.docx",
        content_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        blocks=[
            ParsedBlock(
                block_id="paragraph-1",
                kind="paragraph",
                text="The approved attachment records one governed decision.",
                page=1,
                heading_path=["Decision"],
                source_span="paragraph:1",
            )
        ],
    )
    from app.domain.context.attachment_analysis import project_attachment_manifest

    manifest = project_attachment_manifest(
        document,
        attachment_ref=ATTACHMENT_REF,
        source_truncated=False,
    )
    store.save(
        ChatAttachmentRecord(
            attachment_ref=ATTACHMENT_REF,
            actor_id="user-1",
            session_id="session-1",
            file_name=document.file_name,
            content_type=document.content_type,
            size_bytes=64,
            source_type="document",
            content_truncated=False,
            created_at="2026-09-03T09:00:00+00:00",
        ),
        original=b"fixture",
        suffix=".docx",
        extracted_text=document.blocks[0].text,
        analysis_manifest_json=manifest.model_dump_json(),
    )
    return store


def _envelope() -> QueryEnvelope:
    return QueryEnvelope(
        request_context=RequestContext(
            request_id="req-attachment",
            trace_id="req-attachment",
            root_span_id="root-attachment",
            received_at=NOW,
        ),
        actor_context=ActorContext(
            actor_id="user-1",
            role="analyst",
            auth_session_id="auth-attachment",
            identity_version="identity-v1",
        ),
        conversation_context=ConversationContext(
            conversation_session_id="session-1",
            message_store_revision=1,
        ),
        query_input=QueryInput(
            raw_query="Analyze the uploaded attachment.",
            locale="en-US",
            timezone="UTC",
        ),
        workspace_preference="knowledge",
        requested_resources=RequestedResources(
            selection_mode="scoped",
            attachment_refs=(ATTACHMENT_REF,),
        ),
        delivery_preference=DeliveryPreference(mode="analysis", stream=True),
        runtime_snapshot=RuntimeSnapshot(
            release_id="release-1",
            configuration_version="policy-v1",
            capability_registry_version="capability-v1",
            standard_business_model_version="business-v1",
            data_profile_version="profile-v1",
            source_binding_version="binding-v1",
        ),
        replay_policy=ReplayPolicy(
            trace_detail_level="standard",
            restricted_snapshot_enabled=True,
        ),
    )


def _packet() -> ContextPacket:
    return ContextPacket(
        context_packet_id="context-attachment",
        envelope=AgentRunEnvelope(
            agent_run_id="run-attachment",
            request_id="req-attachment",
            session_id="session-1",
            workspace_mode="knowledge",
            raw_query="Analyze the uploaded attachment.",
        ),
        effective_query="Analyze the uploaded attachment.",
        query_plan=QueryPlan(
            raw_query="Analyze the uploaded attachment.",
            action="pass_through",
            relation_type="standalone",
            effective_query="Analyze the uploaded attachment.",
            history_scope="none",
        ),
    )


def _route_and_grant():
    grant = _grant(expires_at=NOW + timedelta(minutes=5)).model_copy(
        update={"attachment_refs": (ATTACHMENT_REF,), "issued_at": NOW - timedelta(seconds=1)}
    )
    route = _route_plan(grant, subject_refs=(ATTACHMENT_REF,))
    scope = route.scope.model_copy(
        update={
            "scope_intent": route.scope.scope_intent.model_copy(
                update={
                    "requested_resource_refs": RequestedResources(
                        selection_mode="scoped",
                        attachment_refs=(ATTACHMENT_REF,),
                    )
                }
            )
        }
    )
    request_ref = route.request_ref.model_copy(
        update={
            "query_envelope_hash": canonical_sha256(_envelope()),
            "context_packet_id": _packet().context_packet_id,
            "context_packet_revision": _envelope().conversation_context.message_store_revision,
        }
    )
    resolution = route.query_resolution.model_copy(
        update={"effective_query": _packet().effective_query}
    )
    return (
        route.model_copy(
            update={
                "scope": scope,
                "request_ref": request_ref,
                "query_resolution": resolution,
            }
        ),
        grant,
    )


def _runtime(
    store: FileChatAttachmentStore,
    *,
    analysis=None,
) -> AttachmentFullTextPrimaryRuntime:
    resolver = TemporaryAttachmentScopeResolver(store)
    execution_runtime = CurrentOrchestrationRuntime(
        PlanExecutor(
            [TemporaryAttachmentFullTextTool(store=store, scope_resolver=resolver)],
            clock=lambda: NOW,
        ),
        clock=lambda: NOW,
    )
    execution_evidence = ExecutionEvidenceOrchestrator(
        runtime=execution_runtime,
        plan_validator=PlanValidator(
            approved_capabilities={TEMPORARY_ATTACHMENT_FULL_TEXT_CAPABILITY_ID},
            approved_source_bindings={TEMPORARY_ATTACHMENT_SOURCE_ID},
        ),
        evidence_assembler=EvidenceAssembler(default_normalizer_registry()),
        admission_gate=EvidenceAdmissionGate(
            default_admission_policy(policy_snapshot_version="policy-v1")
        ),
    )
    return AttachmentFullTextPrimaryRuntime(
        runtime_ref=RuntimeRef(
            release_id="release-1",
            runtime_data_profile_id="temporary-attachment-profile",
            runtime_data_profile_version="profile-v1",
            capability_registry_version="capability-v1",
            source_binding_version="binding-v1",
            policy_snapshot_version="policy-v1",
        ),
        execution_compiler=AttachmentFullTextExecutionPlanCompiler(
            scope_resolver=resolver,
            enabled=True,
            clock=lambda: NOW,
        ),
        execution_evidence=execution_evidence,
        analysis=analysis,
        clock=lambda: NOW,
    )


class _SlowFailingAnalysis:
    def __init__(self) -> None:
        self.started = threading.Event()

    def analyze(self, handoff, *, produced_at):
        del handoff, produced_at
        self.started.set()
        time.sleep(0.15)
        raise RuntimeError("synthetic analysis failure")


@pytest.mark.parametrize("history_revision", [0, 1, 35])
def test_primary_runtime_runs_one_closed_attachment_chain_to_delivery(
    tmp_path: Path,
    history_revision: int,
) -> None:
    route, grant = _route_and_grant()
    envelope = _envelope()
    envelope = envelope.model_copy(
        update={
            "conversation_context": envelope.conversation_context.model_copy(
                update={"message_store_revision": history_revision},
            )
        }
    )
    route = route.model_copy(
        update={
            "request_ref": route.request_ref.model_copy(
                update={"query_envelope_hash": canonical_sha256(envelope)},
            )
        }
    )
    result = asyncio.run(
        _runtime(_store(tmp_path)).run(
            query_envelope=envelope,
            context_packet=_packet(),
            route_plan=route,
            grant=grant,
        )
    )

    assert result.outcome in {"delivered", "delivered_with_limitations"}
    assert result.compatibility_text
    assert result.compatibility_text.startswith("## ")
    assert result.view_model.status in {"ready", "partial"}
    assert result.citations
    assert all(item.source_type == "temporary_attachment" for item in result.citations)
    assert result.evidence_bundle_ref.artifact_id.startswith("evidence-bundle-")
    assert result.analysis_artifact_ref.artifact_id.startswith("attachment-full-text-analysis-")
    assert result.delivery_plan_ref.artifact_id.startswith("delivery-plan-")
    assert not hasattr(result, "execution")
    assert not hasattr(result, "evidence")
    assert not hasattr(result, "analysis_artifact")


def test_primary_runtime_does_not_block_event_loop_during_sync_analysis(tmp_path: Path) -> None:
    route, grant = _route_and_grant()
    analysis = _SlowFailingAnalysis()

    async def scenario() -> None:
        task = asyncio.create_task(
            _runtime(_store(tmp_path), analysis=analysis).run(
                query_envelope=_envelope(),
                context_packet=_packet(),
                route_plan=route,
                grant=grant,
            )
        )
        for _ in range(100):
            if analysis.started.is_set():
                break
            await asyncio.sleep(0.002)
        assert analysis.started.is_set()
        await asyncio.sleep(0.02)
        assert not task.done()
        with pytest.raises(AttachmentFullTextPrimaryError) as caught:
            await task
        assert caught.value.code == "ATTACHMENT_PRIMARY_ANALYSIS_FAILED"
        assert caught.value.terminal_stage == "analysis"
        assert caught.value.execution_invoked is True
        assert caught.value.retrieval_invoked is True

    asyncio.run(scenario())


@pytest.mark.parametrize("mismatch", ["actor", "packet_revision"])
def test_primary_runtime_refuses_route_lineage_mismatch_before_attachment_access(
    tmp_path: Path,
    mismatch: str,
) -> None:
    route, grant = _route_and_grant()
    if mismatch == "actor":
        grant = grant.model_copy(update={"actor_id": "user-other"})
    else:
        route = route.model_copy(
            update={
                "request_ref": route.request_ref.model_copy(
                    update={"context_packet_revision": 35},
                )
            }
        )

    with pytest.raises(AttachmentFullTextPrimaryError) as caught:
        asyncio.run(
            _runtime(_store(tmp_path)).run(
                query_envelope=_envelope(),
                context_packet=_packet(),
                route_plan=route,
                grant=grant,
            )
        )

    assert caught.value.code == "ATTACHMENT_PRIMARY_ROUTING_LINEAGE_MISMATCH"
    assert caught.value.terminal_stage == "routing"
    assert caught.value.execution_invoked is False
    assert caught.value.retrieval_invoked is False


def test_primary_reason_projection_retains_nested_safe_analysis_diagnostics() -> None:
    error = AttachmentFullTextPrimaryError(
        "ATTACHMENT_PRIMARY_ANALYSIS_NOT_DELIVERABLE",
        reason_codes=(
            "ATTACHMENT_SEMANTIC_PROPOSAL_PROVIDER_UNAVAILABLE",
            "ANALYSIS_VERIFICATION_REFUSED",
        ),
        terminal_stage="analysis",
        execution_invoked=True,
        retrieval_invoked=True,
    )

    assert _safe_reason_codes(error) == (
        "ATTACHMENT_PRIMARY_ANALYSIS_NOT_DELIVERABLE",
        "ATTACHMENT_SEMANTIC_PROPOSAL_PROVIDER_UNAVAILABLE",
        "ANALYSIS_VERIFICATION_REFUSED",
    )
    assert error.terminal_stage == "analysis"
    assert error.execution_invoked is True
    assert error.retrieval_invoked is True


@pytest.mark.parametrize("path", ["full", "targeted"])
def test_validation_failure_reason_is_specific_and_payload_free(path):
    from pydantic import ValidationError
    from app.application.orchestration.attachment_targeted_primary_runtime import (
        _safe_reason_codes as targeted,
    )

    error = ValidationError.from_exception_data(
        "ModelCallSources",
        [
            {
                "type": "too_long",
                "loc": ("attachment_bindings",),
                "input": ["PRIVATE_DOCUMENT_TEXT"],
                "ctx": {"field_type": "Tuple", "max_length": 32, "actual_length": 61},
            }
        ],
    )
    codes = (_safe_reason_codes if path == "full" else targeted)(error)
    assert "MODEL_SOURCE_ATTACHMENT_BINDINGS_LIMIT_EXCEEDED" in codes
    assert "PRIVATE_DOCUMENT_TEXT" not in str(codes)


def test_attachment_exception_survives_terminal_log_and_diagnostic_read(tmp_path):
    from pydantic import ValidationError
    from app.application.conversation.chat_service import (
        _route_plan_terminal_events,
        _safe_attachment_failure_reason_codes,
    )
    from app.application.model_access.model_evidence_scope import model_evidence_observer
    from app.application.observability.operation_snapshot_service import OperationSnapshotService
    from app.infrastructure.observability.jsonl_sink import JsonlSink
    from app.schemas.chat import ChatRequest

    def reject_sources(_bundle):
        raise ValidationError.from_exception_data(
            "ModelCallSources",
            [
                {
                    "type": "too_long",
                    "loc": ("attachment_bindings",),
                    "input": ["PRIVATE_WORKBOOK_BODY"],
                    "ctx": {"field_type": "Tuple", "max_length": 32, "actual_length": 61},
                }
            ],
        )

    sink = JsonlSink(tmp_path / "diagnostics")
    route, grant = _route_and_grant()

    async def run():
        with (
            model_evidence_observer(reject_sources),
            pytest.raises(AttachmentFullTextPrimaryError) as caught,
        ):
            await _runtime(_store(tmp_path)).run(
                query_envelope=_envelope(),
                context_packet=_packet(),
                route_plan=route,
                grant=grant,
            )
        error = caught.value
        codes = _safe_attachment_failure_reason_codes(error)
        events = [
            event
            async for event in _route_plan_terminal_events(
                request=ChatRequest(message="Analyze synthetic attachment"),
                request_id="diagnostic-request",
                started=time.monotonic(),
                disposition="reject",
                message="Analysis failed",
                reason=error.code,
                additional_reason_codes=codes,
                sink=sink,
                badcase_store=None,
                release_id="test-release",
                workspace_trace_id=None,
                terminal_stage=error.terminal_stage,
                authorization_outcome="full",
                execution_invoked=error.execution_invoked,
                retrieval_invoked=error.retrieval_invoked,
            )
        ]
        assert events

    asyncio.run(run())
    stored = sink.read_queries()[0]
    assert stored.execution_invoked and stored.retrieval_invoked
    snapshot = OperationSnapshotService(query_reader=sink, span_reader=sink).detail(
        "diagnostic-request"
    )
    assert snapshot.overall_status == "failed"
    assert snapshot.stages[3].status == "failed"
    assert "MODEL_SOURCE_ATTACHMENT_BINDINGS_LIMIT_EXCEEDED" in snapshot.stages[3].reason_codes
    assert "PRIVATE_WORKBOOK_BODY" not in snapshot.model_dump_json()
    assert "PRIVATE_WORKBOOK_BODY" not in stored.model_dump_json()
    from app.tests.test_operation_snapshot_api_v1 import _client, _principal
    from app.domain.identity.models import UserRole

    service = OperationSnapshotService(query_reader=sink, span_reader=sink)
    with _client(service, principal=_principal(UserRole.ADMIN)) as http:
        response = http.get("/api/admin/operations/requests/diagnostic-request")
        assert response.status_code == 200
        assert response.json()["overall_status"] == "failed"
        assert (
            "MODEL_SOURCE_ATTACHMENT_BINDINGS_LIMIT_EXCEEDED"
            in response.json()["stages"][3]["reason_codes"]
        )
        assert "PRIVATE_WORKBOOK_BODY" not in response.text


def test_safe_failure_projection_handles_unknown_timeout_and_cause_cycles():
    from app.application.analysis.attachment_semantic_failures import (
        attachment_failure_reason_codes,
    )

    error = RuntimeError("SECRET_URL_AND_DOCUMENT_BODY")
    error.__cause__ = error
    assert attachment_failure_reason_codes(error) == ("ATTACHMENT_INTERNAL_ERROR",)
    assert attachment_failure_reason_codes(TimeoutError("SECRET_PROVIDER_BODY")) == (
        "STEP_TIMEOUT",
    )
