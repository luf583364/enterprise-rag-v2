export type ScalarValue = string | number | boolean | null;
export type AnalysisOutputOutcome =
  | "deliverable"
  | "deliverable_with_limitations"
  | "not_ready"
  | "refused";

export interface RequestRef {
  request_id: string;
  trace_id: string;
  agent_run_id: string;
  actor_id: string;
  workspace: "knowledge" | "business" | "hybrid" | "conversation";
  query_envelope_hash: string;
  context_packet_id: string;
  context_packet_revision: number;
}

export interface PlanRef {
  route_plan_id: string;
  route_plan_revision: number;
  route_plan_hash: string;
  execution_plan_id: string;
  execution_plan_revision: number;
  execution_plan_hash: string;
}

export interface ArtifactRef {
  artifact_id: string;
  revision: number;
  artifact_hash: string;
}

export interface ScopeGrantRef {
  grant_id: string;
  grant_version: string;
  grant_hash: string;
  scope_outcome: "full" | "partial";
  issued_at: string;
  expires_at: string;
}

export interface RuntimeRef {
  release_id: string;
  runtime_data_profile_id: string;
  runtime_data_profile_version: string;
  capability_registry_version: string;
  source_binding_version: string;
  policy_snapshot_version: string;
  contract_version: "tool-result.v1";
}

export interface VerifiedDataColumnV1 {
  column_id: string;
  semantic_field_id: string;
  label_key: string;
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
  sensitivity: "public" | "internal" | "masked";
}

export interface VerifiedDataCellV1 {
  column_id: string;
  value: ScalarValue;
  status: "supported" | "missing" | "conflicted" | "masked";
  evidence_ids: string[];
  calculation_id?: string | null;
  reason_code?: string | null;
}

export interface VerifiedDataRowV1 {
  row_id: string;
  subject_ref?: string | null;
  cells: VerifiedDataCellV1[];
}

export interface VerifiedDataViewV1 {
  schema_version: "verified-data-view.v1";
  data_view_id: string;
  kind: "record_set" | "metric_set" | "time_series" | "comparison_matrix";
  title_key: string;
  subject_refs: string[];
  columns: VerifiedDataColumnV1[];
  rows: VerifiedDataRowV1[];
  source_matrix_ref?: string | null;
  source_calculation_ids: string[];
  content_hash: string;
}

export interface AnalysisLimitationV1 {
  schema_version: "analysis-limitation.v1";
  limitation_id: string;
  code: string;
  message: string;
  severity: "info" | "warning" | "blocking";
  related_claim_ids: string[];
  related_data_view_ids: string[];
  evidence_ids: string[];
}

export interface AnalysisOutputEnvelopeV1 {
  schema_version: "analysis-output-envelope.v1";
  analysis_output_id: string;
  request_ref: RequestRef;
  plan_ref: PlanRef;
  scope_grant_ref: ScopeGrantRef;
  runtime_ref: RuntimeRef;
  verified_snapshot_ref?: ArtifactRef | null;
  verified_snapshot_hash?: string | null;
  outcome: AnalysisOutputOutcome;
  verified_data_views: VerifiedDataViewV1[];
  limitations: AnalysisLimitationV1[];
  reason_codes: string[];
  data_as_of?: string | null;
  produced_at: string;
  content_hash: string;
}

export interface AnalysisOutputProjectionV1 {
  schema_version: "analysis-output-projection.v1";
  idempotency_key: string;
  analysis_output_ref?: ArtifactRef | null;
  outcome: AnalysisOutputOutcome;
  verified_claim_count: number;
  data_view_count: number;
  limitation_count: number;
  next_action:
    | "continue_to_delivery"
    | "continue_to_delivery_limited"
    | "request_bounded_replan"
    | "refuse";
  reason_codes: string[];
}


/** Internal Goal Analysis v3 status. Not a new SSE event or an authorization grant. */
export interface SubjectFactResultV1 {
  subject_id: string;
  display_label: string;
  outcome: "verified" | "insufficient";
  verified_claim_ids: string[];
  reason_codes: string[];
}

export type GoalFactAnalysisOutcomeV3 = "verified" | "partial" | "insufficient" | "refused" | "failed";
export type GoalFactDeliveryOutcomeV3 = "ready" | "partial" | "insufficient" | "refused" | "failed";

/** Canonical Claim value object reused by optional AnalysisOutputEnvelopeV2.findings. */
export interface VerifiedClaimV2 {
  schema_version: "verified-claim.v2";
  claim_id: string;
  statement_kind: "fact" | "calculation" | "comparison" | "inference" | "recommendation";
  text: string;
  dimension_id?: string;
  scope: {
    schema_version: "claim-scope.v2";
    subject_refs: string[];
    entity_refs: string[];
    period_start: string | null;
    period_end: string | null;
    data_as_of: string | null;
  };
  evidence_refs: Array<{
    schema_version: "evidence-reference.v2";
    evidence_id: string;
    evidence_hash: string;
    requirement_id: string;
  }>;
  calculation_ref: string | null;
  comparison_matrix_ref: string | null;
  premise_claim_ids: string[];
  verification_reason_code: string;
}
