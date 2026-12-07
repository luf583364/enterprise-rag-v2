from __future__ import annotations

from datetime import timedelta
import os
from zlib import compress as zlib_compress

import pytest

from app.application.orchestration.artifact_resolver import (
    ArtifactAccessContextV3,
    ArtifactAccessDenied,
    ArtifactIntegrityError,
    RequestScopedArtifactResolver,
)
from app.application.orchestration.governed_sales_artifact_codecs import (
    ANALYSIS_CANDIDATE_SET_ARTIFACT_KIND,
    ANALYSIS_DIRECTIVE_ARTIFACT_KIND,
    ANALYSIS_DIRECTIVE_DECISION_ARTIFACT_KIND,
    ANALYSIS_INPUT_ARTIFACT_KIND,
    ANALYSIS_OUTPUT_ARTIFACT_KIND,
    ANALYSIS_VERIFICATION_ARTIFACT_KIND,
    ANALYTICS_EXECUTION_INPUT_ARTIFACT_KIND,
    ANSWER_VIEW_ARTIFACT_KIND,
    CITATION_CATALOG_ARTIFACT_KIND,
    CONTEXT_PACKET_ARTIFACT_KIND,
    EXECUTION_CONTROL_CONTEXT_ARTIFACT_KIND,
    EXECUTION_INPUT_ARTIFACT_KIND,
    EXECUTION_PLAN_ARTIFACT_KIND,
    EVIDENCE_BUNDLE_ARTIFACT_KIND,
    QUERY_ENVELOPE_ARTIFACT_KIND,
    REPORT_SNAPSHOT_ARTIFACT_KIND,
    ROUTE_PLAN_ARTIFACT_KIND,
    VERIFIED_SNAPSHOT_ARTIFACT_KIND,
    DELIVERY_PLAN_ARTIFACT_KIND,
    DELIVERY_EMISSION_ARTIFACT_KIND,
    EXECUTION_BATCH_ARTIFACT_KIND,
    PERSISTED_DELIVERY_RECEIPT_ARTIFACT_KIND,
    governed_sales_artifact_codecs,
)
from app.application.analysis.claim_verifier_v2 import ClaimVerifierV2
from app.application.execution.execution_control_context import (
    bind_execution_plan_v2,
    build_execution_control_context_v2,
)
from app.application.execution.governed_sales_execution_plan import (
    compile_governed_sales_execution_plan,
)
from app.application.execution.governed_monthly_sales_execution import (
    compile_governed_monthly_sales_execution,
)
from app.domain.agent_run.execution_result import RequestRef
from app.domain.agent_run.analysis_input_v3 import AnalysisInputV3
from app.domain.agent_run.evidence_v3 import (
    EvidenceCitationCatalogV3,
    GovernedEvidenceBundleV3,
)
from app.domain.agent_run.execution_loop_evidence import ExecutionLoopEvidenceInputV1
from app.domain.agent_run.delivery_effects_v3 import (
    DeliveryEmissionV1,
    PersistedDeliveryReceiptV1,
)
from app.domain.agent_run.state import ExecutionBudgetState
from app.domain.agent_run.state_v2 import AgentRunNextActionV2
from app.domain.agent_run.state_v3 import CONTEXT_PACKET_V1_SCHEMA_VERSION, AgentRunStateV3
from app.domain.agent_run.versioned_refs import VersionedArtifactRefV1
from app.domain.query_routing.query_envelope import ContractModel
from app.domain.query_routing.hashing import canonical_sha256
from app.tests.test_governed_analysis_v2 import _analysis_input
from app.tests.test_governed_sales_analysis import _coordinator
from app.tests.test_governed_sales_delivery import _catalog, _deliver
from app.tests.test_governed_sales_execution_plan import _legacy_p0_sidecar, _values
from app.tests.test_route_plan_fixtures import _env, _packet


class _CheckpointArtifactRefsV3(ContractModel):
    refs: tuple[VersionedArtifactRefV1, ...]


