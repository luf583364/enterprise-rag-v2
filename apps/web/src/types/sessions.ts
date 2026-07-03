// Server-side session/message DTOs (P1-2). Mirror app/schemas/sessions.py
// (single source of truth: the backend DTO; keep in sync per iron law #10).
import type { CitationItem } from "@/types/events";

export type ServerSessionType = "dialogue" | "qa";

export interface SessionDTO {
  session_id: string;
  session_type: ServerSessionType;
  title: string;
  created_at: string;
  updated_at: string;
}

export interface CreateSessionRequest {
  session_type: ServerSessionType;
  title?: string;
  session_id?: string;
}

export interface RenameSessionRequest {
  title: string;
}

export interface MessageDTO {
  message_id: string;
  session_id: string;
  role: "user" | "assistant";
  content: string;
  citations: CitationItem[] | null;
  request_id: string | null;
  created_at: string;
}

export interface AppendMessageRequest {
  role: "user" | "assistant";
  content: string;
  citations?: CitationItem[] | null;
  request_id?: string | null;
}
