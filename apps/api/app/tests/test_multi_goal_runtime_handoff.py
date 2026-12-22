"""P4 -> production Goal adapter -> the existing scheduler, with fake adjacent stores."""

from dataclasses import replace
from datetime import timedelta
from types import SimpleNamespace
import json

import pytest

from app.application.execution.agent_tools import KnowledgeSearchTool
from app.application.knowledge_base.authorized_knowledge_base_snapshot_service import (
    AuthorizedKnowledgeBaseSnapshotService,
)
from app.application.access.authorized_scope_service import AuthorizedScopeService
from app.application.orchestration.current_orchestration_runtime import CurrentOrchestrationRuntime
from app.application.evidence.goal_document_admission_context import (
    build_goal_document_admission_context,
)
from app.application.execution.execution_control_context import ExecutionScopeViolation
from app.domain.agent_run.goal_execution_resolution import ExecutionResolutionError
from app.domain.agent_run.budget import ExecutionCancellation
from app.application.execution.goal_execution_resolver import GoalExecutionResolver
from app.application.execution.goal_knowledge_search_tool import (
    GoalKnowledgeCatalogTool,
    GoalKnowledgeSearchTool,
)
from app.application.execution.multi_goal_execution_context import (
    GoalNodeInvocation,
    GoalToolExecutionContext,
)
from app.application.query_routing.multi_goal_route_handoff import MultiGoalRouteHandoffV1
from app.application.query_routing.multi_goal_route_plan_validator import (
    MultiGoalRoutePlanValidator,
)
from app.application.execution.plan_executor import PlanExecutor
from app.domain.knowledge_base.evidence_lineage import KnowledgeBaseEvidenceLineageV1
from app.domain.knowledge_base.business_date_review import DocumentTopicReviewV1
from app.domain.retrieval.evidence import EvidenceItem, EvidencePack
from app.domain.query_routing.route_plan_validator import RoutePlanValidator
from app.tests.test_fixed_e0_multi_kb_execution import _MultiRetrieval, _Membership
from app.tests.test_multi_goal_route_entry_v1 import _runtime
from app.tests.test_multi_goal_document_authorization import (
    _registry_for_documents,
    _same_goal_subject_case,
    _source,
)
from app.tests.test_multi_goal_route_plan_composition import _service as _route_service
from app.tests.test_multi_goal_scope_issuance import _resolved
from app.tests.test_multi_goal_route_plan_v3 import _GOAL_REGISTRY
from app.tests.test_authorized_knowledge_base_snapshot import NOW
from app.application.query_routing.route_plan_service import RoutePlanningResult
from app.application.evidence.evidence_assembler import EvidenceAssembler
from app.application.analysis.knowledge_semantic_analysis import (
    KnowledgeQuestionAnswerStrategy,
    KnowledgeSemanticEntailmentVerifier,
)
from app.domain.agent_run.analysis import AnalysisBudget
from app.domain.agent_run.execution_result import Freshness
from app.domain.agent_run.goal_execution_result import GoalExecutionBatchV1, GoalToolResultV1
from app.domain.evidence.goal_admission_context import (
    GoalDocumentAdmissionContextV1,
    GoalDocumentAdmissionContextV2,
)
from app.domain.evidence.normalizers import default_normalizer_registry
from app.domain.evidence.goal_catalog import govern_goal_catalog
from app.domain.agent_run.goal_catalog_analysis import analyze_goal_catalog
from app.domain.agent_run.goal_catalog_delivery import project_goal_catalog
from app.schemas.chat import ChatRequest
from app.schemas.events import RouteEvent, RetrievalEvent, CitationsEvent
from app.tests.test_route_plan_cutover import (
    _enable_shared_context,
    _collect,
    _FixedRoutePlanService,
    _ForbiddenTool,
    _answer_text,
)


class _PinnedRegistry:
    def __init__(self, version):
        self.version = version

    def snapshot(self, context=None):
        return _registry_for_documents()

    def snapshot_for_source_binding_version(self, version, context=None):
        assert version == self.version
        return self.snapshot(context)

    def source_binding_version(self, registry):
        return self.version


class _Retrieval(_MultiRetrieval):
    def __init__(self, *, leak=False, denied=False):
        super().__init__(strategy="global")
        self.leak, self.denied = leak, denied

    def revalidate_snapshot_access(self, **kwargs):
        self.checks.append(kwargs)
        if self.denied:
            raise ExecutionScopeViolation("CURRENT_ACCESS_DENIED")

    def retrieve_raw(self, query, kb, **kwargs):
        self.calls.append((kb, kwargs))
        ref = kwargs["snapshot_ref"]
        document = kwargs["source_bindings"][0].document_ids[0]
        if self.leak:
            document = "unrelated-document"
        lineage = KnowledgeBaseEvidenceLineageV1(
            source_kind="chunk",
            kb_id=kb,
            kb_release_id=ref.release_id,
            content_version_id=ref.content_version_id,
            document_index_version_id=ref.document_index_version_id,
            document_id=document,
            document_revision_id=f"revision-{document}",
            chunk_id=f"chunk-{document}",
            content_hash="a" * 64,
        )
        return SimpleNamespace(
            kb_id=kb,
            pack=EvidencePack(
                query=query,
                index_version=ref.document_index_version_id,
                items=[
                    EvidenceItem(
                        text="governed excerpt",
                        kb_id=kb,
                        file_id=document,
                        index_version=ref.document_index_version_id,
                        source_type="chunk",
                        knowledge_base_lineage=lineage,
                    )
                ],
            ),
        )


def _handoff_runtime(
    tmp_path,
    *,
    leak=False,
    denied=False,
    execution_enabled=True,
    document_subjects=False,
    catalog_first=False,
    summary_first=False,
    catalog_only=False,
    topic_subjects=False,
):
    _, routing, model, _, envelope, packet = _runtime(tmp_path, enabled=True)
    if document_subjects:
        model.response["goal_candidates"][0]["subject_mentions"] = [
            {
                "subject_id": "selected-document",
                "label": "差旅制度.pdf",
            }
        ]
    if catalog_first:
        model.response["goal_candidates"][0]["output_intent"] = "document_catalog"
        routing._goal_routing._document_catalog_goal_enabled = True
        if catalog_only:
            model.response["goal_candidates"][1]["output_intent"] = "document_catalog"
    if topic_subjects:
        for goal, (subject_id, label) in zip(
            model.response["goal_candidates"], (("pp", "聚丙烯"), ("carbon", "碳纤维"))
        ):
            goal["subject_mentions"] = [{"subject_id": subject_id, "label": label}]
    if summary_first:
        model.response["goal_candidates"][0]["output_intent"] = "summary"
    routing._multi_goal_execution_enabled = True
    planned = routing.plan(packet=packet, envelope=envelope)
    assert planned.status == "planned" and planned.plan is None and planned.grant is None, (
        planned.reason_codes
    )
    handoff = planned.multi_goal_handoff
    assert handoff is not None
    if catalog_first or summary_first or topic_subjects:
        source = routing._knowledge_snapshot_service._source
        source.read_authorized_release_records = lambda ids: tuple(
            record for record in source.records if record.knowledge_base.kb_id in ids
        )
    retrieval = _Retrieval(leak=leak, denied=denied)
    tool = GoalKnowledgeSearchTool(
        KnowledgeSearchTool(
            retrieval, membership_verifier=_Membership(), clock=lambda: NOW + timedelta(seconds=1)
        ),
        snapshots=routing._knowledge_snapshot_service,
        registry=_PinnedRegistry(handoff.grant.source_binding_version),
        clock=lambda: NOW + timedelta(seconds=1),
    )
    catalog_tool = (
        (
            GoalKnowledgeCatalogTool(
                tool._tool,
                snapshots=tool._snapshots,
                registry=tool._registry,
                clock=lambda: NOW + timedelta(seconds=1),
                topic_review_reader=SimpleNamespace(
                    active_topic_review_for_identity=lambda _identity, _ref: None
                ),
            ),
        )
        if catalog_first
        else ()
    )
    executor = PlanExecutor(
        (),
        goal_tools=(tool, *catalog_tool),
        goal_execution_enabled=execution_enabled,
        clock=lambda: NOW + timedelta(seconds=1),
    )
    runtime = CurrentOrchestrationRuntime(
        executor,
        clock=lambda: NOW + timedelta(seconds=1),
        goal_resolver=GoalExecutionResolver(
            RoutePlanValidator(_GOAL_REGISTRY), clock=lambda: NOW + timedelta(seconds=1)
        ),
        goal_validator=MultiGoalRoutePlanValidator(_GOAL_REGISTRY),
    )
    return handoff, runtime, retrieval, tool


