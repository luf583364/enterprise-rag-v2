import type { AnalysisLimitationV1, ArtifactRef, ScalarValue } from "./analysis-output";
import type { ContentBindingV1 } from "./delivery";

export interface CitationItemV2 {
  schema_version: "citation-item.v2";
  citation_id: string;
  evidence_id: string;
  source_type:
    | "table_fact"
    | "chunk"
    | "db_row"
    | "analytics_snapshot"
    | "temporary_attachment"
    | "public_web";
  file_id?: string | null;
  file_name?: string | null;
  page?: number | null;
  table_id?: string | null;
  source_span?: string | null;
  preview_text?: string | null;
  score?: number | null;
}

export interface BaseAnswerBlockV1 {
  block_id: string;
  label?: string | null;
  order: number;
  binding: ContentBindingV1;
  citation_ids: string[];
  visibility: "primary" | "secondary" | "details";
}

export interface SummaryBlockV1 extends BaseAnswerBlockV1 {
  kind: "summary";
  headline?: string | null;
  body: string;
}
export interface KeyFindingItemV1 {
  finding_id: string;
  text: string;
  statement_kind:
    | "fact"
    | "calculation"
    | "comparison"
    | "inference"
    | "recommendation";
  claim_id: string;
  citation_ids: string[];
  evidence_ids: string[];
}
export interface KeyFindingsBlockV1 extends BaseAnswerBlockV1 {
  kind: "key_findings";
  items: KeyFindingItemV1[];
}
export interface MetricItemV1 {
  metric_id: string;
  label: string;
  value: ScalarValue;
  formatted_value: string;
  unit?: string | null;
  trend: "up" | "down" | "flat" | "unknown";
  comparison_text?: string | null;
  claim_id?: string | null;
  calculation_id?: string | null;
  evidence_ids: string[];
}
export interface MetricGridBlockV1 extends BaseAnswerBlockV1 {
  kind: "metric_grid";
  items: MetricItemV1[];
}
export interface DataTableColumnV1 {
  column_id: string;
  label: string;
  value_type:
    | "string"
    | "integer"
    | "decimal"
    | "percentage"
    | "currency"
    | "date"
    | "datetime"
    | "boolean"
    | "status";
  unit?: string | null;
  width_hint: "compact" | "normal" | "wide";
}
export interface DataTableCellV1 {
  column_id: string;
  value: ScalarValue;
  formatted_value?: string | null;
  status: "supported" | "missing" | "conflicted" | "masked";
  citation_ids: string[];
}
export interface DataTableRowV1 {
  row_id: string;
  cells: DataTableCellV1[];
}
export interface DataTableBlockV1 extends BaseAnswerBlockV1 {
  kind: "data_table";
  data_view_id: string;
  columns: DataTableColumnV1[];
  rows: DataTableRowV1[];
  row_count: number;
  preview_row_count: number;
  overflow: "horizontal_scroll";
  wrap_cells: true;
  sticky_header: boolean;
  artifact_id?: string | null;
}
export interface ChartSeriesV1 {
  series_id: string;
  label: string;
  values: ScalarValue[];
  data_view_id: string;
  evidence_ids: string[];
}
export interface ChartBlockV1 extends BaseAnswerBlockV1 {
  kind: "chart";
  chart_type: "line" | "bar" | "stacked_bar" | "donut";
  title: string;
  unit?: string | null;
  categories: string[];
  series: ChartSeriesV1[];
  accessible_summary: string;
  accessible_table_block_id: string;
}
export interface LimitationItemV1 {
  limitation_id: string;
  code: string;
  message: string;
  severity: "info" | "warning" | "blocking";
}
export interface LimitationsBlockV1 extends BaseAnswerBlockV1 {
  kind: "limitations";
  items: LimitationItemV1[];
}
export interface CitationsBlockV1 extends BaseAnswerBlockV1 {
  kind: "citations";
  display: "capsules" | "numbered_list";
}
export interface ArtifactBlockV1 extends BaseAnswerBlockV1 {
  kind: "artifact";
  artifact_id: string;
  artifact_kind: "report";
  title: string;
  status: "pending" | "ready" | "failed";
  open_mode: "drawer" | "route";
}
export interface DeliveryActionV1 {
  action_id: string;
  action_type:
    | "open_artifact"
    | "export_pdf"
    | "export_xlsx"
    | "export_csv"
    | "view_evidence";
  label: string;
  enabled: boolean;
  disabled_reason?: string | null;
  target_artifact_id?: string | null;
}
export interface ActionsBlockV1 extends BaseAnswerBlockV1 {
  kind: "actions";
  actions: DeliveryActionV1[];
}
export interface RefusalBlockV1 extends BaseAnswerBlockV1 {
  kind: "refusal";
  title: string;
  message: string;
  reason_code: string;
  recoverable: boolean;
  suggested_actions: string[];
}

export type AnswerBlockV1 =
  | SummaryBlockV1
  | KeyFindingsBlockV1
  | MetricGridBlockV1
  | DataTableBlockV1
  | ChartBlockV1
  | LimitationsBlockV1
  | CitationsBlockV1
  | ArtifactBlockV1
  | ActionsBlockV1
  | RefusalBlockV1;