def _seed_artifacts():
    route_plan, _, catalog, base_execution_input = _values()
    grant = base_execution_input.scope_grant
    envelope = _env(grant.request_id)
    envelope = envelope.model_copy(
        update={
            "actor_context": envelope.actor_context.model_copy(update={"actor_id": grant.actor_id}),
            "workspace_preference": grant.workspace,
            "conversation_context": envelope.conversation_context.model_copy(
                update={"message_store_revision": 7}
            ),
        }
    )
    packet = _packet("governed monthly sales", grant.request_id)
    packet = packet.model_copy(
        update={
            "context_packet_id": "context:resolver-v3",
            "envelope": packet.envelope.model_copy(
                update={"agent_run_id": "agent-run:resolver-v3"}
            ),
        }
    )
    request_ref = RequestRef(
        request_id=grant.request_id,
        trace_id=grant.trace_id,
        agent_run_id=packet.envelope.agent_run_id,
        actor_id=grant.actor_id,
        workspace=grant.workspace,
        query_envelope_hash=canonical_sha256(envelope),
        context_packet_id=packet.context_packet_id,
        context_packet_revision=envelope.conversation_context.message_store_revision,
    )
    route_plan = route_plan.model_copy(
        update={
            "request_ref": route_plan.request_ref.model_copy(
                update={
                    "request_id": request_ref.request_id,
                    "trace_id": request_ref.trace_id,
                    "query_envelope_hash": request_ref.query_envelope_hash,
                    "context_packet_id": request_ref.context_packet_id,
                    "context_packet_revision": request_ref.context_packet_revision,
                }
            ),
            "scope": route_plan.scope.model_copy(
                update={
                    "authorized_scope_grant_ref": grant.to_ref(),
                    "scope_outcome": grant.scope_outcome,
                    "limitation_codes": grant.limitation_codes,
                }
            ),
        }
    )
    sidecar = _legacy_p0_sidecar(route_plan)
    assert sidecar.directive is not None
    parameters = {
        item.parameter_name: item.value
        for item in base_execution_input.parameter_bindings.parameters
    }
    execution_input = compile_governed_monthly_sales_execution(
        execution_input_id="execution-input:resolver-v3",
        catalog=catalog,
        query_id=base_execution_input.query_spec.query_id,
        grant=grant,
        analysis_directive=sidecar.directive,
        data_profile=base_execution_input.data_profile,
        source_binding=base_execution_input.source_binding,
        data_quality_gate=base_execution_input.data_quality_gate,
        row_policy=base_execution_input.row_policy,
        field_policy=base_execution_input.field_policy,
        runtime_lineage=base_execution_input.runtime_lineage,
        period_start=parameters["period_start"],
        period_end_exclusive=parameters["period_end_exclusive"],
    )
    execution_plan = compile_governed_sales_execution_plan(
        route_plan=route_plan,
        directive_decision=sidecar.decision,
        directive=sidecar.directive,
        execution_input=execution_input,
        query_spec=execution_input.query_spec,
        catalog=catalog,
        anchor_date=execution_input.data_profile.data_as_of.date(),
    )
    binding = bind_execution_plan_v2(
        execution_plan,
        binding_id="execution-binding:resolver-v3",
        grant=grant,
        request_ref=request_ref,
        runtime_ref=execution_input.runtime_lineage,
        query_spec=execution_input.query_spec,
        data_profiles=(execution_input.data_profile,),
        source_bindings=(execution_input.source_binding,),
        row_policies=(execution_input.row_policy,),
        field_policies=(execution_input.field_policy,),
        route_plan_id=route_plan.route_plan_id,
        route_plan_revision=route_plan.revision,
        route_plan_hash=canonical_sha256(route_plan),
    )
    execution_control = build_execution_control_context_v2(
        execution_plan,
        context_id="execution-control:resolver-v3",
        binding=binding,
        grant=grant,
        query_spec=execution_input.query_spec,
        data_profiles=(execution_input.data_profile,),
        source_bindings=(execution_input.source_binding,),
        row_policies=(execution_input.row_policy,),
        field_policies=(execution_input.field_policy,),
        validated_at=grant.issued_at,
    )
    return {
        QUERY_ENVELOPE_ARTIFACT_KIND: envelope,
        CONTEXT_PACKET_ARTIFACT_KIND: packet,
        ROUTE_PLAN_ARTIFACT_KIND: route_plan,
        ANALYSIS_DIRECTIVE_DECISION_ARTIFACT_KIND: sidecar.decision,
        ANALYSIS_DIRECTIVE_ARTIFACT_KIND: sidecar.directive,
        EXECUTION_PLAN_ARTIFACT_KIND: execution_plan,
        EXECUTION_INPUT_ARTIFACT_KIND: execution_input,
        EXECUTION_CONTROL_CONTEXT_ARTIFACT_KIND: execution_control,
    }, request_ref