def _multi_document_handoff():
    candidate, envelope, packet = _same_goal_subject_case()
    resolved = _resolved(candidate, (None,))
    decision = AuthorizedScopeService(
        _registry_for_documents()
    ).authorize_goal_document_subjects_v2(
        envelope=envelope,
        packet=packet,
        resolved=resolved,
        goal_ids={"g1": "goal:1"},
        goal_registry=_GOAL_REGISTRY,
        grant_id="grant:subjects",
        issued_at=NOW,
        snapshot_service=AuthorizedKnowledgeBaseSnapshotService(
            _source(),
            clock=lambda: NOW + timedelta(seconds=1),
        ),
        document_available=lambda _kb, _doc: True,
    )
    route = _route_service().compose_v3(
        packet=packet,
        envelope=envelope,
        resolved=resolved,
        grant=decision.grant,
        goal_ids={"g1": "goal:1"},
        goal_registry=_GOAL_REGISTRY,
        document_decision=decision,
    )
    handoff = MultiGoalRouteHandoffV1(
        route=route,
        grant=decision.grant,
        envelope=envelope,
        packet=packet,
        resolved=resolved,
        goal_ids={"g1": "goal:1"},
        document_decision=decision,
    )
    return handoff


@pytest.mark.anyio
async def test_catalog_goal_reads_complete_active_release_manifest_without_retrieval(
    tmp_path, monkeypatch
):
    from app.domain.query_routing.goal_registry import GoalDefinition, GoalRegistry
    from app.tests import test_multi_goal_route_entry_v1 as route_fixture
    from app.tests import test_multi_goal_runtime_handoff as runtime_fixture

    registry = GoalRegistry(
        registry_version="test-v1",
        goals=(
            GoalDefinition(goal_type="business.descriptive_analysis", domain="business"),
            GoalDefinition(
                goal_type="knowledge.question_answer",
                domain="knowledge",
                allowed_evidence_kinds=("governed_document",),
                required_evidence_kinds=("governed_document",),
            ),
        ),
    )
    monkeypatch.setattr(route_fixture, "_GOAL_REGISTRY", registry)
    monkeypatch.setattr(runtime_fixture, "_GOAL_REGISTRY", registry)
    handoff, runtime, retrieval, _ = _handoff_runtime(tmp_path, catalog_first=True)
    assert handoff.route.goals[0].output_intent == "document_catalog"
    assert "knowledge_catalog" in handoff.grant.goal_grants[0].authorized_capability_ids
    topic_reader = SimpleNamespace(
        active_topic_review_for_identity=lambda identity, _ref: (
            DocumentTopicReviewV1(
                document_id=identity.document_id,
                revision_id=identity.revision_id,
                content_hash=identity.content_hash,
                topics=("聚丙烯",),
                reviewed_by="reviewer",
                reviewed_at=NOW,
            ),
            "a" * 64,
        ),
    )
    runtime._executor._goal_tools["knowledge_catalog"]._topic_review_reader = topic_reader
    outcome = await runtime.execute_goal_handoff(handoff, max_calls=2, max_elapsed_ms=20_000)
    catalog = next(
        item for item in outcome.batch.results if item.capability_id == "knowledge_catalog"
    )
    assert catalog.status == "ok"
    assert catalog.typed_payload.payload_kind == "document_catalog.v1"
    assert catalog.typed_payload.total_count == len(catalog.typed_payload.items) == 1
    assert catalog.typed_payload.items[0].identity.document_id == "doc-a"
    assert catalog.typed_payload.items[0].reviewed_topics == ("聚丙烯",)
    assert len(retrieval.calls) == 1  # The second Goal still uses the old search adapter.
    snapshot_service = runtime._executor._goal_tools["knowledge_catalog"]._snapshots
    current = snapshot_service.capture(
        request_id=handoff.grant.request_id,
        trace_id=handoff.grant.trace_id,
        grant=handoff.grant,
        retrieval_target_ids=tuple(sorted(handoff.grant.knowledge_base_ids)),
        include_document_identities=True,
    )
    refs = {ref.kb_id: ref for ref in current.snapshot.knowledge_bases}
    reviewed = {
        (item.kb_id, item.document_id): topic_reader.active_topic_review_for_identity(
            item, refs[item.kb_id]
        )
        for item in current.document_identities
    }
    view = govern_goal_catalog(
        handoff.route,
        handoff.grant,
        outcome.batch,
        outcome.knowledge_scopes,
        current.snapshot,
        current.document_identities,
        reviewed,
    )
    assert view.entries[0].outcome == "ready"
    assert view.entries[0].documents[0].identity.document_id == "doc-a"
    analysis = analyze_goal_catalog(
        view, handoff.route, handoff.grant, analyzed_at=NOW + timedelta(seconds=4)
    )
    delivery = project_goal_catalog(
        analysis, handoff.grant, projected_at=NOW + timedelta(seconds=5)
    )
    assert delivery.outcome == "ready"
    assert "差旅制度" in delivery.text
    assert "聚丙烯" not in delivery.text
    with pytest.raises(ValueError, match="GOAL_CATALOG_TOPIC_REVIEW_MISMATCH"):
        govern_goal_catalog(
            handoff.route,
            handoff.grant,
            outcome.batch,
            outcome.knowledge_scopes,
            current.snapshot,
            current.document_identities,
            reviewed | {("kb-a", "doc-a"): None},
        )
    with pytest.raises(ValueError, match="GOAL_CATALOG_EVIDENCE_NOT_COMPLETE"):
        govern_goal_catalog(
            handoff.route,
            handoff.grant,
            outcome.batch,
            outcome.knowledge_scopes,
            current.snapshot,
            tuple(item for item in current.document_identities if item.document_id != "doc-a"),
            {key: value for key, value in reviewed.items() if key[1] != "doc-a"},
        )


def test_chat_catalog_goal_delivers_current_manifest_without_public_citations(
    tmp_path, monkeypatch
):
    import app.application.conversation.chat_service as chat_service
    from app.domain.query_routing.goal_registry import GoalDefinition, GoalRegistry

    _enable_shared_context(monkeypatch)
    registry = GoalRegistry(
        registry_version="test-v1",
        goals=(
            GoalDefinition(goal_type="business.descriptive_analysis", domain="business"),
            GoalDefinition(
                goal_type="knowledge.question_answer",
                domain="knowledge",
                allowed_evidence_kinds=("governed_document",),
                required_evidence_kinds=("governed_document",),
            ),
        ),
    )
    monkeypatch.setattr("app.tests.test_multi_goal_runtime_handoff._GOAL_REGISTRY", registry)
    monkeypatch.setattr("app.tests.test_multi_goal_route_entry_v1._GOAL_REGISTRY", registry)
    handoff, runtime, retrieval, _ = _handoff_runtime(
        tmp_path,
        catalog_first=True,
        catalog_only=True,
    )

    class _FixtureDateTime(chat_service.datetime):
        @classmethod
        def now(cls, tz=None):
            return NOW + timedelta(seconds=4)

    monkeypatch.setattr(chat_service, "datetime", _FixtureDateTime)
    topic_reader = SimpleNamespace(active_topic_review_for_identity=lambda _identity, _ref: None)
    runtime._executor._goal_tools["knowledge_catalog"]._topic_review_reader = topic_reader
    planned = RoutePlanningResult(
        status="planned", authorization_outcome="full", multi_goal_handoff=handoff
    )
    events = _collect(
        ChatRequest(message=handoff.envelope.query_input.raw_query, kb_id="kb-a"),
        query_envelope=handoff.envelope,
        route_plan_service=_FixedRoutePlanService(planned),
        goal_orchestration_runtime=runtime,
        goal_catalog_snapshot_service=runtime._executor._goal_tools["knowledge_catalog"]._snapshots,
        goal_catalog_topic_reader=topic_reader,
        goal_document_catalog_enabled=True,
        answer_service=_ForbiddenTool(),
        db_service=_ForbiddenTool(),
    )
    assert (
        next(event for event in events if isinstance(event, RouteEvent)).reason
        == "multi_goal_delivery_v1"
    )
    assert "差旅制度" in _answer_text(events)
    assert len(retrieval.calls) == 0
    assert all(not event.items for event in events if isinstance(event, CitationsEvent))
    disabled = _collect(
        ChatRequest(message=handoff.envelope.query_input.raw_query, kb_id="kb-a"),
        query_envelope=handoff.envelope,
        route_plan_service=_FixedRoutePlanService(planned),
        goal_orchestration_runtime=runtime,
        goal_document_catalog_enabled=False,
        answer_service=_ForbiddenTool(),
        db_service=_ForbiddenTool(),
    )
    assert next(event for event in disabled if isinstance(event, RouteEvent)).reason == (
        "MULTI_GOAL_EVIDENCE_DELIVERY_NOT_READY"
    )
    assert "差旅制度" not in _answer_text(disabled)


