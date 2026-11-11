"""Authoritative V3 Artifact codecs for the governed P0 sales checkpoint chain."""

from __future__ import annotations

from app.application.orchestration.artifact_resolver import (
    ArtifactAccessContextV3,
    ArtifactAccessDenied,
    ArtifactIntegrityError,
    VersionedModelArtifactCodec,
)
from app.application.execution.execution_control_context import ExecutionControlContextV2
from app.application.execution.governed_monthly_sales_execution import (
    GovernedMonthlySalesExecutionInputV1,
)
from app.application.execution.governed_analytics_execution_input_v2 import (
    GovernedAnalyticsExecutionInputV2,
)
from app.domain.agent_run.artifact_schema_versions import (
    EXECUTION_CONTROL_CONTEXT_V2_SCHEMA_VERSION,
    GOVERNED_ANALYTICS_EXECUTION_INPUT_V2_SCHEMA_VERSION,
    GOVERNED_MONTHLY_SALES_EXECUTION_INPUT_V1_SCHEMA_VERSION,
)
from app.domain.agent_run.analysis_candidates import (
    ANALYSIS_CANDIDATE_SET_V2_SCHEMA_VERSION,
    AnalysisCandidateSetV2,
)
from app.domain.agent_run.analysis_input_v2 import (
    ANALYSIS_INPUT_V2_SCHEMA_VERSION,
    AnalysisInputV2,
)
from app.domain.agent_run.analysis_input_v3 import AnalysisInputV3
from app.domain.agent_run.evidence_v3 import (
    GovernedEvidenceBundleV3,
    EvidenceCitationCatalogV3,
)
from app.domain.agent_run.execution_loop_evidence import ExecutionLoopEvidenceInputV1
from app.domain.agent_run.analysis_output_v2 import (
    ANALYSIS_OUTPUT_ENVELOPE_V2,
    AnalysisOutputEnvelopeV2,
)
from app.domain.agent_run.analysis_verification_v3 import (
    ANALYSIS_VERIFICATION_RESULT_V3_SCHEMA_VERSION,
    AnalysisVerificationResultV3,
)
from app.domain.agent_run.answer_view_model_v2 import (
    ANSWER_VIEW_MODEL_V2,
    AnswerViewModelV2,
)
from app.domain.agent_run.claims_v3 import (
    VERIFIED_ANALYSIS_SNAPSHOT_V3_SCHEMA_VERSION,
    VerifiedAnalysisSnapshotV3,
)
from app.domain.agent_run.delivery_v2 import (
    DELIVERY_PLAN_V2,
    DeliveryPlanV2,
)
from app.domain.agent_run.delivery_effects_v3 import (
    DELIVERY_EMISSION_V1_SCHEMA_VERSION,
    PERSISTED_DELIVERY_RECEIPT_V1_SCHEMA_VERSION,
    DeliveryEmissionV1,
    PersistedDeliveryReceiptV1,
)
from app.domain.agent_run.evidence_v2 import (
    EVIDENCE_CITATION_CATALOG_V2_SCHEMA_VERSION,
    GOVERNED_EVIDENCE_BUNDLE_V2_SCHEMA_VERSION,
    EvidenceCitationCatalogV2,
    GovernedEvidenceBundleV2,
)
from app.domain.agent_run.execution_result_v2 import (
    EXECUTION_RESULT_BATCH_V2_SCHEMA_VERSION,
    ExecutionResultBatchV2,
)
from app.domain.agent_run.execution_plan import ExecutionPlan
from app.domain.agent_run.models import ContextPacket
from app.domain.agent_run.state_v3 import (
    CONTEXT_PACKET_V1_SCHEMA_VERSION,
    EXECUTION_PLAN_V1_SCHEMA_VERSION,
)
from app.domain.agent_run.versioned_refs import VersionedArtifactRefV1
from app.domain.query_routing.analysis_directive_v2 import (
    ANALYSIS_DIRECTIVE_DECISION_V2_SCHEMA_VERSION,
    ANALYSIS_DIRECTIVE_V2_SCHEMA_VERSION,
    AnalysisDirectiveDecisionV2,
    AnalysisDirectiveV2,
)
from app.domain.query_routing.hashing import canonical_sha256
from app.domain.query_routing.query_envelope import (
    QUERY_ENVELOPE_SCHEMA_VERSION,
    QUERY_ENVELOPE_V3_SCHEMA_VERSION,
    QueryEnvelope,
    QueryEnvelopeV3,
    StructuredDataQueryEnvelopeV1,
)
from app.domain.query_routing.route_plan import (
    ROUTE_PLAN_SCHEMA_VERSION,
    RoutePlan,
)
from app.domain.reporting.snapshot_v2 import (
    REPORT_SNAPSHOT_V2_SCHEMA_VERSION,
    ReportSnapshotV2,
)