def test_registry_has_twenty_eight_exact_unique_checkpoint_codecs() -> None:
    codecs = governed_sales_artifact_codecs()
    legacy_kinds = {
        QUERY_ENVELOPE_ARTIFACT_KIND,
        "query-envelope.v3",
        "structured-data-query-envelope.v1",
        CONTEXT_PACKET_ARTIFACT_KIND,
        ROUTE_PLAN_ARTIFACT_KIND,
        ANALYSIS_DIRECTIVE_DECISION_ARTIFACT_KIND,
        ANALYSIS_DIRECTIVE_ARTIFACT_KIND,
        EXECUTION_PLAN_ARTIFACT_KIND,
        EXECUTION_INPUT_ARTIFACT_KIND,
        ANALYTICS_EXECUTION_INPUT_ARTIFACT_KIND,
        EXECUTION_CONTROL_CONTEXT_ARTIFACT_KIND,
        EXECUTION_BATCH_ARTIFACT_KIND,
        EVIDENCE_BUNDLE_ARTIFACT_KIND,
        CITATION_CATALOG_ARTIFACT_KIND,
        ANALYSIS_INPUT_ARTIFACT_KIND,
        ANALYSIS_CANDIDATE_SET_ARTIFACT_KIND,
        ANALYSIS_VERIFICATION_ARTIFACT_KIND,
        VERIFIED_SNAPSHOT_ARTIFACT_KIND,
        ANALYSIS_OUTPUT_ARTIFACT_KIND,
        DELIVERY_PLAN_ARTIFACT_KIND,
        ANSWER_VIEW_ARTIFACT_KIND,
        REPORT_SNAPSHOT_ARTIFACT_KIND,
        PERSISTED_DELIVERY_RECEIPT_ARTIFACT_KIND,
        DELIVERY_EMISSION_ARTIFACT_KIND,
    }
    loop_kinds = {
        "execution-loop-evidence-input.v1",
        "governed-evidence-bundle.v3",
        "evidence-citation-catalog.v3",
        "analysis-input.v3",
    }

    assert len(legacy_kinds) == 24
    assert legacy_kinds.isdisjoint(loop_kinds)
    assert len(codecs) == 28
    assert {item.artifact_kind for item in codecs} == legacy_kinds | loop_kinds
    assert {item.artifact_schema_version for item in codecs} == legacy_kinds | loop_kinds
    assert all(item.ref_type is VersionedArtifactRefV1 for item in codecs)
    control = next(
        item for item in codecs if item.artifact_kind == EXECUTION_CONTROL_CONTEXT_ARTIFACT_KIND
    )
    assert control.producer_stages == control.consumer_stages == frozenset({"execution"})


