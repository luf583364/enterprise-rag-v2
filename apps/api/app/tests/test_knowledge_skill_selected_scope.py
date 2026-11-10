"""Regressions for authorization of several KBs and selected-scope Skill execution."""

import asyncio
import json
from datetime import datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

import pytest

from app.application.execution.agent_tools import KnowledgeSearchTool, ToolExecutionContext
from app.application.orchestration.current_orchestration_runtime import CurrentOrchestrationRuntime
from app.application.evidence.evidence_assembler import EvidenceAssembler
from app.application.execution.execution_control_context import (
    build_execution_control_context,
    ExecutionScopeViolation,
)
from app.application.orchestration.fixed_e0_chat_primary import (
    FixedE0ChatPrimary,
    FixedE0ChatPrimaryError,
)
from app.application.orchestration.fixed_e0_primary_runtime import (
    FixedE0PrimaryRuntime,
    FixedE0PrimaryRuntimeError,
)
from app.application.execution.fixed_e0_skill_plan_compiler import (
    FixedE0SkillPlanCompiler,
    FixedE0SkillCompileError,
)
from app.application.execution.plan_executor import PlanExecutor
from app.application.skills.skill_catalog_provider import get_builtin_skill_catalog_provider
from app.core.config import FeatureFlags
from app.domain.agent_run.execution_result import ArtifactRef
from app.domain.evidence.decisions import default_admission_policy
from app.domain.evidence.ingestion import EvidenceAdmissionGate
from app.domain.evidence.normalizers import default_normalizer_registry
from app.domain.evidence.ports import EvidenceIngressContext
from app.domain.evidence.knowledge_skill_fusion import fuse_knowledge_candidates
from app.domain.knowledge_base.evidence_lineage import KnowledgeBaseEvidenceLineageV1
from app.domain.knowledge_base.snapshots import (
    AuthorizedKnowledgeBaseCatalogSnapshot,
    KnowledgeBaseSnapshotRef,
)
from app.domain.query_routing.hashing import canonical_sha256
from app.domain.query_routing.query_envelope import RequestedResources
from app.domain.retrieval.evidence import EvidencePack, EvidenceItem
from app.domain.skill_runtime.fixed_e0_compile import KnowledgeSkillCompileRequestV2
from app.domain.skill_runtime.fixed_e0_primary import FixedE0PrimaryContextPacketV1
from app.domain.skill_runtime.knowledge_scope import KnowledgeSkillScopeV1, KnowledgeSkillSourceV1
from app.tests._configuration_surface_fixtures import configuration_surface_path
from app.tests.test_fixed_e0_primary_contract import NOW, _grant, _packet


class _Sources:
    def capability_ids_for(self, source_id):
        return (
            frozenset({"knowledge_text_search"})
            if source_id in {"kb-default", "source-hr", "source-third"}
            else None
        )


def _snapshot_ref(kb):
    return KnowledgeBaseSnapshotRef(
        kb_id=kb,
        release_id=f"release-{kb}",
        release_number=1,
        content_version_id=f"content-{kb}",
        document_index_version_id=f"index-{kb}",
        table_fact_index_version_id=f"facts-{kb}",
        profile_version_id=f"profile-{kb}",
        profile_index_version_id="profile-index",
        release_manifest_hash="c" * 64,
        captured_row_version=1,
    )


def _selected_packet(selected=("kb-default", "kb-hr"), *, shared_source=False, **grant_overrides):
    grant = _grant(
        authorized_source_ids=("kb-default", "source-hr", "source-third", "source-unused"),
        knowledge_base_ids=("kb-default", "kb-hr", "kb-third", "kb-unused"),
        **grant_overrides,
    )
    base = _packet(grant=grant)
    scope = KnowledgeSkillScopeV1(
        grant=grant,
        snapshot=AuthorizedKnowledgeBaseCatalogSnapshot(
            snapshot_id="snapshot-1",
            request_id=grant.request_id,
            trace_id=grant.trace_id,
            scope_grant_id=grant.grant_id,
            scope_grant_hash=grant.grant_hash,
            knowledge_bases=tuple(_snapshot_ref(kb) for kb in grant.knowledge_base_ids),
            captured_at=NOW - timedelta(seconds=30),
            expires_at=grant.expires_at,
        ),
        sources=tuple(
            KnowledgeSkillSourceV1(
                kb_id=kb,
                source_id="kb-default"
                if shared_source
                else {
                    "kb-default": "kb-default",
                    "kb-hr": "source-hr",
                    "kb-third": "source-third",
                }[kb],
            )
            for kb in selected
        ),
        auth_session_id="session-1",
        identity_version="identity-1",
    )
    values = base.compile_request.model_dump(exclude={"schema_version", "content_hash"})
    request = KnowledgeSkillCompileRequestV2.build(
        **{**values, "source_binding_id": scope.sources[0].source_id}, knowledge_scope=scope
    )
    compilation = FixedE0SkillPlanCompiler(
        get_builtin_skill_catalog_provider(), _Sources(), True, clock=lambda: NOW
    ).compile(request)
    return FixedE0PrimaryContextPacketV1.build(
        **base.model_dump(
            exclude={"schema_version", "content_hash", "compile_request", "compilation"}
        ),
        compile_request=request,
        compilation=compilation,
    )