EXECUTION_BATCH_ARTIFACT_KIND = EXECUTION_RESULT_BATCH_V2_SCHEMA_VERSION
EVIDENCE_BUNDLE_ARTIFACT_KIND = GOVERNED_EVIDENCE_BUNDLE_V2_SCHEMA_VERSION
CITATION_CATALOG_ARTIFACT_KIND = EVIDENCE_CITATION_CATALOG_V2_SCHEMA_VERSION
ANALYSIS_INPUT_ARTIFACT_KIND = ANALYSIS_INPUT_V2_SCHEMA_VERSION
ANALYSIS_CANDIDATE_SET_ARTIFACT_KIND = ANALYSIS_CANDIDATE_SET_V2_SCHEMA_VERSION
ANALYSIS_VERIFICATION_ARTIFACT_KIND = ANALYSIS_VERIFICATION_RESULT_V3_SCHEMA_VERSION
VERIFIED_SNAPSHOT_ARTIFACT_KIND = VERIFIED_ANALYSIS_SNAPSHOT_V3_SCHEMA_VERSION
ANALYSIS_OUTPUT_ARTIFACT_KIND = ANALYSIS_OUTPUT_ENVELOPE_V2
DELIVERY_PLAN_ARTIFACT_KIND = DELIVERY_PLAN_V2
ANSWER_VIEW_ARTIFACT_KIND = ANSWER_VIEW_MODEL_V2
REPORT_SNAPSHOT_ARTIFACT_KIND = REPORT_SNAPSHOT_V2_SCHEMA_VERSION
QUERY_ENVELOPE_ARTIFACT_KIND = QUERY_ENVELOPE_SCHEMA_VERSION
CONTEXT_PACKET_ARTIFACT_KIND = CONTEXT_PACKET_V1_SCHEMA_VERSION
ROUTE_PLAN_ARTIFACT_KIND = ROUTE_PLAN_SCHEMA_VERSION
ANALYSIS_DIRECTIVE_DECISION_ARTIFACT_KIND = ANALYSIS_DIRECTIVE_DECISION_V2_SCHEMA_VERSION
ANALYSIS_DIRECTIVE_ARTIFACT_KIND = ANALYSIS_DIRECTIVE_V2_SCHEMA_VERSION
EXECUTION_PLAN_ARTIFACT_KIND = EXECUTION_PLAN_V1_SCHEMA_VERSION
EXECUTION_INPUT_ARTIFACT_KIND = GOVERNED_MONTHLY_SALES_EXECUTION_INPUT_V1_SCHEMA_VERSION
ANALYTICS_EXECUTION_INPUT_ARTIFACT_KIND = GOVERNED_ANALYTICS_EXECUTION_INPUT_V2_SCHEMA_VERSION
EXECUTION_CONTROL_CONTEXT_ARTIFACT_KIND = EXECUTION_CONTROL_CONTEXT_V2_SCHEMA_VERSION
PERSISTED_DELIVERY_RECEIPT_ARTIFACT_KIND = PERSISTED_DELIVERY_RECEIPT_V1_SCHEMA_VERSION
DELIVERY_EMISSION_ARTIFACT_KIND = DELIVERY_EMISSION_V1_SCHEMA_VERSION

