export type AnalysisKind =
  | "grounded_answer"
  | "comparison"
  | "document_analysis"
  | "descriptive_analysis"
  | "report";

export type AnalysisShadowVerdict =
  | "shadow_verified"
  | "shadow_verified_with_limitations"
  | "routing_gap"
  | "evidence_gap"
  | "analysis_gap"
  | "budget_exceeded"
  | "not_comparable"
  | "shadow_error";

export interface AnalysisShadowListItem {
  comparison_id: string;
  request_id: string;
  trace_id: string;
  analysis_kind: AnalysisKind | null;
  capability_id: string;
  verdict: AnalysisShadowVerdict;
  evidence_item_count: number;
  verified_claim_count: number;
  limitation_count: number;
  created_at: string;
}

export interface AnalysisShadowComparisonPage {
  schema_version: "analysis-shadow-comparison-page.v1";
  items: AnalysisShadowListItem[];
  page: number;
  page_size: number;
  total: number;
  pages: number;
}

export interface AnalysisShadowComparisonSummary {
  schema_version: "analysis-shadow-comparison-summary.v1";
  total: number;
  verified: number;
  limited: number;
  routing_gaps: number;
  evidence_gaps: number;
  analysis_gaps: number;
  errors: number;
  updated_at: string | null;
}

export interface AnalysisShadowStageProjection {
  stage: "directive" | "handoff" | "candidate" | "verification" | "snapshot";
  status: "completed" | "limited" | "blocked" | "unsupported" | "failed";
  duration_ms: number;
  artifact_ref: string | null;
  artifact_hash: string | null;
  item_count: number;
  reason_codes: string[];
}

export interface AnalysisShadowEvidenceProjection {
  bundle_id: string;
  bundle_revision: number;
  bundle_hash: string;
  requirement_count: number;
  evidence_item_count: number;
  covered_requirement_count: number;
  limited_requirement_count: number;
  missing_requirement_count: number;
  duplicate_group_count: number;
  conflict_count: number;
  subject_count: number;
  dimension_count: number;
  subject_refs: string[];
  dimension_ids: string[];
  sufficiency_outcome: "sufficient" | "delta_required" | "stop_with_limitations" | "refused";
  reason_codes: string[];
}

export interface AnalysisShadowDirectiveProjection {
  source: "routing" | "legacy_fallback" | "unavailable";
  directive_id: string | null;
  directive_hash: string | null;
  analysis_kind: AnalysisKind | null;
  subject_refs: string[];
  dimension_ids: string[];
  dimension_selectors: Array<"explicit" | "shared_available" | "registered_default">;
  time_scope: string | null;
  requested_output_shapes: Array<"answer" | "table" | "chart" | "report">;
  reason_codes: string[];
}

export interface AnalysisShadowLegacyProjection {
  capability_id: string;
  result_status: "completed" | "partial" | "denied" | "failed" | "cancelled";
  item_count: number;
  data_access_count: number;
  dimension_count: number;
  result_fingerprint: string;
}

export interface AnalysisEvidenceReference {
  evidence_id: string;
  evidence_hash: string;
  requirement_id: string;
}

export interface AnalysisVerifiedClaim {
  claim_id: string;
  statement_kind: "fact" | "calculation" | "comparison" | "inference" | "recommendation";
  text: string;
  evidence_refs: AnalysisEvidenceReference[];
  verification_reason_code: string;
}

export interface AnalysisComparisonCell {
  subject_ref: string;
  dimension_id: string;
  value: string | number | boolean | null;
  unit: string | null;
  status: "supported" | "missing" | "conflicted";
  evidence_ids: string[];
  reason_code: string | null;
}

export interface AnalysisComparisonMatrix {
  matrix_id: string;
  subject_refs: string[];
  dimension_ids: string[];
  cells: AnalysisComparisonCell[];
}

export interface AnalysisVerifiedSnapshot {
  verified_snapshot_id: string;
  verified_claims: AnalysisVerifiedClaim[];
  rejected_claims: Array<{
    claim_id: string;
    statement_kind: string;
    text: string;
    reason_code: string;
    evidence_ids: string[];
  }>;
  comparison_matrices: AnalysisComparisonMatrix[];
  calculations: unknown[];
  evidence_refs: AnalysisEvidenceReference[];
  limitations: string[];
  data_as_of: string | null;
  content_hash: string;
}

export interface AnalysisShadowOutputProjection {
  outcome:
    | "not_run"
    | "verified"
    | "verified_with_limitations"
    | "budget_exceeded"
    | "refused"
    | "failed";
  strategy_id: string | null;
  strategy_version: string | null;
  verified_claim_count: number;
  rejected_claim_count: number;
  comparison_matrix_count: number;
  calculation_count: number;
  limitation_count: number;
  snapshot: AnalysisVerifiedSnapshot | null;
  reason_codes: string[];
}

export interface AnalysisShadowComparisonRecord {
  schema_version: "analysis-shadow-comparison.v1";
  comparison_id: string;
  execution_evidence_comparison_id: string | null;
  request_ref: {
    request_id: string;
    trace_id: string;
    agent_run_id: string;
  };
  analysis_kind: AnalysisKind | null;
  directive: AnalysisShadowDirectiveProjection;
  legacy: AnalysisShadowLegacyProjection;
  evidence: AnalysisShadowEvidenceProjection;
  shadow: AnalysisShadowOutputProjection;
  stages: AnalysisShadowStageProjection[];
  verdict: AnalysisShadowVerdict;
  created_at: string;
  expires_at: string;
}

export interface AnalysisShadowComparisonQuery {
  page: number;
  pageSize: number;
  verdict?: AnalysisShadowVerdict;
  analysisKind?: AnalysisKind;
  capabilityId?: string;
}
