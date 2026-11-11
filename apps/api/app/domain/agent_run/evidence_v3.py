"""Multi-source Evidence containers retaining the existing V2 facts and citations."""

from __future__ import annotations

from calendar import monthrange
from datetime import date, datetime, timedelta
from collections.abc import Mapping
from typing import Annotated, Literal

from pydantic import Field, field_validator, model_validator

from app.domain.agent_run.evidence import CoverageStatus
from app.domain.agent_run.evidence_v2 import (
    BoundedEvidenceDeltaV2,
    EvidenceCandidateV2,
    EvidenceCandidateNormalizationRequest,
    EvidenceCitationCatalogV2,
    EvidenceSafeCitationV2,
    GovernedEvidenceItemV2,
    RequirementCoverageV2,
    Sha256,
    _assert_unique,
    _batch_ref,
    _content_matches_requirement,
    _require_citation_bijection,
    _require_coverage_query_spec_closure,
    _require_sufficiency_decision_shape,
)
from app.domain.agent_run.execution_loop_evidence import (
    ExecutionLoopEvidenceInputV1,
    LOOP_QUERY_SPEC_WINDOW_FIELDS_V1,
    require_same_loop_query_spec_v1,
)
from app.domain.agent_run.execution_result import PlanRef, RequestRef, ScopeGrantRef
from app.domain.agent_run.execution_result_v2 import (
    AnalyticsDataViewPayloadV1,
    ExecutionResultBatchV2,
    ToolResultEnvelopeV2,
)
from app.domain.agent_run.governed_analytics_query_spec import (
    GOVERNED_ANALYTICS_QUERY_SPEC_V2_SCHEMA_VERSION,
    GovernedAnalyticsQuerySpecV2,
)
from app.domain.agent_run.state import NextAction
from app.domain.agent_run.sufficiency import SufficiencyOutcomeV1
from app.domain.agent_run.versioned_refs import RuntimeLineageRefV1, VersionedArtifactRefV1
from app.domain.analytics.data_quality import SalesLogisticsDataQualityGateRefV1
from app.domain.analytics.sales_model import LogicalFieldRefV1
from app.domain.query_routing.analysis_directive_v2 import (
    AnalysisDirectiveRefV2,
    DimensionRefV2,
    FilterPolicyRefV2,
    TimeRoleRefV2,
)
from app.domain.query_routing.hashing import canonical_sha256
from app.domain.query_routing.query_envelope import ContractId, ContractModel, NonEmptyStr

GOVERNED_EVIDENCE_BUNDLE_V3_SCHEMA_VERSION = "governed-evidence-bundle.v3"
REQUIREMENT_COVERAGE_V3_SCHEMA_VERSION = "requirement-coverage.v3"
EVIDENCE_SUFFICIENCY_DECISION_V3_SCHEMA_VERSION = "evidence-sufficiency-decision.v3"
EVIDENCE_CITATION_CATALOG_V3_SCHEMA_VERSION = "evidence-citation-catalog.v3"


class EvidenceFactSelectionV1(ContractModel):
    requirement_id: ContractId
    semantic_slot_hash: Sha256
    selected_evidence_id: ContractId
    alias_evidence_ids: tuple[ContractId, ...] = ()

    @model_validator(mode="after")
    def _selection_is_unique(self):
        _assert_unique((self.selected_evidence_id, *self.alias_evidence_ids), "fact selection ids")
        return self


class RequirementCoverageV3(ContractModel):
    schema_version: Literal[REQUIREMENT_COVERAGE_V3_SCHEMA_VERSION] = (
        REQUIREMENT_COVERAGE_V3_SCHEMA_VERSION
    )
    coverage_id: ContractId
    requirement_id: ContractId
    source_query_refs: tuple[VersionedArtifactRefV1, ...] = Field(min_length=1, max_length=64)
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

    def v2_shape(self) -> RequirementCoverageV2:
        """Reuse the original coverage validator without adapting any source artifact."""
        values = self.model_dump(exclude={"schema_version", "source_query_refs"})
        return RequirementCoverageV2(**values, source_query_ref=self.source_query_refs[0])

    @model_validator(mode="after")
    def _shape_is_closed(self):
        _assert_unique(self.source_query_refs, "coverage source query refs")
        if any(
            ref.artifact_schema_version != GOVERNED_ANALYTICS_QUERY_SPEC_V2_SCHEMA_VERSION
            for ref in self.source_query_refs
        ):
            raise ValueError("V3 coverage requires exact QuerySpecV2 sources")
        self.v2_shape()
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


