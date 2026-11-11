"""Self-verifying Evidence -> Analysis input for the V2 analytics chain.

The artifact carries only governed inputs.  It has no executor, tool, query
specification, SQL, Claim, or CalculationLineage behavior.
"""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import Field, field_validator, model_validator

from app.domain.agent_run.analysis import AnalysisBudget, AnalysisHandoffMode
from app.domain.agent_run.evidence_v2 import (
    EVIDENCE_SUFFICIENCY_DECISION_V2_SCHEMA_VERSION,
    GOVERNED_EVIDENCE_BUNDLE_V2_SCHEMA_VERSION,
    EvidenceSufficiencyDecisionV2,
    GovernedEvidenceBundleV2,
)
from app.domain.agent_run.execution_result import PlanRef, RequestRef, ScopeGrantRef
from app.domain.agent_run.versioned_refs import RuntimeLineageRefV1, VersionedArtifactRefV1
from app.domain.analytics.sales_model import (
    DimensionDefinitionV2,
    MetricDefinitionV2,
    TimeRoleDefinitionV1,
)
from app.domain.query_routing.analysis_directive_v2 import (
    ANALYSIS_DIRECTIVE_V2_SCHEMA_VERSION,
    AnalysisDirectiveRefV2,
    AnalysisDirectiveV2,
)
from app.domain.query_routing.hashing import canonical_sha256
from app.domain.query_routing.query_envelope import ContractId, ContractModel, NonEmptyStr

ANALYSIS_INPUT_V2_SCHEMA_VERSION = "analysis-input.v2"
ANALYSIS_INPUT_CONFLICT_V2_SCHEMA_VERSION = "analysis-input-conflict.v2"

# Owner-approved P0 exception.  These are order-head amount observations whose
# source-system currency semantics are explicitly unresolved.  Keeping this
# allowlist local to the Analysis ingress prevents a future limited metric from
# being admitted merely because it also says UNCONFIRMED.
_LIMITED_UNCONFIRMED_AMOUNT_METRIC_IDS = frozenset(
    {
        "sales_amount_total",
        "sales_actual_payable_total",
        "locked_sales_amount_total",
        "locked_sales_actual_payable_total",
    }
)


class AnalysisInputConflictV2(ContractModel):
    """A retained Evidence conflict; Analysis may limit claims but not erase it."""

    schema_version: Literal[ANALYSIS_INPUT_CONFLICT_V2_SCHEMA_VERSION] = (
        ANALYSIS_INPUT_CONFLICT_V2_SCHEMA_VERSION
    )
    conflict_id: ContractId
    requirement_id: ContractId
    evidence_ids: tuple[ContractId, ...] = Field(min_length=1)
    reason_code: NonEmptyStr

    @model_validator(mode="after")
    def _evidence_ids_are_unique(self) -> "AnalysisInputConflictV2":
        _assert_unique(self.evidence_ids, "conflict Evidence ids")
        return self


