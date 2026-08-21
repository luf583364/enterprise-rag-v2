// Chat DTOs — mirror of apps/api/app/schemas/chat.py.
import type { CitationItem, RouteName } from "./events";

export type ResourceScopeMode = "auto" | "scoped" | "all_authorized";

export interface ChatTurn {
  role: string;
  content: string;
}

export interface ClarificationResume {
  pending_route_state_id: string;
  resume_token: string;
}

export interface ChatRequest {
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
  workspace_mode?: "auto" | "knowledge" | "business";
  routing_trace_id?: string | null;
  client_correlation_id?: string | null;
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