@pytest.mark.anyio
async def test_ordinary_topic_catalog_limits_documents_to_reviewed_source_scope(
    tmp_path, monkeypatch
):
    from app.domain.query_routing.query_envelope import RequestedResources
    from app.tests.test_multi_goal_scope_issuance import _query_context
    from app.domain.query_routing.goal_registry import GoalDefinition, GoalRegistry

    registry = GoalRegistry(
        registry_version="test-v1",
        goals=(
            GoalDefinition(
                goal_type="knowledge.question_answer",
                domain="knowledge",
                allowed_evidence_kinds=("governed_document",),
                required_evidence_kinds=("governed_document",),
            ),
        ),
    )
    monkeypatch.setattr("app.tests.test_multi_goal_runtime_handoff._GOAL_REGISTRY", registry)
    monkeypatch.setattr("app.tests.test_multi_goal_route_entry_v1._GOAL_REGISTRY", registry)

    def ordinary_case():
        candidate, envelope, packet = _query_context(
            (
                ("查找聚丙烯资料", "knowledge.question_answer"),
                ("查找碳纤维资料", "knowledge.question_answer"),
            )
        )
        envelope = envelope.model_copy(
            update={
                "requested_resources": RequestedResources(
                    selection_mode="scoped",
                    knowledge_base_ids=("kb-a",),
                )
            }
        )
        return candidate, envelope, packet

    monkeypatch.setattr("app.tests.test_multi_goal_route_entry_v1._case", ordinary_case)
    handoff, runtime, retrieval, _ = _handoff_runtime(
        tmp_path,
        catalog_first=True,
        catalog_only=True,
        topic_subjects=True,
    )
    assert all(not item.document_ids for item in handoff.grant.goal_grants)
    tool = runtime._executor._goal_tools["knowledge_catalog"]
    topic_reader = SimpleNamespace(
        active_topic_review_for_identity=lambda identity, _ref: (
            DocumentTopicReviewV1(
                document_id=identity.document_id,
                revision_id=identity.revision_id,
                content_hash=identity.content_hash,
                topics=("聚丙烯",),
                reviewed_by="reviewer",
                reviewed_at=NOW,
            ),
            "a" * 64,
        ),
    )
    tool._topic_review_reader = topic_reader
    outcome = await runtime.execute_goal_handoff(handoff, max_calls=2, max_elapsed_ms=20_000)
    assert all(item.status == "ok" for item in outcome.batch.results)
    assert {
        item.identity.document_id
        for result in outcome.batch.results
        for item in result.typed_payload.items
    } == {"doc-a"}
    assert not retrieval.calls
    current = tool._snapshots.capture(
        request_id=handoff.grant.request_id,
        trace_id=handoff.grant.trace_id,
        grant=handoff.grant,
        retrieval_target_ids=("kb-a",),
        include_document_identities=True,
    )
    refs = {ref.kb_id: ref for ref in current.snapshot.knowledge_bases}
    reviewed = {
        (item.kb_id, item.document_id): topic_reader.active_topic_review_for_identity(
            item, refs[item.kb_id]
        )
        for item in current.document_identities
    }
    evidence = govern_goal_catalog(
        handoff.route,
        handoff.grant,
        outcome.batch,
        outcome.knowledge_scopes,
        current.snapshot,
        current.document_identities,
        reviewed,
    )
    assert [item.outcome for item in evidence.entries] == ["ready", "uncovered"]
    assert evidence.entries[0].documents[0].subject_ids == ("pp",)
    assert evidence.entries[1].documents == ()


@pytest.mark.anyio
async def test_ordinary_topic_fact_evidence_does_not_borrow_another_goal_source(
    tmp_path, monkeypatch
):
    from app.domain.query_routing.query_envelope import RequestedResources
    from app.tests.test_multi_goal_scope_issuance import _query_context
    from app.domain.query_routing.goal_registry import GoalDefinition, GoalRegistry
    from app.domain.evidence.goal_admission_context import GoalDocumentAdmissionContextV3

    registry = GoalRegistry(
        registry_version="test-v1",
        goals=(
            GoalDefinition(
                goal_type="knowledge.question_answer",
                domain="knowledge",
                allowed_evidence_kinds=("governed_document",),
                required_evidence_kinds=("governed_document",),
            ),
        ),
    )
    monkeypatch.setattr("app.tests.test_multi_goal_runtime_handoff._GOAL_REGISTRY", registry)
    monkeypatch.setattr("app.tests.test_multi_goal_route_entry_v1._GOAL_REGISTRY", registry)

    def ordinary_case():
        candidate, envelope, packet = _query_context(
            (
                ("查找聚丙烯资料", "knowledge.question_answer"),
                ("查找碳纤维资料", "knowledge.question_answer"),
            )
        )
        envelope = envelope.model_copy(
            update={
                "requested_resources": RequestedResources(
                    selection_mode="scoped",
                    knowledge_base_ids=("kb-a",),
                )
            }
        )
        return candidate, envelope, packet

    monkeypatch.setattr("app.tests.test_multi_goal_route_entry_v1._case", ordinary_case)
    handoff, runtime, retrieval, _ = _handoff_runtime(tmp_path, topic_subjects=True)

    def reviewed(lineage):
        return (
            DocumentTopicReviewV1(
                document_id=lineage.document_id,
                revision_id=lineage.document_revision_id,
                content_hash=lineage.content_hash,
                topics=("聚丙烯",),
                reviewed_by="reviewer",
                reviewed_at=NOW,
            ),
            "a" * 64,
        )

    runtime._topic_review_reader = SimpleNamespace(active_topic_review_for=reviewed)
    outcome = await runtime.execute_goal_handoff(handoff, max_calls=2, max_elapsed_ms=20_000)
    assert type(outcome.admission_context) is GoalDocumentAdmissionContextV3
    by_goal = {item.goal_id: item.observed_subject_refs for item in outcome.admission_context.items}
    assert by_goal == {
        handoff.route.goals[0].goal_id: ("pp",),
        handoff.route.goals[1].goal_id: (),
    }
    assert len(retrieval.calls) == 2
    from app.application.evidence.goal_evidence_status import build_goal_evidence_status_batch
    from app.domain.evidence.decisions import default_admission_policy
    from app.domain.evidence.ingestion import EvidenceAdmissionGate

    context = outcome.admission_context
    assembler = EvidenceAssembler(default_normalizer_registry())
    processing = assembler.ingest_goal_documents(
        outcome.batch,
        compilation=outcome.compilation,
        grant=handoff.grant,
        scopes=outcome.knowledge_scopes,
        assessed_at=NOW + timedelta(seconds=2),
        admission_context=context,
        route=handoff.route,
    )
    admission = EvidenceAdmissionGate(
        default_admission_policy(
            policy_snapshot_version=context.runtime_ref.policy_snapshot_version,
        )
    ).admit_goal_documents(
        processing,
        admission_context=context,
        batch=outcome.batch,
        grant=handoff.grant,
        route=handoff.route,
        scopes=outcome.knowledge_scopes,
        assessed_at=NOW + timedelta(seconds=2),
    )
    governance = assembler.assemble_goal_governance(processing, admission, context, handoff.route)
    status = build_goal_evidence_status_batch(
        handoff.route,
        outcome.compilation,
        outcome.batch,
        handoff.grant,
        assessed_at=NOW + timedelta(seconds=3),
        processing=processing,
        admission=admission,
        admission_context=context,
        governance=governance,
        scopes=outcome.knowledge_scopes,
    )
    assert [entry.reason_code for entry in status.entries] == [
        "DOCUMENT_BUSINESS_DATE_UNKNOWN",
        "GOAL_EVIDENCE_SUBJECT_UNVERIFIED",
    ]
    assert status.outcome == "refused"
    assert all(entry.citation_ids == () for entry in status.entries)
    from app.application.conversation.chat_service import _goal_terminal_status_message

    message = _goal_terminal_status_message(status)
    assert "请补充完整公司或主体名称" in message
    assert "资料业务日期尚未审核" in message
    assert "证据未通过充分性或时效核验" not in message