_EXECUTION_ONLY = frozenset({"execution"})
_EVIDENCE_ONLY = frozenset({"evidence"})
_ANALYSIS_ONLY = frozenset({"analysis"})
_DELIVERY_ONLY = frozenset({"delivery"})
_AFTER_EXECUTION = frozenset({"evidence", "analysis", "delivery"})
_AFTER_EVIDENCE = frozenset({"analysis", "delivery"})
_DELIVERY_AND_EFFECTS = frozenset({"delivery", "persist_delivery", "emit_delivery"})
_EFFECTS = frozenset({"persist_delivery", "emit_delivery"})
_PERSIST_DELIVERY_ONLY = frozenset({"persist_delivery"})
_EMIT_DELIVERY_ONLY = frozenset({"emit_delivery"})


def context_packet_artifact_revision(message_store_revision: int) -> int:
    """Map a zero-based conversation revision to a one-based Artifact revision."""

    return max(1, message_store_revision)


def governed_analytics_artifact_codecs() -> tuple[VersionedModelArtifactCodec, ...]:
    """Return the single fixed registry for governed analytics artifacts."""

    loop_sources = tuple(
        VersionedModelArtifactCodec(
            artifact_kind=schema,
            artifact_schema_version=schema,
            model_type=model,
            ref_type=VersionedArtifactRefV1,
            ref_builder=lambda value, _access: value.to_ref(),
            producer_stages=producers,
            consumer_stages=consumers,
        )
        for model, schema, producers, consumers in (
            (
                ExecutionLoopEvidenceInputV1,
                "execution-loop-evidence-input.v1",
                _EXECUTION_ONLY,
                _EVIDENCE_ONLY,
            ),
            (
                GovernedEvidenceBundleV3,
                "governed-evidence-bundle.v3",
                _EVIDENCE_ONLY,
                _AFTER_EVIDENCE,
            ),
            (
                EvidenceCitationCatalogV3,
                "evidence-citation-catalog.v3",
                _EVIDENCE_ONLY,
                _DELIVERY_ONLY,
            ),
            (AnalysisInputV3, "analysis-input.v3", _EVIDENCE_ONLY, _ANALYSIS_ONLY),
        )
    )
    return loop_sources + (
        VersionedModelArtifactCodec(
            artifact_kind=QUERY_ENVELOPE_V3_SCHEMA_VERSION,
            artifact_schema_version=QUERY_ENVELOPE_V3_SCHEMA_VERSION,
            model_type=QueryEnvelopeV3,
            ref_type=VersionedArtifactRefV1,
            ref_builder=_query_envelope_ref,
            producer_stages=_EXECUTION_ONLY,
            consumer_stages=_EXECUTION_ONLY,
        ),
        VersionedModelArtifactCodec(
            artifact_kind="structured-data-query-envelope.v1",
            artifact_schema_version="structured-data-query-envelope.v1",
            model_type=StructuredDataQueryEnvelopeV1,
            ref_type=VersionedArtifactRefV1,
            ref_builder=_query_envelope_ref,
            producer_stages=_EXECUTION_ONLY,
            consumer_stages=_EXECUTION_ONLY,
        ),
        VersionedModelArtifactCodec(
            artifact_kind=QUERY_ENVELOPE_ARTIFACT_KIND,
            artifact_schema_version=QUERY_ENVELOPE_SCHEMA_VERSION,
            model_type=QueryEnvelope,
            ref_type=VersionedArtifactRefV1,
            ref_builder=_query_envelope_ref,
            producer_stages=_EXECUTION_ONLY,
            consumer_stages=_EXECUTION_ONLY,
        ),
        VersionedModelArtifactCodec(
            artifact_kind=CONTEXT_PACKET_ARTIFACT_KIND,
            artifact_schema_version=CONTEXT_PACKET_V1_SCHEMA_VERSION,
            model_type=ContextPacket,
            ref_type=VersionedArtifactRefV1,
            ref_builder=_context_packet_ref,
            producer_stages=_EXECUTION_ONLY,
            consumer_stages=_EXECUTION_ONLY,
        ),
        VersionedModelArtifactCodec(
            artifact_kind=ROUTE_PLAN_ARTIFACT_KIND,
            artifact_schema_version=ROUTE_PLAN_SCHEMA_VERSION,
            model_type=RoutePlan,
            ref_type=VersionedArtifactRefV1,
            ref_builder=_route_plan_ref,
            producer_stages=_EXECUTION_ONLY,
            consumer_stages=frozenset({"execution", "analysis", "delivery"}),
        ),
        VersionedModelArtifactCodec(
            artifact_kind=ANALYSIS_DIRECTIVE_DECISION_ARTIFACT_KIND,
            artifact_schema_version=ANALYSIS_DIRECTIVE_DECISION_V2_SCHEMA_VERSION,
            model_type=AnalysisDirectiveDecisionV2,
            ref_type=VersionedArtifactRefV1,
            ref_builder=lambda value, _access: _base_ref(value.to_ref()),
            producer_stages=_EXECUTION_ONLY,
            consumer_stages=_EXECUTION_ONLY,
        ),
        VersionedModelArtifactCodec(
            artifact_kind=ANALYSIS_DIRECTIVE_ARTIFACT_KIND,
            artifact_schema_version=ANALYSIS_DIRECTIVE_V2_SCHEMA_VERSION,
            model_type=AnalysisDirectiveV2,
            ref_type=VersionedArtifactRefV1,
            ref_builder=lambda value, _access: _base_ref(value.to_ref()),
            producer_stages=_EXECUTION_ONLY,
            consumer_stages=frozenset({"execution", "evidence", "analysis", "delivery"}),
        ),
        VersionedModelArtifactCodec(
            artifact_kind=EXECUTION_PLAN_ARTIFACT_KIND,
            artifact_schema_version=EXECUTION_PLAN_V1_SCHEMA_VERSION,
            model_type=ExecutionPlan,
            ref_type=VersionedArtifactRefV1,
            ref_builder=lambda value, _access: _canonical_ref(
                artifact_id=value.execution_id,
                schema_version=EXECUTION_PLAN_V1_SCHEMA_VERSION,
                revision=value.revision,
                value=value,
            ),
            producer_stages=_EXECUTION_ONLY,
            consumer_stages=frozenset({"execution", "evidence"}),
        ),
        VersionedModelArtifactCodec(
            artifact_kind=EXECUTION_INPUT_ARTIFACT_KIND,
            artifact_schema_version=GOVERNED_MONTHLY_SALES_EXECUTION_INPUT_V1_SCHEMA_VERSION,
            model_type=GovernedMonthlySalesExecutionInputV1,
            ref_type=VersionedArtifactRefV1,
            ref_builder=_execution_input_ref,
            producer_stages=_EXECUTION_ONLY,
            consumer_stages=frozenset({"execution", "evidence"}),
        ),
        VersionedModelArtifactCodec(
            artifact_kind=ANALYTICS_EXECUTION_INPUT_ARTIFACT_KIND,
            artifact_schema_version=GOVERNED_ANALYTICS_EXECUTION_INPUT_V2_SCHEMA_VERSION,
            model_type=GovernedAnalyticsExecutionInputV2,
            ref_type=VersionedArtifactRefV1,
            ref_builder=_analytics_execution_input_ref,
            producer_stages=_EXECUTION_ONLY,
            consumer_stages=frozenset({"execution", "evidence"}),
        ),
        VersionedModelArtifactCodec(
            artifact_kind=EXECUTION_CONTROL_CONTEXT_ARTIFACT_KIND,
            artifact_schema_version=EXECUTION_CONTROL_CONTEXT_V2_SCHEMA_VERSION,
            model_type=ExecutionControlContextV2,
            ref_type=VersionedArtifactRefV1,
            ref_builder=_execution_control_context_ref,
            producer_stages=_EXECUTION_ONLY,
            consumer_stages=_EXECUTION_ONLY,
        ),
        VersionedModelArtifactCodec(
            artifact_kind=EXECUTION_BATCH_ARTIFACT_KIND,
            artifact_schema_version=EXECUTION_RESULT_BATCH_V2_SCHEMA_VERSION,
            model_type=ExecutionResultBatchV2,
            ref_type=VersionedArtifactRefV1,
            ref_builder=lambda value, _access: _execution_batch_ref(value),
            producer_stages=_EXECUTION_ONLY,
            consumer_stages=_EXECUTION_ONLY | _AFTER_EXECUTION,
        ),
        VersionedModelArtifactCodec(
            artifact_kind=EVIDENCE_BUNDLE_ARTIFACT_KIND,
            artifact_schema_version=GOVERNED_EVIDENCE_BUNDLE_V2_SCHEMA_VERSION,
            model_type=GovernedEvidenceBundleV2,
            ref_type=VersionedArtifactRefV1,
            ref_builder=lambda value, _access: value.to_ref(),
            producer_stages=_EVIDENCE_ONLY,
            consumer_stages=_AFTER_EVIDENCE,
        ),
        VersionedModelArtifactCodec(
            artifact_kind=CITATION_CATALOG_ARTIFACT_KIND,
            artifact_schema_version=EVIDENCE_CITATION_CATALOG_V2_SCHEMA_VERSION,
            model_type=EvidenceCitationCatalogV2,
            ref_type=VersionedArtifactRefV1,
            ref_builder=lambda value, _access: value.to_ref(),
            producer_stages=_EVIDENCE_ONLY,
            consumer_stages=_DELIVERY_ONLY,
        ),
        VersionedModelArtifactCodec(
            artifact_kind=ANALYSIS_INPUT_ARTIFACT_KIND,
            artifact_schema_version=ANALYSIS_INPUT_V2_SCHEMA_VERSION,
            model_type=AnalysisInputV2,
            ref_type=VersionedArtifactRefV1,
            ref_builder=lambda value, _access: value.to_ref(),
            producer_stages=_EVIDENCE_ONLY,
            consumer_stages=_ANALYSIS_ONLY,
        ),
        VersionedModelArtifactCodec(
            artifact_kind=ANALYSIS_CANDIDATE_SET_ARTIFACT_KIND,
            artifact_schema_version=ANALYSIS_CANDIDATE_SET_V2_SCHEMA_VERSION,
            model_type=AnalysisCandidateSetV2,
            ref_type=VersionedArtifactRefV1,
            ref_builder=lambda value, _access: value.to_ref(),
            producer_stages=_ANALYSIS_ONLY,
            consumer_stages=_ANALYSIS_ONLY,
        ),
        VersionedModelArtifactCodec(
            artifact_kind=ANALYSIS_VERIFICATION_ARTIFACT_KIND,
            artifact_schema_version=ANALYSIS_VERIFICATION_RESULT_V3_SCHEMA_VERSION,
            model_type=AnalysisVerificationResultV3,
            ref_type=VersionedArtifactRefV1,
            ref_builder=lambda value, _access: value.to_ref(),
            producer_stages=_ANALYSIS_ONLY,
            consumer_stages=_ANALYSIS_ONLY,
        ),
        VersionedModelArtifactCodec(
            artifact_kind=VERIFIED_SNAPSHOT_ARTIFACT_KIND,
            artifact_schema_version=VERIFIED_ANALYSIS_SNAPSHOT_V3_SCHEMA_VERSION,
            model_type=VerifiedAnalysisSnapshotV3,
            ref_type=VersionedArtifactRefV1,
            ref_builder=lambda value, _access: value.to_ref(),
            producer_stages=_ANALYSIS_ONLY,
            consumer_stages=_DELIVERY_ONLY,
        ),
        VersionedModelArtifactCodec(
            artifact_kind=ANALYSIS_OUTPUT_ARTIFACT_KIND,
            artifact_schema_version=ANALYSIS_OUTPUT_ENVELOPE_V2,
            model_type=AnalysisOutputEnvelopeV2,
            ref_type=VersionedArtifactRefV1,
            ref_builder=lambda value, _access: _base_ref(value.to_ref()),
            producer_stages=_ANALYSIS_ONLY,
            consumer_stages=_DELIVERY_ONLY,
        ),
        VersionedModelArtifactCodec(
            artifact_kind=DELIVERY_PLAN_ARTIFACT_KIND,
            artifact_schema_version=DELIVERY_PLAN_V2,
            model_type=DeliveryPlanV2,
            ref_type=VersionedArtifactRefV1,
            ref_builder=lambda value, _access: _base_ref(value.to_ref()),
            producer_stages=_DELIVERY_ONLY,
            consumer_stages=_DELIVERY_AND_EFFECTS,
        ),
        VersionedModelArtifactCodec(
            artifact_kind=ANSWER_VIEW_ARTIFACT_KIND,
            artifact_schema_version=ANSWER_VIEW_MODEL_V2,
            model_type=AnswerViewModelV2,
            ref_type=VersionedArtifactRefV1,
            ref_builder=lambda value, _access: _base_ref(value.to_ref()),
            producer_stages=_DELIVERY_ONLY,
            # Ordinary Chat consumes the already-produced view in Delivery
            # and stops before either persistence or a new transport effect.
            consumer_stages=_DELIVERY_AND_EFFECTS,
        ),
        VersionedModelArtifactCodec(
            artifact_kind=REPORT_SNAPSHOT_ARTIFACT_KIND,
            artifact_schema_version=REPORT_SNAPSHOT_V2_SCHEMA_VERSION,
            model_type=ReportSnapshotV2,
            ref_type=VersionedArtifactRefV1,
            ref_builder=lambda value, _access: value.to_ref(),
            producer_stages=_DELIVERY_ONLY,
            consumer_stages=_EFFECTS,
        ),
        VersionedModelArtifactCodec(
            artifact_kind=PERSISTED_DELIVERY_RECEIPT_ARTIFACT_KIND,
            artifact_schema_version=PERSISTED_DELIVERY_RECEIPT_V1_SCHEMA_VERSION,
            model_type=PersistedDeliveryReceiptV1,
            ref_type=VersionedArtifactRefV1,
            ref_builder=_persisted_delivery_receipt_ref,
            producer_stages=_PERSIST_DELIVERY_ONLY,
            consumer_stages=_EMIT_DELIVERY_ONLY,
        ),
        VersionedModelArtifactCodec(
            artifact_kind=DELIVERY_EMISSION_ARTIFACT_KIND,
            artifact_schema_version=DELIVERY_EMISSION_V1_SCHEMA_VERSION,
            model_type=DeliveryEmissionV1,
            ref_type=VersionedArtifactRefV1,
            ref_builder=_delivery_emission_ref,
            producer_stages=_EMIT_DELIVERY_ONLY,
            consumer_stages=_EMIT_DELIVERY_ONLY,
        ),
    )


