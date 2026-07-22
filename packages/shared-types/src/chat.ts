// Chat DTOs — mirror of apps/api/app/schemas/chat.py.
import type { CitationItem, RouteName } from "./events";

export interface ChatTurn {
  role: string;
  content: string;
}

export interface ChatRequest {
  message: string;
  session_id?: string;
  kb_id?: string | null;
  collection_name?: string | null;
  history?: ChatTurn[];
  stream?: boolean;
  workspace_mode?: "knowledge" | "business";
  routing_trace_id?: string | null;
  client_correlation_id?: string | null;
  expected_session_revision?: number | null;
}

export interface ChatResponse {
  answer: string;
  table?: unknown | null;
  route: RouteName | "";
  citations: CitationItem[];
  request_id: string;
}
