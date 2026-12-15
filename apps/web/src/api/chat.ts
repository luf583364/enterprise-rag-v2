import type { ChatEvent, ChatRequest, ChatResponse } from "@/types/events";
import { SseContractError, SseParser, validateOfficeSkillRun } from "@/utils/sseParser";

export const AGENT_SCOPE_CHANGED = "agent_scope_changed";

// Transport silence only; active task heartbeats keep server-owned budgets in charge.
const STREAM_IDLE_TIMEOUT_MS = 90_000;

export type OrdinaryChatRequest = Omit<
  ChatRequest,
  "kb_id" | "resource_ids" | "resource_scope_mode" | "collection_name"
> & {
  attachment_refs?: string[];
};

export interface StreamChatOptions {
  apiKey?: string;
  signal?: AbortSignal;
  onEvent: (event: ChatEvent) => void;
  observeRunId?: string;
  onRun?: (runId: string) => void;
}

export interface StreamChatResult {
  status: number;
}

export class ChatApiError extends Error {
  constructor(
    message: string,
    readonly status: number,
  ) {
    super(message);
    this.name = "ChatApiError";
  }
}

export async function streamChat(
  request: OrdinaryChatRequest,
  options: StreamChatOptions,
): Promise<StreamChatResult> {
  const controller = new AbortController();
  const signal = controller.signal;
  let reader: ReadableStreamDefaultReader<Uint8Array> | undefined;
  let idleTimer: ReturnType<typeof setTimeout> | undefined;
  const forwardAbort = () => controller.abort(options.signal?.reason);
  const cancelReader = () => { void reader?.cancel(signal.reason).catch(() => {}); };
  const armTimeout = () => {
    clearTimeout(idleTimer);
    idleTimer = setTimeout(() => controller.abort(new SseContractError(
      "连接长时间没有返回新数据，已停止等待。本次结果尚未确认，请查看任务状态后再决定是否重试。", "stream_timeout",
    )), STREAM_IDLE_TIMEOUT_MS);
  };
  if (options.signal?.aborted) forwardAbort();
  else options.signal?.addEventListener("abort", forwardAbort, { once: true });
  signal.addEventListener("abort", cancelReader, { once: true });

  try {
    signal.throwIfAborted();
    armTimeout();
    const url = options.observeRunId ? `/api/chat/agent-runs/${encodeURIComponent(options.observeRunId)}/events` : "/api/chat";
    const init = {
      method: options.observeRunId ? "GET" : "POST",
      headers: {
        Accept: "text/event-stream",
        "Content-Type": "application/json",
        ...(options.apiKey ? { "X-API-Key": options.apiKey } : {}),
      },
      body: options.observeRunId ? undefined : JSON.stringify({ ...request, stream: true }),
      signal,
    };
    let response = await fetch(url, init);
    let legacyPresentation = false;
    const onEvent = (event: ChatEvent) => {
      options.onEvent(event);
      if (event.type === "start" && legacyPresentation) {
        options.onEvent({ type: "warning", code: "delivery_stream_legacy", message: "当前服务使用兼容展示；更新服务后可使用新版分段呈现。" });
      }
    };
    if (!options.observeRunId && request.delivery_stream_version === "delivery-stream.v2" && response.status === 422) {
      const detail = (await response.clone().json().catch(() => null))?.detail;
      // Only a pre-execution schema rejection can be renegotiated; never retry an executing task.
      if (Array.isArray(detail) && detail.length === 1 && detail[0]?.type === "literal_error"
        && JSON.stringify(detail[0].loc) === '["body","delivery_stream_version"]'
        && detail[0].ctx?.expected === "'delivery-stream.v1'") {
        signal.throwIfAborted();
        response = await fetch(url, { ...init, body: JSON.stringify({ ...request, stream: true, delivery_stream_version: "delivery-stream.v1" }) });
        legacyPresentation = true;
      }
    }

    if (!response.ok) {
      throw new ChatApiError(await response.text(), response.status);
    }
    const runId = response.headers.get("X-Agent-Run-ID");
    if (runId) options.onRun?.(runId);
    if (isJsonResponse(response)) {
      emitJsonChatResponse(request, (await response.json()) as ChatResponse, onEvent);
      return { status: response.status };
    }
    if (!response.body) {
      throw new Error("Chat stream response has no body");
    }

    const parser = new SseParser();
    const decoder = new TextDecoder();
    reader = response.body.getReader();

    while (true) {
      armTimeout();
      const { done, value } = await reader.read();
      clearTimeout(idleTimer);
      signal.throwIfAborted();
      // Deliver a final unterminated block before enforcing the mandatory done
      // event, so an interrupted response retains the text already received.
      const chunk = done ? `${decoder.decode()}\n\n` : decoder.decode(value, { stream: true });
      const events = parser.feed(chunk);
      for (const event of events) {
        signal.throwIfAborted();
        if (event.type === "office_skill_run" && event.session_id !== (request.session_id ?? "default")) {
          throw new SseContractError("Office task session identity changed");
        }
        if (event.type === "agent_files" && (event.session_id !== request.session_id ||
            event.run_id !== (options.observeRunId ?? runId))) {
          throw new SseContractError("Agent download run identity changed");
        }
        onEvent(event);
        if ((runId || options.observeRunId) && event.type === "error" && event.code === AGENT_SCOPE_CHANGED) {
          cancelReader();
          return { status: response.status };
        }
        if (event.type === "done") {
          parser.finish();
          cancelReader();
          return { status: response.status };
        }
      }
      // Bounded runs commit the failure before publishing it. Deliver done if it arrived in the same chunk.
      if ((runId || options.observeRunId) && events.some(event => event.type === "error")) {
        cancelReader();
        return { status: response.status };
      }
      if (done) {
        for (const event of parser.finish()) options.onEvent(event);
        return { status: response.status };
      }
    }
  } catch (error) {
    cancelReader();
    throw signal.aborted ? signal.reason : error;
  } finally {
    clearTimeout(idleTimer);
    options.signal?.removeEventListener("abort", forwardAbort);
    signal.removeEventListener("abort", cancelReader);
    reader?.releaseLock();
  }
}