def _execution_batch_ref(value: ExecutionResultBatchV2) -> VersionedArtifactRefV1:
    return VersionedArtifactRefV1(
        artifact_id=value.batch_id,
        artifact_schema_version=value.schema_version,
        revision=value.revision,
        artifact_hash=value.batch_hash,
    )


def _query_envelope_ref(
    value: QueryEnvelope,
    access: ArtifactAccessContextV3,
) -> VersionedArtifactRefV1:
    request = access.request_ref
    if (
        value.request_context.request_id != request.request_id
        or value.request_context.trace_id != request.trace_id
        or value.actor_context.actor_id != request.actor_id
        # ``auto`` is a client preference, not an execution authority. Query
        # Routing resolves it to the grant/request workspace before this
        # artifact is admitted. Explicit client workspaces must still match.
        or (
            value.workspace_preference != "auto" and value.workspace_preference != request.workspace
        )
    ):
        raise ArtifactAccessDenied("QueryEnvelope authority binding mismatch")
    artifact_hash = canonical_sha256(value)
    if artifact_hash != request.query_envelope_hash:
        raise ArtifactIntegrityError("QueryEnvelope canonical hash mismatch")
    return VersionedArtifactRefV1(
        artifact_id=request.request_id,
        artifact_schema_version=value.schema_version,
        revision=1,
        artifact_hash=artifact_hash,
    )


