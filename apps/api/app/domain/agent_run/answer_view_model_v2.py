"""Answer View Model v2 for the Delivery -> Frontend boundary.

The V2 view reuses V1 non-numeric presentation objects and adds precision-safe
Decimal metric, table, and chart projections. Construction is closed against
one exact DeliveryPlanV2 and its content inventory; the view may format and
arrange already-bound content but cannot introduce identifiers, citations,
facts or numerical lineage outside that plan.
"""

from __future__ import annotations

from collections.abc import Iterable
from datetime import datetime
from decimal import ROUND_HALF_UP, Decimal
from typing import Annotated, Literal, TypeAlias

from pydantic import (
    Field,
    StrictBool,
    StrictInt,
    field_validator,
    model_serializer,
    model_validator,
)

from app.domain.agent_run.analysis_output import AnalysisLimitationV1, DataValueType
from app.domain.agent_run.analysis_output_v2 import (
    AnalysisOutputEnvelopeV2,
    P0_MONTHLY_SALES_TITLE_KEY,
    VerifiedDataViewV2,
    canonical_p0_sales_column_label_key,
    is_p0_monthly_sales_view,
)
from app.domain.agent_run.answer_view_model import (
    ActionsBlockV1,
    ArtifactBlockV1,
    ArtifactDescriptorV1,
    ChartBlockV1,
    ChartSeriesV1,
    CitationsBlockV1,
    DataTableBlockV1,
    DataTableCellV1,
    DataTableColumnV1,
    DataTableRowV1,
    DeliveryCapabilityV1,
    KeyFindingsBlockV1,
    LimitationsBlockV1,
    MetricItemV1,
    MetricGridBlockV1,
    RefusalBlockV1,
    SummaryBlockV1,
)
from app.domain.agent_run.claims import VerifiedClaimV2
from app.domain.agent_run.claims_v3 import (
    CalculationLineageV3,
    VerifiedAnalysisSnapshotV3,
)
from app.domain.agent_run.delivery_v2 import (
    DELIVERY_PLAN_V2,
    DeliveryContentInventoryV2,
    DeliveryPlanRefV2,
    DeliveryPlanV2,
)
from app.domain.agent_run.evidence_v3 import CitationCatalog, revalidate_citation_catalog
from app.domain.agent_run.evidence_v2 import (
    EvidenceSafeCitationV2,
)
from app.domain.agent_run.versioned_refs import VersionedArtifactRefV1
from app.domain.query_routing.hashing import canonical_sha256
from app.domain.query_routing.query_envelope import ContractId, ContractModel, NonEmptyStr

ANSWER_VIEW_MODEL_V2 = "answer-view-model.v2"
REPORT_INLINE_SUMMARY_V1 = "report-inline-summary.v1"
GovernedPresentationValueV2: TypeAlias = str | StrictInt | Decimal | StrictBool | None
_CONTROLLED_NARRATIVE_TEMPLATES = frozenset(
    {
        "已按批准口径生成分析结果。",
        "图表数据与可访问表格一致。",
        "无法基于当前受控证据生成结果。",
    }
)

__all__ = [
    "ANSWER_VIEW_MODEL_V2",
    "AnswerBlockV2",
    "AnswerViewModelV2",
    "AnswerViewRefV2",
    "ChartBlockV2",
    "ChartSeriesV2",
    "DataTableBlockV2",
    "DataTableCellV2",
    "DataTableRowV2",
    "MetricGridBlockV2",
    "MetricItemV2",
    "REPORT_INLINE_SUMMARY_V1",
    "ReportInlineKpiV1",
    "ReportInlineSummaryV1",
]


class AnswerViewRefV2(VersionedArtifactRefV1):
    artifact_schema_version: Literal[ANSWER_VIEW_MODEL_V2]


class MetricItemV2(MetricItemV1):
    value_type: DataValueType
    value: GovernedPresentationValueV2

    @model_validator(mode="before")
    @classmethod
    def _parse_exact_value(cls, values: object) -> object:
        if isinstance(values, dict):
            return _parse_governed_value(values)
        return values

    @model_validator(mode="after")
    def _metric_value_is_exact(self) -> "MetricItemV2":
        _validate_governed_value(self.value, self.value_type)
        return self