@pytest.mark.anyio
async def test_full_document_summary_waits_for_full_text_capability(tmp_path, monkeypatch):
    from app.domain.query_routing.goal_registry import GoalDefinition, GoalRegistry
    from app.tests import test_multi_goal_route_entry_v1 as route_fixture
    from app.tests import test_multi_goal_runtime_handoff as runtime_fixture

    registry = GoalRegistry(
        registry_version="test-v1",
        goals=(
            GoalDefinition(goal_type="business.descriptive_analysis", domain="business"),
            GoalDefinition(
                goal_type="knowledge.question_answer",
                domain="knowledge",
                allowed_evidence_kinds=("governed_document",),
                required_evidence_kinds=("governed_document",),
            ),
        ),
    )
    monkeypatch.setattr(route_fixture, "_GOAL_REGISTRY", registry)
    monkeypatch.setattr(runtime_fixture, "_GOAL_REGISTRY", registry)
    handoff, runtime, retrieval, _ = _handoff_runtime(tmp_path, summary_first=True)
    outcome = await runtime.execute_goal_handoff(handoff, max_calls=2, max_elapsed_ms=20_000)
    assert outcome.compilation.decisions[0].disposition == "unavailable"
    assert len(retrieval.calls) == 1


@pytest.mark.anyio
async def test_catalog_goal_rejects_release_change_after_request_binding(tmp_path, monkeypatch):
    from app.domain.query_routing.goal_registry import GoalDefinition, GoalRegistry
    from app.tests import test_multi_goal_route_entry_v1 as route_fixture
    from app.tests import test_multi_goal_runtime_handoff as runtime_fixture

    registry = GoalRegistry(
        registry_version="test-v1",
        goals=(
            GoalDefinition(goal_type="business.descriptive_analysis", domain="business"),
            GoalDefinition(
                goal_type="knowledge.question_answer",
                domain="knowledge",
                allowed_evidence_kinds=("governed_document",),
                required_evidence_kinds=("governed_document",),
            ),
        ),
    )
    monkeypatch.setattr(route_fixture, "_GOAL_REGISTRY", registry)
    monkeypatch.setattr(runtime_fixture, "_GOAL_REGISTRY", registry)
    handoff, runtime, _, _ = _handoff_runtime(tmp_path, catalog_first=True)
    compilation = runtime._goal_compiler.compile(
        route=handoff.route,
        grant=handoff.grant,
        envelope=handoff.envelope,
        packet=handoff.packet,
        resolved=handoff.resolved,
        goal_ids=handoff.goal_ids,
        document_decision=handoff.document_decision,
        max_calls=2,
        max_elapsed_ms=20_000,
    )
    context = GoalToolExecutionContext(compilation, handoff.route, handoff.grant)
    catalog_tool = runtime._executor._goal_tools["knowledge_catalog"]
    bound = await catalog_tool.bind_request(context, handoff)
    source = catalog_tool._snapshots._source
    source.records = ()
    node = next(item for item in compilation.plan.nodes if item.tool_name == "knowledge_catalog")
    with pytest.raises(ExecutionScopeViolation, match="GOAL_CATALOG_ACCESS_OR_RELEASE_INVALID"):
        await bound.tool.execute_goal(
            GoalNodeInvocation(
                node_id=node.node_id,
                goal_id=context.scope_for(node.node_id).goal_id,
                requirement_id=node.requirement_ids[0],
                query=node.inputs["query"],
                scope=context.scope_for(node.node_id),
            ),
            {},
            ExecutionCancellation(),
        )


@pytest.mark.anyio
async def test_multi_document_handoff_keeps_exact_pairs_through_admission(tmp_path, monkeypatch):
    from app.domain.query_routing.goal_registry import GoalDefinition, GoalRegistry

    registry = GoalRegistry(
        registry_version="test-v1",
        goals=(
            GoalDefinition(goal_type="business.descriptive_analysis", domain="business"),
            GoalDefinition(
                goal_type="knowledge.question_answer",
                domain="knowledge",
                allowed_evidence_kinds=("governed_document",),
                required_evidence_kinds=("governed_document",),
            ),
        ),
    )
    monkeypatch.setattr("app.tests.test_multi_goal_runtime_handoff._GOAL_REGISTRY", registry)
    monkeypatch.setattr("app.tests.test_multi_goal_route_plan_composition._GOAL_REGISTRY", registry)
    handoff = _multi_document_handoff()
    _, runtime, retrieval, _ = _handoff_runtime(tmp_path)
    outcome = await runtime.execute_goal_handoff(handoff, max_calls=2, max_elapsed_ms=20_000)
    assert outcome.batch is not None and outcome.batch.disposition == "ok"
    assert type(outcome.admission_context) is GoalDocumentAdmissionContextV2
    assert {
        (item.provenance.snapshot_id, item.provenance.document_id)
        for item in outcome.admission_context.items
    } == {
        (item.subject_binding.binding.release_id, item.subject_binding.binding.document_id)
        for item in handoff.document_decision.subject_bindings
    }
    assert len(retrieval.calls) == 2


def test_chat_multi_document_goal_refuses_unknown_freshness(tmp_path, monkeypatch):
    import app.application.conversation.chat_service as chat_service
    from app.domain.query_routing.goal_registry import GoalDefinition, GoalRegistry

    _enable_shared_context(monkeypatch)
    registry = GoalRegistry(
        registry_version="test-v1",
        goals=(
            GoalDefinition(goal_type="business.descriptive_analysis", domain="business"),
            GoalDefinition(
                goal_type="knowledge.question_answer",
                domain="knowledge",
                allowed_evidence_kinds=("governed_document",),
                required_evidence_kinds=("governed_document",),
            ),
        ),
    )
    monkeypatch.setattr("app.tests.test_multi_goal_runtime_handoff._GOAL_REGISTRY", registry)
    monkeypatch.setattr("app.tests.test_multi_goal_route_plan_composition._GOAL_REGISTRY", registry)
    handoff = _multi_document_handoff()
    _, runtime, retrieval, _ = _handoff_runtime(tmp_path)

    class _FixtureDateTime(chat_service.datetime):
        @classmethod
        def now(cls, tz=None):
            return NOW + timedelta(seconds=4)

    monkeypatch.setattr(chat_service, "datetime", _FixtureDateTime)
    planned = RoutePlanningResult(
        status="planned", authorization_outcome="full", multi_goal_handoff=handoff
    )
    events = _collect(
        ChatRequest(message=handoff.envelope.query_input.raw_query, kb_id="kb-a"),
        query_envelope=handoff.envelope,
        route_plan_service=_FixedRoutePlanService(planned),
        goal_orchestration_runtime=runtime,
        goal_evidence_assembler=EvidenceAssembler(default_normalizer_registry()),
        answer_service=_ForbiddenTool(),
        db_service=_ForbiddenTool(),
    )
    route = next(event for event in events if isinstance(event, RouteEvent))
    assert route.reason == "GOAL_EVIDENCE_INSUFFICIENT"
    assert len(retrieval.calls) == 2
    assert "governed excerpt" not in _answer_text(events)
    assert all(not event.items for event in events if isinstance(event, CitationsEvent))