def _context_packet_ref(
    value: ContextPacket,
    access: ArtifactAccessContextV3,
) -> VersionedArtifactRefV1:
    if value.context_packet_id != access.request_ref.context_packet_id:
        raise ArtifactAccessDenied("ContextPacket ID binding mismatch")
    if value.envelope.request_id != access.request_ref.request_id:
        raise ArtifactAccessDenied("ContextPacket request binding mismatch")
    if value.envelope.agent_run_id != access.request_ref.agent_run_id:
        raise ArtifactAccessDenied("ContextPacket AgentRun binding mismatch")
    return _canonical_ref(
        artifact_id=value.context_packet_id,
        schema_version=CONTEXT_PACKET_V1_SCHEMA_VERSION,
        # Message-store revision is zero on a conversation's first turn, while
        # versioned Artifact refs are one-based. The request keeps the exact
        # store revision; only the immutable ContextPacket artifact revision is
        # normalized to its first published revision.
        revision=context_packet_artifact_revision(access.request_ref.context_packet_revision),
        value=value,
    )


def _route_plan_ref(
    value: RoutePlan,
    access: ArtifactAccessContextV3,
) -> VersionedArtifactRefV1:
    request = access.request_ref
    route_request = value.request_ref
    if (
        route_request.request_id != request.request_id
        or route_request.trace_id != request.trace_id
        or route_request.query_envelope_hash != request.query_envelope_hash
        or route_request.context_packet_id != request.context_packet_id
        or context_packet_artifact_revision(route_request.context_packet_revision)
        != request.context_packet_revision
    ):
        raise ArtifactAccessDenied("RoutePlan request binding mismatch")
    route_grant = value.scope.authorized_scope_grant_ref
    grant = access.scope_grant_ref
    if route_grant is None or (
        route_grant.grant_id != grant.grant_id
        or route_grant.grant_version != grant.grant_version
        or route_grant.grant_hash != grant.grant_hash
        or route_grant.expires_at != grant.expires_at
        or value.scope.scope_outcome != grant.scope_outcome
    ):
        raise ArtifactAccessDenied("RoutePlan ScopeGrant binding mismatch")
    return _canonical_ref(
        artifact_id=value.route_plan_id,
        schema_version=ROUTE_PLAN_SCHEMA_VERSION,
        revision=value.revision,
        value=value,
    )