class DataTableCellV2(DataTableCellV1):
    value_type: DataValueType
    value: GovernedPresentationValueV2 = None

    @model_validator(mode="before")
    @classmethod
    def _parse_exact_value(cls, values: object) -> object:
        if isinstance(values, dict):
            return _parse_governed_value(values)
        return values

    @model_validator(mode="after")
    def _cell_value_is_exact(self) -> "DataTableCellV2":
        _validate_governed_value(self.value, self.value_type)
        return self


class DataTableRowV2(DataTableRowV1):
    cells: tuple[DataTableCellV2, ...] = Field(min_length=1, max_length=256)


class ChartSeriesV2(ChartSeriesV1):
    value_type: DataValueType
    values: tuple[GovernedPresentationValueV2, ...]

    @model_validator(mode="before")
    @classmethod
    def _parse_exact_values(cls, values: object) -> object:
        if not isinstance(values, dict):
            return values
        parsed = tuple(
            _coerce_governed_value(item, values.get("value_type"))
            for item in values.get("values", ())
        )
        return {**values, "values": parsed}

    @model_validator(mode="after")
    def _series_values_are_exact(self) -> "ChartSeriesV2":
        for value in self.values:
            _validate_governed_value(value, self.value_type)
        return self


class MetricGridBlockV2(MetricGridBlockV1):
    items: tuple[MetricItemV2, ...] = Field(min_length=1, max_length=64)


class DataTableBlockV2(DataTableBlockV1):
    columns: tuple[DataTableColumnV1, ...] = Field(min_length=1, max_length=256)
    rows: tuple[DataTableRowV2, ...] = Field(default_factory=tuple, max_length=200)


class ChartBlockV2(ChartBlockV1):
    series: tuple[ChartSeriesV2, ...] = Field(min_length=1, max_length=64)


AnswerBlockV2 = Annotated[
    SummaryBlockV1
    | KeyFindingsBlockV1
    | MetricGridBlockV2
    | DataTableBlockV2
    | ChartBlockV2
    | LimitationsBlockV1
    | CitationsBlockV1
    | ArtifactBlockV1
    | ActionsBlockV1
    | RefusalBlockV1,
    Field(discriminator="kind"),
]


class ReportInlineKpiV1(ContractModel):
    metric_id: ContractId
    label: NonEmptyStr
    raw_decimal_string: str | None = None
    display_value: NonEmptyStr
    unit: str | None = None
    comparison_value: str | None = None
    comparison_rate: str | None = None
    status: Literal["ready", "limited"] = "ready"


class ReportInlineSummaryV1(ContractModel):
    """Snapshot-bound report summary rendered before the ordinary block flow."""

    schema_version: Literal[REPORT_INLINE_SUMMARY_V1] = REPORT_INLINE_SUMMARY_V1
    snapshot_ref: VersionedArtifactRefV1
    report_family: Literal["sales_standard_v1", "logistics_standard_v1", "ad_hoc"]
    period_label: NonEmptyStr
    quality: Literal["complete", "limited"]
    kpis: tuple[ReportInlineKpiV1, ...] = Field(min_length=1, max_length=32)
    limitations: tuple[AnalysisLimitationV1, ...] = Field(default_factory=tuple, max_length=64)

    @model_validator(mode="after")
    def _is_one_v4_snapshot_projection(self) -> "ReportInlineSummaryV1":
        if self.snapshot_ref.artifact_schema_version != "report-snapshot.v4":
            raise ValueError("inline report summary requires report-snapshot.v4")
        _assert_unique((item.metric_id for item in self.kpis), "inline report KPI IDs")
        _assert_unique((item.limitation_id for item in self.limitations), "inline limitation IDs")
        return self


