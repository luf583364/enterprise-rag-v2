"""Real mixed Execution/Evidence/Analysis/Delivery with local permission and data fakes."""

import asyncio
import json

import pytest

from app.application.query_routing.analysis_directive_service import AnalysisDirectiveService
from app.application.analysis.analysis_shadow_runner import AnalysisShadowRunner
from app.application.analysis.business_record_data_view_projector import (
    BusinessRecordDataViewProjector,
)
from app.application.analysis.claim_verifier_v2 import ClaimVerifierV2
from app.application.data_services.db_service import DbService
from app.application.delivery.delivery_shadow_v1 import DeliveryShadowV1
from app.application.orchestration.governed_knowledge_record_composite_primary import (
    GovernedKnowledgeRecordCompositePrimary,
)
from app.application.orchestration.governed_record_lookup_primary import (
    GovernedRecordLookupPrimaryError,
)
from app.application.analysis.knowledge_record_analysis_strategy import (
    KnowledgeRecordAnalysisStrategy,
)
from app.application.analysis.knowledge_semantic_analysis import (
    KnowledgeQuestionAnswerStrategy,
    KnowledgeSemanticEntailmentVerifier,
)
from app.domain.knowledge_base.errors import KnowledgeBaseRealtimeAccessDenied
from app.domain.knowledge_base.snapshots import AuthorizedKnowledgeBaseCatalogSnapshot
from app.domain.query_routing.hashing import canonical_sha256
from app.domain.skill_runtime.knowledge_scope import KnowledgeSkillScopeV1, KnowledgeSkillSourceV1
from app.tests.audit_fakes import RecordingAuditSink
from app.tests.test_governed_record_lookup_primary import _Executor, ORDER
from app.tests.test_knowledge_record_node_authorization import composite_fixture
from app.tests.test_knowledge_semantic_analysis import Completion, supported
from app.tests.test_knowledge_skill_selected_scope import _Retrieval, _Membership, _snapshot_ref
from app.tests.test_route_plan_fixtures import _packet

RULE = "员工报销需要提供发票。"


class _Rules(_Retrieval):
    def __init__(self, *, failure=None, revoke=None):
        super().__init__(
            fail="policy" if failure == "timeout" else None,
            empty=failure == "empty",
            wrong_release=failure == "release",
        )
        self.revoke = revoke

    def retrieve(self, query, kb, **kwargs):
        pack = super().retrieve(query, kb, **kwargs)
        return pack.model_copy(
            update={"items": [item.model_copy(update={"text": RULE}) for item in pack.items]}
        )

    def revalidate_snapshot_access(self, **kwargs):
        super().revalidate_snapshot_access(**kwargs)
        if self.revoke == kwargs["stage"]:
            raise KnowledgeBaseRealtimeAccessDenied("KNOWLEDGE_BASE_ACCESS_REVOKED")


def _request(factory_args, context):
    envelope, route = factory_args["envelope"], factory_args["route_plan"]
    query = f"查询订单 {ORDER} 并说明公司报销凭证要求。"
    envelope = envelope.model_copy(
        update={
            "query_input": envelope.query_input.model_copy(update={"raw_query": query}),
        }
    )
    packet = _packet(query, envelope.request_context.request_id)
    goals = tuple(
        goal.model_copy(
            update={
                "evidence_requirements": tuple(
                    req.model_copy(update={"evidence_kind": "governed_document"})
                    for req in goal.evidence_requirements
                ),
            }
        )
        if goal.goal_type == "knowledge.question_answer"
        else goal
        for goal in route.goals
    )
    route = route.model_copy(
        update={
            "goals": goals,
            "query_resolution": route.query_resolution.model_copy(
                update={"effective_query": query}
            ),
            "request_ref": route.request_ref.model_copy(
                update={
                    "context_packet_id": packet.context_packet_id,
                    "query_envelope_hash": canonical_sha256(envelope),
                }
            ),
        }
    )
    sidecar = AnalysisDirectiveService().build(route)
    return dict(
        envelope=envelope,
        route_plan=route,
        grant=factory_args["grant"],
        context_packet=packet,
        knowledge_scope=context.knowledge_scope,
        analysis_directive=sidecar.directive,
        analysis_directive_decision=sidecar.decision,
    )