@pytest.mark.parametrize(
    "schema,model_type,producers,consumers",
    (
        (
            "execution-loop-evidence-input.v1",
            ExecutionLoopEvidenceInputV1,
            {"execution"},
            {"evidence"},
        ),
        (
            "governed-evidence-bundle.v3",
            GovernedEvidenceBundleV3,
            {"evidence"},
            {"analysis", "delivery"},
        ),
        (
            "evidence-citation-catalog.v3",
            EvidenceCitationCatalogV3,
            {"evidence"},
            {"delivery"},
        ),
        ("analysis-input.v3", AnalysisInputV3, {"evidence"}, {"analysis"}),
    ),
)
def test_loop_checkpoint_codecs_preserve_exact_layer_boundaries(
    schema, model_type, producers, consumers
) -> None:
    codec = next(item for item in governed_sales_artifact_codecs() if item.artifact_kind == schema)

    assert codec.artifact_schema_version == schema
    assert codec.model_type is model_type
    assert codec.ref_type is VersionedArtifactRefV1
    assert codec.producer_stages == frozenset(producers)
    assert codec.consumer_stages == frozenset(consumers)


def test_seed_artifacts_survive_state_v3_json_roundtrip_and_resolve() -> None:
    artifacts, request_ref = _seed_artifacts()
    execution_input = artifacts[EXECUTION_INPUT_ARTIFACT_KIND]
    grant = execution_input.scope_grant
    now = grant.issued_at + timedelta(seconds=1)
    access = ArtifactAccessContextV3(
        request_ref=request_ref,
        scope_grant_ref=grant.to_execution_ref(),
        runtime_lineage_ref=execution_input.runtime_lineage,
        stage="execution",
    )
    codecs = governed_sales_artifact_codecs()
    resolver = RequestScopedArtifactResolver(codecs, clock=lambda: now)
    bound = resolver.bind_v3(access)
    refs = {kind: bound.put(kind, artifact) for kind, artifact in artifacts.items()}

    state = AgentRunStateV3(
        state_id="state:resolver-v3",
        agent_run_id=request_ref.agent_run_id,
        revision=1,
        lifecycle="created",
        request_ref=request_ref,
        query_envelope_ref=refs[QUERY_ENVELOPE_ARTIFACT_KIND],
        context_packet_ref=refs[CONTEXT_PACKET_ARTIFACT_KIND],
        route_plan_ref=refs[ROUTE_PLAN_ARTIFACT_KIND],
        analysis_directive_decision_ref=refs[ANALYSIS_DIRECTIVE_DECISION_ARTIFACT_KIND],
        analysis_directive_ref=refs[ANALYSIS_DIRECTIVE_ARTIFACT_KIND],
        execution_plan_ref=refs[EXECUTION_PLAN_ARTIFACT_KIND],
        execution_input_ref=refs[EXECUTION_INPUT_ARTIFACT_KIND],
        execution_control_context_ref=refs[EXECUTION_CONTROL_CONTEXT_ARTIFACT_KIND],
        scope_grant_ref=grant.to_execution_ref(),
        runtime_lineage_ref=execution_input.runtime_lineage,
        budget_state=ExecutionBudgetState(
            max_calls=1,
            used_calls=0,
            max_elapsed_ms=5_000,
            elapsed_ms=0,
        ),
        next_action=AgentRunNextActionV2(
            action="route_request",
            reason_code="RUN_CREATED",
        ),
        reason_codes=("RUN_CREATED",),
        created_at=now,
        updated_at=now,
    )
    restored = AgentRunStateV3.model_validate_json(state.model_dump_json())

    restored_refs = {
        QUERY_ENVELOPE_ARTIFACT_KIND: restored.query_envelope_ref,
        CONTEXT_PACKET_ARTIFACT_KIND: restored.context_packet_ref,
        ROUTE_PLAN_ARTIFACT_KIND: restored.route_plan_ref,
        ANALYSIS_DIRECTIVE_DECISION_ARTIFACT_KIND: (restored.analysis_directive_decision_ref),
        ANALYSIS_DIRECTIVE_ARTIFACT_KIND: restored.analysis_directive_ref,
        EXECUTION_PLAN_ARTIFACT_KIND: restored.execution_plan_ref,
        EXECUTION_INPUT_ARTIFACT_KIND: restored.execution_input_ref,
        EXECUTION_CONTROL_CONTEXT_ARTIFACT_KIND: (restored.execution_control_context_ref),
    }
    by_kind = {item.artifact_kind: item for item in codecs}
    for kind, artifact in artifacts.items():
        ref = restored_refs[kind]
        assert type(ref) is VersionedArtifactRefV1
        assert (
            bound.resolve(
                ref,
                expected_kind=kind,
                expected_type=by_kind[kind].model_type,
            )
            == artifact
        )