class _AnswerViewModelPayloadV2(ContractModel):
    view_model_id: ContractId
    revision: int = Field(default=1, ge=1)
    delivery_plan_ref: DeliveryPlanRefV2
    request_id: ContractId
    trace_id: ContractId
    status: Literal["ready", "partial", "refused", "failed"]
    locale: NonEmptyStr
    timezone: NonEmptyStr
    data_as_of: datetime | None = None
    blocks: tuple[AnswerBlockV2, ...] = Field(min_length=1, max_length=32)
    citations: tuple[EvidenceSafeCitationV2, ...] = Field(default_factory=tuple, max_length=2_048)
    artifacts: tuple[ArtifactDescriptorV1, ...] = Field(default_factory=tuple, max_length=32)
    report_summary: ReportInlineSummaryV1 | None = None
    capabilities: tuple[DeliveryCapabilityV1, ...] = Field(default_factory=tuple, max_length=32)
    reason_codes: tuple[NonEmptyStr, ...] = Field(min_length=1, max_length=64)
    created_at: datetime

    @model_serializer(mode="wrap")
    def _serialize_pre_summary_shape(self, handler):
        payload = handler(self)
        # Preserve old frozen payloads while retaining current explicit-null hashes.
        if self.report_summary is None and "report_summary" not in self.model_fields_set:
            payload.pop("report_summary", None)
        return payload

    @field_validator("data_as_of", "created_at")
    @classmethod
    def _timestamps_are_aware(cls, value: datetime | None) -> datetime | None:
        if value is not None and (value.tzinfo is None or value.utcoffset() is None):
            raise ValueError("Answer View timestamps must be timezone-aware")
        return value

    @model_validator(mode="after")
    def _v1_view_semantics_and_v2_plan_ref_are_closed(self) -> "_AnswerViewModelPayloadV2":
        if self.delivery_plan_ref.artifact_schema_version != DELIVERY_PLAN_V2:
            raise ValueError("Answer View requires delivery-plan.v2")
        if self.request_id != self.trace_id:
            raise ValueError("request_id must equal trace_id during compatibility rollout")
        _assert_unique((item.block_id for item in self.blocks), "answer block IDs")
        orders = tuple(item.order for item in self.blocks)
        _assert_unique(orders, "answer block order values")
        if orders != tuple(sorted(orders)):
            raise ValueError("answer blocks must be sorted by order")
        _assert_unique((item.citation_id for item in self.citations), "Citation IDs")
        _assert_unique((item.evidence_id for item in self.citations), "Citation Evidence IDs")
        _assert_unique((item.artifact_id for item in self.artifacts), "Artifact IDs")
        _assert_unique((item.capability_id for item in self.capabilities), "capability IDs")
        _assert_unique(self.reason_codes, "Answer View reason codes")
        if self.report_summary is not None:
            report_ref = self.report_summary.snapshot_ref
            matching_artifacts = tuple(
                item for item in self.artifacts if item.artifact_id == report_ref.artifact_id
            )
            if len(matching_artifacts) != 1:
                raise ValueError("inline report summary requires its declared Artifact")
            artifact = matching_artifacts[0]
            if (
                artifact.version != report_ref.artifact_schema_version
                or artifact.snapshot_ref.revision != report_ref.revision
                or artifact.snapshot_ref.artifact_hash != report_ref.artifact_hash
            ):
                raise ValueError("inline report summary Artifact lineage mismatch")
        citation_ids = {item.citation_id for item in self.citations}
        evidence_by_citation = {item.citation_id: item.evidence_id for item in self.citations}
        for block in self.blocks:
            if not set(block.citation_ids) <= citation_ids:
                raise ValueError("answer block references undeclared Citation")
            if not {evidence_by_citation[item] for item in block.citation_ids} <= set(
                block.binding.evidence_ids
            ):
                raise ValueError("answer block Citation is outside its Evidence binding")
            if isinstance(block, KeyFindingsBlockV1):
                for finding in block.items:
                    if finding.claim_id not in block.binding.claim_ids:
                        raise ValueError("finding Claim is outside its block binding")
                    if not set(finding.citation_ids) <= citation_ids:
                        raise ValueError("finding references undeclared Citation")
                    resolved = {
                        evidence_by_citation[citation_id] for citation_id in finding.citation_ids
                    }
                    if resolved != set(finding.evidence_ids):
                        raise ValueError(
                            "finding Citations must resolve exactly to its Evidence IDs"
                        )
                    if not resolved <= set(block.binding.evidence_ids):
                        raise ValueError("finding Evidence is outside its block binding")
        refusal_blocks = sum(item.kind == "refusal" for item in self.blocks)
        if self.status == "refused" and refusal_blocks != 1:
            raise ValueError("refused Answer View requires exactly one refusal block")
        if self.status != "refused" and refusal_blocks:
            raise ValueError("only refused Answer View may carry a refusal block")
        return self


