// SSE event contract — FROZEN 2026-06-26. Canonical source; keep in lockstep
// with apps/api/app/schemas/events.py (iron law #10: no silent contract change).
// Event name decided: `answer_delta` (not `delta`).
// Canonical CitationItemV2/EvidenceSafeCitationV2 objects survive views, sections and CitationsEvent.
// Legacy CitationsEvent objects remain readable without remapping canonical IDs.
// AnswerViewModelV2 may carry one ReportSnapshotV4-bound inline KPI summary.
import type { AnswerViewModel } from "./answer-view-model";
import type { CitationItemV2, EvidenceSafeCitationV2, KeyFindingItemV1 } from "./answer-view-model";
import type { DeliveryChunkEvent } from "./delivery-stream";
import type { AgentFilesEvent, OfficeSkillRunEventV1 } from "./chat";
export type { AgentFilesEvent, OfficeSkillRunEventV1 } from "./chat";
export type { DeliveryChunkEvent } from "./delivery-stream";

export type EventType =
  | "start"
  | "context"
  | "route"
  | "retrieval"
  | "answer_delta"
  | "table"
  | "citations"
  | "answer_view"
  | "delivery_chunk"
  | "verified_section"
  | "report_summary"
  | "task_progress"
  | "office_skill_run"
  | "agent_files"
  | "warning"
  | "error"
  | "done";

export type DialogueAct =
  | "new_question"
  | "follow_up"
  | "verify_previous_answer"
  | "clarify"
  | "correction";

export type RouteName = "doc" | "db" | "chat" | "hybrid" | "clarify";
export type RouteTerminalStage =
  | "routing"
  | "authorization"
  | "execution"
  | "evidence"
  | "analysis"
  | "delivery";

export interface CitationItem {
  shipment_number?: string | null;
  citation_id: string;
  source_type: "table_fact" | "chunk" | "db_row" | "public_web";
  file_id?: string | null;
  file_name?: string | null;
  page?: number | null;
  table_id?: string | null;
  score?: number | null;
  source_span?: string | null;
  preview_text?: string | null;
}

// Transport the Evidence-owned analytics object without creating a second citation identity.
export type WireCitation = CitationItem | CitationItemV2 | EvidenceSafeCitationV2;

export interface StartEvent {
  type: "start";
  request_id: string;
  session_id: string;
  timestamp: string;
}
export interface ContextEvent {
  type: "context";
  dialogue_act: DialogueAct;
  standalone_query: string;
  inherits_previous_turn: boolean;
}
export interface RouteClarification {
  metric_choice_ref?: string;
  proposal_ref?: string;
  pending_route_state_id: string;
  resume_token: string;
  attempt: number;
  max_attempts: number;
  expires_at: string;
  subject_choice?: {
    schema_version: "subject-choice.v1";
    question: string;
    options: Array<{ option_id: string; label: string }>;
    all_option_id?: string | null;
  } | null;
}
export interface RouteEvent {
  type: "route";
  route: RouteName;
  reason: string;
  flags: Record<string, unknown> & { answer_view_expected?: boolean };
  clarification?: RouteClarification | null;
  terminal_stage?: RouteTerminalStage | null;
}
export interface RetrievalEvent {
  type: "retrieval";
  planner: string;
  table_fact_hits: number;
  vector_hits: number;
  rerank_hits: number;
  resource_selection?: ResourceSelectionTrace | null;
}
export interface SelectedResourceMeta {
  resource_id: string;
  name: string;
}
export interface ResourceSelectionTrace {
  schema_version: "resource-selection-trace.v1";
  selection_mode: "auto" | "scoped" | "all_authorized";
  strategy:
    | "explicit_scope_ranked"
    | "deterministic_ranked"
    | "bounded_authorized_fanout"
    | "no_candidate";
  outcome: "selected" | "no_candidate";
  selector_version: string;
  catalog_hash: string;
  hard_scope_applied: boolean;
  candidate_count: number;
  selected_count: number;
  max_selected: number;
  selected_resources: SelectedResourceMeta[];
  searched_resource_ids: string[];
  hit_resource_ids: string[];
  failed_resource_ids: string[];
  reason_codes: string[];
  duration_ms: number;
}
export interface AnswerDeltaEvent {
  type: "answer_delta";
  content: string;
}
export interface TableEvent {
  type: "table";
  columns: string[];
  rows: unknown[][];
  table_name?: string | null;
  presentation?: TablePresentationMeta | null;
  source?: TableSourceMeta | null;
}

export interface TablePresentationMeta {
  version: "table-presentation.v1";
  progressive_reveal: boolean;
  row_batch_size: number;
}