def _execution_input_ref(
    value: GovernedMonthlySalesExecutionInputV1,
    access: ArtifactAccessContextV3,
) -> VersionedArtifactRefV1:
    grant = value.scope_grant
    request = access.request_ref
    if (
        grant.request_id != request.request_id
        or grant.trace_id != request.trace_id
        or grant.actor_id != request.actor_id
        or grant.workspace != request.workspace
        or grant.to_execution_ref() != access.scope_grant_ref
        or value.runtime_lineage != access.runtime_lineage_ref
    ):
        raise ArtifactAccessDenied("Execution input authority binding mismatch")
    return _base_ref(value.to_ref())


def _analytics_execution_input_ref(
    value: GovernedAnalyticsExecutionInputV2,
    access: ArtifactAccessContextV3,
) -> VersionedArtifactRefV1:
    grant = value.scope_grant
    request = access.request_ref
    if (
        grant.request_id != request.request_id
        or grant.trace_id != request.trace_id
        or grant.actor_id != request.actor_id
        or grant.workspace != request.workspace
        or grant.to_execution_ref() != access.scope_grant_ref
        or value.runtime_lineage != access.runtime_lineage_ref
    ):
        raise ArtifactAccessDenied("analytics Execution input authority binding mismatch")
    return _base_ref(value.to_ref())


