// Server-side session/message DTOs (P1-2). Mirror app/schemas/sessions.py
// (single source of truth: the backend DTO; keep in sync per iron law #10).
import type { WireCitation } from "@/types/events";
import type { SupervisorTaskPlanProjectionV1, SupervisorTaskStateProjectionV1 } from "@/types/events";
import type { AnswerViewModel } from "@shared/answer-view-model";
import type { BoundNetworkAvailabilityV1, NetworkPreferenceV1, SessionNetworkBindingV1 } from "@shared/networkPolicy";
export type { PendingTaskViewV1, PendingTaskSummaryV1, RecoverPendingTaskRequestV1 } from "@shared/pending-task";

export type ServerSessionType = "dialogue" | "qa";

export interface SessionDTO {
  session_id: string;
  session_type: ServerSessionType;
  title: string;
  display_title?: string | null;
  message_revision: number;
  created_at: string;
  updated_at: string;
  network_binding?: SessionNetworkBindingV1 | null;
}

export interface SessionNetworkUpdateDTO extends SessionDTO {
  network_availability?: BoundNetworkAvailabilityV1 | null;
}

export interface CreateSessionRequest {
  session_type: ServerSessionType;
  title?: string;
  session_id?: string;
  network_preference?: NetworkPreferenceV1;
}

export interface UpdateSessionNetworkBindingRequest {
  network_preference: NetworkPreferenceV1;
  expected_binding_revision: number;
}

export interface RenameSessionRequest {
  title: string;
}

export interface ConversationTitleSuggestionRequest {
  first_message: string;
}

export interface ConversationTitleSuggestionDTO {
  title: string;
  source: "model" | "fallback";
}

export interface StructuredResultBlockDTO {
  kind: string;
  payload: unknown;
}

export interface MessageStructuredResultV1DTO {
  execution_progress?: import("@shared/events").ExecutionTaskProgressV2 | null;
  supervisor_plan?: SupervisorTaskPlanProjectionV1 | null;
  supervisor_state?: SupervisorTaskStateProjectionV1 | null;
  version: "message-structured-result.v1";
  blocks: StructuredResultBlockDTO[];
  office_skill_run?: import("@shared/chat").OfficeSkillRunEventV1 | null;
  agent_files?: import("@shared/chat").AgentFilesEvent | null;
}

export interface MessageStructuredResultV2DTO {
  execution_progress?: import("@shared/events").ExecutionTaskProgressV2 | null;
  supervisor_plan?: SupervisorTaskPlanProjectionV1 | null;
  supervisor_state?: SupervisorTaskStateProjectionV1 | null;
  version: "message-structured-result.v2";
  shipment_followup?: string | null;
  answer_view_model: AnswerViewModel;
  office_skill_run?: import("@shared/chat").OfficeSkillRunEventV1 | null;
  agent_files?: import("@shared/chat").AgentFilesEvent | null;
  attachment_analysis_request?: { message: string; attachment_refs: string[] } | null;
}

export type MessageStructuredResultDTO =
  | MessageStructuredResultV1DTO
  | MessageStructuredResultV2DTO;

export interface MessageDTO {
  message_id: string;
  session_id: string;
  role: "user" | "assistant";
  content: string;
  citations: WireCitation[] | null;
  structured_result?: MessageStructuredResultDTO | null;
  request_id: string | null;
  ordinal: number | null;
  session_revision: number | null;
  idempotent_replay: boolean;
  delivery_status: "pending" | "complete" | "failed" | null;
  error_code: string | null;
  created_at: string;
}

export interface AppendMessageRequest {
  role: "user" | "assistant";
  content: string;
  citations?: WireCitation[] | null;
  structured_result?: MessageStructuredResultDTO | null;
  request_id?: string | null;
  idempotency_key?: string | null;
  expected_revision?: number | null;
}

export interface SessionMemoryCapabilityDTO {
  session_id: string;
  enabled: boolean;
  mode: "disabled" | "shadow" | "primary";
  session_revision: number;
  turn_state: "ready" | "in_progress";
  client_history_required: boolean;
  client_message_writes_allowed: boolean;
  expected_revision_required: boolean;
}