def test_context_packet_ref_uses_bound_revision_and_rejects_request_mismatch() -> None:
    artifacts, request_ref = _seed_artifacts()
    execution_input = artifacts[EXECUTION_INPUT_ARTIFACT_KIND]
    packet = artifacts[CONTEXT_PACKET_ARTIFACT_KIND]
    grant = execution_input.scope_grant
    bound = RequestScopedArtifactResolver(
        governed_sales_artifact_codecs(),
        clock=lambda: grant.issued_at + timedelta(seconds=1),
    ).bind_v3(
        ArtifactAccessContextV3(
            request_ref=request_ref,
            scope_grant_ref=grant.to_execution_ref(),
            runtime_lineage_ref=execution_input.runtime_lineage,
            stage="execution",
        )
    )

    ref = bound.put(CONTEXT_PACKET_V1_SCHEMA_VERSION, packet)
    assert ref.revision == 7
    wrong_packet = packet.model_copy(
        update={"envelope": packet.envelope.model_copy(update={"request_id": "other"})}
    )
    with pytest.raises(ArtifactAccessDenied, match="request binding"):
        bound.put(CONTEXT_PACKET_V1_SCHEMA_VERSION, wrong_packet)


@pytest.mark.parametrize("field", ("request_id", "trace_id"))
def test_query_envelope_rejects_cross_request_or_trace(field: str) -> None:
    artifacts, request_ref = _seed_artifacts()
    execution_input = artifacts[EXECUTION_INPUT_ARTIFACT_KIND]
    grant = execution_input.scope_grant
    envelope = artifacts[QUERY_ENVELOPE_ARTIFACT_KIND]
    forged = envelope.model_copy(
        update={
            "request_context": envelope.request_context.model_copy(
                update={field: "other-authority"}
            )
        }
    )
    bound = RequestScopedArtifactResolver(
        governed_sales_artifact_codecs(),
        clock=lambda: grant.issued_at + timedelta(seconds=1),
    ).bind_v3(
        ArtifactAccessContextV3(
            request_ref=request_ref,
            scope_grant_ref=grant.to_execution_ref(),
            runtime_lineage_ref=execution_input.runtime_lineage,
            stage="execution",
        )
    )

    with pytest.raises(ArtifactAccessDenied, match="authority binding"):
        bound.put(QUERY_ENVELOPE_ARTIFACT_KIND, forged)


