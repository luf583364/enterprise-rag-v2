from __future__ import annotations

import asyncio
from datetime import timedelta
from pathlib import Path

import pytest

from app.application.query_routing.analysis_directive_service import AnalysisDirectiveService
from app.application.orchestration.attachment_targeted_primary_runtime import (
    AttachmentTargetedPrimaryError,
    AttachmentTargetedPrimaryRuntime,
)
from app.application.orchestration.current_orchestration_runtime import CurrentOrchestrationRuntime
from app.application.evidence.evidence_assembler import EvidenceAssembler
from app.application.orchestration.execution_evidence_orchestrator import (
    ExecutionEvidenceOrchestrator,
)
from app.application.execution.plan_executor import PlanExecutor
from app.application.query_routing.temporary_attachment_scope_resolver import (
    TemporaryAttachmentScopeResolver,
)
from app.application.execution.temporary_attachment_targeted_plan_compiler import (
    AttachmentTargetedExecutionPlanCompiler,
)
from app.application.execution.temporary_attachment_targeted_tool import (
    TemporaryAttachmentTargetedTool,
)
from app.domain.agent_run.execution_result import RuntimeRef
from app.domain.agent_run.models import AgentRunEnvelope, ContextPacket
from app.domain.agent_run.plan_validator import PlanValidator
from app.domain.context.attachment_analysis import project_attachment_manifest
from app.domain.context.chat_attachment import ChatAttachmentRecord
from app.domain.context.query_plan import QueryPlan
from app.domain.context.temporary_attachment_scope import (
    TEMPORARY_ATTACHMENT_SOURCE_ID,
    TEMPORARY_ATTACHMENT_TARGETED_CAPABILITY_ID,
)
from app.domain.evidence.decisions import default_admission_policy
from app.domain.evidence.ingestion import EvidenceAdmissionGate
from app.domain.evidence.normalizers import default_normalizer_registry
from app.domain.ingestion.parsers.base import ParsedBlock, ParsedDocument
from app.domain.query_routing.hashing import canonical_sha256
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
from app.infrastructure.storage.chat_attachment_store import FileChatAttachmentStore
from app.tests.test_temporary_attachment_targeted_plan_compiler import (
    ATTACHMENT_REFS,
    NOW,
    QUERY,
    _grant,
    _route_plan,
)


class _EmbeddingProvider:
    fingerprint = "test:targeted-primary-v1"

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        return [[1.0, float(len(text) % 5 + 1)] for text in texts]

    def embed_query(self, text: str) -> list[float]:
        return [1.0, float(len(text) % 5 + 1)]


class _NoHitEmbeddingProvider(_EmbeddingProvider):
    fingerprint = "test:targeted-primary-no-hit-v1"

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        return [[1.0, 0.0] for _ in texts]

    def embed_query(self, text: str) -> list[float]:
        return [-1.0, 0.0]


def _store(tmp_path: Path) -> FileChatAttachmentStore:
    store = FileChatAttachmentStore(tmp_path / "attachments")
    for number, attachment_ref in enumerate(ATTACHMENT_REFS, start=1):
        document = ParsedDocument(
            file_id=attachment_ref,
            file_name=f"contract-{number}.docx",
            content_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            blocks=[
                ParsedBlock(
                    block_id="paragraph-8",
                    kind="paragraph",
                    text=(
                        "第八条：违约责任由双方另行书面约定。"
                        if number == 1
                        else "第一条：本合同适用于双方合作。"
                    ),
                    page=8 if number == 1 else 1,
                    heading_path=["合同条款"],
                    source_span="paragraph:8",
                )
            ],
        )
        manifest = project_attachment_manifest(
            document, attachment_ref=attachment_ref, source_truncated=False
        )
        store.save(
            ChatAttachmentRecord(
                attachment_ref=attachment_ref,
                actor_id="user-1",
                session_id="session-1",
                file_name=document.file_name,
                content_type=document.content_type,
                size_bytes=128,
                source_type="document",
                content_truncated=False,
                created_at=NOW.isoformat(),
            ),
            original=b"fixture",
            suffix=".docx",
            extracted_text=document.blocks[0].text,
            analysis_manifest_json=manifest.model_dump_json(),
        )
    return store