class _Retrieval:
    def __init__(self, *, fail=None, empty=False, wrong_release=False):
        self.calls, self.checks = [], []
        self.fail, self.empty, self.wrong_release = fail, empty, wrong_release

    def retrieve(self, query, kb, **kwargs):
        self.calls.append((kb, kwargs))
        if self.fail == kb:
            raise TimeoutError("backend unavailable")
        ref = kwargs["snapshot_ref"]
        lineage = KnowledgeBaseEvidenceLineageV1(
            source_kind="chunk",
            kb_id=kb,
            kb_release_id="wrong-release" if self.wrong_release else ref.release_id,
            content_version_id=ref.content_version_id,
            document_index_version_id=ref.document_index_version_id,
            document_id=f"doc-{kb}",
            document_revision_id=f"revision-{kb}",
            chunk_id=f"chunk-{kb}",
            content_hash="d" * 64,
        )
        return EvidencePack(
            query=query,
            index_version=ref.document_index_version_id,
            embedding_fingerprint="embedding-v1",
            items=[]
            if self.empty
            else [
                EvidenceItem(
                    text=f"Employees in {kb} are entitled to paid annual leave.",
                    kb_id=kb,
                    file_id=lineage.document_id,
                    source_type="chunk",
                    score=0.99,
                    index_version=ref.document_index_version_id,
                    knowledge_base_lineage=lineage,
                )
            ],
        )

    def revalidate_snapshot_access(self, **kwargs):
        self.checks.append(kwargs)


class _Membership:
    def __init__(self):
        self.seen = []

    def require_membership(self, lineages):
        self.seen.extend(lineages)


def _runtime(retrieval, *, sink=None):
    membership = _Membership()
    tool = KnowledgeSearchTool(
        retrieval,
        membership_verifier=membership,
        clock=lambda: NOW,
        observability_sink=sink,
    )
    primary = FixedE0PrimaryRuntime(
        flags=FeatureFlags(skill_fixed_e0_primary_v1=True),
        orchestration_runtime=CurrentOrchestrationRuntime(
            PlanExecutor([tool], clock=lambda: NOW), clock=lambda: NOW
        ),
        evidence_assembler=EvidenceAssembler(default_normalizer_registry()),
        evidence_admission_gate=lambda ref: EvidenceAdmissionGate(
            default_admission_policy(policy_snapshot_version=ref.policy_snapshot_version)
        ),
        clock=lambda: NOW,
        observability_sink=sink,
    )
    return primary, membership


class _SpanSink:
    def __init__(self):
        self.spans = []

    def record_span(self, span):
        self.spans.append(span)


class _FailingSpanSink:
    def record_span(self, _span):
        raise OSError("observability unavailable")


def test_g0_trace_records_real_selected_scope_without_payload_or_resource_ids():
    selected = ("kb-hr", "kb-default", "kb-third")
    packet = _selected_packet(selected)
    sink = _SpanSink()
    primary, _ = _runtime(_Retrieval(), sink=sink)

    delivered = _deliver(primary, packet)

    assert delivered.state.lifecycle == "delivery_ready"
    resource = [span for span in sink.spans if span.name == "retrieval.resource"]
    request = [span for span in sink.spans if span.name == "retrieval.request"]
    fusion = [span for span in sink.spans if span.name == "retrieval.evidence_fusion"]
    analysis = [span for span in sink.spans if span.name == "fixed_e0.analysis"]
    delivery = [span for span in sink.spans if span.name == "fixed_e0.delivery"]
    assert sorted(span.attributes["resource_ordinal"] for span in resource) == [0, 1, 2]
    assert len(request) == len(fusion) == 1
    assert len(analysis) == len(delivery) == 1
    assert request[0].attributes["tool_calls"] == 3
    assert request[0].attributes["selected_kb_count"] == 3
    assert all("embedding_call_count" not in span.attributes for span in resource)
    serialized = json.dumps([span.model_dump(mode="json") for span in sink.spans])
    assert "Employees in" not in serialized
    assert "kb-default" not in serialized
    assert "kb-third" not in serialized
    assert "source-hr" not in serialized