def _runtime(*, failure=None, revoke=None, verification="supported", rows=None, max_claims=256):
    factory, args, context, state = composite_fixture()
    request = _request(args, context)
    executor = _Executor([[ORDER]] if rows is None else rows)
    sink = RecordingAuditSink()
    retrieval = _Rules(failure=failure, revoke=revoke)
    membership = _Membership()

    def answer(call):
        data = json.loads(call.prompt.split("\n", 1)[1])
        return json.dumps(
            {
                "answer_kind": "direct_answer",
                "missing_conditions": [],
                "claims": [
                    {
                        "text": RULE,
                        "evidence_ids": [item["evidence_id"] for item in data["EVIDENCE"]],
                    }
                ],
            }
        )

    def verify(call):
        data = json.loads(call.prompt.split("\n", 1)[1])
        return (
            supported(data["CLAIM"]["evidence_ids"])
            if verification == "supported"
            else json.dumps(
                {
                    "outcome": "unsupported",
                    "relevance": "off_topic",
                    "evidence_ids": [],
                }
            )
        )

    completion = Completion(answer, verify)
    analysis = AnalysisShadowRunner(
        strategy=KnowledgeRecordAnalysisStrategy(
            knowledge_strategy=KnowledgeQuestionAnswerStrategy(
                completion,
                allow_business_records=True,
            )
        ),
        verifier=ClaimVerifierV2(
            semantic_verifier=KnowledgeSemanticEntailmentVerifier(
                completion,
                allow_business_records=True,
            )
        ),
        data_view_projector=BusinessRecordDataViewProjector(),
        delivery_shadow=DeliveryShadowV1(observability_sink=sink),
        max_claims=max_claims,
    )
    runtime = GovernedKnowledgeRecordCompositePrimary(
        db_service=DbService(executor, catalog=factory.catalog, observability_sink=sink),
        access_factory=factory,
        retrieval_service=retrieval,
        membership_verifier=membership,
        analysis_runner=analysis,
        observability_sink=sink,
        clock=lambda: state.now,
    )
    return runtime, request, executor, retrieval, completion, sink, state


def test_one_plan_preserves_both_sources_and_displays_exact_order_and_verified_rules():
    runtime, request, executor, retrieval, completion, sink, _ = _runtime()
    result = asyncio.run(runtime.run(**request))
    assert len(executor.calls) == len(retrieval.calls) == len(sink.records) == 1
    assert len(completion.requests) == 2
    # The knowledge model receives only approved policy text, never DB rows.
    data = json.loads(completion.requests[0].prompt.split("\n", 1)[1])
    assert data["EVIDENCE"] and all(item["text"] == RULE for item in data["EVIDENCE"])
    assert all("values" not in item for item in data["EVIDENCE"])
    assert RULE in result.compatibility_text and ORDER in result.compatibility_text
    assert result.compatibility_text.count(RULE) == 1
    assert any(block.kind == "data_table" for block in result.view_model.blocks)
    narrative = [
        block for block in result.view_model.blocks if block.kind in {"summary", "key_findings"}
    ]
    assert narrative
    assert {item.source_type for item in result.citations} == {"db_row", "chunk"}
    assert len({item.citation_id for item in result.citations}) == len(result.citations)
    assert all(
        item.file_id == "doc-policy" for item in result.citations if item.source_type == "chunk"
    )
    by_id = {item.evidence_id: item.source_type for item in result.citations}
    assert all(by_id[eid] == "chunk" for block in narrative for eid in block.binding.evidence_ids)
    assert [check["stage"] for check in retrieval.checks] == [
        "backend_read",
        "evidence_ingress",
        "delivery",
    ]
    assert all(check["scope_grant"] == request["grant"] for check in retrieval.checks)


def test_ordinary_knowledge_strategy_refuses_the_real_mixed_bundle_before_model_call(monkeypatch):
    runtime, request, _, _, _, _, _ = _runtime()
    captured = []
    original = KnowledgeQuestionAnswerStrategy.propose

    def capture(strategy, value):
        captured.append(value)
        return original(strategy, value)

    with monkeypatch.context() as patch:
        patch.setattr(KnowledgeQuestionAnswerStrategy, "propose", capture)
        asyncio.run(runtime.run(**request))
    assert len(captured) == 1
    completion = Completion(
        lambda _: pytest.fail("ordinary knowledge analysis must not consume business rows"),
        lambda _: pytest.fail("ordinary knowledge verification must not consume business rows"),
    )
    candidates = KnowledgeQuestionAnswerStrategy(completion).propose(captured[0])
    assert candidates.outcome == "unsupported"
    assert candidates.reason_codes == ("KNOWLEDGE_SEMANTIC_EVIDENCE_UNSUPPORTED",)
    assert completion.requests == []


@pytest.mark.parametrize("failure", ["timeout", "empty", "release"])
def test_required_knowledge_node_failure_never_degrades_to_database_only(failure):
    runtime, request, executor, retrieval, completion, _, _ = _runtime(failure=failure)
    with pytest.raises(GovernedRecordLookupPrimaryError):
        asyncio.run(runtime.run(**request))
    assert len(executor.calls) == len(retrieval.calls) == 1
    assert completion.requests == []