def test_query_route_input_and_control_fail_closed_on_authority_tamper() -> None:
    artifacts, request_ref = _seed_artifacts()
    execution_input = artifacts[EXECUTION_INPUT_ARTIFACT_KIND]
    grant = execution_input.scope_grant
    resolver = RequestScopedArtifactResolver(
        governed_sales_artifact_codecs(),
        clock=lambda: grant.issued_at + timedelta(seconds=1),
    )
    bound = resolver.bind_v3(
        ArtifactAccessContextV3(
            request_ref=request_ref,
            scope_grant_ref=grant.to_execution_ref(),
            runtime_lineage_ref=execution_input.runtime_lineage,
            stage="execution",
        )
    )

    envelope = artifacts[QUERY_ENVELOPE_ARTIFACT_KIND]
    changed_actor = envelope.model_copy(
        update={"actor_context": envelope.actor_context.model_copy(update={"actor_id": "other"})}
    )
    changed_workspace = envelope.model_copy(update={"workspace_preference": "knowledge"})
    for forged in (changed_actor, changed_workspace):
        with pytest.raises(ArtifactAccessDenied, match="authority binding"):
            bound.put(QUERY_ENVELOPE_ARTIFACT_KIND, forged)
    changed_query = envelope.model_copy(
        update={"query_input": envelope.query_input.model_copy(update={"raw_query": "changed"})}
    )
    with pytest.raises(ArtifactIntegrityError, match="canonical hash"):
        bound.put(QUERY_ENVELOPE_ARTIFACT_KIND, changed_query)

    route = artifacts[ROUTE_PLAN_ARTIFACT_KIND]
    changed_route_request = route.model_copy(
        update={
            "request_ref": route.request_ref.model_copy(
                update={"context_packet_revision": request_ref.context_packet_revision + 1}
            )
        }
    )
    with pytest.raises(ArtifactAccessDenied, match="request binding"):
        bound.put(ROUTE_PLAN_ARTIFACT_KIND, changed_route_request)
    assert route.scope.authorized_scope_grant_ref is not None
    changed_route_scope = route.model_copy(
        update={
            "scope": route.scope.model_copy(
                update={
                    "authorized_scope_grant_ref": (
                        route.scope.authorized_scope_grant_ref.model_copy(
                            update={"grant_hash": "f" * 64}
                        )
                    )
                }
            )
        }
    )
    with pytest.raises(ArtifactAccessDenied, match="ScopeGrant binding"):
        bound.put(ROUTE_PLAN_ARTIFACT_KIND, changed_route_scope)

    changed_input = execution_input.model_copy(
        update={
            "scope_grant": execution_input.scope_grant.model_copy(
                update={"request_id": "other-authority"}
            )
        }
    )
    with pytest.raises(ArtifactAccessDenied, match="Execution input authority"):
        bound.put(EXECUTION_INPUT_ARTIFACT_KIND, changed_input)

    control = artifacts[EXECUTION_CONTROL_CONTEXT_ARTIFACT_KIND]
    changed_control = control.model_copy(
        update={
            "binding": control.binding.model_copy(
                update={
                    "request_ref": control.binding.request_ref.model_copy(
                        update={"actor_id": "other-authority"}
                    )
                }
            )
        }
    )
    with pytest.raises(ArtifactAccessDenied, match="Execution control authority"):
        bound.put(EXECUTION_CONTROL_CONTEXT_ARTIFACT_KIND, changed_control)


def _checkpoint_artifacts(*, months: int = 1):
    analysis_input = _analysis_input(months=months)
    coordinator, _ = _coordinator()
    output = coordinator.analyze(
        analysis_input,
        produced_at=analysis_input.handoff_at,
    )
    assert output.verified_snapshot is not None
    snapshot = output.verified_snapshot
    candidates = snapshot.candidate_set
    verification = ClaimVerifierV2().verify_v2(analysis_input, candidates)
    citation_catalog = _catalog(output)
    delivery_result, answer, report = _deliver(output, catalog=citation_catalog)
    assert delivery_result.plan is not None and answer is not None and report is not None
    persisted_delivery = PersistedDeliveryReceiptV1.create(
        persisted_delivery_receipt_id="persisted-delivery:resolver-v3",
        request_ref=analysis_input.request_ref,
        scope_grant_ref=analysis_input.scope_grant_ref,
        runtime_lineage_ref=analysis_input.runtime_lineage_ref,
        report_snapshot_ref=report.to_ref(),
        idempotency_key="persist-delivery:resolver-v3",
        persisted_at=analysis_input.handoff_at,
    )
    emission = DeliveryEmissionV1.create(
        emission_id="delivery-emission:resolver-v3",
        persisted_delivery=persisted_delivery,
        answer_view_ref=answer.to_ref(),
        idempotency_key="emit-delivery:resolver-v3",
        accepted_at=analysis_input.handoff_at + timedelta(seconds=1),
    )
    return analysis_input, {
        EXECUTION_BATCH_ARTIFACT_KIND: analysis_input.evidence.execution_batch,
        EVIDENCE_BUNDLE_ARTIFACT_KIND: analysis_input.evidence,
        CITATION_CATALOG_ARTIFACT_KIND: citation_catalog,
        ANALYSIS_INPUT_ARTIFACT_KIND: analysis_input,
        ANALYSIS_CANDIDATE_SET_ARTIFACT_KIND: candidates,
        ANALYSIS_VERIFICATION_ARTIFACT_KIND: verification,
        VERIFIED_SNAPSHOT_ARTIFACT_KIND: snapshot,
        ANALYSIS_OUTPUT_ARTIFACT_KIND: output,
        DELIVERY_PLAN_ARTIFACT_KIND: delivery_result.plan,
        ANSWER_VIEW_ARTIFACT_KIND: answer,
        REPORT_SNAPSHOT_ARTIFACT_KIND: report,
        PERSISTED_DELIVERY_RECEIPT_ARTIFACT_KIND: persisted_delivery,
        DELIVERY_EMISSION_ARTIFACT_KIND: emission,
    }


