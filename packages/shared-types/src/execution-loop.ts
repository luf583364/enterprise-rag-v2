/** Batch 1 contracts only: no SSE event, planner binding, or execution is enabled. */
import type { PlanRef, RequestRef, ScopeGrantRef } from "./analysis-output";
import type { VersionedArtifactRefV1 } from "./answer-view-model";
import type { DimensionRefV2, MetricRefV2, RuntimeLineageRefV1 } from "./reporting";

interface LoopArtifactV1 {
  artifact_id: string;
  revision: 1;
}

/** Preserve the current Python ScopeGrant extension without changing legacy DTOs. */
type LoopScopeGrantRefV1 = ScopeGrantRef & {
  authorization_revision: number;
  authorization_revalidate_at: string | null;
};

export interface GovernedQueryCandidateV1 {
  candidate_id: string;
  operation: "aggregate" | "timeseries";
  metric_ref: MetricRefV2;
  dimension_ref: DimensionRefV2;
  period_start: string;
  period_end_exclusive: string;
}

export interface ExecutionStepProposalV1 extends LoopArtifactV1 {
  schema_version: "execution-step-proposal.v1";
  step_index: number;
  action: "execute" | "finish" | "clarify";
  observation_refs: VersionedArtifactRefV1[];
  queries: GovernedQueryCandidateV1[];
  missing_slots: Array<"metric" | "time_scope" | "comparison_baseline">;
}

export interface ObservationMetricPointV1 {
  metric_ref: MetricRefV2;
  period_start: string;
  period_end_exclusive: string;
  value_decimal: string | null;
  unit_code: string;
}

export interface SafeToolObservationV1 extends LoopArtifactV1 {
  schema_version: "safe-tool-observation.v1";
  model_purpose: "analysis_planning";
  step_index: number;
  result_ref: VersionedArtifactRefV1;
  status: "ok" | "empty" | "denied" | "failed" | "timeout" | "cancelled" | "skipped";
  data_origin: "synthetic" | "governed_business";
  /** Nonempty only for server-proven synthetic inputs; never an egress permit. */
  points: ObservationMetricPointV1[];
}

/** Transient local-model input, not Evidence, SSE content, or an input permission. */
export interface BusinessPlanningObservationV1 {
  schema_version: "business-planning-observation.v1";
  observation_ref: VersionedArtifactRefV1;
  result_hash: string;
  status: SafeToolObservationV1["status"];
  points: ObservationMetricPointV1[];
}

export interface ExecutionLoopAnchorV1 extends LoopArtifactV1 {
  schema_version: "execution-loop-anchor.v1";
  request_ref: RequestRef;
  root_plan_ref: PlanRef;
  directive_ref: VersionedArtifactRefV1;
  scope_grant_ref: LoopScopeGrantRefV1;
  runtime_lineage_ref: RuntimeLineageRefV1;
  execution_budget: {
    max_calls: number;
    max_elapsed_ms: number;
    /** Tool names are validated against the existing Python ToolName registry. */
    max_calls_by_tool: Record<string, number>;
  };
  max_model_steps: number;
  max_parallel_tools: number;
  max_evidence_replans: 0 | 1;
  started_at: string;
  deadline_at: string;
}

export interface ExecutionLoopBudgetSnapshotV1 {
  execution: {
    total_calls: number;
    calls_by_tool: Record<string, number>;
    elapsed_ms: number;
    state: string;
    reason_code: string | null;
  };
  model_steps_used: number;
  evidence_replans_used: number;
}

export interface ExecutionPlannerRequestV1 {
  schema_version: "execution-planner-request.v1";
  model_purpose: "analysis_planning";
  anchor_ref: VersionedArtifactRefV1;
  directive_ref: VersionedArtifactRefV1;
  catalog_entry_refs: VersionedArtifactRefV1[];
  step_index: number;
  observations: SafeToolObservationV1[];
  budget: ExecutionLoopBudgetSnapshotV1;
}

export interface ExecutionStepReceiptV1 extends LoopArtifactV1 {
  schema_version: "execution-step-receipt.v1";
  step_index: number;
  proposal_ref: VersionedArtifactRefV1;
  plan_ref: PlanRef;
  batch_ref: VersionedArtifactRefV1;
  request_ref: RequestRef;
  scope_grant_ref: LoopScopeGrantRefV1;
  runtime_lineage_ref: RuntimeLineageRefV1;
  query_fingerprints: string[];
  status: "executed" | "reused" | "failed" | "cancelled" | "denied";
  reused_step_index: number | null;
  budget: ExecutionLoopBudgetSnapshotV1;
}

export interface ExecutionLoopReceiptV1 extends LoopArtifactV1 {
  schema_version: "execution-loop-receipt.v1";
  anchor: ExecutionLoopAnchorV1;
  steps: ExecutionStepReceiptV1[];
  budget: ExecutionLoopBudgetSnapshotV1;
  stop_reason:
    | "completed" | "clarification_required" | "no_authorized_tools" | "budget_exhausted"
    | "cancelled" | "authorization_revoked" | "no_progress" | "planner_unavailable"
    | "invalid_proposal" | "tool_failed";
}

// Execution-owned source references; no raw rows, authority, or UI instructions.
export interface ExecutionLoopEvidenceNodeBindingV1 {
  node_id: string;
  execution_input_ref: VersionedArtifactRefV1;
  query_spec_ref: VersionedArtifactRefV1;
  control_context_ref: VersionedArtifactRefV1;
}

export interface ExecutionLoopEvidenceChildBindingV1 {
  step_receipt_ref: VersionedArtifactRefV1;
  plan_ref: PlanRef;
  batch_ref: VersionedArtifactRefV1;
  node_bindings: ExecutionLoopEvidenceNodeBindingV1[];
  reused_step_receipt_refs: VersionedArtifactRefV1[];
}

export interface ExecutionLoopEvidenceInputV1 extends LoopArtifactV1 {
  schema_version: "execution-loop-evidence-input.v1";
  request_ref: RequestRef;
  plan_ref: PlanRef;
  execution_input_ref: VersionedArtifactRefV1;
  root_query_spec_ref: VersionedArtifactRefV1;
  directive_ref: VersionedArtifactRefV1;
  scope_grant_ref: LoopScopeGrantRefV1;
  runtime_lineage_ref: RuntimeLineageRefV1;
  loop_receipt_ref: VersionedArtifactRefV1;
  child_bindings: ExecutionLoopEvidenceChildBindingV1[];
}
