export type AnalysisKind =
  | "grounded_answer"
  | "descriptive_analysis"
  | "comparison"
  | "report"
  | "document_analysis";

export type AnalysisDimensionSelector =
  | "explicit"
  | "shared_available"
  | "registered_default";

export interface AnalysisDirectiveRef {
  schema_version: "analysis-directive-ref.v1";
  directive_id: string;
  directive_hash: string;
}

export interface AnalysisDimensionRequirement {
  requirement_id: string;
  selector: AnalysisDimensionSelector;
  dimension_ids: string[];
  template_ref: string | null;
  required: boolean;
}

export interface AnalysisComparisonSpec {
  subject_refs: string[];
  dimension_requirement_refs: string[];
  alignment_policy: "subject_by_dimension";
  missing_value_policy: "explicit_missing_cell" | "reject_incomplete";
  required_matrix_shape: "complete_subject_dimension_grid";
}

export interface AnalysisDirectiveV1 {
  schema_version: "analysis-directive.v1";
  directive_id: string;
  analysis_kind: AnalysisKind;
  resolved_query: string;
  goal_refs: string[];
  subject_refs: string[];
  dimension_ids: string[];
  dimension_requirements: AnalysisDimensionRequirement[];
  comparison_spec: AnalysisComparisonSpec | null;
  time_scope: string | null;
  requested_output_shapes: Array<"answer" | "table" | "chart" | "report">;
  completeness_policy: "strict" | "allow_limited";
  analysis_budget_ref: string | null;
  derivation:
    | "routing_deterministic"
    | "routing_governed_template"
    | "legacy_fallback";
  reason_codes: string[];
}

export interface AnalysisDirectiveDecisionV1 {
  schema_version: "analysis-directive-decision.v1";
  decision_id: string;
  route_plan_id: string;
  route_plan_revision: number;
  outcome: "ready" | "not_required" | "clarify" | "rejected";
  directive_ref: AnalysisDirectiveRef | null;
  missing_requirements: string[];
  reason_codes: string[];
}

/** Optional V2 Routing sidecar field; omitted in legacy snapshots, never a grant. */
export interface CalendarHalfComparisonV1 {
  period_comparison?: "calendar_halves";
  /** Inclusive ISO year boundaries; the server validates a complete natural year. */
  time_scope: string;
}