def test_required_database_empty_never_degrades_to_knowledge_only():
    runtime, request, executor, retrieval, completion, _, _ = _runtime(rows=[])
    with pytest.raises(GovernedRecordLookupPrimaryError, match="GOVERNED_RECORD_LOOKUP_EMPTY"):
        asyncio.run(runtime.run(**request))
    assert len(executor.calls) == len(retrieval.calls) == 1
    assert completion.requests == []


@pytest.mark.parametrize("stage", ["backend_read", "delivery"])
def test_knowledge_revocation_stops_whole_delivery(stage):
    runtime, request, executor, _, _, _, _ = _runtime(revoke=stage)
    with pytest.raises(GovernedRecordLookupPrimaryError, match="KNOWLEDGE_BASE_ACCESS_REVOKED"):
        asyncio.run(runtime.run(**request))
    assert len(executor.calls) == (0 if stage == "backend_read" else 1)


def test_rejected_policy_claims_cannot_be_replaced_by_verified_database_scalars():
    runtime, request, _, _, _, _, _ = _runtime(verification="unsupported")
    with pytest.raises(GovernedRecordLookupPrimaryError, match="COMPOSITE_RULES_NOT_DELIVERABLE"):
        asyncio.run(runtime.run(**request))


def test_combined_claim_budget_is_enforced_without_partial_output():
    runtime, request, _, _, _, _, _ = _runtime(max_claims=1)
    with pytest.raises(
        GovernedRecordLookupPrimaryError, match="GOVERNED_RECORD_ANALYSIS_NOT_DELIVERABLE"
    ):
        asyncio.run(runtime.run(**request))


def test_formal_super_admin_route_and_database_grant_reach_mixed_delivery(monkeypatch):
    from app.tests.test_database_routing_delivery_integration import _setup

    planned, envelope, packet, _, base, sql, audit, _, _, now = _setup(
        monkeypatch,
        "super_admin",
        composite=True,
    )
    assert planned.plan.disposition == "proceed"
    grant = planned.grant
    assert grant.authorized_source_ids == ("kb_default", "sales_db")
    scope = KnowledgeSkillScopeV1(
        grant=grant,
        snapshot=AuthorizedKnowledgeBaseCatalogSnapshot(
            snapshot_id="formal-selected-publication",
            request_id=grant.request_id,
            trace_id=grant.trace_id,
            scope_grant_id=grant.grant_id,
            scope_grant_hash=grant.grant_hash,
            knowledge_bases=tuple(_snapshot_ref(kb) for kb in grant.knowledge_base_ids),
            captured_at=now,
            expires_at=grant.expires_at,
        ),
        sources=tuple(
            KnowledgeSkillSourceV1(source_id="kb_default", kb_id=kb)
            for kb in grant.knowledge_base_ids
        ),
        auth_session_id=envelope.actor_context.auth_session_id,
        identity_version="identity.v1",
    )
    fake_runtime, *_ = _runtime()
    runtime = GovernedKnowledgeRecordCompositePrimary(
        # This fixture exposes its actual SQLite-backed authorization factory;
        # the production composite does not reconstruct or widen its grant.
        db_service=base._db_service,
        access_factory=base._access_factory,
        retrieval_service=_Rules(),
        membership_verifier=_Membership(),
        analysis_runner=fake_runtime._analysis,
        observability_sink=audit,
        clock=lambda: now,
    )
    sidecar = AnalysisDirectiveService().build(planned.plan)
    result = asyncio.run(
        runtime.run(
            envelope=envelope,
            route_plan=planned.plan,
            grant=grant,
            context_packet=packet,
            analysis_directive=sidecar.directive,
            analysis_directive_decision=sidecar.decision,
            knowledge_scope=scope,
        )
    )
    assert RULE in result.compatibility_text and ORDER in result.compatibility_text
    assert "已完成" in result.compatibility_text
    assert len(sql.calls) == len(audit.records) == 1


def test_database_revoked_during_knowledge_verification_prevents_entire_delivery():
    runtime, request, _, _, completion, _, state = _runtime()
    original = completion.outputs[1]

    def revoke(call):
        state.databases = ()
        return original(call)

    completion.outputs[1] = revoke
    with pytest.raises(GovernedRecordLookupPrimaryError, match="governed_database_access_denied"):
        asyncio.run(runtime.run(**request))