@pytest.mark.parametrize("structured", [False, True])
def test_chat_multi_document_goal_delivers_only_with_synthetic_known_freshness(
    tmp_path,
    monkeypatch,
    structured,
):
    import app.application.conversation.chat_service as chat_service
    from app.domain.query_routing.goal_registry import GoalDefinition, GoalRegistry

    _enable_shared_context(monkeypatch)
    registry = GoalRegistry(
        registry_version="test-v1",
        goals=(
            GoalDefinition(goal_type="business.descriptive_analysis", domain="business"),
            GoalDefinition(
                goal_type="knowledge.question_answer",
                domain="knowledge",
                allowed_evidence_kinds=("governed_document",),
                required_evidence_kinds=("governed_document",),
            ),
        ),
    )
    monkeypatch.setattr("app.tests.test_multi_goal_runtime_handoff._GOAL_REGISTRY", registry)
    monkeypatch.setattr("app.tests.test_multi_goal_route_plan_composition._GOAL_REGISTRY", registry)
    monkeypatch.setattr("app.tests.test_multi_goal_route_entry_v1._GOAL_REGISTRY", registry)
    candidate, envelope, packet = _same_goal_subject_case()
    _, routing, model, _, _, _ = _runtime(tmp_path, enabled=True)
    model.response = candidate.model_dump(mode="json")
    routing._multi_goal_execution_enabled = True
    _, runtime, retrieval, _ = _handoff_runtime(tmp_path)

    class _FixtureDateTime(chat_service.datetime):
        @classmethod
        def now(cls, tz=None):
            return NOW + timedelta(seconds=4)

    class _KnownSourceRuntime:
        async def execute_goal_handoff(self, *args, **kwargs):
            outcome = await runtime.execute_goal_handoff(*args, **kwargs)
            proof = outcome.admission_context
            assert type(proof) is GoalDocumentAdmissionContextV2
            known = GoalDocumentAdmissionContextV2.build(
                **{
                    **proof.model_dump(exclude={"content_hash", "items", "subject_bindings"}),
                    "runtime_ref": proof.runtime_ref,
                    "subject_bindings": proof.subject_bindings,
                    "items": tuple(
                        item.model_copy(
                            update={
                                "freshness": Freshness(status="known", data_as_of=NOW),
                            }
                        )
                        for item in proof.items
                    ),
                }
            )
            return replace(outcome, admission_context=known)

        def release(self, request_id):
            runtime.release(request_id)

    class _Completion:
        provider_id = "test"
        provider_version = "no-network"

        def complete(self, request):
            payload = json.loads(request.prompt.rsplit("\n", 1)[-1])
            if request.operation == "knowledge_answer":
                return json.dumps(
                    {
                        "answer_kind": "direct_answer",
                        "missing_conditions": [],
                        "claims": [
                            {
                                "text": "governed excerpt",
                                "evidence_ids": [item["evidence_id"]],
                                "risk_level": "high",
                            }
                            for item in payload["EVIDENCE"]
                        ],
                    }
                )
            return json.dumps(
                {
                    "decisions": [
                        {
                            "claim_id": claim["claim_id"],
                            "outcome": "supported",
                            "relevance": "answers_question",
                            "evidence_ids": claim["evidence_ids"],
                        }
                        for claim in payload["CLAIMS"]
                    ]
                }
            )

    monkeypatch.setattr(chat_service, "datetime", _FixtureDateTime)
    completion = _Completion()
    views = []
    events = _collect(
        ChatRequest(message=envelope.query_input.raw_query, kb_id="kb-a"),
        query_envelope=envelope,
        route_plan_service=routing,
        goal_orchestration_runtime=_KnownSourceRuntime(),
        delivery_view_consumer=views.append if structured else None,
        goal_evidence_assembler=EvidenceAssembler(default_normalizer_registry()),
        goal_knowledge_strategy=KnowledgeQuestionAnswerStrategy(completion),
        goal_knowledge_verifier=KnowledgeSemanticEntailmentVerifier(completion),
        goal_analysis_budget=AnalysisBudget(
            max_claims=8, max_comparison_cells=8, max_output_tokens=1024, max_duration_ms=10_000
        ),
        answer_service=_ForbiddenTool(),
        db_service=_ForbiddenTool(),
    )
    route = next(event for event in events if isinstance(event, RouteEvent))
    assert route.reason == "multi_goal_delivery_v1"
    assert route.flags["answer_view_expected"] is structured
    assert len(views) == int(structured)
    assert len(retrieval.calls) == 2
    citations = next(event for event in events if isinstance(event, CitationsEvent))
    assert {item.file_id for item in citations.items} == {"doc-a", "doc-b"}


@pytest.mark.anyio
async def test_multi_document_tool_binding_preserves_exact_kb_document_pairs(tmp_path):
    handoff = _multi_document_handoff()
    _, runtime, _, tool = _handoff_runtime(tmp_path)
    compilation = runtime._goal_compiler.compile(
        route=handoff.route,
        grant=handoff.grant,
        envelope=handoff.envelope,
        packet=handoff.packet,
        resolved=handoff.resolved,
        goal_ids=handoff.goal_ids,
        document_decision=handoff.document_decision,
        max_calls=2,
        max_elapsed_ms=20_000,
    )
    binding = await tool.bind_request(
        GoalToolExecutionContext(compilation, handoff.route, handoff.grant),
        handoff,
    )
    assert len(binding.knowledge_scopes) == 1
    assert [
        (source.kb_id, source.document_ids) for source in binding.knowledge_scopes[0].sources
    ] == [
        ("kb-a", ("doc-a",)),
        ("kb-b", ("doc-b",)),
    ]
    assert tool._scopes == {}


@pytest.mark.anyio
async def test_multi_document_tool_binding_rejects_changed_release_identity(tmp_path):
    handoff = _multi_document_handoff()
    _, runtime, _, tool = _handoff_runtime(tmp_path)
    compilation = runtime._goal_compiler.compile(
        route=handoff.route,
        grant=handoff.grant,
        envelope=handoff.envelope,
        packet=handoff.packet,
        resolved=handoff.resolved,
        goal_ids=handoff.goal_ids,
        document_decision=handoff.document_decision,
        max_calls=2,
        max_elapsed_ms=20_000,
    )
    genuine = tool._snapshots

    class ChangedSnapshot:
        def capture(self, **kwargs):
            captured = genuine.capture(**kwargs)
            identities = list(captured.document_identities)
            identities[1] = identities[1].model_copy(update={"revision_id": "new-revision"})
            return replace(captured, document_identities=tuple(identities))

    tool._snapshots = ChangedSnapshot()
    with pytest.raises(ExecutionScopeViolation, match="GOAL_DOCUMENT_VERSION_CHANGED"):
        await tool.bind_request(
            GoalToolExecutionContext(compilation, handoff.route, handoff.grant),
            handoff,
        )


@pytest.mark.anyio
async def test_formal_handoff_uses_real_adapter_and_exact_document_scopes(tmp_path):
    handoff, runtime, retrieval, singleton = _handoff_runtime(tmp_path)
    result = await runtime.execute_goal_handoff(handoff, max_calls=2, max_elapsed_ms=20_000)
    assert result.batch.used_calls == 2
    assert len(result.knowledge_scopes) == 2 and result.continuation_checkpoint is None
    assert all(scope.grant == handoff.grant for scope in result.knowledge_scopes)
    assert [item.status for item in result.batch.results] == ["ok", "ok"]
    assert singleton._scopes == {}  # no cross-request mutable tool context
    assert {b.document_ids for _, kwargs in retrieval.calls for b in kwargs["source_bindings"]} == {
        ("doc-a",),
        ("doc-b",),
    }
    assert all(kwargs["scope_grant"] is handoff.grant for _, kwargs in retrieval.calls)
    assert {e.file_id for r in result.batch.results for e in r.typed_payload.excerpts} == {
        "doc-a",
        "doc-b",
    }
    replay = await runtime.execute_goal_handoff(handoff, max_calls=2, max_elapsed_ms=20_000)
    assert replay == result and len(retrieval.calls) == 2
    runtime.release(handoff.grant.request_id)
    assert not runtime._goal_replay


@pytest.mark.anyio
@pytest.mark.parametrize("nested", [False, True])
async def test_knowledge_denial_retains_safe_operator_reason(tmp_path, monkeypatch, caplog, nested):
    from app.domain.knowledge_base.errors import KnowledgeBaseSnapshotError

    handoff, runtime, _, tool = _handoff_runtime(tmp_path)
    reason = "KNOWLEDGE_BASE_DOCUMENT_SCOPE_CARDINALITY_UNSUPPORTED"

    async def refused(**kwargs):
        if nested:
            raise ExceptionGroup(
                "hidden", [ValueError("private payload"), KnowledgeBaseSnapshotError(reason)]
            )
        raise KnowledgeBaseSnapshotError("private payload")

    monkeypatch.setattr(tool._tool, "retrieve_scoped", refused)
    with pytest.raises(ExecutionScopeViolation):
        await runtime.execute_goal_handoff(handoff, max_calls=2, max_elapsed_ms=20_000)
    assert f"request_id={handoff.grant.request_id}" in caplog.text
    assert "reason=" + (reason if nested else "snapshot_error") in caplog.text
    assert "private payload" not in caplog.text