class AnswerViewModelV2(_AnswerViewModelPayloadV2):
    schema_version: Literal[ANSWER_VIEW_MODEL_V2] = ANSWER_VIEW_MODEL_V2
    content_hash: str = Field(pattern=r"^[0-9a-f]{64}$")

    @classmethod
    def create_from_plan(
        cls,
        *,
        view_model_id: str,
        delivery_plan: DeliveryPlanV2,
        content_inventory: DeliveryContentInventoryV2,
        analysis_output: AnalysisOutputEnvelopeV2,
        verified_snapshot: VerifiedAnalysisSnapshotV3,
        citation_catalog: CitationCatalog,
        status: Literal["ready", "partial", "refused", "failed"],
        blocks: Iterable[AnswerBlockV2],
        reason_codes: Iterable[str],
        created_at: datetime,
        revision: int = 1,
        artifacts: Iterable[ArtifactDescriptorV1] = (),
        capabilities: Iterable[DeliveryCapabilityV1] = (),
        report_summary: ReportInlineSummaryV1 | None = None,
    ) -> "AnswerViewModelV2":
        """Derive immutable view lineage and citations from one sealed plan."""

        citation_catalog = revalidate_citation_catalog(citation_catalog)
        resolved_blocks = tuple(blocks)
        resolved_artifacts = tuple(artifacts)
        resolved_capabilities = tuple(capabilities)
        if content_inventory != delivery_plan.content_inventory:
            raise ValueError("Answer View content inventory must match Delivery plan")
        if delivery_plan.analysis_output_ref != analysis_output.to_ref():
            raise ValueError("Answer View Analysis output ref must match Delivery plan")
        if delivery_plan.request_ref != analysis_output.request_ref:
            raise ValueError("Answer View request lineage mismatch")
        if verified_snapshot.to_ref() != analysis_output.verified_snapshot_ref:
            raise ValueError("Answer View Verified Analysis snapshot ref mismatch")
        if (
            verified_snapshot.request_ref != analysis_output.request_ref
            or verified_snapshot.plan_ref != analysis_output.plan_ref
        ):
            raise ValueError("Answer View Verified Analysis lineage mismatch")
        if content_inventory.evidence_bundle_ref != citation_catalog.bundle_ref:
            raise ValueError("Answer View Citation Catalog lineage mismatch")
        expected_inventory = DeliveryContentInventoryV2.from_sources(
            snapshot=verified_snapshot,
            analysis_output=analysis_output,
            citation_catalog=citation_catalog,
        )
        if content_inventory != expected_inventory:
            raise ValueError("Answer View inventory does not match resolved source content")
        _validate_blocks_against_plan(
            resolved_blocks,
            delivery_plan,
            content_inventory,
            resolved_artifacts,
            verified_snapshot,
            analysis_output,
            citation_catalog,
        )
        catalog_by_id = {item.citation_id: item for item in citation_catalog.citations}
        if set(content_inventory.citation_ids) != set(catalog_by_id):
            raise ValueError("Answer View Citation Catalog must match Delivery inventory")
        citations = tuple(catalog_by_id[citation_id] for citation_id in delivery_plan.citation_ids)
        if created_at < delivery_plan.created_at or created_at < analysis_output.produced_at:
            raise ValueError("Answer View cannot precede Delivery plan or Analysis output")
        payload = _AnswerViewModelPayloadV2(
            view_model_id=view_model_id,
            revision=revision,
            delivery_plan_ref=delivery_plan.to_ref(),
            request_id=delivery_plan.request_ref.request_id,
            trace_id=delivery_plan.request_ref.trace_id,
            status=status,
            locale=delivery_plan.locale,
            timezone=delivery_plan.timezone,
            data_as_of=analysis_output.data_as_of,
            blocks=resolved_blocks,
            citations=citations,
            artifacts=resolved_artifacts,
            report_summary=report_summary,
            capabilities=resolved_capabilities,
            reason_codes=tuple(reason_codes),
            created_at=created_at,
        )
        return cls(**payload.model_dump(), content_hash=canonical_sha256(payload))

    @model_validator(mode="after")
    def _hash_matches_payload(self) -> "AnswerViewModelV2":
        payload = _AnswerViewModelPayloadV2.model_validate(
            self.model_dump(exclude={"schema_version", "content_hash"})
        )
        if self.content_hash != canonical_sha256(payload):
            raise ValueError("Answer View Model v2 content hash mismatch")
        return self

    def to_ref(self) -> AnswerViewRefV2:
        return AnswerViewRefV2(
            artifact_id=self.view_model_id,
            artifact_schema_version=ANSWER_VIEW_MODEL_V2,
            revision=self.revision,
            artifact_hash=self.content_hash,
        )


