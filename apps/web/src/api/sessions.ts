// Server-side sessions API client (P1-2). No API key: gated only by
// FF_V2_CHAT_API, same surface as /api/chat. Every call is meant to be used
// best-effort by the stores — callers decide how to fall back on failure.
import type { RouteClarification } from "@/types/events";
import type { MessageFeedbackState, MessageFeedbackWrite } from "@shared/message-feedback";
import type { PendingTaskViewV1, RecoverPendingTaskRequestV1 } from "@/types/sessions";
import type {
  AppendMessageRequest,
  ConversationTitleSuggestionDTO,
  ConversationTitleSuggestionRequest,
  CreateSessionRequest,
  MessageDTO,
  RenameSessionRequest,
  ServerSessionType,
  SessionMemoryCapabilityDTO,
  SessionDTO,
  SessionNetworkUpdateDTO,
  UpdateSessionNetworkBindingRequest,
} from "@/types/sessions";

export class SessionsApiError extends Error {
  constructor(
    message: string,
    readonly status: number,
  ) {
    super(message);
    this.name = "SessionsApiError";
  }
}

async function getJson<T>(url: string, apiKey?: string, signal?: AbortSignal): Promise<T> {
  const res = await fetch(url, {
    headers: apiKey ? { "X-API-Key": apiKey } : undefined,
    signal,
  });
  if (!res.ok) {
    throw new SessionsApiError(await res.text(), res.status);
  }
  return (await res.json()) as T;
}

async function send<T>(
  url: string,
  method: "POST" | "PUT" | "PATCH" | "DELETE",
  body?: unknown,
  apiKey?: string,
): Promise<T> {
  const res = await fetch(url, {
    method,
    headers: {
      ...(body === undefined ? {} : { "Content-Type": "application/json" }),
      ...(apiKey ? { "X-API-Key": apiKey } : {}),
    },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  if (!res.ok) {
    throw new SessionsApiError(await res.text(), res.status);
  }
  return res.status === 204 ? (undefined as T) : ((await res.json()) as T);
}

export const sessionsApi = {
  feedback: (sessionId: string, messageId: string) =>
    getJson<MessageFeedbackState>(`/api/sessions/${encodeURIComponent(sessionId)}/messages/${encodeURIComponent(messageId)}/feedback`),
  saveFeedback: (sessionId: string, messageId: string, value: MessageFeedbackWrite) =>
    send<MessageFeedbackState>(`/api/sessions/${encodeURIComponent(sessionId)}/messages/${encodeURIComponent(messageId)}/feedback`, "PUT", value),
  pendingTask: (sessionId: string) =>
    getJson<PendingTaskViewV1>(`/api/sessions/${encodeURIComponent(sessionId)}/pending-task`),
  recoverPendingTask: (sessionId: string, request: RecoverPendingTaskRequestV1) =>
    send<RouteClarification>(`/api/sessions/${encodeURIComponent(sessionId)}/pending-task/resume`, "POST", request),
  list: (sessionType?: ServerSessionType, apiKey?: string, signal?: AbortSignal) =>
    getJson<SessionDTO[]>(
      sessionType ? `/api/sessions?session_type=${sessionType}` : "/api/sessions",
      apiKey,
      signal,
    ),
  create: (req: CreateSessionRequest, apiKey?: string) =>
    send<SessionDTO>("/api/sessions", "POST", req, apiKey),
  updateNetworkBinding: (
    sessionId: string,
    req: UpdateSessionNetworkBindingRequest,
    apiKey?: string,
  ) => send<SessionNetworkUpdateDTO>("/api/sessions/" + sessionId + "/network-binding", "PUT", req, apiKey),
  rename: (sessionId: string, req: RenameSessionRequest, apiKey?: string) =>
    send<SessionDTO>(`/api/sessions/${sessionId}`, "PATCH", req, apiKey),
  suggestTitle: (
    sessionId: string,
    req: ConversationTitleSuggestionRequest,
    apiKey?: string,
  ) =>
    send<ConversationTitleSuggestionDTO>(
      `/api/sessions/${sessionId}/title-suggestion`,
      "POST",
      req,
      apiKey,
    ),
  generateTitle: (sessionId: string, firstMessage: string, expectedTitle: string, apiKey?: string) =>
    send<SessionDTO>(`/api/sessions/${encodeURIComponent(sessionId)}/generated-title?expected_title=${encodeURIComponent(expectedTitle)}`,
      "POST", { first_message: firstMessage }, apiKey),
  remove: (sessionId: string, apiKey?: string) =>
    send<void>(`/api/sessions/${sessionId}`, "DELETE", undefined, apiKey),
  listMessages: (sessionId: string, apiKey?: string) =>
    getJson<MessageDTO[]>(`/api/sessions/${sessionId}/messages`, apiKey),
  appendMessage: (sessionId: string, req: AppendMessageRequest, apiKey?: string) =>
    send<MessageDTO>(`/api/sessions/${sessionId}/messages`, "POST", req, apiKey),
  memoryCapability: (sessionId: string, apiKey?: string) =>
    getJson<SessionMemoryCapabilityDTO>(
      `/api/sessions/${sessionId}/memory-capability`,
      apiKey,
    ),
};
