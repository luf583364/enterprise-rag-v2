// Chat DTOs — mirror of apps/api/app/schemas/chat.py.
import type { WireCitation, RouteName } from "./events";
import type { AnswerMethod } from "./networkPolicy";

export type ResourceScopeMode = "auto" | "scoped" | "all_authorized";
export type ChatDeliveryPreference = "answer" | "analysis" | "report";

export interface OfficeSkillPinV1 {
  skill_id: string;
  revision: number;
  skill_version: string;
  content_hash: string;
}
export interface InstructionSkillSelectionV1 {
  schema_version: "instruction-skill-selection.v1";
  pin: OfficeSkillPinV1;
}
export interface OfficeSkillSelectionV1 {
  pin: OfficeSkillPinV1;
  output_format: "docx" | "pptx" | "xlsx";
  title: string;
  workbook_plan?: OfficeWorkbookPlanV1 | null;
  workbook_proposal_ref?: string | null;
  workbook_proposal_revision?: number | null;
}
export interface OfficeWorkbookProposalV1 {
  schema_version: "office-workbook-plan-proposal.v1";
  proposal_id: string;
  revision: number;
  skill_pin: OfficeSkillPinV1;
  request_id: string;
  trace_id: string;
  actor_id: string;
  workspace_id: string;
  session_id: string;
  release_id: string;
  runtime_data_profile_id: string;
  instruction_sha256: string;
  structures: { source_id: string; source_version: string; content_sha256: string; selection: OfficeWorkbookInputV1; columns: string[] }[];
  plan: OfficeWorkbookPlanV1 | null;
  missing_slots: string[];
  clarifications: string[];
  elapsed_ms: number;
  model_calls_used: number;
  expires_at: string;
}
export interface OfficeWorkbookInputV1 {
  source_id: string;
  role: "baseline" | "source";
  sheet: string;
  header_row: number;
  first_row: number;
  last_row: number;
  first_column: number;
  last_column: number;
  csv_options?: { encoding: "utf-8-sig" | "utf-8" | "gb18030"; delimiter: "comma" | "semicolon" | "tab" } | null;
}
export interface OfficeWorkbookKeyV1 { baseline_column: string; source_id: string; source_column: string }
export interface OfficeWorkbookColumnV1 { source_id: string; source_column: string; output_column: string; baseline_column?: string | null }
export interface OfficeWorkbookPlanV1 {
  schema_version: "office-workbook-plan.v1";
  operation: "concat" | "enrich" | "reconcile";
  output_mode: "new_values" | "baseline_copy";
  inputs: OfficeWorkbookInputV1[];
  keys: OfficeWorkbookKeyV1[];
  columns: OfficeWorkbookColumnV1[];
  write_mode: "append" | "fill_empty" | "overwrite";
  normalization: "none";
}
export type OfficeSkillRunStatusV1 = "queued" | "running" | "verifying" | "succeeded" | "failed" | "cancelling" | "cancelled" | "timed_out";
export interface OfficeSkillArtifactV1 {
  artifact_id: string;
  filename: string;
  media_type: string;
  size_bytes: number;
  sha256: string;
  verified_content_hash: string;
}
export interface OfficeWorkbookSummaryV1 {
  input_rows: number;
  output_rows: number;
  matched_count: number;
  changed_count: number;
  unresolved_count: number;
}
export interface OfficeSkillRunEventV1 {
  type: "office_skill_run";
  contract_version: "office-skill-run.v1";
  request_id: string;
  run_id: string;
  session_id: string;
  status: OfficeSkillRunStatusV1;
  skill_pin: OfficeSkillPinV1;
  artifacts: OfficeSkillArtifactV1[];
  workbook_summary?: OfficeWorkbookSummaryV1 | null;
  error_code: string | null;
}

/** Server-registered files from one bounded agent run; URLs never grant access. */
export interface AgentFilesEvent {
  type: "agent_files";
  run_id: string;
  session_id: string;
  files: { artifact_id: string; filename: string; url: string; sha256: string }[];
}

/** Untrusted exact ref selected from a server-provided AnalysisOutput list. */
export interface RequestedAnalysisOutputRefV2 {
  artifact_id: string;
  artifact_schema_version: string;
  revision: number;
  artifact_hash: string;
}

export interface ChatTurn {
  role: string;
  content: string;
}

export interface ClarificationResume {
  displayed_metric_choice?: { ref: string; question: string };
  displayed_proposal?: { ref: string; question: string };
  pending_route_state_id: string;
  resume_token: string;
  selected_option_id?: string | null;
}

export interface ChatRequest {
  reasoning_effort?: import("./modelAccess").ReasoningEffort | null;
  /** Client preference only; all three fields must accompany controlled requests. */
  network_contract_version?: "network-policy.v1" | null;
  answer_method?: AnswerMethod | null;
  expected_network_binding_revision?: number | null;
  /** Bypass completed attachment analysis reuse and produce a new verified result. */
  attachment_analysis_refresh?: boolean;
  message: string;
  skill_selection?: OfficeSkillSelectionV1 | null;
  instruction_skill_selection?: InstructionSkillSelectionV1 | null;
  session_id?: string;
  kb_id?: string | null;
  resource_scope_mode?: ResourceScopeMode | null;
  resource_ids?: string[];
  /** Opaque actor/session-bound references returned by POST /api/chat/attachments. */
  attachment_refs?: string[];
  collection_name?: string | null;
  history?: ChatTurn[];
  stream?: boolean;
  delivery_preference?: ChatDeliveryPreference;
  requested_analysis_output_ref?: RequestedAnalysisOutputRefV2 | null;
  workspace_mode?: "auto" | "knowledge" | "business";
  routing_trace_id?: string | null;
  client_correlation_id?: string | null;
  execution_progress_version?: "execution-task-progress.v2" | null;
  report_delivery_progress_version?: "report-delivery-progress.v1" | null;
  delivery_stream_version?: "delivery-stream.v1" | "delivery-stream.v2" | null;
  verified_section_stream_version?: "verified-section-stream.v1" | null;
  expected_session_revision?: number | null;
  clarification_resume?: ClarificationResume | null;
}

export interface ChatResponse {
  office_skill_run?: OfficeSkillRunEventV1 | null;
  answer: string;
  table?: unknown | null;
  route: RouteName | "";
  citations: WireCitation[];
  request_id: string;
  clarification?: import("./events").RouteClarification | null;
}