def _envelope(query: str = QUERY) -> QueryEnvelope:
    return QueryEnvelope(
        request_context=RequestContext(
            request_id="req-targeted", trace_id="req-targeted", root_span_id="root", received_at=NOW
        ),
        actor_context=ActorContext(
            actor_id="user-1",
            role="analyst",
            auth_session_id="auth",
            identity_version="identity-v1",
        ),
        conversation_context=ConversationContext(
            conversation_session_id="session-1", message_store_revision=1
        ),
        query_input=QueryInput(raw_query=query, locale="zh-CN", timezone="Asia/Shanghai"),
        workspace_preference="knowledge",
        requested_resources=RequestedResources(
            selection_mode="scoped", attachment_refs=ATTACHMENT_REFS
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
        replay_policy=ReplayPolicy(trace_detail_level="standard", restricted_snapshot_enabled=True),
    )


def _packet(query: str = QUERY) -> ContextPacket:
    return ContextPacket(
        context_packet_id="context-targeted",
        envelope=AgentRunEnvelope(
            agent_run_id="run-targeted",
            request_id="req-targeted",
            session_id="session-1",
            workspace_mode="knowledge",
            raw_query=query,
        ),
        effective_query=query,
        query_plan=QueryPlan(
            raw_query=query,
            action="pass_through",
            relation_type="standalone",
            effective_query=query,
            history_scope="none",
        ),
    )


def _route_and_grant(query: str = QUERY):
    grant = _grant().model_copy(update={"issued_at": NOW - timedelta(seconds=1)})
    route = _route_plan(grant, query=query)
    envelope, packet = _envelope(query), _packet(query)
    route = route.model_copy(
        update={
            "request_ref": route.request_ref.model_copy(
                update={
                    "query_envelope_hash": canonical_sha256(envelope),
                    "context_packet_id": packet.context_packet_id,
                    "context_packet_revision": 1,
                }
            ),
            "query_resolution": route.query_resolution.model_copy(
                update={"effective_query": query}
            ),
        }
    )
    built = AnalysisDirectiveService().build(route)
    assert built.directive is not None and built.decision.outcome == "ready"
    return envelope, packet, route, grant, built.directive, built.decision


def _runtime(
    store: FileChatAttachmentStore,
    provider: _EmbeddingProvider | None = None,
) -> AttachmentTargetedPrimaryRuntime:
    resolver = TemporaryAttachmentScopeResolver(store)
    runtime = CurrentOrchestrationRuntime(
        PlanExecutor(
            [
                TemporaryAttachmentTargetedTool(
                    store=store,
                    embedding_provider=provider or _EmbeddingProvider(),
                    scope_resolver=resolver,
                )
            ],
            clock=lambda: NOW,
        ),
        clock=lambda: NOW,
    )
    execution_evidence = ExecutionEvidenceOrchestrator(
        runtime=runtime,
        plan_validator=PlanValidator(
            approved_capabilities={TEMPORARY_ATTACHMENT_TARGETED_CAPABILITY_ID},
            approved_source_bindings={TEMPORARY_ATTACHMENT_SOURCE_ID},
        ),
        evidence_assembler=EvidenceAssembler(default_normalizer_registry()),
        admission_gate=EvidenceAdmissionGate(
            default_admission_policy(policy_snapshot_version="policy-v1")
        ),
    )
    return AttachmentTargetedPrimaryRuntime(
        runtime_ref=RuntimeRef(
            release_id="release-1",
            runtime_data_profile_id="temporary-attachment-profile",
            runtime_data_profile_version="profile-v1",
            capability_registry_version="capability-v1",
            source_binding_version="binding-v1",
            policy_snapshot_version="policy-v1",
        ),
        execution_compiler=AttachmentTargetedExecutionPlanCompiler(
            scope_resolver=resolver, enabled=True, clock=lambda: NOW
        ),
        execution_evidence=execution_evidence,
        clock=lambda: NOW,
    )


@pytest.mark.parametrize("history_revision", [0, 1, 35])
def test_targeted_primary_uses_signed_request_query_and_returns_minimal_hit_subset(
    tmp_path: Path,
    history_revision: int,
) -> None:
    envelope, packet, route, grant, directive, decision = _route_and_grant()
    assert directive.goal_refs == (route.goals[0].goal_id,)
    assert route.goals[0].goal_id != route.goals[0].goal_type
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
            context_packet=packet,
            route_plan=route,
            grant=grant,
            analysis_directive=directive,
            analysis_directive_decision=decision,
        )
    )

    assert result.outcome == "delivered_with_limitations"
    assert result.compatibility_text
    assert result.compatibility_text.startswith("## ")
    assert result.view_model is not None
    assert result.citations
    assert all(item.source_type == "temporary_attachment" for item in result.citations)
    assert len(result.lineage_refs) == 4
    assert not hasattr(result, "execution")
    assert not hasattr(result, "evidence")