def _validate_blocks_against_plan(
    blocks: tuple[AnswerBlockV2, ...],
    plan: DeliveryPlanV2,
    inventory: DeliveryContentInventoryV2,
    artifacts: tuple[ArtifactDescriptorV1, ...],
    snapshot: VerifiedAnalysisSnapshotV3,
    analysis_output: AnalysisOutputEnvelopeV2,
    citation_catalog: CitationCatalog,
) -> None:
    if len(blocks) != len(plan.sections):
        raise ValueError("Answer View blocks must map one-to-one to Delivery sections")
    artifact_ids = {item.artifact_id for item in artifacts}
    table_block_ids = {item.block_id for item in blocks if isinstance(item, DataTableBlockV1)}
    table_blocks = {item.block_id: item for item in blocks if isinstance(item, DataTableBlockV1)}
    claims = {
        item.claim_id: item for item in (*snapshot.verified_claims, *analysis_output.findings)
    }
    calculations = {item.calculation_id: item for item in snapshot.calculations}
    data_views = {item.data_view_id: item for item in analysis_output.verified_data_views}
    limitations = {item.limitation_id: item for item in analysis_output.limitations}
    citation_by_evidence = {
        item.evidence_id: item.citation_id for item in citation_catalog.citations
    }
    approved_narrative = (
        {item.text for item in snapshot.verified_claims}
        | {item.message for item in analysis_output.limitations}
        | set(_CONTROLLED_NARRATIVE_TEMPLATES)
    )
    from app.domain.agent_run.analytics_explanation import (
        output_narrative,
        output_narrative_sections,
    )

    monthly_narrative = output_narrative(analysis_output)
    monthly_sections = {
        (label, body)
        for concise in (False, True)
        for label, body in output_narrative_sections(analysis_output, concise=concise)
    }
    if snapshot.analysis_input.directive.period_comparison == "calendar_halves":
        monthly_sections.update(output_narrative_sections(analysis_output, comparison_lead=True))
    for block, section in zip(blocks, plan.sections, strict=True):
        if (
            block.block_id != section.section_id
            or block.kind != section.kind
            or block.order != section.order
            or block.binding != section.binding
        ):
            raise ValueError(
                "Answer View block must preserve Delivery section identity and binding"
            )
        if not set(block.citation_ids) <= set(plan.citation_ids):
            raise ValueError("Answer View block selects Citation outside Delivery plan")
        if isinstance(block, SummaryBlockV1):
            if (monthly_narrative is not None and block.body == monthly_narrative) or (
                section.label_key == block.label == block.headline
                and (block.label, block.body) in monthly_sections
            ):
                expected_calculations = tuple(item.calculation_id for item in snapshot.calculations)
                expected_evidence = tuple(
                    dict.fromkeys(
                        key for item in snapshot.calculations for key in item.input_evidence_ids
                    )
                )
                if (
                    block.binding.calculation_ids != expected_calculations
                    or block.binding.evidence_ids != expected_evidence
                    or block.citation_ids
                    != _citation_ids_for_evidence(expected_evidence, citation_by_evidence)
                ):
                    raise ValueError(
                        "monthly narrative must preserve calculation and evidence bindings"
                    )
            else:
                _validate_narrative(block.body, approved_narrative)
        elif isinstance(block, KeyFindingsBlockV1):
            for item in block.items:
                _assert_subset((item.claim_id,), inventory.claim_ids, "Claim")
                _assert_subset(item.evidence_ids, inventory.evidence_ids, "Evidence")
                claim = claims[item.claim_id]
                claim_evidence = tuple(ref.evidence_id for ref in claim.evidence_refs)
                if (
                    item.text != claim.text
                    or item.statement_kind != claim.statement_kind
                    or item.evidence_ids != claim_evidence
                    or item.citation_ids
                    != _citation_ids_for_evidence(claim_evidence, citation_by_evidence)
                ):
                    raise ValueError("finding must be an exact Verified Claim projection")
        elif isinstance(block, MetricGridBlockV1):
            for item in block.items:
                if item.claim_id is not None:
                    _assert_subset((item.claim_id,), inventory.claim_ids, "Claim")
                if item.calculation_id is not None:
                    _assert_subset(
                        (item.calculation_id,),
                        inventory.calculation_ids,
                        "calculation",
                    )
                _assert_subset(item.evidence_ids, inventory.evidence_ids, "Evidence")
                _validate_metric_item(
                    item,
                    block,
                    calculations,
                    claims,
                    data_views,
                    plan.locale,
                )
                if item.comparison_text is not None:
                    _validate_narrative(
                        item.comparison_text,
                        approved_narrative,
                    )
        elif isinstance(block, DataTableBlockV1):
            _assert_subset((block.data_view_id,), inventory.data_view_ids, "data view")
            source_view = data_views[block.data_view_id]
            if is_p0_monthly_sales_view(source_view) and (
                section.label_key != P0_MONTHLY_SALES_TITLE_KEY
                or block.label != P0_MONTHLY_SALES_TITLE_KEY
            ):
                raise ValueError("P0 table requires its canonical presentation title")
            _validate_table_projection(
                block,
                source_view,
                plan.locale,
                citation_by_evidence,
            )
            if block.artifact_id is not None and block.artifact_id not in artifact_ids:
                raise ValueError("table block references undeclared Artifact")
        elif isinstance(block, ChartBlockV1):
            if block.accessible_table_block_id not in table_block_ids:
                raise ValueError("chart requires a declared accessible table block")
            _validate_chart_projection(
                block,
                table_blocks[block.accessible_table_block_id],
                data_views,
                inventory,
            )
            source_view = data_views[table_blocks[block.accessible_table_block_id].data_view_id]
            if is_p0_monthly_sales_view(source_view) and (
                section.label_key != P0_MONTHLY_SALES_TITLE_KEY
                or block.label != P0_MONTHLY_SALES_TITLE_KEY
                or block.title != P0_MONTHLY_SALES_TITLE_KEY
            ):
                raise ValueError("P0 chart requires its canonical presentation title")
            _validate_narrative(block.accessible_summary, approved_narrative)
        elif isinstance(block, LimitationsBlockV1):
            _assert_subset(
                (item.limitation_id for item in block.items),
                inventory.limitation_ids,
                "limitation",
            )
            for item in block.items:
                source = limitations[item.limitation_id]
                if (
                    item.code != source.code
                    or item.message != source.message
                    or item.severity != source.severity
                ):
                    raise ValueError("limitation must be an exact Analysis Limitation projection")
        elif isinstance(block, ArtifactBlockV1):
            if block.artifact_id not in artifact_ids:
                raise ValueError("Artifact block references undeclared Artifact")
        elif isinstance(block, ActionsBlockV1):
            for action in block.actions:
                if (
                    action.target_artifact_id is not None
                    and action.target_artifact_id not in artifact_ids
                ):
                    raise ValueError("Delivery action references undeclared Artifact")
        elif isinstance(block, RefusalBlockV1):
            _validate_narrative(block.message, approved_narrative)


