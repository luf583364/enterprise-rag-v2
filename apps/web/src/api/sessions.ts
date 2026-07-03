// Server-side sessions API client (P1-2). No API key: gated only by
// FF_V2_CHAT_API, same surface as /api/chat. Every call is meant to be used
// best-effort by the stores — callers decide how to fall back on failure.
import type {
  AppendMessageRequest,
  CreateSessionRequest,
  MessageDTO,
  RenameSessionRequest,
  ServerSessionType,
  SessionDTO,
} from "@/types/sessions";

async function getJson<T>(url: string): Promise<T> {
  const res = await fetch(url);
  if (!res.ok) {
    throw new Error(`${res.status} ${await res.text()}`);
  }
  return (await res.json()) as T;
}

async function send<T>(
  url: string,
  method: "POST" | "PATCH" | "DELETE",
  body?: unknown,
): Promise<T> {
  const res = await fetch(url, {
    method,
    headers: body === undefined ? undefined : { "Content-Type": "application/json" },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  if (!res.ok) {
    throw new Error(`${res.status} ${await res.text()}`);
  }
  return res.status === 204 ? (undefined as T) : ((await res.json()) as T);
}

export const sessionsApi = {
  list: (sessionType?: ServerSessionType) =>
    getJson<SessionDTO[]>(
      sessionType ? `/api/sessions?session_type=${sessionType}` : "/api/sessions",
    ),
  create: (req: CreateSessionRequest) => send<SessionDTO>("/api/sessions", "POST", req),
  rename: (sessionId: string, req: RenameSessionRequest) =>
    send<SessionDTO>(`/api/sessions/${sessionId}`, "PATCH", req),
  remove: (sessionId: string) => send<void>(`/api/sessions/${sessionId}`, "DELETE"),
  listMessages: (sessionId: string) => getJson<MessageDTO[]>(`/api/sessions/${sessionId}/messages`),
  appendMessage: (sessionId: string, req: AppendMessageRequest) =>
    send<MessageDTO>(`/api/sessions/${sessionId}/messages`, "POST", req),
};