# Compatibility import only; both names resolve to the same registry function.
governed_sales_artifact_codecs = governed_analytics_artifact_codecs


def _execution_control_context_ref(
    value: ExecutionControlContextV2,
    access: ArtifactAccessContextV3,
) -> VersionedArtifactRefV1:
    if (
        value.binding.request_ref != access.request_ref
        or value.binding.scope_grant_ref != access.scope_grant_ref
        or value.binding.runtime_ref != access.runtime_lineage_ref
    ):
        raise ArtifactAccessDenied("Execution control authority binding mismatch")
    return _base_ref(value.to_ref())


def _persisted_delivery_receipt_ref(
    value: PersistedDeliveryReceiptV1,
    access: ArtifactAccessContextV3,
) -> VersionedArtifactRefV1:
    if (
        value.request_ref != access.request_ref
        or value.scope_grant_ref != access.scope_grant_ref
        or value.runtime_lineage_ref != access.runtime_lineage_ref
    ):
        raise ArtifactAccessDenied("persisted Delivery receipt authority binding mismatch")
    return value.to_ref()


def _delivery_emission_ref(
    value: DeliveryEmissionV1,
    access: ArtifactAccessContextV3,
) -> VersionedArtifactRefV1:
    if (
        value.request_ref != access.request_ref
        or value.scope_grant_ref != access.scope_grant_ref
        or value.runtime_lineage_ref != access.runtime_lineage_ref
    ):
        raise ArtifactAccessDenied("Delivery emission authority binding mismatch")
    return value.to_ref()