def _validate_metric_item(
    item: MetricItemV2,
    block: MetricGridBlockV1,
    calculations: dict[str, CalculationLineageV3],
    claims: dict[str, VerifiedClaimV2],
    data_views: dict[str, VerifiedDataViewV2],
    locale: str,
) -> None:
    calculation_id = item.calculation_id
    evidence_ids = item.evidence_ids
    expected_value: object
    expected_value_type: DataValueType
    expected_unit: str | None
    if calculation_id is not None:
        calculation = calculations[calculation_id]
        expected_value = calculation.result_decimal
        expected_value_type = "decimal"
        expected_unit = calculation.unit
        expected_evidence = calculation.input_evidence_ids
        if evidence_ids != expected_evidence:
            raise ValueError("metric Evidence must equal Calculation Lineage inputs")
        claim_id = item.claim_id
        if claim_id is not None and claims[claim_id].calculation_ref != calculation_id:
            raise ValueError("metric Claim must resolve to the selected calculation")
        if block.binding.data_view_ids:
            sources = tuple(
                (cell, column)
                for view_id in block.binding.data_view_ids
                for row in data_views[view_id].rows
                for cell in row.cells
                for column in data_views[view_id].columns
                if cell.column_id == column.column_id and cell.calculation_id == calculation_id
            )
            if len(sources) != 1:
                raise ValueError("calculated metric must resolve to one bound DataView cell")
            cell, column = sources[0]
            if (
                cell.status != "supported"
                or not _strict_value_equal(item.value, cell.value)
                or cell.evidence_ids != evidence_ids
                or column.unit != item.unit
            ):
                raise ValueError("calculated metric must preserve its DataView value and lineage")
    else:
        matches: list[tuple[object, DataValueType, str | None, tuple[str, ...]]] = []
        for data_view_id in block.binding.data_view_ids:
            view = data_views[data_view_id]
            columns = {column.column_id: column for column in view.columns}
            for row in view.rows:
                for cell in row.cells:
                    column = columns[cell.column_id]
                    if item.metric_id not in {cell.column_id, column.semantic_field_id}:
                        continue
                    if _strict_value_equal(item.value, cell.value):
                        matches.append(
                            (cell.value, cell.value_type, column.unit, cell.evidence_ids)
                        )
        if len(matches) != 1:
            raise ValueError("metric value must resolve uniquely to a Verified Data View cell")
        expected_value, expected_value_type, expected_unit, expected_evidence = matches[0]
        if evidence_ids != expected_evidence:
            raise ValueError("metric Evidence must equal Verified Data View cell Evidence")
    if not _strict_value_equal(item.value, expected_value):
        raise ValueError("metric raw value must equal its verified source value")
    if item.value_type != expected_value_type:
        raise ValueError("metric value type must equal its verified source value type")
    if item.unit != expected_unit:
        raise ValueError("metric unit must equal its verified source unit")
    expected_formatted = _format_scalar(expected_value, expected_unit, locale)
    if item.formatted_value != expected_formatted:
        raise ValueError("metric formatted value must be deterministic")