def test_targeted_primary_projects_no_hit_as_refusal_without_full_text_fallback(
    tmp_path: Path,
) -> None:
    query = "第九十九条的仲裁地点是什么？"
    envelope, packet, route, grant, directive, decision = _route_and_grant(query)
    result = asyncio.run(
        _runtime(_store(tmp_path), _NoHitEmbeddingProvider()).run(
            query_envelope=envelope,
            context_packet=packet,
            route_plan=route,
            grant=grant,
            analysis_directive=directive,
            analysis_directive_decision=decision,
        )
    )

    assert result.outcome == "refused"
    assert result.view_model is not None
    assert result.view_model.status == "refused"
    assert result.citations == ()
    assert "ATTACHMENT_TARGETED_RETRIEVAL_NO_HIT" in result.reason_codes


def test_targeted_primary_classifies_an_inactive_scope_grant_as_authorization(
    tmp_path: Path,
) -> None:
    envelope, packet, route, grant, directive, decision = _route_and_grant()
    inactive_grant = grant.model_copy(update={"expires_at": NOW})
    route = route.model_copy(
        update={
            "scope": route.scope.model_copy(
                update={"authorized_scope_grant_ref": inactive_grant.to_ref()}
            )
        }
    )

    with pytest.raises(AttachmentTargetedPrimaryError) as captured:
        asyncio.run(
            _runtime(_store(tmp_path)).run(
                query_envelope=envelope,
                context_packet=packet,
                route_plan=route,
                grant=inactive_grant,
                analysis_directive=directive,
                analysis_directive_decision=decision,
            )
        )

    assert captured.value.code == "ATTACHMENT_TARGETED_PRIMARY_SCOPE_GRANT_INACTIVE"
    assert captured.value.terminal_stage == "authorization"
    assert captured.value.execution_invoked is False
    assert captured.value.retrieval_invoked is False


def test_targeted_primary_classifies_invalid_directive_as_routing(tmp_path: Path) -> None:
    envelope, packet, route, grant, directive, decision = _route_and_grant()
    invalid_decision = decision.model_copy(update={"outcome": "refused"})

    with pytest.raises(AttachmentTargetedPrimaryError) as captured:
        asyncio.run(
            _runtime(_store(tmp_path)).run(
                query_envelope=envelope,
                context_packet=packet,
                route_plan=route,
                grant=grant,
                analysis_directive=directive,
                analysis_directive_decision=invalid_decision,
            )
        )

    assert captured.value.code == "ATTACHMENT_TARGETED_PRIMARY_DIRECTIVE_INVALID"
    assert captured.value.terminal_stage == "routing"


@pytest.mark.parametrize("invalid_ref", ["goal-other", "knowledge.attachment_targeted_question"])
def test_targeted_directive_rejects_foreign_id_and_goal_type_as_id(
    tmp_path: Path,
    invalid_ref: str,
) -> None:
    _, _, route, _, directive, decision = _route_and_grant()
    directive = directive.model_copy(update={"goal_refs": (invalid_ref,)})
    decision = decision.model_copy(update={"directive_ref": directive.to_ref()})
    with pytest.raises(AttachmentTargetedPrimaryError) as captured:
        _runtime(_store(tmp_path))._resolve_directive(
            route,
            analysis_directive=directive,
            analysis_directive_decision=decision,
        )
    assert captured.value.code == "ATTACHMENT_TARGETED_PRIMARY_DIRECTIVE_INVALID"
    assert captured.value.execution_invoked is False


@pytest.mark.parametrize(
    "foreign_type", ["knowledge.question_answer", "knowledge.attachment_full_text_analysis"]
)
def test_targeted_directive_rejects_other_goal_type_even_when_id_matches(
    tmp_path: Path,
    foreign_type: str,
) -> None:
    _, _, route, _, directive, decision = _route_and_grant()
    route = route.model_copy(
        update={
            "goals": (route.goals[0].model_copy(update={"goal_type": foreign_type}),),
        }
    )
    with pytest.raises(AttachmentTargetedPrimaryError) as captured:
        _runtime(_store(tmp_path))._resolve_directive(
            route,
            analysis_directive=directive,
            analysis_directive_decision=decision,
        )
    assert captured.value.code == "ATTACHMENT_TARGETED_PRIMARY_DIRECTIVE_INVALID"


def test_targeted_directive_builder_fallback_uses_instance_id(tmp_path: Path) -> None:
    _, _, route, _, _, _ = _route_and_grant()
    directive, decision = _runtime(_store(tmp_path))._resolve_directive(
        route,
        analysis_directive=None,
        analysis_directive_decision=None,
    )
    assert decision.outcome == "ready"
    assert directive.goal_refs == (route.goals[0].goal_id,)
