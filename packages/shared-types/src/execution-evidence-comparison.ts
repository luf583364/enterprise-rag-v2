export type ComparisonVerdict =
  | "match"
  | "expected_governance_delta"
  | "mismatch"
  | "incomplete"
  | "comparison_error";

export type DimensionOutcome =
  | "match"
  | "expected_governance_delta"
  | "mismatch"
  | "incomplete"
  | "not_comparable";

export type ComparisonDimensionId =
  | "lineage"
  | "data_access_count"
  | "memory_read_count"
  | "pipeline_status"
  | "db_projection"
  | "analytics_projection"
  | "rag_source_order"
  | "citation_order"
  | "result"
  | "evidence_governance";

export type ProjectionStatus = "observed" | "not_applicable" | "unavailable";
export type PipelineResultStatus =
  | "completed"
  | "partial"
  | "denied"
  | "failed"
  | "cancelled";
export type ReplayAccessPurpose =
  | "incident_investigation"
  | "audit_review"
  | "regression_analysis";

export interface ComparisonRequestRef {
  request_id: string;
  trace_id: string;
  agent_run_id: string;
  actor_id: string;
  workspace: "knowledge" | "business" | "hybrid" | "conversation";
  query_envelope_hash: string;
  context_packet_id: string;
  context_packet_revision: number;
}

export interface ComparisonScopeGrantRef {
  grant_id: string;
  grant_version: string;
  grant_hash: string;
  scope_outcome: string;
  issued_at: string;
  expires_at: string;
}

export interface ComparisonRuntimeRef {
  release_id: string;
  runtime_data_profile_id: string;
  runtime_data_profile_version: string;
  capability_registry_version: string;
  source_binding_version: string;
  policy_snapshot_version: string;
  contract_version: string;
}

export interface ComparisonLineageProjection {
  scope_grant_ref: ComparisonScopeGrantRef;
  runtime_ref: ComparisonRuntimeRef;
  source_snapshot_hashes: string[];
}

export interface SafeResultDimensionProjection {
  dimension:
    | "db_projection"
    | "analytics_projection"
    | "rag_source_order"
    | "citation_order"
    | "result";
  status: ProjectionStatus;
  fingerprint: string | null;
  item_count: number;
  semantic_ids: string[];
}

export interface EvidenceGovernanceProjection {
  applied: boolean;
  accepted_count: number;
  rejected_count: number;
  deduplicated_count: number;
  conflict_count: number;
  covered_requirement_count: number;
  limited_requirement_count: number;
  data_control_block_count: number;
  sufficiency_outcome:
    | "not_evaluated"
    | "sufficient"
    | "delta_required"
    | "stop_with_limitations"
    | "refused";
  delta_attempts: number;
}

export interface ComparisonSideProjection {
  pipeline: "legacy" | "v1";
  lineage: ComparisonLineageProjection;
  result_status: PipelineResultStatus;
  data_access_count: number;
  memory_read_count: number;
  duration_ms: number;
  dimensions: SafeResultDimensionProjection[];
  governance: EvidenceGovernanceProjection;
}

export interface ComparisonDimensionResult {
  dimension: ComparisonDimensionId;
  outcome: DimensionOutcome;
  reason_codes: string[];
}

export interface ExecutionEvidenceComparisonRecord {
  schema_version: "execution-evidence-comparison.v1";
  comparison_id: string;
  request_ref: ComparisonRequestRef;
  capability_ids: string[];
  legacy: ComparisonSideProjection;
  v1: ComparisonSideProjection;
  comparability: "comparable" | "not_comparable";
  verdict: ComparisonVerdict;
  dimensions: ComparisonDimensionResult[];
  graph_ref: string | null;
  graph_hash: string | null;
  restricted_replay_ref: string | null;
  latency_delta_ms: number;
  created_at: string;
  expires_at: string;
}

export interface ExecutionEvidenceComparisonPage {
  schema_version: "execution-evidence-comparison-page.v1";
  items: ExecutionEvidenceComparisonRecord[];
  page: number;
  page_size: number;
  total: number;
  pages: number;
}

export interface ExecutionEvidenceComparisonSummary {
  schema_version: "execution-evidence-comparison-summary.v1";
  total: number;
  comparable: number;
  match: number;
  expected_governance_delta: number;
  mismatch: number;
  incomplete: number;
  comparison_error: number;
  data_control_blocks: number;
  match_rate: number;
  p95_latency_delta_ms: number;
  updated_at: string | null;
}

export type ExecutionEvidenceNodeKind =
  | "plan_validation"
  | "capability_execution"
  | "batch_sealing"
  | "evidence_validation"
  | "normalization"
  | "deduplication"
  | "conflict_detection"
  | "coverage"
  | "sufficiency"
  | "delta_planning"
  | "analysis_handoff";

export interface OrchestrationGraphNode {
  node_id: string;
  parent_node_ids: string[];
  kind: ExecutionEvidenceNodeKind;
  execution_mode: "initial" | "retry" | "resume" | "bounded_delta";
  execution_round: number;
  superstep: number;
  attempt: number;
  started_at: string;
  completed_at: string;
  duration_ms: number;
  status: string;
  object_ref: string | null;
  object_hash: string | null;
  reason_codes: string[];
  item_count: number;
  used_calls: number;
  max_calls: number;
}

export interface OrchestrationGraphEdge {
  source_node_id: string;
  target_node_id: string;
  edge_kind: "control" | "dependency";
}

export interface ExecutionRoundSummary {
  execution_round: number;
  execution_mode: "initial" | "retry" | "resume" | "bounded_delta";
  node_count: number;
  started_at: string;
  completed_at: string;
  duration_ms: number;
}

export interface OrchestrationGraphView {
  schema_version: "orchestration-graph-view.v1";
  graph_id: string;
  request_ref: ComparisonRequestRef;
  orchestration_runtime: string;
  state_revision: number;
  nodes: OrchestrationGraphNode[];
  edges: OrchestrationGraphEdge[];
  execution_rounds: ExecutionRoundSummary[];
  critical_path_ms: number;
}

export interface ReplayAuthorizedScopeProjection {
  role: string;
  authorized_capability_ids: string[];
  authorized_source_ids: string[];
  authorized_entity_ids: string[];
  knowledge_base_ids: string[];
  document_ids: string[];
  attachment_refs: string[];
  row_policy_refs: string[];
  field_policy_refs: string[];
}

export interface ExecutionEvidenceReplayControl {
  request_ref: ComparisonRequestRef;
  plan_refs: Array<Record<string, string | number>>;
  scope_grant_ref: ComparisonScopeGrantRef;
  runtime_ref: ComparisonRuntimeRef;
  authorized_scope: ReplayAuthorizedScopeProjection;
  execution_batch_refs: Array<Record<string, string | number>>;
  evidence_bundle_refs: Array<Record<string, string | number>>;
  sufficiency_decisions: Array<{
    decision_id: string;
    decision_hash: string;
    outcome: string;
    reason_codes: string[];
  }>;
  delta_fingerprint: string | null;
  delta_status: "ready" | "stopped" | "refused" | null;
  graph_ref: string | null;
  graph_hash: string | null;
}

export interface ComparisonRestrictedViewResponse {
  comparison_id: string;
  control: ExecutionEvidenceReplayControl;
}

export interface ExecutionEvidenceComparisonQuery {
  page: number;
  pageSize: number;
  verdict?: ComparisonVerdict;
  capabilityId?: string;
}
