import type { ArtifactRef, ScalarValue } from "./analysis-output";
import type { ContentBindingV1 } from "./delivery";

export interface CitationItemV2 {
  schema_version: "citation-item.v2";
  citation_id: string;
  evidence_id: string;
  source_type: "table_fact" | "chunk" | "db_row" | "analytics_snapshot";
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
  statement_kind: "fact" | "calculation" | "comparison" | "inference" | "recommendation";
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
