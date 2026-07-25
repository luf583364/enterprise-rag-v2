import type {
  AnalysisKind,
  AnalysisShadowVerdict,
} from "./analysis-shadow-comparison";

export type AnalysisEvaluationLayer =
  | "routing"
  | "execution"
  | "evidence"
  | "analysis"
  | "delivery"
  | "ingestion";

export type AutomaticAssessmentLayer =
  | "routing"
  | "evidence"
  | "analysis"
  | "delivery";

export type HumanReviewJudgement =
  | "better"
  | "equivalent"
  | "worse"
  | "not_judged";

export type HumanReviewStatus = "pending" | "reviewed";

export interface AnalysisCoverageFraction {
  numerator: number;
  denominator: number;
  status: "complete" | "partial" | "missing" | "not_applicable";
}

export interface AnalysisLayerAssessment {
  layer: AutomaticAssessmentLayer;
  status: "pass" | "limited" | "fail" | "not_evaluated";
  reason_codes: string[];
}

export interface AnalysisShadowEvaluationMetrics {
  requested_subject_coverage: AnalysisCoverageFraction;
  explicit_dimension_coverage: AnalysisCoverageFraction;
  shared_dimension_count: number;
  evidence_item_count: number;
  covered_requirement_count: number;
  limited_requirement_count: number;
  missing_requirement_count: number;
  conflict_count: number;
  verified_claim_count: number;
  rejected_claim_count: number;
  verified_claims_without_evidence_count: number;
  comparison_matrix_count: number;
  supported_cell_count: number;
  missing_cell_count: number;
  conflicted_cell_count: number;
  limitation_count: number;
  total_analysis_duration_ms: number;
}

export interface AnalysisShadowEvaluation {
  schema_version: "analysis-shadow-evaluation.v1";
  evaluation_id: string;
  comparison_id: string;
  request_id: string;
  analysis_kind: AnalysisKind | null;
  capability_id: string;
  shadow_verdict: AnalysisShadowVerdict;
  created_at: string;
  automatic_outcome: "ready_for_review" | "limited" | "blocked";
  automatic_fault_layers: AutomaticAssessmentLayer[];
  assessments: AnalysisLayerAssessment[];
  metrics: AnalysisShadowEvaluationMetrics;
  reason_codes: string[];
  comparison_record_hash: string;
}

export interface AnalysisShadowReview {
  schema_version: "analysis-shadow-review.v1";
  review_id: string;
  comparison_id: string;
  revision: number;
  judgement: HumanReviewJudgement;
  fault_layers: AnalysisEvaluationLayer[];
  note: string;
  reviewer_actor_id: string;
  created_at: string;
  updated_at: string;
  expires_at: string;
}

export interface AnalysisShadowReviewInput {
  judgement: HumanReviewJudgement;
  fault_layers: AnalysisEvaluationLayer[];
  note: string;
  expected_revision: number | null;
}

export interface AnalysisShadowEvaluationView {
  evaluation: AnalysisShadowEvaluation;
  review_status: HumanReviewStatus;
  review: AnalysisShadowReview | null;
}

export interface AnalysisShadowEvaluationPage {
  schema_version: "analysis-shadow-evaluation-page.v1";
  items: AnalysisShadowEvaluationView[];
  page: number;
  page_size: number;
  total: number;
  pages: number;
}

export interface AnalysisLayerCount {
  layer: AnalysisEvaluationLayer;
  automatic_count: number;
  human_count: number;
}

export interface AnalysisShadowEvaluationSummary {
  schema_version: "analysis-shadow-evaluation-summary.v1";
  total: number;
  pending_review: number;
  reviewed: number;
  better: number;
  equivalent: number;
  worse: number;
  not_judged: number;
  automatic_ready: number;
  automatic_limited: number;
  automatic_blocked: number;
  layer_counts: AnalysisLayerCount[];
  updated_at: string | null;
}

export interface AnalysisShadowEvaluationQuery {
  page: number;
  pageSize: number;
  reviewStatus?: HumanReviewStatus;
  judgement?: HumanReviewJudgement;
  faultLayer?: AnalysisEvaluationLayer;
  analysisKind?: AnalysisKind;
  capabilityId?: string;
  shadowVerdict?: AnalysisShadowVerdict;
}