def _validate_table_projection(
    block: DataTableBlockV2,
    source: VerifiedDataViewV2,
    locale: str,
    citation_by_evidence: dict[str, str],
) -> None:
    source_columns = source.columns
    if len(block.columns) != len(source_columns):
        raise ValueError("table columns must exactly project Verified Data View columns")
    for column, expected in zip(block.columns, source_columns, strict=True):
        if (
            column.column_id != expected.column_id
            or (
                is_p0_monthly_sales_view(source)
                and column.label != canonical_p0_sales_column_label_key(expected.semantic_field_id)
            )
            or column.value_type != expected.value_type
            or column.unit != expected.unit
        ):
            raise ValueError("table columns must exactly project Verified Data View columns")
    source_rows = source.rows
    if block.row_count != len(source_rows) or block.preview_row_count != len(block.rows):
        raise ValueError("table row counts must derive from Verified Data View")
    if len(block.rows) > len(source_rows):
        raise ValueError("table preview cannot exceed Verified Data View")
    columns = {item.column_id: item for item in source_columns}
    for row, expected_row in zip(block.rows, source_rows, strict=False):
        if row.row_id != expected_row.row_id:
            raise ValueError("table row identity must preserve Verified Data View order")
        expected_cells = {item.column_id: item for item in expected_row.cells}
        for cell in row.cells:
            expected = expected_cells[cell.column_id]
            source_column = columns[cell.column_id]
            if (
                cell.value_type != expected.value_type
                or cell.status != expected.status
                or not _strict_value_equal(cell.value, expected.value)
            ):
                raise ValueError("table raw cell must equal Verified Data View cell")
            expected_formatted = _format_scalar(expected.value, source_column.unit, locale)
            if cell.formatted_value != expected_formatted:
                raise ValueError("table formatted cell must be deterministic")
            expected_citations = _citation_ids_for_evidence(
                expected.evidence_ids,
                citation_by_evidence,
            )
            if cell.citation_ids != expected_citations:
                raise ValueError("table Citation must exactly resolve source Evidence")
            if not set(cell.citation_ids) <= set(block.citation_ids):
                raise ValueError("table cell Citation is outside its block binding")