@pytest.mark.anyio
@pytest.mark.parametrize("case", ["disabled", "tamper", "revoked", "leak"])
async def test_formal_handoff_fails_closed_without_legacy_fallback(tmp_path, case):
    handoff, runtime, retrieval, _ = _handoff_runtime(
        tmp_path,
        leak=case == "leak",
        denied=case == "revoked",
        execution_enabled=case != "disabled",
    )
    if case == "tamper":
        handoff = replace(
            handoff,
            route=handoff.route.model_copy(
                update={
                    "request_ref": handoff.route.request_ref.model_copy(
                        update={"request_id": "other-request"}
                    )
                }
            ),
        )
    with pytest.raises((ExecutionScopeViolation, ExecutionResolutionError)):
        await runtime.execute_goal_handoff(handoff, max_calls=2, max_elapsed_ms=20_000)
    if case != "leak":
        assert not retrieval.calls
    assert not runtime._goal_replay


@pytest.mark.anyio
@pytest.mark.parametrize("change", ["cancel", "expire"])
@pytest.mark.parametrize("replay", [False, True])
async def test_handoff_rechecks_cancellation_and_authorization_after_binding(
    tmp_path,
    monkeypatch,
    change,
    replay,
):
    handoff, runtime, retrieval, tool = _handoff_runtime(tmp_path)
    if replay:
        await runtime.execute_goal_handoff(handoff, max_calls=2, max_elapsed_ms=20_000)
    token = ExecutionCancellation()
    original_bind = tool.bind_request

    async def changed_during_bind(context, proof):
        result = await original_bind(context, proof)
        if change == "cancel":
            token.cancel("USER_CANCELLED")
        else:
            monkeypatch.setattr(runtime, "_clock", lambda: handoff.grant.expires_at)
        return result

    monkeypatch.setattr(tool, "bind_request", changed_during_bind)
    code = "GOAL_EXECUTION_CANCELLED" if change == "cancel" else "SCOPE_GRANT_EXPIRED"
    with pytest.raises(ExecutionScopeViolation, match=code):
        await runtime.execute_goal_handoff(
            handoff,
            max_calls=2,
            max_elapsed_ms=20_000,
            cancellation=token,
        )
    assert len(retrieval.calls) == (2 if replay else 0)
    assert not runtime._goal_replay


@pytest.mark.anyio
async def test_handoff_does_not_release_results_when_grant_expires_during_retrieval(
    tmp_path, monkeypatch
):
    handoff, runtime, retrieval, _ = _handoff_runtime(tmp_path)
    original_retrieve = retrieval.retrieve_raw

    def expires_during_retrieval(*args, **kwargs):
        pack = original_retrieve(*args, **kwargs)
        monkeypatch.setattr(runtime, "_clock", lambda: handoff.grant.expires_at)
        return pack

    monkeypatch.setattr(retrieval, "retrieve_raw", expires_during_retrieval)
    with pytest.raises(ExecutionScopeViolation, match="SCOPE_GRANT_EXPIRED"):
        await runtime.execute_goal_handoff(handoff, max_calls=2, max_elapsed_ms=20_000)
    assert len(retrieval.calls) == 2
    assert not runtime._goal_replay


@pytest.mark.parametrize("progress_enabled", [False, True])
def test_chat_dispatches_handoff_but_does_not_present_unverified_tool_payload(
    tmp_path, monkeypatch, progress_enabled
):
    import app.application.conversation.chat_service as chat_service

    _enable_shared_context(monkeypatch)
    from app.schemas.events import TaskProgressEvent

    monkeypatch.setattr(
        chat_service,
        "get_settings",
        lambda: SimpleNamespace(
            flags=SimpleNamespace(execution_progress_sse_v1=progress_enabled),
        ),
    )

    class FixtureDateTime(chat_service.datetime):
        @classmethod
        def now(cls, tz=None):
            return NOW + timedelta(seconds=4)

    monkeypatch.setattr(chat_service, "datetime", FixtureDateTime)
    handoff, runtime, retrieval, _ = _handoff_runtime(tmp_path)
    planned = RoutePlanningResult(
        status="planned", authorization_outcome="full", multi_goal_handoff=handoff
    )
    events = _collect(
        ChatRequest(
            message=handoff.envelope.query_input.raw_query,
            kb_id="kb-a",
            execution_progress_version="execution-task-progress.v2",
        ),
        query_envelope=handoff.envelope,
        route_plan_service=_FixedRoutePlanService(planned),
        goal_orchestration_runtime=runtime,
        answer_service=_ForbiddenTool(),
        db_service=_ForbiddenTool(),
    )
    assert len(retrieval.calls) == 2
    route = next(event for event in events if isinstance(event, RouteEvent))
    assert route.reason == "MULTI_GOAL_EVIDENCE_DELIVERY_NOT_READY"
    assert route.terminal_stage == "evidence" and route.flags["execution_skipped"] is False
    assert "governed excerpt" not in _answer_text(events)
    assert all(not event.items for event in events if isinstance(event, CitationsEvent))
    assert not runtime._goal_replay

    names = [event.type.value for event in events]
    assert names.count("start") == names.count("done") == 1
    progress = [event.progress for event in events if isinstance(event, TaskProgressEvent)]
    assert bool(progress) is progress_enabled
    if progress:
        assert progress[-1].status == "failed"


@pytest.mark.parametrize("with_subject_gaps", [False, True])
def test_chat_evidence_gate_refuses_unknown_business_freshness(
    tmp_path, monkeypatch, caplog, with_subject_gaps
):
    import app.application.conversation.chat_service as chat_service
    from app.tests import test_multi_goal_route_entry_v1 as route_fixture
    from app.domain.query_routing.goal_registry import GoalDefinition, GoalRegistry

    _enable_shared_context(monkeypatch)
    registry = GoalRegistry(
        registry_version="test-v1",
        goals=(
            GoalDefinition(goal_type="business.descriptive_analysis", domain="business"),
            GoalDefinition(
                goal_type="knowledge.question_answer",
                domain="knowledge",
                allowed_evidence_kinds=("governed_document",),
                required_evidence_kinds=("governed_document",),
            ),
        ),
    )
    monkeypatch.setattr(route_fixture, "_GOAL_REGISTRY", registry)
    monkeypatch.setattr("app.tests.test_multi_goal_runtime_handoff._GOAL_REGISTRY", registry)
    if with_subject_gaps:
        from app.domain.query_routing.query_envelope import RequestedResources
        from app.tests.test_multi_goal_scope_issuance import _query_context

        def current_and_content():
            candidate, envelope, packet = _query_context(
                (
                    ("聚丙烯在产装置总数能否确认", "knowledge.question_answer"),
                    ("查找碳纤维资料", "knowledge.question_answer"),
                )
            )
            first, second = candidate.goal_candidates
            first = first.model_copy(update={"document_answer_purpose": "business_validity"})
            scoped = RequestedResources(selection_mode="scoped", knowledge_base_ids=("kb-a",))
            return (
                candidate.model_copy(update={"goal_candidates": (first, second)}),
                envelope.model_copy(update={"requested_resources": scoped}),
                packet,
            )

        monkeypatch.setattr(route_fixture, "_case", current_and_content)
    handoff, runtime, retrieval, _ = _handoff_runtime(tmp_path, topic_subjects=with_subject_gaps)

    class _FixtureDateTime(chat_service.datetime):
        @classmethod
        def now(cls, tz=None):
            return NOW + timedelta(seconds=4)

    monkeypatch.setattr(chat_service, "datetime", _FixtureDateTime)
    planned = RoutePlanningResult(
        status="planned", authorization_outcome="full", multi_goal_handoff=handoff
    )
    events = _collect(
        ChatRequest(message=handoff.envelope.query_input.raw_query, kb_id="kb-a"),
        query_envelope=handoff.envelope,
        route_plan_service=_FixedRoutePlanService(planned),
        goal_orchestration_runtime=runtime,
        goal_evidence_assembler=EvidenceAssembler(default_normalizer_registry()),
        answer_service=_ForbiddenTool(),
        db_service=_ForbiddenTool(),
    )
    route = next(event for event in events if isinstance(event, RouteEvent))
    assert route.reason == "GOAL_EVIDENCE_INSUFFICIENT"
    assert route.terminal_stage == "evidence" and len(retrieval.calls) == 2
    if with_subject_gaps:
        first, second = _answer_text(events).splitlines()[-2:]
        assert "主体" in first and "业务日期尚未审核" in first
        assert "总数" in first and "完整清单" in first and "实际状态" in first
        assert "请补充完整公司或主体名称" in second and "完整清单" not in second
        assert "GOAL_EVIDENCE_SUBJECT_UNVERIFIED" in caplog.text
    else:
        assert "1. 资料业务日期尚未审核，无法核验该目标" in _answer_text(events)
        assert "2. 资料业务日期尚未审核，无法核验该目标" in _answer_text(events)
    assert "governed excerpt" not in _answer_text(events)
    assert all(not event.items for event in events if isinstance(event, CitationsEvent))
    assert not runtime._goal_replay
    assert "DOCUMENT_BUSINESS_DATE_UNKNOWN" in caplog.text
    assert "multi-goal evidence refused" in caplog.text
    assert "governed excerpt" not in caplog.text