def _month_starts(start: date, end_exclusive: date) -> tuple[date, ...]:
    if (
        type(start) is not date
        or type(end_exclusive) is not date
        or start.day != 1
        or end_exclusive.day != 1
    ):
        raise ValueError("Evidence V3 requires natural-month date windows")
    months = []
    while start < end_exclusive:
        months.append(start)
        start = date(start.year + (start.month == 12), start.month % 12 + 1, 1)
    return tuple(months)


def semantic_fact_slot_hash_v3(item: GovernedEvidenceItemV2) -> str:
    candidate = item.candidate
    observation = candidate.content.observation
    semantic = observation.model_dump(
        mode="json",
        exclude={
            "observation_id",
            "value_decimal",
            "null_state",
            "source_query_ref",
            "source_provenance_refs",
            "limitation_codes",
        },
    )
    spec = candidate.content.semantic_closure.query_spec
    source_semantics = spec.model_dump(mode="json", exclude=LOOP_QUERY_SPEC_WINDOW_FIELDS_V1)
    return canonical_sha256(
        {
            "requirement_id": candidate.requirement_id,
            "observation_semantics": semantic,
            "source_semantics": source_semantics,
            "runtime_lineage": candidate.runtime_lineage_ref.model_dump(mode="json"),
        }
    )


def select_original_facts_v3(
    original_items: tuple[GovernedEvidenceItemV2, ...],
    *,
    envelopes: tuple[ToolResultEnvelopeV2, ...],
    root_query_spec: GovernedAnalyticsQuerySpecV2,
) -> tuple[EvidenceFactSelectionV1, ...]:
    """First actual source wins only after every equal-slot source was compared."""
    envelope_by_ref = {canonical_sha256(envelope.to_ref()): envelope for envelope in envelopes}
    groups: dict[str, list[GovernedEvidenceItemV2]] = {}
    for item in original_items:
        key = semantic_fact_slot_hash_v3(item)
        group = groups.setdefault(key, [])
        envelope = envelope_by_ref.get(canonical_sha256(item.candidate.envelope_ref))
        if envelope is None:
            raise ValueError("fact selection envelope does not resolve")
        if group:
            first = group[0]
            prior = first.candidate.content.observation
            observation = item.candidate.content.observation
            first_envelope = envelope_by_ref[canonical_sha256(first.candidate.envelope_ref)]
            if (
                prior.value_decimal != observation.value_decimal
                or prior.null_state != observation.null_state
                or first_envelope.freshness != envelope.freshness
            ):
                raise ValueError("same-slot Evidence value, null state or freshness conflict")
        group.append(item)
    metric_order = {
        metric.metric_id: index for index, metric in enumerate(root_query_spec.metric_refs)
    }
    ordered = sorted(
        groups.items(),
        key=lambda entry: (
            metric_order[entry[1][0].candidate.content.observation.metric_id],
            entry[1][0].candidate.content.observation.period_start,
            entry[1][0].candidate.content.observation.period_end,
        ),
    )
    return tuple(
        EvidenceFactSelectionV1(
            requirement_id=group[0].candidate.requirement_id,
            semantic_slot_hash=key,
            selected_evidence_id=group[0].evidence_id,
            alias_evidence_ids=tuple(item.evidence_id for item in group[1:]),
        )
        for key, group in ordered
    )