def _base_ref(value: VersionedArtifactRefV1) -> VersionedArtifactRefV1:
    """Normalize specialized refs to the checkpoint-safe base value without field loss."""

    return VersionedArtifactRefV1.model_validate(value.model_dump(mode="python", round_trip=True))


def _canonical_ref(
    *,
    artifact_id: str,
    schema_version: str,
    revision: int,
    value: object,
) -> VersionedArtifactRefV1:
    return VersionedArtifactRefV1(
        artifact_id=artifact_id,
        artifact_schema_version=schema_version,
        revision=revision,
        artifact_hash=canonical_sha256(value),
    )


__all__ = [
    "ANALYTICS_EXECUTION_INPUT_ARTIFACT_KIND",
    "ANALYSIS_CANDIDATE_SET_ARTIFACT_KIND",
    "ANALYSIS_DIRECTIVE_ARTIFACT_KIND",
    "ANALYSIS_DIRECTIVE_DECISION_ARTIFACT_KIND",
    "ANALYSIS_INPUT_ARTIFACT_KIND",
    "ANALYSIS_OUTPUT_ARTIFACT_KIND",
    "ANALYSIS_VERIFICATION_ARTIFACT_KIND",
    "ANSWER_VIEW_ARTIFACT_KIND",
    "CITATION_CATALOG_ARTIFACT_KIND",
    "CONTEXT_PACKET_ARTIFACT_KIND",
    "DELIVERY_PLAN_ARTIFACT_KIND",
    "DELIVERY_EMISSION_ARTIFACT_KIND",
    "EVIDENCE_BUNDLE_ARTIFACT_KIND",
    "EXECUTION_BATCH_ARTIFACT_KIND",
    "EXECUTION_CONTROL_CONTEXT_ARTIFACT_KIND",
    "EXECUTION_INPUT_ARTIFACT_KIND",
    "EXECUTION_PLAN_ARTIFACT_KIND",
    "QUERY_ENVELOPE_ARTIFACT_KIND",
    "PERSISTED_DELIVERY_RECEIPT_ARTIFACT_KIND",
    "REPORT_SNAPSHOT_ARTIFACT_KIND",
    "ROUTE_PLAN_ARTIFACT_KIND",
    "VERIFIED_SNAPSHOT_ARTIFACT_KIND",
    "context_packet_artifact_revision",
    "governed_analytics_artifact_codecs",
    "governed_sales_artifact_codecs",
]