def test_g0_trace_sink_failure_does_not_change_governed_answer():
    primary, _ = _runtime(_Retrieval(), sink=_FailingSpanSink())

    delivered = _deliver(primary, _selected_packet())

    assert delivered.state.lifecycle == "delivery_ready"
    assert len(delivered.delivery_artifact.answer_view.citations) == 2


def test_g0_trace_marks_failed_resource_without_turning_it_into_empty_evidence():
    sink = _SpanSink()
    primary, _ = _runtime(_Retrieval(fail="kb-default"), sink=sink)

    with pytest.raises(FixedE0PrimaryRuntimeError, match="KNOWLEDGE_SKILL_RETRIEVAL_UNAVAILABLE"):
        _deliver(primary, _selected_packet())

    assert any(span.name == "retrieval.resource" and span.status == "error" for span in sink.spans)
    assert any(span.name == "retrieval.request" and span.status == "error" for span in sink.spans)


def _deliver(primary, packet):
    return asyncio.run(
        primary.run_to_delivery(
            packet=packet,
            query_envelope_ref=ArtifactRef(
                artifact_id="query-1", revision=1, artifact_hash="a" * 64
            ),
        )
    )


@pytest.mark.parametrize(
    "selected", [("kb-default",), ("kb-default", "kb-hr"), ("kb-hr", "kb-default", "kb-third")]
)
@pytest.mark.parametrize("shared_source", [False, True])
def test_real_executor_delivers_only_selected_kbs_with_pinned_provenance(selected, shared_source):
    packet = _selected_packet(selected, shared_source=shared_source)
    retrieval = _Retrieval()
    primary, membership = _runtime(retrieval)
    delivered = _deliver(primary, packet)
    assert delivered.state.lifecycle == "delivery_ready"
    assert sorted(kb for kb, _ in retrieval.calls) == sorted(selected)
    assert len(membership.seen) == len(selected)
    assert len(delivered.delivery_artifact.answer_view.citations) == len(selected)
    assert len({c.citation_id for c in delivered.delivery_artifact.answer_view.citations}) == len(
        selected
    )
    for kb, kwargs in retrieval.calls:
        assert kwargs["snapshot_ref"].kb_id == kb
        assert tuple(binding.kb_id for binding in kwargs["source_bindings"]) == (kb,)
        assert kwargs["scope_grant"] == packet.compile_request.scope_grant
        assert kwargs["auth_session_id"] == "session-1"
    assert len(retrieval.checks) == len(selected)
    plan = packet.compilation.execution_plan
    assert plan.max_calls == len(selected)
    assert [node.knowledge_base_ids for node in plan.nodes] == [(kb,) for kb in selected]
    assert "kb-unused" in plan.scope_binding.knowledge_base_ids
    assert all("kb-unused" not in node.knowledge_base_ids for node in plan.nodes)


@pytest.mark.parametrize(
    "retrieval", [_Retrieval(fail="kb-default"), _Retrieval(wrong_release=True)]
)
def test_backend_failure_or_wrong_release_never_becomes_a_successful_answer(retrieval):
    primary, _ = _runtime(retrieval)
    with pytest.raises(FixedE0PrimaryRuntimeError, match="KNOWLEDGE_SKILL_RETRIEVAL_UNAVAILABLE"):
        _deliver(primary, _selected_packet())


@pytest.mark.parametrize("restriction", ["document_ids", "attachment_refs"])
def test_unsupported_resource_filter_is_preserved_and_denied_before_retrieval(restriction):
    packet = _selected_packet(**{restriction: ("restricted-resource",)})
    retrieval = _Retrieval()
    primary, _ = _runtime(retrieval)
    assert all(
        getattr(node, restriction) == ("restricted-resource",)
        for node in packet.compilation.execution_plan.nodes
    )
    with pytest.raises(FixedE0PrimaryRuntimeError, match="KNOWLEDGE_SKILL_RETRIEVAL_UNAVAILABLE"):
        _deliver(primary, packet)
    assert retrieval.calls == []