def test_thirteen_checkpoint_artifacts_roundtrip_as_base_refs() -> None:
    analysis_input, artifacts = _checkpoint_artifacts()
    codecs = governed_sales_artifact_codecs()
    by_kind = {item.artifact_kind: item for item in codecs}
    resolver = RequestScopedArtifactResolver(codecs, clock=lambda: analysis_input.handoff_at)
    refs: list[VersionedArtifactRefV1] = []

    for kind, artifact in artifacts.items():
        codec = by_kind[kind]
        producer = next(iter(codec.producer_stages))
        ref = resolver.bind_v3(
            ArtifactAccessContextV3(
                request_ref=analysis_input.request_ref,
                scope_grant_ref=analysis_input.scope_grant_ref,
                runtime_lineage_ref=analysis_input.runtime_lineage_ref,
                stage=producer,
            )
        ).put(kind, artifact)
        assert type(ref) is VersionedArtifactRefV1
        refs.append(ref)

    restored = _CheckpointArtifactRefsV3.model_validate_json(
        _CheckpointArtifactRefsV3(refs=tuple(refs)).model_dump_json()
    )
    for (kind, artifact), ref in zip(artifacts.items(), restored.refs, strict=True):
        codec = by_kind[kind]
        consumer = next(iter(codec.consumer_stages))
        resolved = resolver.bind_v3(
            ArtifactAccessContextV3(
                request_ref=analysis_input.request_ref,
                scope_grant_ref=analysis_input.scope_grant_ref,
                runtime_lineage_ref=analysis_input.runtime_lineage_ref,
                stage=consumer,
            )
        ).resolve(ref, expected_kind=kind, expected_type=codec.model_type)
        assert resolved == artifact