def test_chat_explains_independent_failure_without_exposing_sibling_payload(tmp_path, monkeypatch):
    import app.application.conversation.chat_service as chat_service
    from app.tests import test_multi_goal_route_entry_v1 as route_fixture
    from app.domain.query_routing.goal_registry import GoalDefinition, GoalRegistry

    _enable_shared_context(monkeypatch)
    registry = GoalRegistry(
        registry_version="test-v1",
        goals=(
            GoalDefinition(goal_type="business.descriptive_analysis", domain="business"),
            GoalDefinition(
                goal_type="knowledge.question_answer",
                domain="knowledge",
                allowed_evidence_kinds=("governed_document",),
                required_evidence_kinds=("governed_document",),
            ),
        ),
    )
    monkeypatch.setattr(route_fixture, "_GOAL_REGISTRY", registry)
    monkeypatch.setattr("app.tests.test_multi_goal_runtime_handoff._GOAL_REGISTRY", registry)
    handoff, runtime, retrieval, _ = _handoff_runtime(tmp_path)

    class _FixtureDateTime(chat_service.datetime):
        @classmethod
        def now(cls, tz=None):
            return NOW + timedelta(seconds=4)

    class _PartialRuntime:
        async def execute_goal_handoff(self, *args, **kwargs):
            outcome = await runtime.execute_goal_handoff(*args, **kwargs)
            batch = outcome.batch
            failed = GoalToolResultV1.build(
                **{
                    **batch.results[0].model_dump(exclude={"schema_version", "content_hash"}),
                    "status": "failed",
                    "typed_payload": None,
                    "source_versions": {},
                    "error_code": "SIMULATED_TOOL_FAILURE",
                }
            )
            partial = GoalExecutionBatchV1.build(
                **{
                    **batch.model_dump(
                        exclude={"schema_version", "content_hash", "disposition", "results"}
                    ),
                    "results": (failed, batch.results[1]),
                }
            )
            return replace(outcome, batch=partial, admission_context=None)

        def release(self, request_id):
            runtime.release(request_id)

    monkeypatch.setattr(chat_service, "datetime", _FixtureDateTime)
    planned = RoutePlanningResult(
        status="planned", authorization_outcome="full", multi_goal_handoff=handoff
    )
    events = _collect(
        ChatRequest(message=handoff.envelope.query_input.raw_query, kb_id="kb-a"),
        query_envelope=handoff.envelope,
        route_plan_service=_FixedRoutePlanService(planned),
        goal_orchestration_runtime=_PartialRuntime(),
        goal_evidence_assembler=EvidenceAssembler(default_normalizer_registry()),
        answer_service=_ForbiddenTool(),
        db_service=_ForbiddenTool(),
    )
    route = next(event for event in events if isinstance(event, RouteEvent))
    assert route.reason == "MULTI_GOAL_EVIDENCE_DELIVERY_NOT_READY"
    assert "1. 执行失败" in _answer_text(events)
    assert "2. 缺少完整的证据治理证明" in _answer_text(events)
    assert "governed excerpt" not in _answer_text(events)
    assert all(not event.items for event in events if isinstance(event, CitationsEvent))
    assert len(retrieval.calls) == 2 and not runtime._goal_replay


@pytest.mark.parametrize(
    "action, expected", [("rewrite", "follow_up"), ("pass_through", "new_question")]
)
def test_projected_context_reflects_resolved_query_plan(action, expected):
    from app.application.conversation.chat_service import _packet_context_event
    from app.domain.context.query_plan import QueryPlan

    query = "甲公司何时成立？"
    plan = QueryPlan(
        raw_query="它何时成立？" if action == "rewrite" else query,
        action=action,
        effective_query=query,
        history_scope="recent" if action == "rewrite" else "none",
        relation_type="recent_context_followup" if action == "rewrite" else "standalone",
    )
    event = _packet_context_event(SimpleNamespace(query_plan=plan, effective_query=query))
    assert event.dialogue_act == expected and event.standalone_query == query
    assert event.inherits_previous_turn is (action == "rewrite")


@pytest.mark.parametrize("progress_enabled", [False, True])
def test_chat_delivers_only_verified_goal_claims_with_original_citations(
    tmp_path, monkeypatch, progress_enabled
):
    import app.application.conversation.chat_service as chat_service
    from app.schemas.events import TaskProgressEvent
    from app.tests import test_multi_goal_route_entry_v1 as route_fixture
    from app.domain.query_routing.goal_registry import GoalDefinition, GoalRegistry

    _enable_shared_context(monkeypatch)
    settings = chat_service.get_settings()
    monkeypatch.setattr(
        chat_service,
        "get_settings",
        lambda: SimpleNamespace(
            flags=settings.flags.model_copy(update={"execution_progress_sse_v1": progress_enabled}),
        ),
    )
    registry = GoalRegistry(
        registry_version="test-v1",
        goals=(
            GoalDefinition(goal_type="business.descriptive_analysis", domain="business"),
            GoalDefinition(
                goal_type="knowledge.question_answer",
                domain="knowledge",
                allowed_evidence_kinds=("governed_document",),
                required_evidence_kinds=("governed_document",),
            ),
        ),
    )
    monkeypatch.setattr(route_fixture, "_GOAL_REGISTRY", registry)
    monkeypatch.setattr("app.tests.test_multi_goal_runtime_handoff._GOAL_REGISTRY", registry)
    handoff, runtime, retrieval, _ = _handoff_runtime(tmp_path)

    class _FixtureDateTime(chat_service.datetime):
        @classmethod
        def now(cls, tz=None):
            return NOW + timedelta(seconds=4)

    class _KnownSourceRuntime:
        async def execute_goal_handoff(self, *args, **kwargs):
            outcome = await runtime.execute_goal_handoff(*args, **kwargs)
            proof = outcome.admission_context
            assert isinstance(proof, GoalDocumentAdmissionContextV1)
            known = GoalDocumentAdmissionContextV1.build(
                **{
                    **proof.model_dump(exclude={"content_hash", "items"}),
                    "runtime_ref": proof.runtime_ref,
                    "items": tuple(
                        item.model_copy(
                            update={
                                "freshness": Freshness(status="known", data_as_of=NOW),
                            }
                        )
                        for item in proof.items
                    ),
                }
            )
            return replace(outcome, admission_context=known)

        def release(self, request_id):
            runtime.release(request_id)

    class _Completion:
        provider_id = "test"
        provider_version = "no-network"

        def complete(self, request):
            payload = json.loads(request.prompt.rsplit("\n", 1)[-1])
            if request.operation == "knowledge_answer":
                evidence_id = payload["EVIDENCE"][0]["evidence_id"]
                return json.dumps(
                    {
                        "answer_kind": "direct_answer",
                        "missing_conditions": [],
                        "claims": [
                            {
                                "text": "governed excerpt",
                                "evidence_ids": [evidence_id],
                                "risk_level": "high",
                            }
                        ],
                    }
                )
            return json.dumps(
                {
                    "decisions": [
                        {
                            "claim_id": claim["claim_id"],
                            "outcome": "supported",
                            "relevance": "answers_question",
                            "evidence_ids": claim["evidence_ids"],
                        }
                        for claim in payload["CLAIMS"]
                    ]
                }
            )

    monkeypatch.setattr(chat_service, "datetime", _FixtureDateTime)
    completion = _Completion()
    planned = RoutePlanningResult(
        status="planned", authorization_outcome="full", multi_goal_handoff=handoff
    )
    assert chat_service.get_settings().flags.execution_progress_sse_v1 is progress_enabled
    events = _collect(
        ChatRequest(
            message=handoff.envelope.query_input.raw_query,
            kb_id="kb-a",
            execution_progress_version="execution-task-progress.v2",
        ),
        query_envelope=handoff.envelope,
        route_plan_service=_FixedRoutePlanService(planned),
        goal_orchestration_runtime=_KnownSourceRuntime(),
        goal_evidence_assembler=EvidenceAssembler(default_normalizer_registry()),
        goal_knowledge_strategy=KnowledgeQuestionAnswerStrategy(completion),
        goal_knowledge_verifier=KnowledgeSemanticEntailmentVerifier(completion),
        goal_analysis_budget=AnalysisBudget(
            max_claims=8,
            max_comparison_cells=8,
            max_output_tokens=1024,
            max_duration_ms=10_000,
        ),
        answer_service=_ForbiddenTool(),
        db_service=_ForbiddenTool(),
    )
    route = next(event for event in events if isinstance(event, RouteEvent))
    assert route.reason == "multi_goal_delivery_v1"
    assert len(retrieval.calls) == 2
    retrieved = next(event for event in events if isinstance(event, RetrievalEvent))
    assert retrieved.vector_hits == 2 and retrieved.table_fact_hits == 0
    assert _answer_text(events).count("governed excerpt") == 2
    citations = next(event for event in events if isinstance(event, CitationsEvent))
    assert len(citations.items) == 2
    assert {item.file_id for item in citations.items} == {"doc-a", "doc-b"}
    assert not runtime._goal_replay

    names = [event.type.value for event in events]
    assert names.count("start") == names.count("done") == 1
    progress = [event.progress for event in events if isinstance(event, TaskProgressEvent)]
    assert bool(progress) is progress_enabled
    if progress:
        assert progress[0].phase == "planning"
        assert progress[-1].status == "completed"
        assert names.index("task_progress") < names.index("answer_delta")
        assert [item.sequence for item in progress] == sorted({item.sequence for item in progress})
        assert {item.phase for item in progress} >= {"execution", "analysis", "delivery"}