@pytest.mark.parametrize(
    "mutation", ["outside", "duplicate", "too_many", "snapshot_grant", "expired"]
)
def test_invalid_selected_scope_rejected_before_tool_execution(mutation):
    packet = _selected_packet()
    raw = packet.compile_request.model_dump(exclude={"schema_version", "content_hash"})
    scope = raw["knowledge_scope"]
    if mutation == "outside":
        scope["sources"][0]["kb_id"] = "kb-not-authorized"
    elif mutation == "duplicate":
        scope["sources"] = (scope["sources"][0], scope["sources"][0])
    elif mutation == "too_many":
        scope["sources"] = scope["sources"] * 2
    elif mutation == "snapshot_grant":
        scope["snapshot"]["scope_grant_hash"] = "f" * 64
    else:
        scope["snapshot"]["expires_at"] = NOW - timedelta(seconds=1)
    with pytest.raises(ValueError):
        KnowledgeSkillCompileRequestV2.build(**raw)


def test_every_selected_source_must_have_required_capability():
    packet = _selected_packet()

    class DeniedSecond:
        def capability_ids_for(self, source):
            return frozenset({"knowledge_text_search"}) if source == "kb-default" else frozenset()

    with pytest.raises(FixedE0SkillCompileError, match="SKILL_SOURCE_CAPABILITY_NOT_BOUND"):
        FixedE0SkillPlanCompiler(
            get_builtin_skill_catalog_provider(), DeniedSecond(), True, clock=lambda: NOW
        ).compile(packet.compile_request)


def test_selected_scope_switch_defaults_off_and_requires_cockpit():
    assert not FeatureFlags(_env_file=None).skill_knowledge_selected_scope_v1
    with pytest.raises(ValueError, match="requires FF_V2_SKILL_FIXED_E0_CHAT_PRIMARY_V1"):
        FeatureFlags(_env_file=None, skill_knowledge_selected_scope_v1=True)
    root = Path(__file__).parents[4]
    for path, expected in (
        (".env.example", "FF_V2_SKILL_KNOWLEDGE_SELECTED_SCOPE_V1=false"),
        ("apps/api/config/application.example.yaml", "skill_knowledge_selected_scope_v1: false"),
    ):
        assert expected in (root / path).read_text(encoding="utf-8")


@pytest.mark.parametrize(
    "path, expected",
    [
        (".env", "FF_V2_SKILL_KNOWLEDGE_SELECTED_SCOPE_V1=true"),
        ("apps/api/config/application.local.yaml", "skill_knowledge_selected_scope_v1: true"),
    ],
)
def test_local_selected_scope_verification_intent(path, expected):
    local_file = configuration_surface_path(Path(__file__).parents[4], path)
    assert expected in local_file.read_text(encoding="utf-8")


def _cockpit(
    monkeypatch,
    *,
    requested=None,
    enabled=True,
    retrieval=None,
):
    packet = _selected_packet()
    scope = packet.compile_request.knowledge_scope
    grant = scope.grant
    query = "公司的年休假制度是什么"
    envelope = SimpleNamespace(
        request_context=SimpleNamespace(request_id=grant.request_id, trace_id=grant.trace_id),
        actor_context=SimpleNamespace(
            actor_id=grant.actor_id, auth_session_id="session-1", identity_version="identity-1"
        ),
        query_input=SimpleNamespace(raw_query=query),
        requested_resources=requested or RequestedResources(),
        runtime_snapshot=SimpleNamespace(
            release_id="release-v1", data_profile_version="profile-v1"
        ),
    )
    context = SimpleNamespace(
        context_packet_id=packet.context_packet_id,
        envelope=SimpleNamespace(
            request_id=grant.request_id,
            raw_query=query,
            agent_run_id=packet.request_ref.agent_run_id,
        ),
    )
    selection = SimpleNamespace(
        selected_resource_ids=tuple(s.kb_id for s in scope.sources),
        outcome="selected",
        request_id=grant.request_id,
        trace_id=grant.trace_id,
        route_plan_id=packet.route_plan.route_plan_id,
        route_plan_revision=packet.route_plan.revision,
        scope_grant_id=grant.grant_id,
        scope_grant_hash=grant.grant_hash,
    )
    decision = SimpleNamespace(
        plan=selection,
        scope_grant=grant,
        selected_source_bindings=scope.sources,
        knowledge_base_snapshot=scope.snapshot,
        auth_session_id="session-1",
        identity_version="identity-1",
    )

    class FrozenDateTime(datetime):
        @classmethod
        def now(cls, tz=None):
            return NOW

    monkeypatch.setattr(
        "app.application.orchestration.fixed_e0_chat_primary.datetime", FrozenDateTime
    )
    monkeypatch.setattr(
        "app.application.orchestration.fixed_e0_chat_primary.canonical_sha256",
        lambda item: "a" * 64 if item is envelope else canonical_sha256(item),
    )
    retrieval = retrieval or _Retrieval()
    runtime, _ = _runtime(retrieval)
    cockpit = FixedE0ChatPrimary(
        catalog_provider=get_builtin_skill_catalog_provider(),
        compiler=FixedE0SkillPlanCompiler(
            get_builtin_skill_catalog_provider(), _Sources(), True, clock=lambda: NOW
        ),
        runtime=runtime,
        selected_scope_enabled=enabled,
        access_revalidator=retrieval,
    )
    kwargs = dict(
        query_envelope=envelope,
        context_packet=context,
        route_plan=packet.route_plan,
        grant=grant,
        resource_routing=decision,
        analysis_directive=packet.analysis_directive,
        analysis_directive_decision=packet.analysis_directive_decision,
    )
    return cockpit, kwargs, retrieval