class _AnalysisInputPayloadV2(ContractModel):
    analysis_input_id: ContractId
    revision: int = Field(default=1, ge=1)
    request_ref: RequestRef
    plan_ref: PlanRef
    scope_grant_ref: ScopeGrantRef
    runtime_lineage_ref: RuntimeLineageRefV1
    directive_ref: AnalysisDirectiveRefV2
    directive: AnalysisDirectiveV2
    evidence_bundle_ref: VersionedArtifactRefV1
    evidence: GovernedEvidenceBundleV2
    sufficiency_decision_ref: VersionedArtifactRefV1
    sufficiency_decision: EvidenceSufficiencyDecisionV2
    handoff_mode: AnalysisHandoffMode
    limitations: tuple[NonEmptyStr, ...] = ()
    conflicts: tuple[AnalysisInputConflictV2, ...] = ()
    budget: AnalysisBudget
    handoff_at: datetime

    @field_validator("directive", mode="before")
    @classmethod
    def _revalidate_directive_instance(cls, value: object) -> object:
        if isinstance(value, AnalysisDirectiveV2):
            return value.model_dump(mode="python", round_trip=True)
        return value

    @field_validator("evidence", mode="before")
    @classmethod
    def _revalidate_evidence_instance(cls, value: object) -> object:
        if isinstance(value, GovernedEvidenceBundleV2):
            return value.model_dump(mode="python", round_trip=True)
        return value

    @field_validator("sufficiency_decision", mode="before")
    @classmethod
    def _revalidate_decision_instance(cls, value: object) -> object:
        if isinstance(value, EvidenceSufficiencyDecisionV2):
            return value.model_dump(mode="python", round_trip=True)
        return value

    @field_validator("handoff_at")
    @classmethod
    def _handoff_at_is_aware(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("Analysis handoff timestamp must be timezone-aware")
        return value

    @model_validator(mode="after")
    def _handoff_is_closed(self) -> "_AnalysisInputPayloadV2":
        self._validate_artifact_refs()
        self._validate_scope_and_outcome()
        self._validate_semantic_closure()
        self._validate_limitations_and_conflicts()
        return self

    def _validate_artifact_refs(self) -> None:
        if self.directive_ref != self.directive.to_ref():
            raise ValueError("Analysis Directive ref must match the embedded V2 artifact")
        if self.evidence_bundle_ref != self.evidence.to_ref():
            raise ValueError("Evidence Bundle ref must match the embedded V2 artifact")
        expected_decision_ref = VersionedArtifactRefV1(
            artifact_id=self.sufficiency_decision.decision_id,
            artifact_schema_version=EVIDENCE_SUFFICIENCY_DECISION_V2_SCHEMA_VERSION,
            revision=1,
            artifact_hash=self.sufficiency_decision.decision_hash,
        )
        if self.sufficiency_decision_ref != expected_decision_ref:
            raise ValueError("Sufficiency Decision ref must match the embedded V2 artifact")
        if (
            self.evidence_bundle_ref.artifact_schema_version
            != GOVERNED_EVIDENCE_BUNDLE_V2_SCHEMA_VERSION
            or self.directive_ref.artifact_schema_version != ANALYSIS_DIRECTIVE_V2_SCHEMA_VERSION
        ):
            raise ValueError("Analysis upstream artifact schema mismatch")

    def _validate_scope_and_outcome(self) -> None:
        bundle = self.evidence
        decision = self.sufficiency_decision
        comparisons = (
            (self.request_ref, bundle.request_ref, "request"),
            (self.plan_ref, bundle.plan_ref, "plan"),
            (self.scope_grant_ref, bundle.scope_grant_ref, "ScopeGrant"),
            (self.runtime_lineage_ref, bundle.runtime_lineage_ref, "runtime lineage"),
            (decision.request_ref, bundle.request_ref, "decision request"),
            (decision.plan_ref, bundle.plan_ref, "decision plan"),
            (decision.scope_grant_ref, bundle.scope_grant_ref, "decision ScopeGrant"),
            (
                decision.runtime_lineage_ref,
                bundle.runtime_lineage_ref,
                "decision runtime lineage",
            ),
            (bundle.directive_ref, self.directive_ref, "Bundle Directive"),
            (decision.directive_ref, self.directive_ref, "decision Directive"),
            (decision.bundle_ref, self.evidence_bundle_ref, "decision Bundle"),
        )
        for actual, expected, label in comparisons:
            if actual != expected:
                raise ValueError(f"Analysis {label} ref mismatch")
        if decision.requirement_coverage != bundle.requirement_coverage:
            raise ValueError("Sufficiency coverage must match the Evidence Bundle")
        if decision.requirements_hash != bundle.requirements_hash:
            raise ValueError("Sufficiency requirements must match the Evidence Bundle")
        if decision.outcome not in {"sufficient", "stop_with_limitations"}:
            raise ValueError(f"Evidence outcome {decision.outcome!r} cannot enter Analysis")
        expected_mode: AnalysisHandoffMode = (
            "full" if decision.outcome == "sufficient" else "limited"
        )
        if self.handoff_mode != expected_mode:
            raise ValueError("Analysis handoff mode must match Evidence outcome")
        if decision.assessed_at > self.handoff_at:
            raise ValueError("Analysis handoff cannot predate its sufficiency decision")
        if self.handoff_at >= self.scope_grant_ref.expires_at:
            raise ValueError("Analysis handoff requires an unexpired ScopeGrant")

    def _validate_semantic_closure(self) -> None:
        for spec in self.evidence.query_specs:
            spec.require_analysis_directive(self.directive)
        directive_metric_refs = {
            (item.metric_id, item.definition_version) for item in self.directive.metric_refs
        }
        query_metric_refs = {
            (item.metric_id, item.definition_version)
            for spec in self.evidence.query_specs
            for item in spec.metric_refs
        }
        if directive_metric_refs != query_metric_refs:
            raise ValueError("Analysis metric/version closure mismatch")
        directive_dimensions = {
            (item.dimension_id, item.definition_version) for item in self.directive.dimension_refs
        }
        directive_filters = set(self.directive.filter_policy_refs)
        query_dimensions = {
            (item.dimension_id, item.definition_version)
            for spec in self.evidence.query_specs
            for item in spec.dimension_refs
        }
        if query_dimensions != directive_dimensions:
            raise ValueError("Analysis dimension closure mismatch")
        for coverage in self.evidence.requirement_coverage:
            for source_ref in _coverage_source_query_refs(coverage):
                spec = next(
                    (item for item in self.evidence.query_specs if item.to_ref() == source_ref),
                    None,
                )
                if spec is None or coverage.data_quality_gate_ref != spec.data_quality_gate_ref:
                    raise ValueError("Analysis data quality gate closure mismatch")
            coverage_dimensions = {
                (item.dimension_id, item.definition_version)
                for item in coverage.required_dimension_refs
            }
            if coverage_dimensions != directive_dimensions:
                raise ValueError("Analysis dimension closure mismatch")
            if coverage.required_time_role_ref != self.directive.time_role_ref:
                raise ValueError("Analysis time-role closure mismatch")
            coverage_filters = set(coverage.required_filter_policy_refs)
            if not coverage_filters or not coverage_filters <= directive_filters:
                raise ValueError("Analysis filter-policy closure mismatch")
            if not coverage.required_fact_grain or not coverage.required_dedupe_key_refs:
                raise ValueError("Analysis grain/dedupe closure is incomplete")
            if not coverage.required_unit_code or not coverage.required_unit_semantics_status:
                raise ValueError("Analysis unit closure is incomplete")
        evidence_subjects = {
            subject for item in self.evidence.items for subject in item.candidate.subject_refs
        }
        if set(self.directive.subject_refs) != evidence_subjects:
            raise ValueError("Analysis subject closure mismatch")
        self._validate_resolved_semantic_definitions(directive_metric_refs)

    def _validate_resolved_semantic_definitions(
        self,
        directive_metric_refs: set[tuple[str, str]],
    ) -> None:
        metric_definitions: dict[tuple[str, str], MetricDefinitionV2] = {}
        dimension_definitions: dict[tuple[str, str], DimensionDefinitionV2] = {}
        time_role_definitions: dict[tuple[str, str], TimeRoleDefinitionV1] = {}
        for item in self.evidence.items:
            semantic = item.candidate.content.semantic_closure
            if not semantic.data_quality_gate.accepted_for_aggregation:
                raise ValueError("rejected data quality gate cannot enter Analysis")
            semantic.data_quality_gate.require_query_scope(
                data_profile_refs=semantic.data_profile_refs,
                fact_grain=semantic.query_spec.expected_fact_grain,
                dedupe_key_ids=tuple(
                    ref.logical_field_id for ref in semantic.query_spec.dedupe_key_refs
                ),
            )
            for definition in semantic.metric_definitions:
                _merge_semantic_definition(
                    metric_definitions,
                    (definition.metric_id, definition.definition_version),
                    definition,
                )
            for definition in semantic.dimension_definitions:
                _merge_semantic_definition(
                    dimension_definitions,
                    (definition.dimension_id, definition.definition_version),
                    definition,
                )
            definition = semantic.time_role_definition
            _merge_semantic_definition(
                time_role_definitions,
                (definition.time_role_id, definition.definition_version),
                definition,
            )
        if set(metric_definitions) != directive_metric_refs:
            raise ValueError("Analysis resolved metric definitions are incomplete")
        directive_dimensions = {
            (item.dimension_id, item.definition_version) for item in self.directive.dimension_refs
        }
        if set(dimension_definitions) != directive_dimensions:
            raise ValueError("Analysis resolved dimension definitions are incomplete")
        directive_time_role = (
            self.directive.time_role_ref.time_role_id,
            self.directive.time_role_ref.definition_version,
        )
        if set(time_role_definitions) != {directive_time_role}:
            raise ValueError("Analysis resolved time-role definition is incomplete")
        for definition in metric_definitions.values():
            self._require_metric_is_analysis_eligible(definition)
            self._require_explicit_limited_semantics(
                definition.availability,
                definition.limitation_codes,
                "metric",
            )
        for definition in dimension_definitions.values():
            if definition.availability in {"disabled", "pending_owner_confirmation"}:
                raise ValueError("disabled or unconfirmed dimension cannot enter Analysis")
            self._require_explicit_limited_semantics(
                definition.availability,
                definition.limitation_codes,
                "dimension",
            )
        for definition in time_role_definitions.values():
            if definition.availability in {"disabled", "pending_owner_confirmation"}:
                raise ValueError("disabled or unconfirmed time role cannot enter Analysis")
            self._require_explicit_limited_semantics(
                definition.availability,
                definition.limitation_codes,
                "time role",
            )

    def _require_metric_is_analysis_eligible(self, definition: MetricDefinitionV2) -> None:
        _require_metric_analysis_eligibility(
            definition,
            handoff_mode=self.handoff_mode,
            sufficiency_outcome=self.sufficiency_decision.outcome,
            upstream_limitations=_upstream_limitation_codes(
                self.evidence,
                self.sufficiency_decision,
            ),
            analysis_limitations=set(self.limitations),
        )

    def _require_explicit_limited_semantics(
        self,
        availability: str,
        limitation_codes: tuple[str, ...],
        label: str,
    ) -> None:
        if availability != "limited":
            return
        if self.handoff_mode != "limited" or not set(limitation_codes) <= set(self.limitations):
            raise ValueError(f"limited {label} requires an explicit preserved limitation")

    def _validate_limitations_and_conflicts(self) -> None:
        _assert_unique(self.limitations, "Analysis limitations")
        _assert_unique((item.conflict_id for item in self.conflicts), "Analysis conflict ids")
        upstream_limitations = _upstream_limitation_codes(
            self.evidence,
            self.sufficiency_decision,
        )
        if not upstream_limitations <= set(self.limitations):
            raise ValueError("Analysis input must preserve all upstream limitations")
        if self.handoff_mode == "limited" and not self.limitations:
            raise ValueError("limited Analysis handoff requires limitations")
        if self.handoff_mode == "full" and self.conflicts:
            raise ValueError("full Analysis handoff cannot carry unresolved conflicts")
        evidence_ids = {item.evidence_id for item in self.evidence.items}
        requirement_ids = {item.requirement_id for item in self.evidence.requirement_coverage}
        for conflict in self.conflicts:
            if conflict.requirement_id not in requirement_ids:
                raise ValueError("Analysis conflict requirement does not resolve")
            if not set(conflict.evidence_ids) <= evidence_ids:
                raise ValueError("Analysis conflict Evidence refs do not resolve")


class AnalysisInputV2(_AnalysisInputPayloadV2):
    """The sole sealed V2 ordinary-data input accepted by Analysis."""

    schema_version: Literal[ANALYSIS_INPUT_V2_SCHEMA_VERSION] = ANALYSIS_INPUT_V2_SCHEMA_VERSION
    content_hash: str = Field(pattern=r"^[0-9a-f]{64}$")

    @classmethod
    def create(cls, **values: object) -> "AnalysisInputV2":
        values.pop("schema_version", None)
        values.pop("content_hash", None)
        payload = _AnalysisInputPayloadV2.model_validate(values)
        return cls(**payload.model_dump(), content_hash=canonical_sha256(payload))

    @model_validator(mode="after")
    def _content_hash_is_valid(self) -> "AnalysisInputV2":
        payload = self.model_dump(
            mode="json",
            exclude={"schema_version", "content_hash"},
        )
        if self.content_hash != canonical_sha256(payload):
            raise ValueError("Analysis Input V2 content hash mismatch")
        return self

    @property
    def analysis_input_hash(self) -> str:
        return canonical_sha256(self)

    def to_ref(self) -> VersionedArtifactRefV1:
        return VersionedArtifactRefV1(
            artifact_id=self.analysis_input_id,
            artifact_schema_version=self.schema_version,
            revision=self.revision,
            artifact_hash=self.content_hash,
        )

    def evidence_data_as_of(self) -> datetime:
        """Resolve one exact watermark from the Evidence-bound result envelopes.

        Analysis must not substitute wall-clock time or infer freshness from an
        observation period.  Every admitted Evidence item already binds one
        envelope in the embedded Execution batch, so this method closes that
        existing lineage without adding another profile lookup path.
        """

        envelopes = {item.to_ref(): item for item in self.evidence.execution_batch.results}
        watermarks: set[datetime] = set()
        if not self.evidence.items:
            raise ValueError("Analysis data_as_of requires governed Evidence")
        for item in self.evidence.items:
            envelope = envelopes.get(item.candidate.envelope_ref)
            if envelope is None:
                raise ValueError("Analysis Evidence envelope does not resolve")
            freshness = envelope.freshness
            if freshness.status != "known" or freshness.data_as_of is None:
                raise ValueError("Analysis Evidence requires a known data_as_of")
            watermarks.add(freshness.data_as_of)
        if len(watermarks) != 1:
            raise ValueError("Analysis Evidence data_as_of values must be identical")
        return next(iter(watermarks))


def _coverage_source_query_refs(coverage: object) -> tuple[VersionedArtifactRefV1, ...]:
    if coverage.schema_version == "requirement-coverage.v2":
        return (coverage.source_query_ref,)
    if coverage.schema_version == "requirement-coverage.v3":
        return coverage.source_query_refs
    raise ValueError("unknown Analysis coverage schema")


def _upstream_limitation_codes(
    bundle: GovernedEvidenceBundleV2,
    decision: EvidenceSufficiencyDecisionV2,
) -> set[str]:
    codes = set(decision.reason_codes if decision.outcome == "stop_with_limitations" else ())
    for coverage in bundle.requirement_coverage:
        if coverage.status != "covered":
            codes.update(coverage.reason_codes)
    source_items = (
        bundle.original_items
        if bundle.schema_version == "governed-evidence-bundle.v3"
        else bundle.items
    )
    for item in source_items:
        codes.update(item.candidate.warning_codes)
        codes.update(item.candidate.limitation_codes)
        codes.update(item.admission_limitation_codes)
        codes.update(item.candidate.content.observation.limitation_codes)
    return codes


def _require_metric_analysis_eligibility(
    definition: MetricDefinitionV2,
    *,
    handoff_mode: AnalysisHandoffMode,
    sufficiency_outcome: str,
    upstream_limitations: set[str],
    analysis_limitations: set[str],
) -> None:
    """Fail closed except for the four owner-approved limited amount metrics."""

    if definition.availability in {"disabled", "pending_owner_confirmation"}:
        raise ValueError("disabled or unconfirmed metric cannot enter Analysis")
    if definition.unit_semantics_status != "UNCONFIRMED":
        return
    metric_limitations = set(definition.limitation_codes)
    if (
        definition.metric_id not in _LIMITED_UNCONFIRMED_AMOUNT_METRIC_IDS
        or definition.availability != "limited"
        or definition.formula is not None
        or handoff_mode != "limited"
        or sufficiency_outcome != "stop_with_limitations"
        or not metric_limitations
        or not metric_limitations <= upstream_limitations
        or not metric_limitations <= analysis_limitations
    ):
        raise ValueError(
            "UNCONFIRMED metric requires the owner-approved limited handoff "
            "with every semantic limitation preserved"
        )


def _assert_unique(values: object, label: str) -> None:
    materialized = tuple(values)  # type: ignore[arg-type]
    if len(materialized) != len(set(materialized)):
        raise ValueError(f"{label} must be unique")


def _merge_semantic_definition(
    definitions: dict[tuple[str, str], object],
    key: tuple[str, str],
    value: object,
) -> None:
    existing = definitions.get(key)
    if existing is not None and existing != value:
        raise ValueError("Analysis semantic definition versions conflict")
    definitions[key] = value


__all__ = [
    "ANALYSIS_INPUT_CONFLICT_V2_SCHEMA_VERSION",
    "ANALYSIS_INPUT_V2_SCHEMA_VERSION",
    "AnalysisInputConflictV2",
    "AnalysisInputV2",
]
