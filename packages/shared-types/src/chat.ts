// Chat DTOs — mirror of apps/api/app/schemas/chat.py.
import type { CitationItem, RouteName } from "./events";
import type { AnswerMethod } from "./networkPolicy";

export type ResourceScopeMode = "auto" | "scoped" | "all_authorized";
export type ChatDeliveryPreference = "answer" | "analysis" | "report";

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
  expected_session_revision?: number | null;
  clarification_resume?: ClarificationResume | null;
}

export interface ChatResponse {
  answer: string;
  table?: unknown | null;
  route: RouteName | "";
  citations: CitationItem[];
  request_id: string;
  clarification?: import("./events").RouteClarification | null;
}