def _validate_chart_projection(
    block: ChartBlockV2,
    table: DataTableBlockV2,
    data_views: dict[str, VerifiedDataViewV2],
    inventory: DeliveryContentInventoryV2,
) -> None:
    category_candidates = tuple(
        tuple(
            next(cell for cell in row.cells if cell.column_id == column.column_id).formatted_value
            or ""
            for row in table.rows
        )
        for column in table.columns
    )
    if block.categories not in category_candidates:
        raise ValueError("chart categories must exactly project its accessible table")
    series_units: set[str | None] = set()
    for series in block.series:
        _assert_subset((series.data_view_id,), inventory.data_view_ids, "data view")
        _assert_subset(series.evidence_ids, inventory.evidence_ids, "Evidence")
        if series.data_view_id != table.data_view_id:
            raise ValueError("chart series must use its accessible table data view")
        view = data_views[series.data_view_id]
        candidates: list[tuple[tuple[object, ...], tuple[str, ...], str | None]] = []
        for column in view.columns:
            cells = tuple(
                next(cell for cell in row.cells if cell.column_id == column.column_id)
                for row in view.rows
            )
            values = tuple(cell.value for cell in cells)
            evidence = tuple(dict.fromkeys(eid for cell in cells for eid in cell.evidence_ids))
            value_types = {cell.value_type for cell in cells}
            if (
                len(value_types) == 1
                and series.value_type == next(iter(value_types))
                and _strict_values_equal(series.values, values)
                and series.evidence_ids == evidence
                and (
                    not is_p0_monthly_sales_view(view)
                    or series.label == canonical_p0_sales_column_label_key(column.semantic_field_id)
                )
            ):
                candidates.append((values, evidence, column.unit))
        if len(candidates) != 1:
            raise ValueError("chart series values must resolve uniquely to Verified Data View")
        series_units.add(candidates[0][2])
    if block.unit is not None and series_units != {block.unit}:
        raise ValueError("chart unit must match every verified source series")


def _citation_ids_for_evidence(
    evidence_ids: Iterable[str],
    citation_by_evidence: dict[str, str],
) -> tuple[str, ...]:
    try:
        return tuple(citation_by_evidence[item] for item in evidence_ids)
    except KeyError as exc:
        raise ValueError("view content references Evidence without safe Citation") from exc


def _format_scalar(value: object, unit: str | None, locale: str) -> str | None:
    if value is None:
        return None
    if isinstance(value, float):
        raise ValueError("V2 governed analytics presentation forbids float values")
    if isinstance(value, bool):
        if locale == "zh-CN":
            rendered = "是" if value else "否"
        else:
            rendered = "true" if value else "false"
    elif isinstance(value, Decimal) and unit == "percent":
        rendered = format(value.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP), "f")
        return f"{rendered}%"
    elif isinstance(value, Decimal):
        rendered = format(value, "f")
    else:
        rendered = str(value)
    return f"{rendered} {unit}" if unit is not None else rendered


def _strict_value_equal(left: object, right: object) -> bool:
    if isinstance(left, float) or isinstance(right, float):
        raise ValueError("V2 governed analytics presentation forbids float values")
    return type(left) is type(right) and left == right


def _parse_governed_value(values: dict[object, object]) -> dict[object, object]:
    return {
        **values,
        "value": _coerce_governed_value(values.get("value"), values.get("value_type")),
    }


def _coerce_governed_value(value: object, value_type: object) -> object:
    if isinstance(value, float):
        raise ValueError("V2 governed analytics presentation forbids float values")
    if value is not None and value_type in {"decimal", "percentage", "currency"}:
        try:
            return Decimal(value)
        except Exception as exc:
            raise ValueError("numeric presentation values must be valid Decimal values") from exc
    return value


def _validate_governed_value(value: object, value_type: DataValueType) -> None:
    decimal_type = value_type in {"decimal", "percentage", "currency"}
    if decimal_type and (not isinstance(value, Decimal) or not value.is_finite()):
        raise ValueError("numeric presentation values require a finite Decimal")
    if value_type == "integer" and (not isinstance(value, int) or isinstance(value, bool)):
        raise ValueError("integer presentation values require an integer")
    if value_type == "boolean" and not isinstance(value, bool):
        raise ValueError("boolean presentation values require a boolean")
    if value_type in {"string", "date", "datetime", "status"} and not isinstance(value, str):
        raise ValueError("text presentation values require a string")


def _strict_values_equal(left: Iterable[object], right: Iterable[object]) -> bool:
    left_values = tuple(left)
    right_values = tuple(right)
    return len(left_values) == len(right_values) and all(
        _strict_value_equal(actual, expected)
        for actual, expected in zip(left_values, right_values, strict=True)
    )


def _validate_narrative(text: str, approved_texts: set[str]) -> None:
    if text not in approved_texts:
        raise ValueError(
            "factual narrative must equal a Verified Claim, Analysis Limitation, or controlled template"
        )


def _assert_unique(values: Iterable[object], label: str) -> None:
    materialized = tuple(values)
    if len(materialized) != len(set(materialized)):
        raise ValueError(f"{label} must be unique")


def _assert_subset(selected: Iterable[str], allowed: Iterable[str], label: str) -> None:
    if not set(selected) <= set(allowed):
        raise ValueError(f"Answer View selects undeclared {label} IDs")
