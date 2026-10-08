import type {
  AnalysisOutputEnvelopeV1,
  ArtifactRef,
  RequestRef,
} from "./analysis-output";

export type DeliverySurface = "chat" | "artifact" | "report_preview" | "export";
export type DeliveryFormat = "view_model" | "html" | "pdf" | "xlsx" | "csv";
export type DeliverySectionKind =
  | "summary"
  | "key_findings"
  | "metric_grid"
  | "data_table"
  | "chart"
  | "limitations"
  | "citations"
  | "artifact"
  | "actions"
  | "refusal";

export interface DeliveryRequestV1 {
  schema_version: "delivery-request.v1";
  delivery_request_id: string;
  request_ref: RequestRef;
  surface: DeliverySurface;
  format: DeliveryFormat;
  detail_level: "concise" | "standard" | "detailed";
  locale: string;
  timezone: string;
  max_inline_rows: number;
  max_inline_blocks: number;
  requested_at: string;
}

export interface CitationCatalogItemV1 {
  evidence_id: string;
  citation_id: string;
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

export interface CitationCatalogV1 {
  schema_version: "citation-catalog.v1";
  evidence_bundle_ref: ArtifactRef;
  items: CitationCatalogItemV1[];
}

export interface ContentBindingV1 {
  claim_ids: string[];
  data_view_ids: string[];
  comparison_matrix_ids: string[];
  calculation_ids: string[];
  limitation_ids: string[];
  evidence_ids: string[];
}

export interface SummaryOptionsV1 {
  kind: "summary";
  max_claims: number;
  show_data_as_of: boolean;
}
export interface KeyFindingsOptionsV1 {
  kind: "key_findings";
  max_items: number;
  group_by: "none" | "statement_kind" | "subject";
}
export interface MetricGridOptionsV1 {
  kind: "metric_grid";
  columns: number;
  show_unit: boolean;
}
export interface DataTableOptionsV1 {
  kind: "data_table";
  max_inline_rows: number;
  overflow: "horizontal_scroll";
  wrap_cells: true;
  sticky_header: boolean;
  progressive_reveal: boolean;
}
export interface ChartOptionsV1 {
  kind: "chart";
  chart_type: "line" | "bar" | "stacked_bar" | "donut";
  accessible_table_required: true;
  legend: boolean;
}
export interface LimitationsOptionsV1 {
  kind: "limitations";
  initially_expanded: boolean;
}
export interface CitationsOptionsV1 {
  kind: "citations";
  display: "capsules" | "numbered_list";
}
export interface ArtifactOptionsV1 {
  kind: "artifact";
  artifact_kind: "report";
  open_mode: "drawer" | "route";
}
export interface ActionOptionsV1 {
  kind: "actions";
  allowed_actions: (
    | "open_artifact"
    | "export_pdf"
    | "export_xlsx"
    | "export_csv"
    | "view_evidence"
  )[];
}
export interface RefusalOptionsV1 {
  kind: "refusal";
  recoverable: boolean;
}

export type DeliverySectionOptionsV1 =
  | SummaryOptionsV1
  | KeyFindingsOptionsV1
  | MetricGridOptionsV1
  | DataTableOptionsV1
  | ChartOptionsV1
  | LimitationsOptionsV1
  | CitationsOptionsV1
  | ArtifactOptionsV1
  | ActionOptionsV1
  | RefusalOptionsV1;

export interface DeliverySectionSpecV1 {
  section_id: string;
  kind: DeliverySectionKind;
  label_key: string;
  order: number;
  binding: ContentBindingV1;
  options: DeliverySectionOptionsV1;
}

export interface ArtifactPolicyV1 {
  max_inline_bytes: number;
  large_payload_mode: "artifact_ref";
  report_open_mode: "drawer" | "route";
}

export interface DeliveryPlanV1 {
  schema_version: "delivery-plan.v1";
  delivery_plan_id: string;
  analysis_output_ref: ArtifactRef;
  analysis_output_hash: string;
  request_ref: RequestRef;
  surface: DeliverySurface;
  format: DeliveryFormat;
  detail_level: "concise" | "standard" | "detailed";
  locale: string;
  timezone: string;
  sections: DeliverySectionSpecV1[];
  citation_ids: string[];
  artifact_policy: ArtifactPolicyV1;
  created_at: string;
  content_hash: string;
}

export interface DeliveryPlanRequestV1 {
  schema_version: "delivery-plan-request.v1";
  idempotency_key: string;
  analysis_output: AnalysisOutputEnvelopeV1;
  analysis_output_ref: ArtifactRef;
  delivery_request: DeliveryRequestV1;
  citation_catalog: CitationCatalogV1;
}

export interface DeliveryPlanResultV1 {
  schema_version: "delivery-plan-result.v1";
  result_id: string;
  outcome: "planned" | "planned_degraded" | "not_deliverable" | "refused";
  plan?: DeliveryPlanV1 | null;
  reason_codes: string[];
}

export interface DeliveryStateProjectionV1 {
  schema_version: "delivery-state-projection.v1";
  idempotency_key: string;
  delivery_plan_ref?: ArtifactRef | null;
  outcome: "planned" | "planned_degraded" | "not_deliverable" | "refused";
  section_count: number;
  next_action: "project_frontend" | "project_frontend_degraded" | "refuse";
  reason_codes: string[];
}
