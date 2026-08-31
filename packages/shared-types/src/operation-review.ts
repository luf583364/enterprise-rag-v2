import type {
  OperationLayer,
  OperationStageAuthority,
  OperationStageStatus,
} from "./operation-snapshot";

export const OPERATION_REVIEW_SCHEMA_VERSION = "operation-review.v1" as const;

export type ComparisonVerdict = "aligned" | "partial" | "legacy_only" | "failed";
export type ComparisonAssessment = "match" | "warning" | "missing" | "failure";
export type QualityVerdict = "pass" | "review" | "blocked" | "not_assessable";
export type QualityCheckStatus = "pass" | "warning" | "fail" | "not_recorded";

export interface OperationQuerySummaryV1 {
  route: string;
  query_type: string;
  standalone_query: string;
  answer_preview: string;
  latency_ms: number;
  disposition: "proceed" | "clarify" | "reject";
  terminal_stage: "routing" | "authorization" | "execution" | "evidence" | "analysis" | "delivery";
  refused: boolean;
  execution_invoked: boolean;
  retrieval_invoked: boolean;
  reason_codes: string[];
}

export interface OperationComparisonRowV1 {
  layer: OperationLayer;
  expected: "primary_succeeded";
  actual_status: OperationStageStatus;
  actual_authority: OperationStageAuthority;
  assessment: ComparisonAssessment;
  duration_ms: number | null;
  metric_count: number;
  artifact_count: number;
  reason_codes: string[];
}

export interface ExecutionComparisonV1 {
  verdict: ComparisonVerdict;
  rows: OperationComparisonRowV1[];
  reason_codes: string[];
}

export type QualityCheckId =
  | "answer_available"
  | "evidence_available"
  | "citations_available"
  | "conflict_free"
  | "audit_clean"
  | "five_layer_complete";

export interface QualityCheckV1 {
  check_id: QualityCheckId;
  label: string;
  status: QualityCheckStatus;
  detail: string;
}

export interface EvidencePreviewV1 {
  citation_id: string;
  source_type: string;
  file_id: string | null;
  file_name: string;
  page: number | null;
  score: number | null;
  preview_text: string;
}

export interface LinkedBadCaseV1 {
  case_id: string;
  status: "pending" | "promoted" | "rejected";
  label: string;
}

export interface AnswerQualityReviewV1 {
  verdict: QualityVerdict;
  checks: QualityCheckV1[];
  evidence_count: number;
  citation_count: number;
  evidence: EvidencePreviewV1[];
  linked_bad_case: LinkedBadCaseV1 | null;
  reason_codes: string[];
}

export interface OperationReviewV1 {
  schema_version: typeof OPERATION_REVIEW_SCHEMA_VERSION;
  request_id: string;
  generated_at: string;
  query: OperationQuerySummaryV1;
  comparison: ExecutionComparisonV1;
  quality: AnswerQualityReviewV1;
}