def build_root_requirement_coverage_v3(
    *,
    coverage_id: str,
    root_query_spec: GovernedAnalyticsQuerySpecV2,
    query_specs: tuple[GovernedAnalyticsQuerySpecV2, ...],
    original_items: tuple[GovernedEvidenceItemV2, ...],
    fact_selections: tuple[EvidenceFactSelectionV1, ...],
    metric_id: str,
) -> RequirementCoverageV3:
    source_items = tuple(
        item for item in original_items if item.candidate.content.observation.metric_id == metric_id
    )
    if not source_items:
        raise ValueError("root coverage requires original metric Evidence")
    first = source_items[0].candidate
    observation = first.content.observation
    months = _month_starts(root_query_spec.period_start, root_query_spec.period_end_exclusive)
    prototype = RequirementCoverageV2.from_candidate(
        candidate=first,
        coverage_id=coverage_id,
        required_period_start=months[0],
        required_period_end=root_query_spec.period_end_exclusive - timedelta(days=1),
        required_timezone=observation.timezone,
        required_distinct_items=len(months),
        status="missing",
        reason_codes=("ROOT_MONTHS_MISSING",),
    )
    by_id = {item.evidence_id: item for item in source_items}
    qualified, limited, matching = [], [], []
    for selection in fact_selections:
        if selection.requirement_id != first.requirement_id:
            continue
        selected = by_id[selection.selected_evidence_id]
        if selected.candidate.content.observation.null_state != "present":
            raise ValueError("non-present source facts cannot qualify root coverage")
        if not _content_matches_requirement(selected.candidate.content, prototype):
            raise ValueError("selected Evidence violates root requirement semantics")
        matching.append(selected.evidence_id)
        group = (
            by_id[item_id]
            for item_id in (selection.selected_evidence_id, *selection.alias_evidence_ids)
        )
        is_limited = any(
            item.admission_limitation_codes or item.candidate.content.observation.limitation_codes
            for item in group
        )
        (limited if is_limited else qualified).append(selected.evidence_id)
    status = (
        "limited"
        if limited
        else (
            "covered"
            if len(qualified) == len(months)
            else "insufficient"
            if qualified
            else "missing"
        )
    )
    reason = {
        "limited": "SOURCE_FACT_LIMITATIONS",
        "covered": "ROOT_MONTHS_COVERED",
        "insufficient": "ROOT_MONTHS_INCOMPLETE",
        "missing": "ROOT_MONTHS_MISSING",
    }[status]
    values = prototype.model_dump(exclude={"schema_version", "source_query_ref"})
    values.update(
        status=status,
        matching_item_ids=tuple(matching),
        qualified_item_ids=tuple(qualified),
        limited_item_ids=tuple(limited),
        reason_codes=(reason,),
    )
    return RequirementCoverageV3(
        **values,
        source_query_refs=tuple(
            spec.to_ref() for spec in query_specs if metric_id in spec.metric_ids
        ),
    )