def test_cockpit_consumes_selection_and_rechecks_access_before_returning(monkeypatch):
    cockpit, kwargs, retrieval = _cockpit(monkeypatch)
    result = asyncio.run(cockpit.run(**kwargs))
    assert result.skill_version == "1.2.0"
    assert len(result.citations) == 2
    assert retrieval.checks[-1]["stage"] == "delivery"
    assert {r.kb_id for r in retrieval.checks[-1]["snapshot_refs"]} == {"kb-default", "kb-hr"}
    assert tuple(
        (binding.source_id, binding.kb_id) for binding in retrieval.checks[-1]["source_bindings"]
    ) == (("kb-default", "kb-default"), ("source-hr", "kb-hr"))


def test_cockpit_canonicalizes_delivery_bindings_after_semantic_ranking(monkeypatch):
    packet = _selected_packet(("kb-third", "kb-default", "kb-hr"))
    scope = packet.compile_request.knowledge_scope
    assert tuple(source.source_id for source in scope.sources) == (
        "source-third",
        "kb-default",
        "source-hr",
    )
    cockpit, kwargs, retrieval = _cockpit(monkeypatch)
    kwargs["resource_routing"].plan.selected_resource_ids = tuple(
        source.kb_id for source in scope.sources
    )
    kwargs["resource_routing"].selected_source_bindings = scope.sources
    kwargs["resource_routing"].knowledge_base_snapshot = scope.snapshot
    kwargs["resource_routing"].scope_grant = scope.grant
    kwargs["grant"] = scope.grant

    # Rebuild the request lineage around the custom ordering while exercising
    # the same delivery revalidation path.
    kwargs["route_plan"] = packet.route_plan
    kwargs["analysis_directive"] = packet.analysis_directive
    kwargs["analysis_directive_decision"] = packet.analysis_directive_decision
    kwargs["context_packet"].context_packet_id = packet.context_packet_id
    kwargs["context_packet"].envelope.agent_run_id = packet.request_ref.agent_run_id
    asyncio.run(cockpit.run(**kwargs))

    assert tuple(
        (binding.source_id, binding.kb_id) for binding in retrieval.checks[-1]["source_bindings"]
    ) == (
        ("kb-default", "kb-default"),
        ("source-hr", "kb-hr"),
        ("source-third", "kb-third"),
    )


def test_explicit_scope_cannot_be_expanded_by_resource_selection(monkeypatch):
    cockpit, kwargs, retrieval = _cockpit(
        monkeypatch,
        requested=RequestedResources(selection_mode="scoped", knowledge_base_ids=("kb-default",)),
    )
    with pytest.raises(FixedE0ChatPrimaryError, match="KNOWLEDGE_SKILL_SELECTION_INVALID"):
        asyncio.run(cockpit.run(**kwargs))
    assert not retrieval.calls


def test_stale_selection_plan_is_rejected_before_retrieval(monkeypatch):
    cockpit, kwargs, retrieval = _cockpit(monkeypatch)
    kwargs["resource_routing"].plan.route_plan_revision += 1
    with pytest.raises(FixedE0ChatPrimaryError, match="KNOWLEDGE_SKILL_SELECTION_INVALID"):
        asyncio.run(cockpit.run(**kwargs))
    assert not retrieval.calls


