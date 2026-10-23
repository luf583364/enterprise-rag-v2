// Chat DTOs — mirror of apps/api/app/schemas/chat.py.
import type { CitationItem, RouteName } from "./events";
import type { AnswerMethod } from "./networkPolicy";

export type ResourceScopeMode = "auto" | "scoped" | "all_authorized";
export type ChatDeliveryPreference = "answer" | "analysis" | "report";

export interface OfficeSkillPinV1 {
  skill_id: string;
  revision: number;
  skill_version: string;
  content_hash: string;
}
export interface OfficeSkillSelectionV1 {
  pin: OfficeSkillPinV1;
  output_format: "docx" | "pptx" | "xlsx";
  title: string;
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
export interface OfficeSkillRunEventV1 {
  type: "office_skill_run";
  contract_version: "office-skill-run.v1";
  request_id: string;
  run_id: string;
  session_id: string;
  status: OfficeSkillRunStatusV1;
  skill_pin: OfficeSkillPinV1;
  artifacts: OfficeSkillArtifactV1[];
  error_code: string | null;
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
  pending_route_state_id: string;
  resume_token: string;
  selected_option_id?: string | null;
}

export interface ChatRequest {
  /** Client preference only; all three fields must accompany controlled requests. */
  network_contract_version?: "network-policy.v1" | null;
  answer_method?: AnswerMethod | null;
  expected_network_binding_revision?: number | null;
  /** Bypass completed attachment analysis reuse and produce a new verified result. */
  attachment_analysis_refresh?: boolean;
  message: string;
  skill_selection?: OfficeSkillSelectionV1 | null;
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
  delivery_stream_version?: "delivery-stream.v1" | null;
  expected_session_revision?: number | null;
  clarification_resume?: ClarificationResume | null;
}

export interface ChatResponse {
  office_skill_run?: OfficeSkillRunEventV1 | null;
  answer: string;
  table?: unknown | null;
  route: RouteName | "";
  citations: CitationItem[];
  request_id: string;
  clarification?: import("./events").RouteClarification | null;
}