def test_delivery_effect_codecs_enforce_exact_stages_and_authority() -> None:
    analysis_input, artifacts = _checkpoint_artifacts()
    receipt = artifacts[PERSISTED_DELIVERY_RECEIPT_ARTIFACT_KIND]
    emission = artifacts[DELIVERY_EMISSION_ARTIFACT_KIND]
    codecs = {item.artifact_kind: item for item in governed_sales_artifact_codecs()}
    receipt_codec = codecs[PERSISTED_DELIVERY_RECEIPT_ARTIFACT_KIND]
    emission_codec = codecs[DELIVERY_EMISSION_ARTIFACT_KIND]

    assert receipt_codec.producer_stages == frozenset({"persist_delivery"})
    assert receipt_codec.consumer_stages == frozenset({"emit_delivery"})
    assert emission_codec.producer_stages == frozenset({"emit_delivery"})
    assert emission_codec.consumer_stages == frozenset({"emit_delivery"})

    resolver = RequestScopedArtifactResolver(
        governed_sales_artifact_codecs(),
        clock=lambda: analysis_input.handoff_at,
    )
    authority = {
        "request_ref": analysis_input.request_ref,
        "scope_grant_ref": analysis_input.scope_grant_ref,
        "runtime_lineage_ref": analysis_input.runtime_lineage_ref,
    }
    with pytest.raises(ArtifactAccessDenied):
        resolver.bind_v3(ArtifactAccessContextV3(**authority, stage="delivery")).put(
            PERSISTED_DELIVERY_RECEIPT_ARTIFACT_KIND,
            receipt,
        )
    with pytest.raises(ArtifactAccessDenied):
        resolver.bind_v3(ArtifactAccessContextV3(**authority, stage="persist_delivery")).put(
            DELIVERY_EMISSION_ARTIFACT_KIND,
            emission,
        )

    mismatched_authorities = (
        {
            "request_ref": receipt.request_ref.model_copy(update={"actor_id": "other-actor"}),
            "scope_grant_ref": receipt.scope_grant_ref,
            "runtime_lineage_ref": receipt.runtime_lineage_ref,
        },
        {
            "request_ref": receipt.request_ref,
            "scope_grant_ref": receipt.scope_grant_ref.model_copy(
                update={"grant_id": "other-grant"}
            ),
            "runtime_lineage_ref": receipt.runtime_lineage_ref,
        },
        {
            "request_ref": receipt.request_ref,
            "scope_grant_ref": receipt.scope_grant_ref,
            "runtime_lineage_ref": type(receipt.runtime_lineage_ref).build(
                release_id="other-release",
                runtime_data_profile_refs=receipt.runtime_lineage_ref.runtime_data_profile_refs,
                capability_registry_version=(
                    receipt.runtime_lineage_ref.capability_registry_version
                ),
                source_binding_versions=receipt.runtime_lineage_ref.source_binding_versions,
                policy_snapshot_version=receipt.runtime_lineage_ref.policy_snapshot_version,
            ),
        },
    )
    for index, mismatch in enumerate(mismatched_authorities):
        cross_authority_receipt = PersistedDeliveryReceiptV1.create(
            persisted_delivery_receipt_id=f"persisted-delivery:cross-authority:{index}",
            **mismatch,
            report_snapshot_ref=receipt.report_snapshot_ref,
            idempotency_key=f"persist-delivery:cross-authority:{index}",
            persisted_at=receipt.persisted_at,
        )
        with pytest.raises(ArtifactAccessDenied, match="authority binding"):
            resolver.bind_v3(ArtifactAccessContextV3(**authority, stage="persist_delivery")).put(
                PERSISTED_DELIVERY_RECEIPT_ARTIFACT_KIND, cross_authority_receipt
            )

        cross_authority_emission = DeliveryEmissionV1.create(
            emission_id=f"delivery-emission:cross-authority:{index}",
            persisted_delivery=cross_authority_receipt,
            answer_view_ref=emission.answer_view_ref,
            idempotency_key=f"emit-delivery:cross-authority:{index}",
            accepted_at=emission.accepted_at,
        )
        with pytest.raises(ArtifactAccessDenied, match="authority binding"):
            resolver.bind_v3(ArtifactAccessContextV3(**authority, stage="emit_delivery")).put(
                DELIVERY_EMISSION_ARTIFACT_KIND, cross_authority_emission
            )


@pytest.mark.skipif(
    os.environ.get("RUN_NIGHTLY_RESOLVER_SIZE") != "1",
    reason="slow nightly 120-month governed Artifact capacity regression",
)
def test_slow_nightly_120_month_checkpoint_set_fits_v3_default_budgets() -> None:
    _, artifacts = _checkpoint_artifacts(months=120)
    logical_sizes = tuple(
        len(item.model_dump_json().encode("utf-8")) for item in artifacts.values()
    )
    compressed_sizes = tuple(
        len(zlib_compress(item.model_dump_json().encode("utf-8"))) for item in artifacts.values()
    )

    assert max(logical_sizes) <= 64 * 1024 * 1024
    assert sum(logical_sizes) <= 256 * 1024 * 1024
    assert max(compressed_sizes) <= 2 * 1024 * 1024
    assert sum(compressed_sizes) <= 8 * 1024 * 1024
