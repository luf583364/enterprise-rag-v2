import type {
  AnalysisLimitationV1,
  RequestRef,
  ScopeGrantRef,
} from "./analysis-output";
import type { VersionedArtifactRefV1 } from "./answer-view-model";
import type { AnswerViewModelV2 } from "./answer-view-model";

export interface ReportingPeriodRequestV2 {
  schema_version: "reporting-period-request.v2";
  period_type: "day" | "week" | "month" | "quarter" | "half_year" | "year" | "custom";
  period_mode: "completed" | "current_to_date" | "rolling" | "exact";
  period_start: string;
  period_end_exclusive: string;
  granularity: "day" | "month";
  comparison: "previous_equivalent" | "year_over_year" | "none";
  cutoff_at: string | null;
}

export interface DeliverableSpec {
  response_mode: "answer_only" | "inline_analysis" | "report_only" | "analysis_and_report";
  inline_components: ("summary" | "kpi" | "chart" | "table_preview" | "citations" | "limitations")[];
  report_mode: "none" | "offer" | "auto";
  report_type: string | null;
  report_detail: "summary" | "full";
  export_formats: ("pdf" | "xlsx")[];
}

export interface StandardReportRequestV2 {
  schema_version: "standard-report-request.v2";
  kind: "standard";
  report_family_id: "sales_standard_v1";
  main_period: ReportingPeriodRequestV2;
  period_mode: ReportingPeriodRequestV2["period_mode"];
  timezone: string;
  locale: string;
  report_profile_ref: VersionedArtifactRefV1;
  deliverable_spec: DeliverableSpec;
}

export interface ReportRequestPlanV2 {
  schema_version: "report-request-plan.v2";
  report_request_plan_id: string;
  revision: number;
  request_id: string;
  trace_id: string;
  /** Standard reports retain the exact V1/V2/V3 reference, including the network-bound hash. */
  query_envelope_ref: VersionedArtifactRefV1;
  route_plan_ref: VersionedArtifactRefV1;
  report_goal_id: string;
  request: StandardReportRequestV2;
}

export interface ReportInteractionStateV1 {
  schema_version: "report-interaction-state.v1";
  request_id: string;
  state: "running" | "rendering" | "ready" | "failed" | "cancelled" | "interrupted";
  analysis_ready: boolean;
  updated_at: string;
  summary_view: AnswerViewModelV2 | null;
}

export type ReportNarrativePlacementV1 =
  | "executive"
  | "performance"
  | "dimension"
  | "governance";

export interface ReportNarrativeSnapshotV1 {
  schema_version: "report-narrative-snapshot.v1";
  narrative_id: string;
  placement: ReportNarrativePlacementV1;
  audience: "management";
  title: string;
  body: string;
  claim_text_hash: string;
  claim_ids: string[];
  data_view_ids: string[];
  citation_ids: string[];
  evidence_ids: string[];
}

export type ReportGranularityV4 = "day" | "week" | "month";
export type ReportPeriodModeV4 = "completed" | "current_to_date" | "exact";
export type ReportQualityV4 = "complete" | "limited";
export type ReportFamilyV4 =
  | "sales_standard_v1"
  | "logistics_standard_v1"
  | "ad_hoc";

export interface ReportingWindowV4 {
  start_at: string;
  end_at_exclusive: string;
}

export interface ReportingComparisonWindowV4 {
  comparison_id: string;
  comparison_kind: "previous_period" | "year_over_year";
  window: ReportingWindowV4;
}

export interface ReportingPeriodV4 {
  granularity: ReportGranularityV4;
  period_mode: ReportPeriodModeV4;
  period_label: string;
  timezone: string;
  primary_window: ReportingWindowV4;
  comparison_windows: ReportingComparisonWindowV4[];
}

export interface EffectiveReportSettingsV4 {
  locale: string;
  timezone: string;
  currency: string;
}