export async function postChat(request: OrdinaryChatRequest): Promise<ChatResponse> {
  // `postChat` is a legacy, non-production convenience call. Keep it on the
  // ordinary-chat contract even if an untyped caller supplies stale V1/V2
  // resource-selection fields at runtime.
  const ordinaryRequest = { ...(request as ChatRequest) };
  delete ordinaryRequest.kb_id;
  delete ordinaryRequest.resource_ids;
  delete ordinaryRequest.resource_scope_mode;
  delete ordinaryRequest.collection_name;
  const response = await fetch("/api/chat", {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
    },
    body: JSON.stringify({ ...ordinaryRequest, stream: false }),
  });

  if (!response.ok) {
    throw new Error(await response.text());
  }
  if (isEventStreamResponse(response)) {
    return chatResponseFromEvents(parseSseText(await response.text()), request);
  }
  const result = (await response.json()) as ChatResponse;
  validateOfficeResponse(request, result);
  return result;
}

function isJsonResponse(response: Response): boolean {
  return response.headers.get("content-type")?.includes("application/json") ?? false;
}

function isEventStreamResponse(response: Response): boolean {
  return response.headers.get("content-type")?.includes("text/event-stream") ?? false;
}

function emitJsonChatResponse(
  request: ChatRequest,
  response: ChatResponse,
  onEvent: (event: ChatEvent) => void,
): void {
  for (const event of eventsFromChatResponse(request, response)) {
    onEvent(event);
  }
}

function eventsFromChatResponse(request: ChatRequest, response: ChatResponse): ChatEvent[] {
  validateOfficeResponse(request, response);
  const requestId = response.request_id || `client-${Date.now()}`;
  const events: ChatEvent[] = [
    {
      type: "start",
      request_id: requestId,
      session_id: request.session_id ?? "default",
      timestamp: new Date().toISOString(),
    },
  ];

  if (response.route) {
    events.push({
      type: "route",
      route: response.route,
      reason: "non_stream_response",
      flags: {},
      clarification: response.clarification ?? null,
    });
  }

  if (response.office_skill_run) events.push(response.office_skill_run);

  const table = tableEventFromResponse(response.table);
  if (table) {
    events.push(table);
  }

  if (response.answer) {
    events.push({ type: "answer_delta", content: response.answer });
  }
  events.push({ type: "citations", items: response.citations ?? [] });
  events.push({ type: "done", request_id: requestId, latency_ms: 0 });
  return events;
}

function tableEventFromResponse(table: unknown): ChatEvent | null {
  if (!table || typeof table !== "object") {
    return null;
  }
  const record = table as Record<string, unknown>;
  if (!Array.isArray(record.columns) || !Array.isArray(record.rows)) {
    return null;
  }
  return {
    type: "table",
    columns: record.columns.map(String),
    rows: record.rows as unknown[][],
    table_name: typeof record.table_name === "string" ? record.table_name : null,
  };
}

function parseSseText(text: string): ChatEvent[] {
  const parser = new SseParser();
  return [...parser.feed(text), ...parser.finish()];
}

function chatResponseFromEvents(events: ChatEvent[], request: ChatRequest): ChatResponse {
  let route: ChatResponse["route"] = "";
  let table: unknown | null = null;
  let requestId = "";
  const answerParts: string[] = [];
  let citations: ChatResponse["citations"] = [];
  let clarification: ChatResponse["clarification"] = null;
  let officeSkillRun: ChatResponse["office_skill_run"];

  for (const event of events) {
    if (event.type === "error") {
      throw Object.assign(new Error(event.message), { code: event.code });
    } else if (event.type === "route") {
      route = event.route;
      clarification = event.clarification ?? null;
    } else if (event.type === "table") {
      table = {
        columns: event.columns,
        rows: event.rows,
        table_name: event.table_name ?? null,
      };
    } else if (event.type === "office_skill_run") {
      officeSkillRun = event;
    } else if (event.type === "answer_delta") {
      answerParts.push(event.content);
    } else if (event.type === "citations") {
      citations = event.items;
    } else if (event.type === "done") {
      requestId = event.request_id;
    }
  }

  const response: ChatResponse = {
    answer: answerParts.join(""),
    table,
    route,
    citations,
    request_id: requestId,
    clarification,
    ...(officeSkillRun ? { office_skill_run: officeSkillRun } : {}),
  };
  validateOfficeResponse(request, response);
  return response;
}

function validateOfficeResponse(request: ChatRequest, response: ChatResponse): void {
  const event = response.office_skill_run;
  if (!event) return;
  validateOfficeSkillRun(event);
  if (event.type !== "office_skill_run" || event.request_id !== response.request_id ||
      event.session_id !== (request.session_id ?? "default")) {
    throw new SseContractError("Office task response identity changed");
  }
}