def test_rollback_keeps_original_single_resource_gate(monkeypatch):
    cockpit, kwargs, retrieval = _cockpit(monkeypatch, enabled=False)
    with pytest.raises(FixedE0ChatPrimaryError, match="FIXED_E0_SINGLE_RESOURCE_REQUIRED"):
        asyncio.run(cockpit.run(**kwargs))
    assert not retrieval.calls


def test_revoked_access_blocks_completed_answer_delivery(monkeypatch):
    class Revoked(_Retrieval):
        def revalidate_snapshot_access(self, **kwargs):
            super().revalidate_snapshot_access(**kwargs)
            if kwargs["stage"] == "delivery":
                raise ValueError("access revoked")

    cockpit, kwargs, retrieval = _cockpit(monkeypatch, retrieval=Revoked())
    with pytest.raises(ValueError, match="access revoked"):
        asyncio.run(cockpit.run(**kwargs))
    assert len(retrieval.calls) == 2


def test_tool_context_cannot_substitute_an_unselected_library():
    packet = _selected_packet()
    plan = packet.compilation.execution_plan
    context = ToolExecutionContext(
        control=build_execution_control_context(plan, validated_at=NOW),
        effective_query="leave policy",
        knowledge_scope=packet.compile_request.knowledge_scope,
    )
    node = plan.nodes[0].model_copy(update={"knowledge_base_ids": ("kb-unused",)})
    with pytest.raises(ExecutionScopeViolation, match="KNOWLEDGE_SKILL_NODE_SCOPE_MISMATCH"):
        context.assert_node_authorized(node, at=NOW)


def test_rrf_uses_per_library_rank_and_preserves_candidate_identity():
    class UnequalScores(_Retrieval):
        def retrieve(self, query, kb, **kwargs):
            pack = super().retrieve(query, kb, **kwargs)
            original = pack.items[0]
            pack.items = [
                original.model_copy(
                    update={
                        "text": f"{kb} policy clause {rank}",
                        "score": 9999.0 - rank if kb == "kb-default" else 0.001,
                        "knowledge_base_lineage": original.knowledge_base_lineage.model_copy(
                            update={
                                "chunk_id": f"chunk-{kb}-{rank}",
                                "content_hash": str(rank) * 64,
                            }
                        ),
                    }
                )
                for rank in range(1, 4)
            ]
            return pack

    packet = _selected_packet()
    plan = packet.compilation.execution_plan
    context = ToolExecutionContext(
        control=build_execution_control_context(plan, validated_at=NOW),
        effective_query="policy",
        knowledge_scope=packet.compile_request.knowledge_scope,
    )
    batch = asyncio.run(
        PlanExecutor(
            [
                KnowledgeSearchTool(
                    UnequalScores(), membership_verifier=_Membership(), clock=lambda: NOW
                )
            ],
            clock=lambda: NOW,
        ).execute(plan, context)
    )
    processing = EvidenceAssembler(default_normalizer_registry()).ingest(
        batch,
        EvidenceIngressContext(
            request_ref=batch.request_ref,
            plan_ref=batch.plan_ref,
            scope_grant_ref=batch.scope_grant_ref,
            runtime_ref=batch.runtime_ref,
            expected_batch_id=batch.batch_id,
            expected_batch_revision=batch.revision,
            expected_batch_hash=batch.batch_hash,
        ),
    )
    fused = fuse_knowledge_candidates(processing, ("kb-default", "kb-hr"), max_items=2)
    assert [c.content.knowledge_base_id for c in fused.candidates] == ["kb-default", "kb-hr"]
    originals = {c.candidate_id: c.candidate_hash for c in processing.candidates}
    assert all(originals[c.candidate_id] == c.candidate_hash for c in fused.candidates)


def test_no_hits_remains_distinct_from_unavailable_backend():
    primary, _ = _runtime(_Retrieval(empty=True))
    try:
        result = _deliver(primary, _selected_packet())
    except FixedE0PrimaryRuntimeError as exc:
        assert exc.code != "KNOWLEDGE_SKILL_RETRIEVAL_UNAVAILABLE"
    else:
        assert not result.delivery_artifact.answer_view.citations
        assert result.delivery_artifact.answer_view.status != "ready"