export interface ReportPresentationKpiV4 {
  metric_id: string;
  label: string;
  raw_decimal_string?: string | null;
  display_value: string;
  unit?: string | null;
  comparison_value?: string | null;
  comparison_rate?: string | null;
  status: "ready" | "limited";
}

/** JSON number constrained by the server contract to an integer. */
export type ReportPresentationIntegerV4 = number;

export type ReportPresentationCellV4 =
  | string
  | ReportPresentationIntegerV4
  | boolean
  | null;

export interface ReportPresentationTableV4 {
  table_id: string;
  title: string;
  columns: string[];
  rows: ReportPresentationCellV4[][];
  total_rows: number;
  is_detail: boolean;
  render_warning?: string | null;
}

export interface ReportPresentationSnapshotV4 {
  narratives: ReportNarrativeSnapshotV1[];
  kpis: ReportPresentationKpiV4[];
  tables: ReportPresentationTableV4[];
  citation_ids: string[];
}

export interface RuntimeLineageRefV1 {
  schema_version: "runtime-lineage-ref.v1";
  release_id: string;
  runtime_data_profile_refs: VersionedArtifactRefV1[];
  capability_registry_version: string;
  source_binding_versions: string[];
  policy_snapshot_version: string;
  lineage_hash: string;
}

export interface CreatorProvenanceV3 {
  actor_ref: string;
  role_id: string;
  role_version: string;
  authorization_ref: ScopeGrantRef & {
    authorization_revision: number;
    authorization_revalidate_at?: string | null;
  };
  created_at: string;
}

export interface MetricRefV2 {
  metric_id: string;
  definition_version: string;
}

export interface DimensionRefV2 {
  dimension_id: string;
  definition_version: string;
}

/** Internal immutable artifact. APIs should expose ReportSnapshotSummaryV4 by default. */
export interface ReportSnapshotV4 {
  schema_version: "report-snapshot.v4";
  report_snapshot_id: string;
  revision: number;
  report_family: ReportFamilyV4;
  report_profile_ref: VersionedArtifactRefV1;
  reporting_period: ReportingPeriodV4;
  effective_settings: EffectiveReportSettingsV4;
  quality: ReportQualityV4;
  presentation_snapshot: ReportPresentationSnapshotV4;
  creator_provenance: CreatorProvenanceV3;
  request_ref: RequestRef;
  runtime_ref: RuntimeLineageRefV1;
  source_report_snapshot_refs: VersionedArtifactRefV1[];
  analysis_output_refs: VersionedArtifactRefV1[];
  verified_analysis_snapshot_refs: VersionedArtifactRefV1[];
  citation_catalog_refs: VersionedArtifactRefV1[];
  delivery_plan_refs: VersionedArtifactRefV1[];
  metric_definition_versions: MetricRefV2[];
  dimension_definition_versions: DimensionRefV2[];
  data_profile_refs: VersionedArtifactRefV1[];
  source_binding_versions: string[];
  limitations: AnalysisLimitationV1[];
  data_as_of: string;
  frozen_at: string;
  supersedes?: VersionedArtifactRefV1 | null;
  content_hash: string;
}

/** Allowlisted report-center projection. Internal audit refs remain server-side. */
export interface ReportSnapshotSummaryV4 {
  schema_version: "report-snapshot-summary.v4";
  report_snapshot_id: string;
  revision: number;
  report_family: ReportFamilyV4;
  reporting_period: ReportingPeriodV4;
  effective_settings: EffectiveReportSettingsV4;
  quality: ReportQualityV4;
  limitation_codes: string[];
  data_as_of: string;
  frozen_at: string;
}

export type StandardReportFamilyV1 =
  | "sales_standard_v1"
  | "logistics_standard_v1";
export type StandardReportDefinitionStatusV1 =
  | "draft"
  | "published"
  | "retired";

export interface ReportingPeriodRequestV1 {
  schema_version: "reporting-period-request.v1";
  period_type: "day" | "week" | "month";
  period_start: string;
  period_end: string;
}