@pytest.mark.parametrize("known_source", [True, False])
def test_chat_partially_delivers_only_independent_verified_goal(
    tmp_path,
    monkeypatch,
    known_source,
):
    import app.application.conversation.chat_service as chat_service
    from app.tests import test_multi_goal_route_entry_v1 as route_fixture
    from app.domain.query_routing.goal_registry import GoalDefinition, GoalRegistry

    _enable_shared_context(monkeypatch)
    registry = GoalRegistry(
        registry_version="test-v1",
        goals=(
            GoalDefinition(goal_type="business.descriptive_analysis", domain="business"),
            GoalDefinition(
                goal_type="knowledge.question_answer",
                domain="knowledge",
                allowed_evidence_kinds=("governed_document",),
                required_evidence_kinds=("governed_document",),
            ),
        ),
    )
    monkeypatch.setattr(route_fixture, "_GOAL_REGISTRY", registry)
    monkeypatch.setattr("app.tests.test_multi_goal_runtime_handoff._GOAL_REGISTRY", registry)
    handoff, runtime, retrieval, tool = _handoff_runtime(tmp_path)

    class _FixtureDateTime(chat_service.datetime):
        @classmethod
        def now(cls, tz=None):
            return NOW + timedelta(seconds=4)

    class _PartialKnownRuntime:
        async def execute_goal_handoff(self, *args, **kwargs):
            outcome = await runtime.execute_goal_handoff(*args, **kwargs)
            first, second = outcome.batch.results
            failed = GoalToolResultV1.build(
                **{
                    **first.model_dump(exclude={"schema_version", "content_hash"}),
                    "status": "failed",
                    "typed_payload": None,
                    "source_versions": {},
                    "error_code": "SIMULATED_TOOL_FAILURE",
                }
            )
            partial = GoalExecutionBatchV1.build(
                **{
                    **outcome.batch.model_dump(
                        exclude={
                            "schema_version",
                            "content_hash",
                            "disposition",
                            "results",
                        }
                    ),
                    "results": (failed, second),
                }
            )
            proof = build_goal_document_admission_context(
                handoff=handoff,
                compilation=outcome.compilation,
                batch=partial,
                scopes=outcome.knowledge_scopes,
                receipts={second.node_id: outcome.admission_context.items[1].membership_receipt},
                assessed_at=NOW + timedelta(seconds=2),
                classification="confidential",
                connector_id=tool.connector_id,
                connector_version=tool.connector_version,
            )
            if known_source:
                proof = GoalDocumentAdmissionContextV1.build(
                    **{
                        **proof.model_dump(exclude={"content_hash", "items"}),
                        "runtime_ref": proof.runtime_ref,
                        "items": tuple(
                            item.model_copy(
                                update={
                                    "freshness": Freshness(status="known", data_as_of=NOW),
                                }
                            )
                            for item in proof.items
                        ),
                    }
                )
            return replace(outcome, batch=partial, admission_context=proof)

        def release(self, request_id):
            runtime.release(request_id)

    class _Completion:
        provider_id = "test"
        provider_version = "no-network"

        def complete(self, request):
            payload = json.loads(request.prompt.rsplit("\n", 1)[-1])
            if request.operation == "knowledge_answer":
                evidence_id = payload["EVIDENCE"][0]["evidence_id"]
                return json.dumps(
                    {
                        "answer_kind": "direct_answer",
                        "missing_conditions": [],
                        "claims": [
                            {
                                "text": "governed excerpt",
                                "evidence_ids": [evidence_id],
                                "risk_level": "high",
                            }
                        ],
                    }
                )
            return json.dumps(
                {
                    "decisions": [
                        {
                            "claim_id": claim["claim_id"],
                            "outcome": "supported",
                            "relevance": "answers_question",
                            "evidence_ids": claim["evidence_ids"],
                        }
                        for claim in payload["CLAIMS"]
                    ]
                }
            )

    monkeypatch.setattr(chat_service, "datetime", _FixtureDateTime)
    planned = RoutePlanningResult(
        status="planned", authorization_outcome="full", multi_goal_handoff=handoff
    )
    completion = _Completion()
    events = _collect(
        ChatRequest(message=handoff.envelope.query_input.raw_query, kb_id="kb-a"),
        query_envelope=handoff.envelope,
        route_plan_service=_FixedRoutePlanService(planned),
        goal_orchestration_runtime=_PartialKnownRuntime(),
        goal_evidence_assembler=EvidenceAssembler(default_normalizer_registry()),
        goal_knowledge_strategy=KnowledgeQuestionAnswerStrategy(completion),
        goal_knowledge_verifier=KnowledgeSemanticEntailmentVerifier(completion),
        goal_analysis_budget=AnalysisBudget(
            max_claims=8,
            max_comparison_cells=8,
            max_output_tokens=1024,
            max_duration_ms=10_000,
        ),
        answer_service=_ForbiddenTool(),
        db_service=_ForbiddenTool(),
    )
    route = next(event for event in events if isinstance(event, RouteEvent))
    if not known_source:
        assert route.reason == "GOAL_EVIDENCE_INSUFFICIENT"
        assert "governed excerpt" not in _answer_text(events)
        assert all(not event.items for event in events if isinstance(event, CitationsEvent))
        return
    assert route.reason == "multi_goal_delivery_v1"
    answer = _answer_text(events)
    assert "1. " in answer and "该目标执行失败，暂无可交付的事实回答" in answer
    assert answer.count("governed excerpt") == 1
    citations = next(event for event in events if isinstance(event, CitationsEvent))
    assert len(citations.items) == 1 and citations.items[0].file_id == "doc-b"
    assert len(retrieval.calls) == 2 and not runtime._goal_replay
