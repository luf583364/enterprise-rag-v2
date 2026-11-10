"""Analytics Evidence V2 contracts over ExecutionResultBatchV2.

This module only normalizes and governs Execution observations.  It cannot
execute tools and deliberately contains no Claim or CalculationLineage type.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime
from types import MappingProxyType
from typing import Annotated, Literal, Mapping

from pydantic import Field, field_validator, model_validator

from app.domain.agent_run.evidence import CoverageStatus
from app.domain.agent_run.execution_result import (
    PlanRef,
    RequestRef,
    RequirementBinding,
    ScopeGrantRef,
)
from app.domain.agent_run.execution_result_v2 import (
    ANALYTICS_DATA_VIEW_V1_PAYLOAD_KIND,
    EXECUTION_RESULT_BATCH_V2_SCHEMA_VERSION,
    AnalyticsDataViewPayloadV1,
    AnalyticsObservationV1,
    AnalyticsSemanticClosureV1,
    ExecutionResultBatchV2,
    ToolResultEnvelopeV2,
    TOOL_RESULT_V2_SCHEMA_VERSION,
    require_analytics_observation_semantic_closure,
)
from app.domain.agent_run.governed_analytics_query_spec import (
    GOVERNED_ANALYTICS_QUERY_SPEC_SCHEMA_VERSION,
    GOVERNED_ANALYTICS_QUERY_SPEC_V2_SCHEMA_VERSION,
    GovernedAnalyticsQuerySpecV1,
    GovernedAnalyticsQuerySpecV2,
)
from app.domain.agent_run.state import NextAction
from app.domain.agent_run.sufficiency import SufficiencyOutcomeV1
from app.domain.agent_run.versioned_refs import RuntimeLineageRefV1, VersionedArtifactRefV1
from app.domain.query_routing.analysis_directive_v2 import (
    AnalysisDirectiveRefV2,
    DimensionRefV2,
    FilterPolicyRefV2,
    TimeRoleRefV2,
)
from app.domain.analytics.sales_model import LogicalFieldRefV1, MetricDefinitionV2
from app.domain.analytics.data_quality import SalesLogisticsDataQualityGateRefV1
from app.domain.query_routing.hashing import canonical_sha256
from app.domain.query_routing.query_envelope import ContractId, ContractModel, NonEmptyStr

ANALYTICS_OBSERVATION_CONTENT_V1_SCHEMA_VERSION = "analytics-observation-content.v1"
EVIDENCE_CANDIDATE_V2_SCHEMA_VERSION = "evidence-candidate.v2"
GOVERNED_EVIDENCE_ITEM_V2_SCHEMA_VERSION = "governed-evidence-item.v2"
GOVERNED_EVIDENCE_BUNDLE_V2_SCHEMA_VERSION = "governed-evidence-bundle.v2"
REQUIREMENT_COVERAGE_V2_SCHEMA_VERSION = "requirement-coverage.v2"
EVIDENCE_SUFFICIENCY_DECISION_V2_SCHEMA_VERSION = "evidence-sufficiency-decision.v2"
BOUNDED_EVIDENCE_DELTA_V2_SCHEMA_VERSION = "bounded-evidence-delta.v2"
EVIDENCE_SAFE_CITATION_V2_SCHEMA_VERSION = "evidence-safe-citation.v2"
EVIDENCE_CITATION_CATALOG_V2_SCHEMA_VERSION = "evidence-citation-catalog.v2"

Sha256 = Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]


@dataclass(frozen=True, slots=True)
class EvidenceCandidateNormalizationRequest:
    """Typed, non-contract request used by the Evidence bulk normalizer."""

    observation_id: str
    requirement_id: str
    candidate_id: str


@dataclass(frozen=True, slots=True)
class _CandidateNormalizationContext:
    """One deeply validated Execution closure shared by many candidates."""

    batch: ExecutionResultBatchV2
    envelope: ToolResultEnvelopeV2
    query_spec: GovernedAnalyticsQuerySpecV1 | GovernedAnalyticsQuerySpecV2
    semantic_closure: AnalyticsSemanticClosureV1
    batch_ref: VersionedArtifactRefV1
    envelope_ref: VersionedArtifactRefV1
    observations_by_id: Mapping[str, AnalyticsObservationV1]
    observation_hashes_by_id: Mapping[str, str]
    bindings_by_requirement: Mapping[str, RequirementBinding]

    @classmethod
    def create(
        cls,
        *,
        batch: ExecutionResultBatchV2,
        envelope: ToolResultEnvelopeV2,
        query_spec: GovernedAnalyticsQuerySpecV1 | GovernedAnalyticsQuerySpecV2,
    ) -> "_CandidateNormalizationContext":
        # Re-parse the complete closure once. The bulk path never trusts an
        # unvalidated model_copy and does not amortize away the hash checks.
        resolved_batch = ExecutionResultBatchV2.model_validate(batch.model_dump())
        resolved_query_spec = _validate_query_spec(query_spec)
        resolved_envelope = next(
            (item for item in resolved_batch.results if item.tool_call_id == envelope.tool_call_id),
            None,
        )
        if resolved_envelope is None or resolved_envelope != envelope:
            raise ValueError("Evidence candidate envelope must belong to the V2 batch")
        payload = resolved_envelope.payload
        if not isinstance(payload, AnalyticsDataViewPayloadV1):
            raise ValueError("Evidence V2 only normalizes analytics_data_view.v1")
        semantic_closure = payload.require_resolved_query_spec(resolved_query_spec)
        observations = {item.observation_id: item for item in payload.observations}
        if len(observations) != len(payload.observations):
            raise ValueError("Evidence payload observation ids must be unique")
        bindings = {item.requirement_id: item for item in resolved_envelope.requirement_bindings}
        if len(bindings) != len(resolved_envelope.requirement_bindings):
            raise ValueError("Evidence envelope requirement bindings must be unique")
        return cls(
            batch=resolved_batch,
            envelope=resolved_envelope,
            query_spec=resolved_query_spec,
            semantic_closure=semantic_closure,
            batch_ref=_batch_ref(resolved_batch),
            envelope_ref=resolved_envelope.to_ref(),
            observations_by_id=MappingProxyType(observations),
            observation_hashes_by_id=MappingProxyType(
                {
                    observation_id: canonical_sha256(observation)
                    for observation_id, observation in observations.items()
                }
            ),
            bindings_by_requirement=MappingProxyType(bindings),
        )


class AnalyticsObservationContentV1(ContractModel):
    schema_version: Literal[ANALYTICS_OBSERVATION_CONTENT_V1_SCHEMA_VERSION] = (
        ANALYTICS_OBSERVATION_CONTENT_V1_SCHEMA_VERSION
    )
    content_kind: Literal["analytics_observation"] = "analytics_observation"
    observation: AnalyticsObservationV1
    source_query_refs: tuple[VersionedArtifactRefV1, ...] = Field(min_length=1, max_length=64)
    semantic_closure: AnalyticsSemanticClosureV1
    source_row_count: int = Field(ge=0)

    @model_validator(mode="after")
    def _query_refs_are_unique(self) -> "AnalyticsObservationContentV1":
        _assert_unique(self.source_query_refs, "source query refs")
        if self.source_query_refs != (self.semantic_closure.query_spec_ref,):
            raise ValueError("Evidence content must bind exactly one resolved QuerySpec")
        if self.observation.source_query_ref != self.semantic_closure.query_spec_ref:
            raise ValueError("Evidence observation QuerySpec ref mismatch")
        require_analytics_observation_semantic_closure(
            self.observation,
            self.semantic_closure,
        )
        return self


class EvidenceCandidateV2(ContractModel):
    schema_version: Literal[EVIDENCE_CANDIDATE_V2_SCHEMA_VERSION] = (
        EVIDENCE_CANDIDATE_V2_SCHEMA_VERSION
    )
    candidate_id: ContractId
    normalizer_key: Literal[ANALYTICS_DATA_VIEW_V1_PAYLOAD_KIND] = (
        ANALYTICS_DATA_VIEW_V1_PAYLOAD_KIND
    )
    batch_ref: VersionedArtifactRefV1
    tool_call_id: ContractId
    envelope_ref: VersionedArtifactRefV1
    payload_content_hash: Sha256
    observation_member_hash: Sha256
    node_id: ContractId
    request_ref: RequestRef
    plan_ref: PlanRef
    scope_grant_ref: ScopeGrantRef
    runtime_lineage_ref: RuntimeLineageRefV1
    requirement_id: ContractId
    subject_refs: tuple[ContractId, ...] = ()
    policy_proof_hash: Sha256
    data_classification: Literal["internal", "confidential", "restricted"]
    warning_codes: tuple[NonEmptyStr, ...] = ()
    limitation_codes: tuple[NonEmptyStr, ...] = ()
    content: AnalyticsObservationContentV1
    canonical_identity: Sha256

    @classmethod
    def from_execution(
        cls,
        *,
        batch: ExecutionResultBatchV2,
        envelope: ToolResultEnvelopeV2,
        observation_id: str,
        query_spec: GovernedAnalyticsQuerySpecV1 | GovernedAnalyticsQuerySpecV2,
        requirement_id: str,
        candidate_id: str,
    ) -> "EvidenceCandidateV2":
        """Purely normalize one already-validated analytics observation."""

        return cls.normalize_many_from_execution(
            batch=batch,
            envelope=envelope,
            query_spec=query_spec,
            requests=(
                EvidenceCandidateNormalizationRequest(
                    observation_id=observation_id,
                    requirement_id=requirement_id,
                    candidate_id=candidate_id,
                ),
            ),
        )[0]

    @classmethod
    def normalize_many_from_execution(
        cls,
        *,
        batch: ExecutionResultBatchV2,
        envelope: ToolResultEnvelopeV2,
        query_spec: GovernedAnalyticsQuerySpecV1 | GovernedAnalyticsQuerySpecV2,
        requests: tuple[EvidenceCandidateNormalizationRequest, ...],
    ) -> tuple["EvidenceCandidateV2", ...]:
        """Normalize many members after one deep Execution closure validation."""

        if not requests:
            return ()
        context = _CandidateNormalizationContext.create(
            batch=batch,
            envelope=envelope,
            query_spec=query_spec,
        )
        return tuple(cls._from_normalization_context(context, request) for request in requests)

    @classmethod
    def _from_normalization_context(
        cls,
        context: _CandidateNormalizationContext,
        request: EvidenceCandidateNormalizationRequest,
    ) -> "EvidenceCandidateV2":
        observation = context.observations_by_id.get(request.observation_id)
        if observation is None:
            raise ValueError("Evidence observation ref does not resolve in the envelope")
        binding = context.bindings_by_requirement.get(request.requirement_id)
        if binding is None:
            raise ValueError("Evidence requirement ref does not resolve in the envelope")
        envelope = context.envelope
        payload = envelope.payload
        assert isinstance(payload, AnalyticsDataViewPayloadV1)
        content = AnalyticsObservationContentV1(
            observation=observation,
            source_query_refs=(context.query_spec.to_ref(),),
            semantic_closure=context.semantic_closure,
            source_row_count=payload.row_count,
        )
        observation_member_hash = context.observation_hashes_by_id[request.observation_id]
        identity_payload = {
            "batch_hash": context.batch_ref.artifact_hash,
            "envelope_ref": context.envelope_ref.model_dump(mode="json", round_trip=True),
            "payload_content_hash": envelope.payload_descriptor.content_hash,
            "observation_member_hash": observation_member_hash,
            "requirement_id": request.requirement_id,
            "content_hash": canonical_sha256(content),
        }
        return cls(
            candidate_id=request.candidate_id,
            batch_ref=context.batch_ref,
            tool_call_id=envelope.tool_call_id,
            envelope_ref=context.envelope_ref,
            payload_content_hash=envelope.payload_descriptor.content_hash,
            observation_member_hash=observation_member_hash,
            node_id=envelope.node_ref.node_id,
            request_ref=envelope.request_ref,
            plan_ref=envelope.plan_ref,
            scope_grant_ref=envelope.scope_grant_ref,
            runtime_lineage_ref=envelope.runtime_lineage_ref,
            requirement_id=request.requirement_id,
            subject_refs=binding.subject_refs,
            policy_proof_hash=envelope.policy_proof.proof_hash,
            data_classification=envelope.payload_descriptor.data_classification,
            warning_codes=envelope.warning_codes,
            limitation_codes=envelope.limitation_codes,
            content=content,
            canonical_identity=canonical_sha256(identity_payload),
        )

    @model_validator(mode="after")
    def _candidate_is_closed(self) -> "EvidenceCandidateV2":
        if self.batch_ref.artifact_schema_version != EXECUTION_RESULT_BATCH_V2_SCHEMA_VERSION:
            raise ValueError("Evidence candidate requires an ExecutionResultBatchV2 ref")
        if self.envelope_ref.artifact_schema_version != TOOL_RESULT_V2_SCHEMA_VERSION:
            raise ValueError("Evidence candidate requires a ToolResultEnvelopeV2 ref")
        if self.envelope_ref.artifact_id != self.tool_call_id:
            raise ValueError("Evidence candidate envelope ref must match tool call")
        if self.observation_member_hash != canonical_sha256(self.content.observation):
            raise ValueError("Evidence observation member hash mismatch")
        _assert_unique(self.subject_refs, "candidate subject refs")
        _assert_unique(self.warning_codes, "candidate warning codes")
        _assert_unique(self.limitation_codes, "candidate limitation codes")
        identity_payload = {
            "batch_hash": self.batch_ref.artifact_hash,
            "envelope_ref": self.envelope_ref.model_dump(mode="json", round_trip=True),
            "payload_content_hash": self.payload_content_hash,
            "observation_member_hash": self.observation_member_hash,
            "requirement_id": self.requirement_id,
            "content_hash": canonical_sha256(self.content),
        }
        if self.canonical_identity != canonical_sha256(identity_payload):
            raise ValueError("Evidence candidate canonical identity mismatch")
        return self

    @property
    def envelope_hash(self) -> str:
        return self.envelope_ref.artifact_hash

    @property
    def candidate_hash(self) -> str:
        return canonical_sha256(self)


class GovernedEvidenceItemV2(ContractModel):
    schema_version: Literal[GOVERNED_EVIDENCE_ITEM_V2_SCHEMA_VERSION] = (
        GOVERNED_EVIDENCE_ITEM_V2_SCHEMA_VERSION
    )
    evidence_id: ContractId
    candidate: EvidenceCandidateV2
    admission_decision_ref: ContractId
    admission_decision_hash: Sha256
    provenance_assessment_ref: ContractId
    provenance_assessment_hash: Sha256
    freshness_assessment_ref: ContractId
    freshness_assessment_hash: Sha256
    admission_limitation_codes: tuple[NonEmptyStr, ...] = ()

    @model_validator(mode="after")
    def _item_is_safe(self) -> "GovernedEvidenceItemV2":
        if self.candidate.data_classification == "restricted":
            raise ValueError("restricted candidate requires the restricted Evidence path")
        _assert_unique(self.admission_limitation_codes, "admission limitation codes")
        return self

    @property
    def evidence_hash(self) -> str:
        return canonical_sha256(self)


class RequirementCoverageV2(ContractModel):
    schema_version: Literal[REQUIREMENT_COVERAGE_V2_SCHEMA_VERSION] = (
        REQUIREMENT_COVERAGE_V2_SCHEMA_VERSION
    )
    coverage_id: ContractId
    requirement_id: ContractId
    source_query_ref: VersionedArtifactRefV1
    data_quality_gate_ref: SalesLogisticsDataQualityGateRefV1
    metric_id: ContractId
    metric_definition_version: NonEmptyStr
    required_fact_grain: NonEmptyStr
    required_dedupe_key_refs: tuple[LogicalFieldRefV1, ...] = Field(min_length=1)
    required_dimension_refs: tuple[DimensionRefV2, ...] = ()
    required_time_role_ref: TimeRoleRefV2
    required_period_start: date
    required_period_end: date
    required_timezone: NonEmptyStr
    required_filter_policy_refs: tuple[FilterPolicyRefV2, ...] = Field(min_length=1, max_length=32)
    required_unit_code: NonEmptyStr
    required_unit_semantics_status: Literal["confirmed", "unconfirmed", "not_applicable"]
    status: CoverageStatus
    required_distinct_items: int = Field(ge=1)
    matching_item_ids: tuple[ContractId, ...] = ()
    qualified_item_ids: tuple[ContractId, ...] = ()
    limited_item_ids: tuple[ContractId, ...] = ()
    mismatched_item_ids: tuple[ContractId, ...] = ()
    reason_codes: tuple[NonEmptyStr, ...] = Field(min_length=1)

    @classmethod
    def from_candidate(
        cls,
        *,
        candidate: EvidenceCandidateV2,
        coverage_id: str,
        required_period_start: date,
        required_period_end: date,
        required_timezone: str,
        required_distinct_items: int,
        status: CoverageStatus,
        matching_item_ids: tuple[str, ...] = (),
        qualified_item_ids: tuple[str, ...] = (),
        limited_item_ids: tuple[str, ...] = (),
        mismatched_item_ids: tuple[str, ...] = (),
        reason_codes: tuple[str, ...],
    ) -> "RequirementCoverageV2":
        observation = candidate.content.observation
        return cls(
            coverage_id=coverage_id,
            requirement_id=candidate.requirement_id,
            source_query_ref=candidate.content.semantic_closure.query_spec_ref,
            data_quality_gate_ref=(candidate.content.semantic_closure.data_quality_gate.to_ref()),
            metric_id=observation.metric_id,
            metric_definition_version=observation.metric_definition_version,
            required_fact_grain=observation.fact_grain,
            required_dedupe_key_refs=observation.dedupe_key_refs,
            required_dimension_refs=tuple(
                DimensionRefV2(
                    dimension_id=item.dimension_id,
                    definition_version=item.dimension_definition_version,
                )
                for item in observation.dimension_coordinates
            ),
            required_time_role_ref=TimeRoleRefV2(
                time_role_id=observation.time_role_id,
                definition_version=observation.time_role_definition_version,
            ),
            required_period_start=required_period_start,
            required_period_end=required_period_end,
            required_timezone=required_timezone,
            required_filter_policy_refs=observation.filter_policy_refs,
            required_unit_code=observation.unit_code,
            required_unit_semantics_status=observation.unit_semantics_status,
            status=status,
            required_distinct_items=required_distinct_items,
            matching_item_ids=matching_item_ids,
            qualified_item_ids=qualified_item_ids,
            limited_item_ids=limited_item_ids,
            mismatched_item_ids=mismatched_item_ids,
            reason_codes=reason_codes,
        )

    @model_validator(mode="after")
    def _coverage_shape_is_valid(self) -> "RequirementCoverageV2":
        if self.required_period_end < self.required_period_start:
            raise ValueError("coverage period_end cannot precede period_start")
        _assert_unique(
            (item.dimension_id for item in self.required_dimension_refs),
            "required dimension refs",
        )
        if self.source_query_ref.artifact_schema_version not in {
            GOVERNED_ANALYTICS_QUERY_SPEC_SCHEMA_VERSION,
            GOVERNED_ANALYTICS_QUERY_SPEC_V2_SCHEMA_VERSION,
        }:
            raise ValueError("coverage requires a governed QuerySpec ref")
        if (
            self.data_quality_gate_ref.artifact_schema_version
            != "sales-logistics-data-quality-gate.v1"
        ):
            raise ValueError("coverage requires a typed data quality gate ref")
        _assert_unique(
            (item.logical_field_id for item in self.required_dedupe_key_refs),
            "required dedupe key refs",
        )
        _assert_unique(
            (item.filter_policy_id for item in self.required_filter_policy_refs),
            "required filter policy refs",
        )
        groups = (
            self.matching_item_ids,
            self.qualified_item_ids,
            self.limited_item_ids,
            self.mismatched_item_ids,
            self.reason_codes,
        )
        if any(len(group) != len(set(group)) for group in groups):
            raise ValueError("coverage references and reasons must be unique")
        matching = set(self.matching_item_ids)
        qualified = set(self.qualified_item_ids)
        limited = set(self.limited_item_ids)
        if not qualified <= matching or not limited <= matching or qualified & limited:
            raise ValueError("qualified and limited items must partition matching items")
        if self.status == "covered" and (len(qualified) < self.required_distinct_items or limited):
            raise ValueError("covered requirement needs enough qualified items")
        if self.status == "limited" and not limited:
            raise ValueError("limited coverage requires a limited item")
        if self.status == "missing" and matching:
            raise ValueError("missing coverage cannot contain matching items")
        if self.status == "insufficient" and (
            not qualified or len(qualified) >= self.required_distinct_items or limited
        ):
            raise ValueError("insufficient coverage requires too few qualified items")
        if self.status == "conflicted":
            raise ValueError("conflicted analytics coverage requires a future conflict artifact")
        return self

    @property
    def requirement_hash(self) -> str:
        return canonical_sha256(
            self.model_dump(
                mode="json",
                exclude={
                    "coverage_id",
                    "status",
                    "matching_item_ids",
                    "qualified_item_ids",
                    "limited_item_ids",
                    "mismatched_item_ids",
                    "reason_codes",
                },
            )
        )


class GovernedEvidenceBundleV2(ContractModel):
    schema_version: Literal[GOVERNED_EVIDENCE_BUNDLE_V2_SCHEMA_VERSION] = (
        GOVERNED_EVIDENCE_BUNDLE_V2_SCHEMA_VERSION
    )
    bundle_id: ContractId
    revision: int = Field(default=1, ge=1)
    parent_bundle_ref: VersionedArtifactRefV1 | None = None
    execution_batch: ExecutionResultBatchV2
    execution_batch_ref: VersionedArtifactRefV1
    execution_envelope_hashes: tuple[Sha256, ...] = Field(min_length=1)
    request_ref: RequestRef
    plan_ref: PlanRef
    scope_grant_ref: ScopeGrantRef
    runtime_lineage_ref: RuntimeLineageRefV1
    directive_ref: AnalysisDirectiveRefV2
    query_specs: tuple[GovernedAnalyticsQuerySpecV1 | GovernedAnalyticsQuerySpecV2, ...] = Field(
        min_length=1
    )
    items: tuple[GovernedEvidenceItemV2, ...]
    requirement_coverage: tuple[RequirementCoverageV2, ...] = Field(min_length=1)
    built_at: datetime

    @field_validator("built_at")
    @classmethod
    def _built_at_is_aware(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("Evidence bundle timestamp must be timezone-aware")
        return value

    @model_validator(mode="after")
    def _bundle_is_closed(self) -> "GovernedEvidenceBundleV2":
        ExecutionResultBatchV2.model_validate(self.execution_batch.model_dump())
        if _batch_ref(self.execution_batch) != self.execution_batch_ref:
            raise ValueError("Evidence Bundle embedded batch ref mismatch")
        if self.execution_batch_ref.artifact_schema_version != (
            EXECUTION_RESULT_BATCH_V2_SCHEMA_VERSION
        ):
            raise ValueError("Evidence Bundle requires an ExecutionResultBatchV2 ref")
        if (self.revision == 1) != (self.parent_bundle_ref is None):
            raise ValueError("only Evidence Bundle revision 1 may omit its parent")
        if self.parent_bundle_ref is not None and (
            self.parent_bundle_ref.artifact_id != self.bundle_id
            or self.parent_bundle_ref.artifact_schema_version
            != GOVERNED_EVIDENCE_BUNDLE_V2_SCHEMA_VERSION
            or self.parent_bundle_ref.revision != self.revision - 1
        ):
            raise ValueError("Evidence parent must be the immediately previous V2 revision")
        _assert_unique(self.execution_envelope_hashes, "execution envelope hashes")
        if set(self.execution_envelope_hashes) != {
            item.envelope_hash for item in self.execution_batch.results
        }:
            raise ValueError("Evidence Bundle envelope hashes must close the embedded batch")
        _assert_unique((item.spec_id for item in self.query_specs), "QuerySpec ids")
        _assert_unique((item.evidence_id for item in self.items), "Evidence item ids")
        _assert_unique(
            (item.candidate.candidate_id for item in self.items),
            "Evidence candidate ids",
        )
        _assert_unique(
            (item.candidate.canonical_identity for item in self.items),
            "Evidence canonical identities",
        )
        _assert_unique(
            (item.requirement_id for item in self.requirement_coverage),
            "coverage requirement ids",
        )
        evidence_by_id = {item.evidence_id: item for item in self.items}
        evidence_ids = set(evidence_by_id)
        query_specs_by_ref = {item.to_ref(): item for item in self.query_specs}
        envelopes_by_tool_call: dict[str, ToolResultEnvelopeV2] = {}
        envelope_refs_by_tool_call: dict[str, VersionedArtifactRefV1] = {}
        observations_by_tool_call: dict[str, dict[str, AnalyticsObservationV1]] = {}
        for envelope in self.execution_batch.results:
            if envelope.tool_call_id in envelopes_by_tool_call:
                raise ValueError("Evidence execution tool call ids must be unique")
            envelopes_by_tool_call[envelope.tool_call_id] = envelope
            envelope_refs_by_tool_call[envelope.tool_call_id] = envelope.to_ref()
            if isinstance(envelope.payload, AnalyticsDataViewPayloadV1):
                indexed = {
                    observation.observation_id: observation
                    for observation in envelope.payload.observations
                }
                if len(indexed) != len(envelope.payload.observations):
                    raise ValueError("Evidence payload observation ids must be unique")
                observations_by_tool_call[envelope.tool_call_id] = indexed
        metric_definitions: dict[tuple[VersionedArtifactRefV1, str, str], MetricDefinitionV2] = {}
        for spec in self.query_specs:
            if spec.analysis_directive_ref != self.directive_ref:
                raise ValueError("Evidence QuerySpec Directive ref mismatch")
            if spec.scope_grant_ref != self.scope_grant_ref:
                raise ValueError("Evidence QuerySpec ScopeGrant mismatch")
            if set(spec.data_profile_refs) != set(
                self.runtime_lineage_ref.runtime_data_profile_refs
            ):
                raise ValueError("Evidence QuerySpec DataProfile refs mismatch")
        coverage_by_requirement = {item.requirement_id: item for item in self.requirement_coverage}
        for item in self.items:
            candidate = item.candidate
            envelope = envelopes_by_tool_call.get(candidate.tool_call_id)
            if (
                envelope is None
                or envelope_refs_by_tool_call[candidate.tool_call_id] != candidate.envelope_ref
            ):
                raise ValueError("Evidence candidate envelope does not resolve in batch")
            if envelope.payload_descriptor.content_hash != candidate.payload_content_hash:
                raise ValueError("Evidence candidate payload hash mismatch")
            payload = envelope.payload
            if not isinstance(payload, AnalyticsDataViewPayloadV1):
                raise ValueError("Evidence candidate requires an inline analytics payload")
            source_observation = observations_by_tool_call[candidate.tool_call_id].get(
                candidate.content.observation.observation_id
            )
            if (
                source_observation is None
                or source_observation != candidate.content.observation
                or canonical_sha256(source_observation) != candidate.observation_member_hash
            ):
                raise ValueError("Evidence observation is not an exact batch payload member")
            if (
                candidate.batch_ref != self.execution_batch_ref
                or candidate.envelope_hash not in self.execution_envelope_hashes
                or candidate.request_ref != self.request_ref
                or candidate.plan_ref != self.plan_ref
                or candidate.scope_grant_ref != self.scope_grant_ref
                or candidate.runtime_lineage_ref != self.runtime_lineage_ref
            ):
                raise ValueError("Evidence item refs must match Bundle refs")
            if candidate.requirement_id not in coverage_by_requirement:
                raise ValueError("Evidence item requirement does not resolve in Bundle coverage")
            if candidate.content.semantic_closure.query_spec_ref not in query_specs_by_ref:
                raise ValueError("Evidence item QuerySpec does not resolve in Bundle")
            for definition in candidate.content.semantic_closure.metric_definitions:
                key = (
                    candidate.content.semantic_closure.query_spec_ref,
                    definition.metric_id,
                    definition.definition_version,
                )
                existing = metric_definitions.get(key)
                if existing is not None and existing != definition:
                    raise ValueError("Evidence metric definitions conflict inside Bundle")
                metric_definitions[key] = definition
        for coverage in self.requirement_coverage:
            spec = query_specs_by_ref.get(coverage.source_query_ref)
            if spec is None:
                raise ValueError("Evidence coverage QuerySpec ref does not resolve")
            definition = metric_definitions.get(
                (
                    coverage.source_query_ref,
                    coverage.metric_id,
                    coverage.metric_definition_version,
                )
            )
            _require_coverage_query_spec_closure(coverage, spec, definition)
            all_refs = (
                set(coverage.matching_item_ids)
                | set(coverage.qualified_item_ids)
                | set(coverage.limited_item_ids)
                | set(coverage.mismatched_item_ids)
            )
            if not all_refs <= evidence_ids:
                raise ValueError("Evidence coverage contains an unresolved item ref")
            for evidence_id in all_refs:
                item = evidence_by_id[evidence_id]
                if item.candidate.requirement_id != coverage.requirement_id:
                    raise ValueError("Evidence coverage crosses requirement boundaries")
                matches = _content_matches_requirement(item.candidate.content, coverage)
                if evidence_id in coverage.matching_item_ids and not matches:
                    raise ValueError("matching Evidence item violates semantic closure")
                if evidence_id in coverage.mismatched_item_ids and matches:
                    raise ValueError("mismatched Evidence item actually satisfies semantics")
                # Envelope warnings/limitations describe the governed tool call as a
                # whole (for example, unavailable policy audit counts).  They remain
                # sealed on the candidate, but cannot classify every metric-period
                # observation as limited.  Evidence eligibility is deliberately
                # narrower: admission findings plus the observation's own codes.
                limited = bool(
                    item.admission_limitation_codes
                    or item.candidate.content.observation.limitation_codes
                )
                if evidence_id in coverage.qualified_item_ids and limited:
                    raise ValueError("qualified Evidence item cannot carry limitations")
                if evidence_id in coverage.limited_item_ids and not limited:
                    raise ValueError("limited Evidence item requires an explicit limitation")
        return self

    @property
    def requirements_hash(self) -> str:
        return canonical_sha256(
            tuple(
                sorted(
                    (item.requirement_id, item.requirement_hash)
                    for item in self.requirement_coverage
                )
            )
        )

    @property
    def bundle_hash(self) -> str:
        return canonical_sha256(self)

    def to_ref(self) -> VersionedArtifactRefV1:
        return VersionedArtifactRefV1(
            artifact_id=self.bundle_id,
            artifact_schema_version=self.schema_version,
            revision=self.revision,
            artifact_hash=self.bundle_hash,
        )


class BoundedEvidenceDeltaV2(ContractModel):
    schema_version: Literal[BOUNDED_EVIDENCE_DELTA_V2_SCHEMA_VERSION] = (
        BOUNDED_EVIDENCE_DELTA_V2_SCHEMA_VERSION
    )
    request_ref: RequestRef
    plan_ref: PlanRef
    scope_grant_ref: ScopeGrantRef
    runtime_lineage_ref: RuntimeLineageRefV1
    directive_ref: AnalysisDirectiveRefV2
    unresolved_requirement_ids: tuple[ContractId, ...] = Field(min_length=1)
    max_calls: int = Field(ge=1)
    max_elapsed_ms: int = Field(ge=1)

    @model_validator(mode="after")
    def _requirements_are_unique(self) -> "BoundedEvidenceDeltaV2":
        _assert_unique(self.unresolved_requirement_ids, "delta requirement ids")
        return self


class EvidenceSufficiencyDecisionV2(ContractModel):
    schema_version: Literal[EVIDENCE_SUFFICIENCY_DECISION_V2_SCHEMA_VERSION] = (
        EVIDENCE_SUFFICIENCY_DECISION_V2_SCHEMA_VERSION
    )
    decision_id: ContractId
    bundle_ref: VersionedArtifactRefV1
    bundle_hash: Sha256
    requirements_hash: Sha256
    request_ref: RequestRef
    plan_ref: PlanRef
    scope_grant_ref: ScopeGrantRef
    runtime_lineage_ref: RuntimeLineageRefV1
    directive_ref: AnalysisDirectiveRefV2
    outcome: SufficiencyOutcomeV1
    requirement_coverage: tuple[RequirementCoverageV2, ...] = Field(min_length=1)
    unresolved_requirement_ids: tuple[ContractId, ...] = ()
    reason_codes: tuple[NonEmptyStr, ...] = Field(min_length=1)
    next_action: NextAction
    bounded_delta: BoundedEvidenceDeltaV2 | None = None
    assessed_at: datetime

    @classmethod
    def from_bundle(
        cls,
        *,
        decision_id: str,
        bundle: GovernedEvidenceBundleV2,
        outcome: SufficiencyOutcomeV1,
        unresolved_requirement_ids: tuple[str, ...],
        reason_codes: tuple[str, ...],
        next_action: NextAction,
        assessed_at: datetime,
        bounded_delta: BoundedEvidenceDeltaV2 | None = None,
    ) -> "EvidenceSufficiencyDecisionV2":
        return cls(
            decision_id=decision_id,
            bundle_ref=bundle.to_ref(),
            bundle_hash=bundle.bundle_hash,
            requirements_hash=bundle.requirements_hash,
            request_ref=bundle.request_ref,
            plan_ref=bundle.plan_ref,
            scope_grant_ref=bundle.scope_grant_ref,
            runtime_lineage_ref=bundle.runtime_lineage_ref,
            directive_ref=bundle.directive_ref,
            outcome=outcome,
            requirement_coverage=bundle.requirement_coverage,
            unresolved_requirement_ids=unresolved_requirement_ids,
            reason_codes=reason_codes,
            next_action=next_action,
            bounded_delta=bounded_delta,
            assessed_at=assessed_at,
        )

    @field_validator("assessed_at")
    @classmethod
    def _assessed_at_is_aware(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("sufficiency decision timestamp must be timezone-aware")
        return value

    @model_validator(mode="after")
    def _decision_is_closed(self) -> "EvidenceSufficiencyDecisionV2":
        if (
            self.bundle_ref.artifact_schema_version != GOVERNED_EVIDENCE_BUNDLE_V2_SCHEMA_VERSION
            or self.bundle_ref.artifact_hash != self.bundle_hash
        ):
            raise ValueError("sufficiency decision must bind the exact V2 Bundle")
        _require_sufficiency_decision_shape(self)
        return self

    @property
    def decision_hash(self) -> str:
        return canonical_sha256(self)


class EvidenceSafeCitationV2(ContractModel):
    """PII-safe Evidence identity; it deliberately has no free-form locator."""

    schema_version: Literal[EVIDENCE_SAFE_CITATION_V2_SCHEMA_VERSION] = (
        EVIDENCE_SAFE_CITATION_V2_SCHEMA_VERSION
    )
    citation_id: ContractId
    evidence_id: ContractId
    source_type: Literal["analytics"] = "analytics"
    source_label_key: Literal[
        "sales_order_analytics",
        "sales_order_item_analytics",
        "logistics_shipment_analytics",
        "order_shipment_bridge_analytics",
    ]

    @property
    def citation_hash(self) -> str:
        return canonical_sha256(self)


class _EvidenceCitationCatalogPayloadV2(ContractModel):
    catalog_id: ContractId
    revision: int = Field(default=1, ge=1)
    bundle_ref: VersionedArtifactRefV1
    bundle: GovernedEvidenceBundleV2
    citations: tuple[EvidenceSafeCitationV2, ...]

    @model_validator(mode="after")
    def _catalog_is_bundle_closed(self) -> "_EvidenceCitationCatalogPayloadV2":
        GovernedEvidenceBundleV2.model_validate(self.bundle.model_dump())
        if self.bundle_ref != self.bundle.to_ref():
            raise ValueError("Citation Catalog Bundle ref must match the embedded V2 Bundle")
        if self.bundle_ref.artifact_schema_version != GOVERNED_EVIDENCE_BUNDLE_V2_SCHEMA_VERSION:
            raise ValueError("Citation Catalog requires a governed-evidence-bundle.v2 ref")
        _require_citation_bijection(self.bundle.items, self.citations)
        return self


class EvidenceCitationCatalogV2(_EvidenceCitationCatalogPayloadV2):
    """Self-verifying, Evidence-owned citation identity catalog."""

    schema_version: Literal[EVIDENCE_CITATION_CATALOG_V2_SCHEMA_VERSION] = (
        EVIDENCE_CITATION_CATALOG_V2_SCHEMA_VERSION
    )
    content_hash: Sha256

    @classmethod
    def create(cls, **values: object) -> "EvidenceCitationCatalogV2":
        values.pop("schema_version", None)
        values.pop("content_hash", None)
        payload = _EvidenceCitationCatalogPayloadV2.model_validate(values)
        # The payload validator above deeply closes the embedded Bundle and all
        # citation refs. Avoid parsing that same immutable graph twice more in
        # the trusted factory; direct construction still runs every validator.
        payload_values = {
            field_name: getattr(payload, field_name)
            for field_name in _EvidenceCitationCatalogPayloadV2.model_fields
        }
        return cls.model_construct(
            schema_version=EVIDENCE_CITATION_CATALOG_V2_SCHEMA_VERSION,
            **payload_values,
            content_hash=canonical_sha256(payload),
        )

    @model_validator(mode="after")
    def _content_hash_is_valid(self) -> "EvidenceCitationCatalogV2":
        payload = _EvidenceCitationCatalogPayloadV2(
            **self.model_dump(exclude={"schema_version", "content_hash"})
        )
        if self.content_hash != canonical_sha256(payload):
            raise ValueError("Evidence Citation Catalog content hash mismatch")
        return self

    def to_ref(self) -> VersionedArtifactRefV1:
        return VersionedArtifactRefV1(
            artifact_id=self.catalog_id,
            artifact_schema_version=self.schema_version,
            revision=self.revision,
            artifact_hash=self.content_hash,
        )


def _require_sufficiency_decision_shape(decision) -> None:
    _assert_unique(
        (item.requirement_id for item in decision.requirement_coverage),
        "decision coverage requirements",
    )
    _assert_unique(decision.unresolved_requirement_ids, "unresolved requirement ids")
    _assert_unique(decision.reason_codes, "sufficiency reason codes")
    expected_requirements_hash = canonical_sha256(
        tuple(
            sorted(
                (item.requirement_id, item.requirement_hash)
                for item in decision.requirement_coverage
            )
        )
    )
    if decision.requirements_hash != expected_requirements_hash:
        raise ValueError("sufficiency requirements hash mismatch")
    unresolved = {
        item.requirement_id for item in decision.requirement_coverage if item.status != "covered"
    }
    if decision.outcome == "sufficient" and (unresolved or decision.unresolved_requirement_ids):
        raise ValueError("sufficient decision requires complete coverage")
    if decision.outcome in {"delta_required", "stop_with_limitations"} and (
        set(decision.unresolved_requirement_ids) != unresolved
    ):
        raise ValueError("unresolved requirements must match coverage")
    expected_action = {
        "sufficient": "continue_to_analysis",
        "delta_required": "request_bounded_delta",
        "stop_with_limitations": "continue_to_analysis_limited",
        "refused": "refuse",
    }[decision.outcome]
    if decision.next_action.action != expected_action:
        raise ValueError("sufficiency outcome does not match NextAction")
    if (decision.outcome == "delta_required") != (decision.bounded_delta is not None):
        raise ValueError("only delta_required carries one bounded delta")
    if decision.bounded_delta is not None:
        delta = decision.bounded_delta
        if (
            delta.request_ref != decision.request_ref
            or delta.plan_ref != decision.plan_ref
            or delta.scope_grant_ref != decision.scope_grant_ref
            or delta.runtime_lineage_ref != decision.runtime_lineage_ref
            or delta.directive_ref != decision.directive_ref
        ):
            raise ValueError("bounded delta cannot broaden or change Evidence scope")
        if set(delta.unresolved_requirement_ids) != set(decision.unresolved_requirement_ids):
            raise ValueError("bounded delta requirements must match unresolved coverage")
        if decision.assessed_at >= decision.scope_grant_ref.expires_at:
            raise ValueError("bounded delta requires an unexpired ScopeGrant")


def _require_citation_bijection(
    items: tuple[GovernedEvidenceItemV2, ...],
    citations: tuple[EvidenceSafeCitationV2, ...],
) -> None:
    _assert_unique((item.citation_id for item in citations), "citation ids")
    _assert_unique((item.evidence_id for item in citations), "citation Evidence ids")
    evidence_by_id = {item.evidence_id: item for item in items}
    citation_evidence_ids = {item.evidence_id for item in citations}
    if citation_evidence_ids != set(evidence_by_id):
        raise ValueError("Citation Catalog must map every Bundle Evidence ID exactly once")
    label_by_grain = {
        "sales_order_head": "sales_order_analytics",
        "sales_order_item": "sales_order_item_analytics",
        "logistics_shipment": "logistics_shipment_analytics",
        "order_shipment_relation": "order_shipment_bridge_analytics",
    }
    for citation in citations:
        grain = evidence_by_id[citation.evidence_id].candidate.content.observation.fact_grain
        expected_label = label_by_grain.get(grain)
        if expected_label is None or citation.source_label_key != expected_label:
            raise ValueError("Citation semantic label must match Evidence fact grain")


def _content_matches_requirement(
    content: AnalyticsObservationContentV1,
    coverage: RequirementCoverageV2,
) -> bool:
    observation = content.observation
    dimensions = {
        (item.dimension_id, item.dimension_definition_version)
        for item in observation.dimension_coordinates
    }
    required_dimensions = {
        (item.dimension_id, item.definition_version) for item in coverage.required_dimension_refs
    }
    return all(
        (
            observation.metric_id == coverage.metric_id,
            observation.metric_definition_version == coverage.metric_definition_version,
            observation.fact_grain == coverage.required_fact_grain,
            observation.dedupe_key_refs == coverage.required_dedupe_key_refs,
            dimensions == required_dimensions,
            (
                observation.time_role_id,
                observation.time_role_definition_version,
            )
            == (
                coverage.required_time_role_ref.time_role_id,
                coverage.required_time_role_ref.definition_version,
            ),
            observation.period_start >= coverage.required_period_start,
            observation.period_end <= coverage.required_period_end,
            observation.timezone == coverage.required_timezone,
            set(observation.filter_policy_refs) == set(coverage.required_filter_policy_refs),
            observation.unit_code == coverage.required_unit_code,
            observation.unit_semantics_status == coverage.required_unit_semantics_status,
        )
    )


def _batch_ref(batch: ExecutionResultBatchV2) -> VersionedArtifactRefV1:
    return VersionedArtifactRefV1(
        artifact_id=batch.batch_id,
        artifact_schema_version=batch.schema_version,
        revision=batch.revision,
        artifact_hash=batch.batch_hash,
    )


def _require_coverage_query_spec_closure(
    coverage: RequirementCoverageV2,
    spec: GovernedAnalyticsQuerySpecV1 | GovernedAnalyticsQuerySpecV2,
    metric_definition: MetricDefinitionV2 | None,
) -> None:
    if coverage.data_quality_gate_ref != spec.data_quality_gate_ref:
        raise ValueError("Evidence coverage data quality gate must derive from QuerySpec")
    if (coverage.metric_id, coverage.metric_definition_version) not in {
        (item.metric_id, item.definition_version) for item in spec.metric_refs
    }:
        raise ValueError("Evidence coverage metric/version exceeds QuerySpec")
    if set(coverage.required_dimension_refs) != set(spec.dimension_refs):
        raise ValueError("Evidence coverage dimensions must derive from QuerySpec")
    if coverage.required_time_role_ref != spec.time_role_ref:
        raise ValueError("Evidence coverage time role must derive from QuerySpec")
    coverage_filters = set(coverage.required_filter_policy_refs)
    if not coverage_filters or not coverage_filters <= set(spec.filter_policy_refs):
        raise ValueError("Evidence coverage status policies must derive from QuerySpec")
    if metric_definition is None or coverage_filters != set(metric_definition.status_policy_refs):
        raise ValueError("Evidence coverage status policies must match metric definition")
    if coverage.required_fact_grain != spec.expected_fact_grain:
        raise ValueError("Evidence coverage grain must derive from QuerySpec")
    if coverage.required_dedupe_key_refs != spec.dedupe_key_refs:
        raise ValueError("Evidence coverage dedupe keys must derive from QuerySpec")


def _assert_unique(values: object, label: str) -> None:
    materialized = tuple(values)  # type: ignore[arg-type]
    if len(materialized) != len(set(materialized)):
        raise ValueError(f"{label} must be unique")


def _validate_query_spec(
    query_spec: GovernedAnalyticsQuerySpecV1 | GovernedAnalyticsQuerySpecV2,
) -> GovernedAnalyticsQuerySpecV1 | GovernedAnalyticsQuerySpecV2:
    if isinstance(query_spec, GovernedAnalyticsQuerySpecV2):
        return GovernedAnalyticsQuerySpecV2.model_validate(query_spec.model_dump())
    return GovernedAnalyticsQuerySpecV1.model_validate(query_spec.model_dump())


__all__ = [
    "ANALYTICS_OBSERVATION_CONTENT_V1_SCHEMA_VERSION",
    "EVIDENCE_CANDIDATE_V2_SCHEMA_VERSION",
    "EVIDENCE_CITATION_CATALOG_V2_SCHEMA_VERSION",
    "EVIDENCE_SAFE_CITATION_V2_SCHEMA_VERSION",
    "EVIDENCE_SUFFICIENCY_DECISION_V2_SCHEMA_VERSION",
    "GOVERNED_EVIDENCE_BUNDLE_V2_SCHEMA_VERSION",
    "GOVERNED_EVIDENCE_ITEM_V2_SCHEMA_VERSION",
    "REQUIREMENT_COVERAGE_V2_SCHEMA_VERSION",
    "AnalyticsObservationContentV1",
    "BoundedEvidenceDeltaV2",
    "EvidenceCandidateV2",
    "EvidenceCitationCatalogV2",
    "EvidenceSafeCitationV2",
    "EvidenceSufficiencyDecisionV2",
    "GovernedEvidenceBundleV2",
    "GovernedEvidenceItemV2",
    "RequirementCoverageV2",
]