@pytest.mark.parametrize("count", [2, 3])
def test_selected_published_knowledge_nodes_share_the_parent_grant_and_one_db_execution(count):
    runtime, request, executor, retrieval, _, _, _ = _runtime()
    old_scope = request["knowledge_scope"]
    kbs = tuple(sorted(("policy", *(f"rules-{index}" for index in range(1, count)))))
    grant = request["grant"].model_copy(
        update={
            "knowledge_base_ids": kbs,
            "authorized_source_ids": tuple(sorted((*kbs, "sales_db"))),
        }
    )
    scope = old_scope.model_copy(
        update={
            "grant": grant,
            "sources": tuple(KnowledgeSkillSourceV1(source_id=kb, kb_id=kb) for kb in kbs),
            "snapshot": old_scope.snapshot.model_copy(
                update={
                    "scope_grant_hash": grant.grant_hash,
                    "knowledge_bases": tuple(_snapshot_ref(kb) for kb in kbs),
                }
            ),
        }
    )
    route = request["route_plan"]
    route = route.model_copy(
        update={
            "scope": route.scope.model_copy(
                update={
                    "authorized_scope_grant_ref": grant.to_ref(),
                }
            )
        }
    )
    sidecar = AnalysisDirectiveService().build(route)
    request.update(
        grant=grant,
        knowledge_scope=scope,
        route_plan=route,
        analysis_directive=sidecar.directive,
        analysis_directive_decision=sidecar.decision,
    )
    result = asyncio.run(runtime.run(**request))
    assert len(executor.calls) == 1 and len(retrieval.calls) == count
    assert {item.file_id for item in result.citations if item.source_type == "chunk"} == {
        f"doc-{kb}" for kb in kbs
    }
    assert all(kwargs["scope_grant"] == grant for _, kwargs in retrieval.calls)


def test_both_successful_tools_still_refuse_when_evidence_admission_rejects_rules(monkeypatch):
    from app.application.orchestration import governed_record_lookup_primary as record

    original = record._record_admission_policy

    def policy(version):
        value = original(version)
        freshness = value.freshness_policy.model_copy(
            update={
                "rules": tuple(
                    rule.model_copy(update={"unknown_effect": "reject"})
                    if rule.candidate_kind == "document_support"
                    else rule
                    for rule in value.freshness_policy.rules
                )
            }
        )
        return value.model_copy(update={"freshness_policy": freshness})

    monkeypatch.setattr(record, "_record_admission_policy", policy)
    runtime, request, executor, retrieval, completion, _, _ = _runtime()
    with pytest.raises(GovernedRecordLookupPrimaryError, match="EVIDENCE_NOT_READY") as raised:
        asyncio.run(runtime.run(**request))
    assert raised.value.terminal_stage == "evidence" and raised.value.execution_invoked
    assert len(executor.calls) == len(retrieval.calls) == 1
    assert completion.requests == []


def test_one_bundle_input_verifier_snapshot_and_delivery_for_the_whole_request(monkeypatch):
    runtime, request, _, _, _, _, _ = _runtime()
    calls = {}
    targets = {
        "ingest": (runtime._assembler, "ingest"),
        "bundle": (runtime._assembler, "assemble_bundle"),
        "structural": (runtime._analysis._strategy._structural, "propose"),
        "knowledge": (runtime._analysis._strategy._knowledge, "propose"),
        "verify": (runtime._analysis._verifier, "verify"),
        "snapshot": (runtime._analysis._snapshot_builder, "build"),
        "delivery": (runtime._analysis._delivery_shadow, "observe_best_effort"),
    }
    for name, (target, method) in targets.items():
        target = type(target)
        original = getattr(target, method)

        def capture(*args, _original=original, _name=name, **kwargs):
            calls.setdefault(_name, []).append((args[1:], kwargs))
            return _original(*args, **kwargs)

        monkeypatch.setattr(target, method, capture)
    asyncio.run(runtime.run(**request))
    assert {name: len(items) for name, items in calls.items()} == {name: 1 for name in targets}
    structural = calls["structural"][0][0][0]
    knowledge = calls["knowledge"][0][0][0]
    verify = calls["verify"][0][0][0]
    assert structural is knowledge is verify
    assert len(structural.evidence.items) == 2
    assert structural.scope_grant_ref == request["grant"].to_execution_ref()


def test_expired_snapshot_records_authorization_stage_without_invoking_tools():
    from datetime import timedelta

    runtime, request, executor, retrieval, _, _, state = _runtime()
    scope = request["knowledge_scope"]
    request["knowledge_scope"] = scope.model_copy(
        update={
            "snapshot": scope.snapshot.model_copy(
                update={
                    "captured_at": state.now - timedelta(minutes=2),
                    "expires_at": state.now - timedelta(minutes=1),
                },
            )
        }
    )
    with pytest.raises(GovernedRecordLookupPrimaryError, match="SCOPE_EXPIRED") as raised:
        asyncio.run(runtime.run(**request))
    assert raised.value.terminal_stage == "authorization" and not raised.value.execution_invoked
    assert executor.calls == retrieval.calls == []