export interface TableSourceMeta {
  version: "table-source.v1";
  source_kind: "database" | "analytics";
  source_profile: "smoke" | "validation_snapshot" | "production";
  source_id: string;
  source_name?: string | null;
}
export interface CitationsEvent {
  type: "citations";
  items: WireCitation[];
}
export interface AnswerViewEvent {
  type: "answer_view";
  view_model: AnswerViewModel;
}
export interface ReportSummaryEvent {
  type: "report_summary";
  schema_version: "report-delivery-progress.v1";
  view_model: Extract<AnswerViewModel, { schema_version: "answer-view-model.v2" }>;
}
export interface ExecutionTaskProgressV2 {
  schema_version: "execution-task-progress.v2";
  request_id: string;
  agent_run_id: string | null;
  sequence: number;
  plan_revision: number;
  phase: "planning" | "execution" | "evidence" | "analysis" | "delivery";
  status: "running" | "completed" | "limited" | "refused" | "failed" | "cancelled";
  started_at?: string | null;
  elapsed_ms?: number | null;
  operations?: ExecutionOperationProgressV2[];
  omitted_operation_count?: number;
  supervisor_plan?: SupervisorTaskPlanProjectionV1 | null;
  supervisor_state?: SupervisorTaskStateProjectionV1 | null;
  nodes: {
    node_id: string;
    ordinal: number;
    status: "pending" | "running" | "completed" | "failed" | "cancelled" | "blocked";
  }[];
}
export interface SupervisorGoalProjectionV1 {
  schema_version: "supervisor-goal-projection.v1";
  ordinal: number;
  goal_id: string;
  requirement_id: string;
  goal_type: string;
  depends_on_goal_ids: string[];
}
export interface SupervisorTaskPlanProjectionV1 {
  schema_version: "supervisor-task-plan-projection.v1";
  plan_hash: string;
  plan_revision: 1;
  goals: SupervisorGoalProjectionV1[];
}
export interface SupervisorGoalStateProjectionV1 {
  schema_version: "supervisor-goal-state-projection.v1";
  ordinal: number;
  goal_id: string;
  requirement_id: string;
  goal_type: string;
  depends_on_goal_ids: string[];
  status: "pending" | "ready" | "running" | "completed" | "empty" | "refused" | "failed" | "cancelled" | "blocked";
  result_hash?: string | null;
  reason_code?: string | null;
}
export interface SupervisorTaskStateProjectionV1 {
  schema_version: "supervisor-task-state-projection.v1";
  request_id: string;
  agent_run_id: string;
  attempt: number;
  plan_hash: string;
  plan_revision: 1;
  goals: SupervisorGoalStateProjectionV1[];
  evidence_status: "pending" | "running" | "completed" | "limited" | "refused" | "failed" | "cancelled";
  analysis_status: "pending" | "running" | "completed" | "limited" | "refused" | "failed" | "cancelled";
  delivery_status: "pending" | "running" | "completed" | "limited" | "refused" | "failed" | "cancelled";
  answer_view_hash?: string | null;
  content_hash: string;
}
export const executionOperationActors = ["supervisor", "sales", "logistics", "rag"] as const;
export type BusinessObservationV1 =
  | { kind: "orders" | "shipments" | "excerpts" | "metrics" | "monthly_rows"; count: number; unmatched?: null }
  | { kind: "matches"; count: number; unmatched: number };

export interface ExecutionOperationProgressV2 {
  observation?: BusinessObservationV1 | null;
  record_only?: boolean;
  operation_id: string;
  actor?: (typeof executionOperationActors)[number] | null;
  parent_operation_id?: string | null;
  tool_name?: string | null;
  ordinal: number;
  kind: "read" | "query" | "analyze" | "verify" | "write";
  status: "pending" | "running" | "completed" | "failed" | "cancelled" | "blocked";
  label: string;
  detail?: string | null;
  source_ref?: string | null;
  source_name?: string | null;
  started_at?: string | null;
  finished_at?: string | null;
  elapsed_ms?: number | null;
  reason_code?: string | null;
}
export interface VerifiedSectionEvent {
  type: "verified_section";
  schema_version: "verified-section-stream.v1";
  request_id: string;
  trace_id: string;
  sequence: number;
  section: {
    schema_version: "verified-section-view.v1";
    section_id: string;
    analysis_input_ref: { artifact_id: string; revision: number; artifact_hash: string };
    finding: KeyFindingItemV1;
    citations: CitationItemV2[];
  };
}

export interface TaskProgressEvent {
  type: "task_progress";
  progress: ExecutionTaskProgressV2;
}
export interface WarningEvent {
  type: "warning";
  code: string;
  message: string;
}
export interface ErrorEvent {
  type: "error";
  code: string;
  message: string;
}
export interface DoneEvent {
  type: "done";
  message_id?: string | null;
  request_id: string;
  latency_ms: number;
}

export type ChatEvent =
  | StartEvent
  | ContextEvent
  | RouteEvent
  | RetrievalEvent
  | AnswerDeltaEvent
  | TableEvent
  | CitationsEvent
  | AnswerViewEvent
  | DeliveryChunkEvent
  | VerifiedSectionEvent
  | ReportSummaryEvent
  | TaskProgressEvent
  | OfficeSkillRunEventV1
  | AgentFilesEvent
  | WarningEvent
  | ErrorEvent
  | DoneEvent;