export interface StandardReportDefinitionV1 {
  schema_version: "standard-report-definition.v1";
  definition_id: string;
  revision: number;
  organization_id: string;
  display_name: string;
  report_family_id: StandardReportFamilyV1;
  report_profile_ref: VersionedArtifactRefV1;
  template_ref: VersionedArtifactRefV1;
  status: StandardReportDefinitionStatusV1;
  locale: string;
  timezone: string;
  currency: string;
  created_by_actor_id: string;
  created_at: string;
  published_at?: string | null;
  retired_at?: string | null;
  supersedes?: VersionedArtifactRefV1 | null;
}

export interface ReportRecipientRevisionV1 {
  schema_version: "report-recipient-revision.v1";
  recipient_revision_id: string;
  revision: number;
  organization_id: string;
  recipient_actor_ids: string[];
  created_by_actor_id: string;
  created_at: string;
}

export interface ReportRecurrenceV1 {
  frequency: "daily" | "weekly" | "monthly";
  local_time: string;
  weekday?: number | null;
  day_of_month?: number | null;
}

export interface ReportRetryPolicyV1 {
  max_attempts: number;
  retry_delay_seconds: number;
}

export interface ReportScheduleConfirmationV1 {
  schema_version: "report-schedule-confirmation.v1";
  confirmation_id: string;
  definition_ref: VersionedArtifactRefV1;
  template_ref: VersionedArtifactRefV1;
  preview_report_snapshot_ref: VersionedArtifactRefV1;
  confirmed_by_actor_id: string;
  confirmed_at: string;
}

export type ReportScheduleStatusV1 =
  | "draft"
  | "active"
  | "paused"
  | "suspended"
  | "archived";

export interface ReportScheduleV1 {
  schema_version: "report-schedule.v1";
  schedule_id: string;
  revision: number;
  organization_id: string;
  owner_actor_id: string;
  definition_ref: VersionedArtifactRefV1;
  template_ref: VersionedArtifactRefV1;
  recipient_revision_ref: VersionedArtifactRefV1;
  timezone: string;
  recurrence: ReportRecurrenceV1;
  readiness_deadline_minutes: number;
  retry_policy: ReportRetryPolicyV1;
  backfill_policy: "latest_only";
  status: ReportScheduleStatusV1;
  activation_confirmation?: ReportScheduleConfirmationV1 | null;
  suspension_reason_code?: string | null;
  created_at: string;
  archived_at?: string | null;
  supersedes?: VersionedArtifactRefV1 | null;
}

export type ReportRunStatusV1 =
  | "planned"
  | "waiting_for_data"
  | "running"
  | "generated"
  | "delayed"
  | "failed"
  | "cancelled";

export interface ReportRunV1 {
  schema_version: "report-run.v1";
  run_id: string;
  revision: number;
  schedule_ref: VersionedArtifactRefV1;
  definition_ref: VersionedArtifactRefV1;
  recipient_revision_ref: VersionedArtifactRefV1;
  organization_id: string;
  owner_actor_id: string;
  nominal_period: ReportingPeriodRequestV1;
  period_mode: "completed";
  effective_settings: EffectiveReportSettingsV4;
  readiness_deadline_at: string;
  status: ReportRunStatusV1;
  attempt: number;
  planned_at: string;
  started_at?: string | null;
  finished_at?: string | null;
  report_snapshot_ref?: VersionedArtifactRefV1 | null;
  outcome_reason_code?: string | null;
}

export interface ReportDeliveryRecordV1 {
  schema_version: "report-delivery-record.v1";
  delivery_record_id: string;
  revision: number;
  run_ref: VersionedArtifactRefV1;
  report_snapshot_ref: VersionedArtifactRefV1;
  snapshot_quality: ReportQualityV4;
  recipient_revision_ref: VersionedArtifactRefV1;
  recipient_actor_id: string;
  channel: "in_app";
  status: "queued" | "delivered" | "failed" | "skipped";
  queued_at: string;
  delivered_at?: string | null;
  opened_at?: string | null;
  outcome_reason_code?: string | null;
}