export interface ArtifactDescriptorV1 {
  artifact_id: string;
  kind: "report";
  version: string;
  title: string;
  status: "pending" | "ready" | "failed";
  snapshot_ref: ArtifactRef;
  available_formats: ("html" | "pdf" | "xlsx" | "csv")[];
  created_at: string;
  expires_at?: string | null;
}
export interface DeliveryCapabilityV1 {
  capability_id: string;
  enabled: boolean;
  disabled_reason?: string | null;
}
export const ATTACHMENT_DEMAND_OUTPUT_CAPABILITY = "attachment-demand-output.v1";
export interface AnswerViewModelV1 {
  schema_version: "answer-view-model.v1";
  view_model_id: string;
  delivery_plan_ref: ArtifactRef;
  request_id: string;
  trace_id: string;
  status: "ready" | "partial" | "refused" | "failed";
  locale: string;
  timezone: string;
  data_as_of?: string | null;
  blocks: AnswerBlockV1[];
  citations: CitationItemV2[];
  artifacts: ArtifactDescriptorV1[];
  capabilities: DeliveryCapabilityV1[];
  reason_codes: string[];
  created_at: string;
  content_hash: string;
}

/**
 * Exact scalar types carried by AnswerViewModelV2. Decimal-like values are
 * serialized by the backend as strings; consumers must not coerce them to
 * JavaScript numbers for authoritative storage or re-serialization.
 */
export type DataValueTypeV2 =
  | "string"
  | "integer"
  | "decimal"
  | "percentage"
  | "currency"
  | "date"
  | "datetime"
  | "boolean"
  | "status";

export type GovernedPresentationValueV2 = string | number | boolean | null;

export interface MetricItemV2 extends Omit<MetricItemV1, "value"> {
  value_type: DataValueTypeV2;
  value: GovernedPresentationValueV2;
}

export interface MetricGridBlockV2 extends Omit<MetricGridBlockV1, "items"> {
  items: MetricItemV2[];
}

export interface DataTableCellV2 extends Omit<DataTableCellV1, "value"> {
  value_type: DataValueTypeV2;
  value: GovernedPresentationValueV2;
}

export interface DataTableRowV2 extends Omit<DataTableRowV1, "cells"> {
  cells: DataTableCellV2[];
}

export interface DataTableBlockV2 extends Omit<DataTableBlockV1, "rows"> {
  rows: DataTableRowV2[];
}

export interface ChartSeriesV2 extends Omit<ChartSeriesV1, "values"> {
  value_type: DataValueTypeV2;
  values: GovernedPresentationValueV2[];
}

export interface ChartBlockV2 extends Omit<ChartBlockV1, "series"> {
  series: ChartSeriesV2[];
}

export type AnswerBlockV2 =
  | SummaryBlockV1
  | KeyFindingsBlockV1
  | MetricGridBlockV2
  | DataTableBlockV2
  | ChartBlockV2
  | LimitationsBlockV1
  | CitationsBlockV1
  | ArtifactBlockV1
  | ActionsBlockV1
  | RefusalBlockV1;

export interface VersionedArtifactRefV1 {
  schema_version: "versioned-artifact-ref.v1";
  artifact_id: string;
  artifact_schema_version: string;
  revision: number;
  artifact_hash: string;
}

export interface DeliveryPlanRefV2 extends VersionedArtifactRefV1 {
  artifact_schema_version: "delivery-plan.v2";
}

export interface EvidenceSafeCitationV2 {
  schema_version: "evidence-safe-citation.v2";
  citation_id: string;
  evidence_id: string;
  source_type: "analytics";
  source_label_key:
    | "sales_order_analytics"
    | "sales_order_item_analytics"
    | "logistics_shipment_analytics"
    | "order_shipment_bridge_analytics";
}

export interface ReportInlineKpiV1 {
  metric_id: string;
  label: string;
  raw_decimal_string?: string | null;
  display_value: string;
  unit?: string | null;
  comparison_value?: string | null;
  comparison_rate?: string | null;
  status: "ready" | "limited";
}

export interface ReportInlineSummaryV1 {
  schema_version: "report-inline-summary.v1";
  snapshot_ref: VersionedArtifactRefV1 & {
    artifact_schema_version: "report-snapshot.v4";
  };
  report_family: "sales_standard_v1" | "logistics_standard_v1" | "ad_hoc";
  period_label: string;
  quality: "complete" | "limited";
  kpis: ReportInlineKpiV1[];
  limitations: AnalysisLimitationV1[];
}

export interface AnswerViewModelV2 {
  schema_version: "answer-view-model.v2";
  view_model_id: string;
  revision: number;
  delivery_plan_ref: DeliveryPlanRefV2;
  request_id: string;
  trace_id: string;
  status: "ready" | "partial" | "refused" | "failed";
  locale: string;
  timezone: string;
  data_as_of?: string | null;
  blocks: AnswerBlockV2[];
  citations: EvidenceSafeCitationV2[];
  artifacts: ArtifactDescriptorV1[];
  report_summary?: ReportInlineSummaryV1 | null;
  capabilities: DeliveryCapabilityV1[];
  reason_codes: string[];
  created_at: string;
  content_hash: string;
}

export type AnswerViewModel = AnswerViewModelV1 | AnswerViewModelV2;