class GovernedEvidenceBundleV3(ContractModel):
    schema_version: Literal[GOVERNED_EVIDENCE_BUNDLE_V3_SCHEMA_VERSION] = (
        GOVERNED_EVIDENCE_BUNDLE_V3_SCHEMA_VERSION
    )
    bundle_id: ContractId
    revision: int = Field(default=1, ge=1)
    parent_bundle_ref: VersionedArtifactRefV1 | None = None
    source_manifest_ref: VersionedArtifactRefV1
    source_manifest: ExecutionLoopEvidenceInputV1
    root_query_spec: GovernedAnalyticsQuerySpecV2
    execution_batches: tuple[ExecutionResultBatchV2, ...] = Field(min_length=1, max_length=64)
    execution_envelope_hashes: tuple[Sha256, ...] = Field(min_length=1, max_length=64)
    request_ref: RequestRef
    plan_ref: PlanRef
    scope_grant_ref: ScopeGrantRef
    runtime_lineage_ref: RuntimeLineageRefV1
    directive_ref: AnalysisDirectiveRefV2
    query_specs: tuple[GovernedAnalyticsQuerySpecV2, ...] = Field(min_length=1, max_length=64)
    original_items: tuple[GovernedEvidenceItemV2, ...]
    items: tuple[GovernedEvidenceItemV2, ...]
    fact_selections: tuple[EvidenceFactSelectionV1, ...]
    requirement_coverage: tuple[RequirementCoverageV3, ...] = Field(min_length=1)
    built_at: datetime

    @field_validator("built_at")
    @classmethod
    def _time_is_aware(cls, value):
        if value.utcoffset() is None:
            raise ValueError("Evidence bundle timestamp must be timezone-aware")
        return value

    @model_validator(mode="after")
    def _bundle_is_closed(self):
        manifest = ExecutionLoopEvidenceInputV1.model_validate(self.source_manifest.model_dump())
        root = GovernedAnalyticsQuerySpecV2.model_validate(self.root_query_spec.model_dump())
        if self.source_manifest_ref != manifest.to_ref():
            raise ValueError("Evidence V3 manifest ref mismatch")
        if root.to_ref() != manifest.root_query_spec_ref:
            raise ValueError("Evidence root QuerySpec must match the original manifest reference")
        if (self.revision == 1) != (self.parent_bundle_ref is None):
            raise ValueError("only Evidence Bundle revision 1 may omit its parent")
        if self.parent_bundle_ref is not None and (
            self.parent_bundle_ref.artifact_id != self.bundle_id
            or self.parent_bundle_ref.artifact_schema_version != self.schema_version
            or self.parent_bundle_ref.revision != self.revision - 1
        ):
            raise ValueError("Evidence parent must be the immediately previous V3 revision")
        for name in (
            "request_ref",
            "plan_ref",
            "scope_grant_ref",
            "runtime_lineage_ref",
            "directive_ref",
        ):
            if canonical_sha256(getattr(self, name)) != canonical_sha256(getattr(manifest, name)):
                raise ValueError("Evidence V3 root refs must match source manifest")
        if (
            root.analysis_directive_ref != self.directive_ref
            or root.scope_grant_ref != self.scope_grant_ref
            or root.data_profile_refs != self.runtime_lineage_ref.runtime_data_profile_refs
        ):
            raise ValueError("Evidence root QuerySpec scope mismatch")
        if tuple(_batch_ref(batch) for batch in self.execution_batches) != tuple(
            child.batch_ref for child in manifest.child_bindings
        ):
            raise ValueError("Evidence V3 batches must exactly preserve manifest order")
        expected_spec_refs = tuple(
            node.query_spec_ref for child in manifest.child_bindings for node in child.node_bindings
        )
        if tuple(spec.to_ref() for spec in self.query_specs) != expected_spec_refs:
            raise ValueError("Evidence V3 QuerySpecs must exactly preserve manifest node order")
        _assert_unique((spec.spec_id for spec in self.query_specs), "QuerySpec ids")
        envelopes = tuple(
            envelope for batch in self.execution_batches for envelope in batch.results
        )
        if self.execution_envelope_hashes != tuple(
            envelope.envelope_hash for envelope in envelopes
        ):
            raise ValueError("Evidence V3 envelope hashes must preserve every original source")
        _assert_unique(self.execution_envelope_hashes, "execution envelope hashes")
        _assert_unique((item.evidence_id for item in self.original_items), "original Evidence ids")
        _assert_unique(
            (item.candidate.candidate_id for item in self.original_items), "original candidate ids"
        )
        _assert_unique(
            (item.candidate.canonical_identity for item in self.original_items),
            "original canonical identities",
        )
        _assert_unique(
            (coverage.requirement_id for coverage in self.requirement_coverage),
            "coverage requirement ids",
        )
        specs = iter(self.query_specs)
        original_index = 0
        watermarks = set()
        provenance_identity = None
        for batch, child in zip(self.execution_batches, manifest.child_bindings):
            ExecutionResultBatchV2.model_validate(batch.model_dump())
            if (
                batch.status != "completed"
                or batch.plan_ref != child.plan_ref
                or batch.request_ref != self.request_ref
                or batch.scope_grant_ref != self.scope_grant_ref
                or batch.runtime_lineage_ref != self.runtime_lineage_ref
                or self.built_at < batch.completed_at
                or self.built_at >= self.scope_grant_ref.expires_at
                or tuple(result.node_ref.node_id for result in batch.results)
                != tuple(node.node_id for node in child.node_bindings)
            ):
                raise ValueError(
                    "Evidence V3 requires every original child batch and node to succeed"
                )
            for envelope in batch.results:
                spec = next(specs)
                require_same_loop_query_spec_v1(root, spec)
                payload = envelope.payload
                if (
                    envelope.status != "ok"
                    or not isinstance(payload, AnalyticsDataViewPayloadV1)
                    or envelope.freshness.status != "known"
                    or envelope.freshness.data_as_of is None
                ):
                    raise ValueError(
                        "Evidence V3 requires successful sources with known watermarks"
                    )
                watermarks.add(envelope.freshness.data_as_of)
                source_identity = tuple(
                    canonical_sha256(
                        provenance.model_dump(
                            mode="json",
                            exclude={"retrieved_at"},
                        )
                    )
                    for provenance in envelope.provenance
                )
                if provenance_identity is None:
                    provenance_identity = source_identity
                if source_identity != provenance_identity:
                    raise ValueError("Evidence V3 original source provenance semantics conflict")
                payload.require_resolved_query_spec(spec)
                members = self.original_items[
                    original_index : original_index + len(payload.observations)
                ]
                if len(members) != len(payload.observations):
                    raise ValueError("Evidence V3 omitted original observations")
                expected_members = EvidenceCandidateV2.normalize_many_from_execution(
                    batch=batch,
                    envelope=envelope,
                    query_spec=spec,
                    requests=tuple(
                        EvidenceCandidateNormalizationRequest(
                            observation_id=observation.observation_id,
                            requirement_id=f"metric:{observation.metric_id}",
                            candidate_id=item.candidate.candidate_id,
                        )
                        for observation, item in zip(payload.observations, members)
                    ),
                )
                original_index += len(members)
                for observation, item, expected in zip(
                    payload.observations, members, expected_members
                ):
                    if item.candidate != expected:
                        raise ValueError(
                            "Evidence V3 original Items must exactly preserve normalization and order"
                        )
                    if (
                        observation.observation_kind != "source_fact"
                        or observation.report_window is not None
                        or observation.period_start.day != 1
                        or observation.period_end
                        != date(
                            observation.period_start.year,
                            observation.period_start.month,
                            monthrange(
                                observation.period_start.year, observation.period_start.month
                            )[1],
                        )
                        or len(observation.dimension_coordinates) != 1
                        or observation.dimension_coordinates[0].coordinate_value
                        != f"{observation.period_start:%Y-%m}"
                        or not spec.period_start
                        <= observation.period_start
                        <= observation.period_end
                        < spec.period_end_exclusive
                    ):
                        raise ValueError("Evidence V3 requires original natural-month source facts")
        if original_index != len(self.original_items) or len(watermarks) != 1:
            raise ValueError("Evidence V3 original membership or source watermark conflict")
        expected_selections = select_original_facts_v3(
            self.original_items, envelopes=envelopes, root_query_spec=root
        )
        if self.fact_selections != expected_selections:
            raise ValueError(
                "Evidence V3 fact selections must preserve first actual source and all aliases"
            )
        by_id = {item.evidence_id: item for item in self.original_items}
        if self.items != tuple(
            by_id[selection.selected_evidence_id] for selection in expected_selections
        ):
            raise ValueError("Evidence V3 items must be the selected original objects")
        if tuple(coverage.metric_id for coverage in self.requirement_coverage) != tuple(
            metric.metric_id for metric in root.metric_refs
        ):
            raise ValueError("Evidence V3 coverage must preserve every root metric requirement")
        for coverage in self.requirement_coverage:
            expected = build_root_requirement_coverage_v3(
                coverage_id=coverage.coverage_id,
                root_query_spec=root,
                query_specs=self.query_specs,
                original_items=self.original_items,
                fact_selections=expected_selections,
                metric_id=coverage.metric_id,
            )
            omitted = {"reason_codes"}
            if coverage.model_dump(exclude=omitted) != expected.model_dump(exclude=omitted):
                raise ValueError(
                    "Evidence V3 coverage must derive from complete root months and selected facts"
                )
            if not set(expected.reason_codes) <= set(coverage.reason_codes):
                raise ValueError("Evidence V3 coverage lost its required reasons")
            first = next(
                item
                for item in self.original_items
                if item.candidate.content.observation.metric_id == coverage.metric_id
            )
            definition = next(
                definition
                for definition in first.candidate.content.semantic_closure.metric_definitions
                if definition.metric_id == coverage.metric_id
            )
            for spec in self.query_specs:
                _require_coverage_query_spec_closure(coverage, spec, definition)
        return self

    @property
    def upstream_limitation_codes(self) -> tuple[str, ...]:
        return tuple(
            dict.fromkeys(
                code
                for item in self.original_items
                for code in (
                    *item.candidate.warning_codes,
                    *item.candidate.limitation_codes,
                    *item.admission_limitation_codes,
                    *item.candidate.content.observation.limitation_codes,
                )
            )
        )

    @property
    def requirements_hash(self) -> str:
        return canonical_sha256(
            tuple(
                sorted(
                    (coverage.requirement_id, coverage.requirement_hash)
                    for coverage in self.requirement_coverage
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


class EvidenceSufficiencyDecisionV3(ContractModel):
    schema_version: Literal[EVIDENCE_SUFFICIENCY_DECISION_V3_SCHEMA_VERSION] = (
        EVIDENCE_SUFFICIENCY_DECISION_V3_SCHEMA_VERSION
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
    requirement_coverage: tuple[RequirementCoverageV3, ...] = Field(min_length=1)
    unresolved_requirement_ids: tuple[ContractId, ...] = ()
    reason_codes: tuple[NonEmptyStr, ...] = Field(min_length=1)
    next_action: NextAction
    bounded_delta: BoundedEvidenceDeltaV2 | None = None
    assessed_at: datetime

    @classmethod
    def from_bundle(
        cls,
        *,
        decision_id,
        bundle,
        outcome,
        unresolved_requirement_ids,
        reason_codes,
        next_action,
        assessed_at,
    ):
        GovernedEvidenceBundleV3.model_validate(bundle.model_dump())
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
            reason_codes=tuple(dict.fromkeys((*reason_codes, *bundle.upstream_limitation_codes))),
            next_action=next_action,
            assessed_at=assessed_at,
        )

    @model_validator(mode="after")
    def _decision_is_closed(self):
        if (
            self.bundle_ref.artifact_schema_version != GOVERNED_EVIDENCE_BUNDLE_V3_SCHEMA_VERSION
            or self.bundle_ref.artifact_hash != self.bundle_hash
        ):
            raise ValueError("sufficiency decision must bind the exact V3 Bundle")
        if self.assessed_at.utcoffset() is None:
            raise ValueError("sufficiency decision timestamp must be timezone-aware")
        if self.bounded_delta is not None or self.outcome == "delta_required":
            raise ValueError("dynamic multi-source Evidence Delta is unavailable")
        if self.outcome in {"sufficient", "stop_with_limitations"} and any(
            coverage.status not in {"covered", "limited"}
            or len(coverage.matching_item_ids) < coverage.required_distinct_items
            for coverage in self.requirement_coverage
        ):
            raise ValueError(
                "Analysis requires complete original root months even with limitations"
            )
        _require_sufficiency_decision_shape(self)
        return self

    @property
    def decision_hash(self) -> str:
        return canonical_sha256(self)


class _EvidenceCitationCatalogPayloadV3(ContractModel):
    catalog_id: ContractId
    revision: int = Field(default=1, ge=1)
    bundle_ref: VersionedArtifactRefV1
    bundle: GovernedEvidenceBundleV3
    citations: tuple[EvidenceSafeCitationV2, ...]

    @model_validator(mode="after")
    def _catalog_is_closed(self):
        GovernedEvidenceBundleV3.model_validate(self.bundle.model_dump())
        if self.bundle_ref != self.bundle.to_ref():
            raise ValueError("Citation Catalog Bundle ref must match the embedded V3 Bundle")
        _require_citation_bijection(self.bundle.items, self.citations)
        return self


class EvidenceCitationCatalogV3(_EvidenceCitationCatalogPayloadV3):
    schema_version: Literal[EVIDENCE_CITATION_CATALOG_V3_SCHEMA_VERSION] = (
        EVIDENCE_CITATION_CATALOG_V3_SCHEMA_VERSION
    )
    content_hash: Sha256

    @classmethod
    def create(cls, **values):
        values.pop("schema_version", None)
        values.pop("content_hash", None)
        payload = _EvidenceCitationCatalogPayloadV3.model_validate(values)
        return cls(**values, content_hash=canonical_sha256(payload))

    @model_validator(mode="after")
    def _hash_is_closed(self):
        payload = _EvidenceCitationCatalogPayloadV3.model_validate(
            self.model_dump(exclude={"schema_version", "content_hash"})
        )
        if self.content_hash != canonical_sha256(payload):
            raise ValueError("Evidence Citation Catalog V3 content hash mismatch")
        return self

    def to_ref(self) -> VersionedArtifactRefV1:
        return VersionedArtifactRefV1(
            artifact_id=self.catalog_id,
            artifact_schema_version=self.schema_version,
            revision=self.revision,
            artifact_hash=self.content_hash,
        )


CitationCatalog = Annotated[
    EvidenceCitationCatalogV2 | EvidenceCitationCatalogV3,
    Field(discriminator="schema_version"),
]


def revalidate_citation_catalog(value) -> EvidenceCitationCatalogV2 | EvidenceCitationCatalogV3:
    if isinstance(value, (EvidenceCitationCatalogV2, EvidenceCitationCatalogV3)):
        value = value.model_dump()
    if not isinstance(value, Mapping):
        raise ValueError("Citation Catalog requires a versioned V2 or V3 contract")
    schema = value.get("schema_version")
    if schema == "evidence-citation-catalog.v2":
        return EvidenceCitationCatalogV2.model_validate(value)
    if schema == EVIDENCE_CITATION_CATALOG_V3_SCHEMA_VERSION:
        return EvidenceCitationCatalogV3.model_validate(value)
    raise ValueError("unsupported Citation Catalog schema")
