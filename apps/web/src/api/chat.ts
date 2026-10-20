import type { ChatEvent, ChatRequest, ChatResponse } from "@/types/events";
import { SseContractError, SseParser } from "@/utils/sseParser";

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
    const response = await fetch("/api/chat", {
      method: "POST",
      headers: {
        Accept: "text/event-stream",
        "Content-Type": "application/json",
        ...(options.apiKey ? { "X-API-Key": options.apiKey } : {}),
      },
      body: JSON.stringify({ ...request, stream: true }),
      signal,
    });

    if (!response.ok) {
      throw new ChatApiError(await response.text(), response.status);
    }
    if (isJsonResponse(response)) {
      emitJsonChatResponse(request, (await response.json()) as ChatResponse, options.onEvent);
      return { status: response.status };
    }
    if (!response.body) {
      throw new Error("Chat stream response has no body");
    }

    const parser = new SseParser();
    const decoder = new TextDecoder();
    reader = response.body.getReader();
    let unpaintedCharacters = 0;

    while (true) {
      armTimeout();
      const { done, value } = await reader.read();
      clearTimeout(idleTimer);
      signal.throwIfAborted();
      // Deliver a final unterminated block before enforcing the mandatory done
      // event, so an interrupted response retains the text already received.
      const chunk = done ? `${decoder.decode()}\n\n` : decoder.decode(value, { stream: true });
      const events = parser.feed(chunk);
      // Pace short bursts so they remain readable; increase the batch for long
      // bursts instead of making a large answer take minutes to reveal.
      const charactersPerFrame = Math.max(4, Math.ceil(events.reduce(
        (total, event) => total + (event.type === "answer_delta" ? event.content.length : 0), 0,
      ) / 120));
      for (const event of events) {
        if (event.type !== "answer_delta" && unpaintedCharacters) {
          await yieldForStreamPaint(signal, Math.ceil(unpaintedCharacters / charactersPerFrame));
          unpaintedCharacters = 0;
        }
        signal.throwIfAborted();
        options.onEvent(event);
        if (event.type === "answer_delta") {
          unpaintedCharacters += event.content.length;
          if (unpaintedCharacters >= Math.max(64, charactersPerFrame * 2)) {
            await yieldForStreamPaint(signal, Math.ceil(unpaintedCharacters / charactersPerFrame));
            unpaintedCharacters = 0;
          }
        }
        if (event.type === "done") {
          parser.finish();
          cancelReader();
          return { status: response.status };
        }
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

async function yieldForStreamPaint(signal?: AbortSignal, frames = 2): Promise<void> {
  if (typeof document === "undefined" || document.visibilityState === "hidden" ||
      typeof requestAnimationFrame !== "function" || signal?.aborted) return;
  // A network read can contain the entire verified answer and done. Vue's
  // microtask flush alone cannot paint between them. This is display pacing
  // of received, verified text, not a model token stream or a reasoning trace.
  await new Promise<void>((resolve) => {
    let frame = 0;
    const finish = () => {
      cancelAnimationFrame(frame);
      signal?.removeEventListener("abort", finish);
      document.removeEventListener("visibilitychange", hidden);
      resolve();
    };
    const hidden = () => { if (document.visibilityState === "hidden") finish(); };
    signal?.addEventListener("abort", finish, { once: true });
    document.addEventListener("visibilitychange", hidden);
    const paint = () => {
      if (--frames <= 0) finish();
      else frame = requestAnimationFrame(paint);
    };
    frames = Math.max(2, frames);
    frame = requestAnimationFrame(paint);
  });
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
    return chatResponseFromEvents(parseSseText(await response.text()));
  }
  return (await response.json()) as ChatResponse;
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

function chatResponseFromEvents(events: ChatEvent[]): ChatResponse {
  let route: ChatResponse["route"] = "";
  let table: unknown | null = null;
  let requestId = "";
  const answerParts: string[] = [];
  let citations: ChatResponse["citations"] = [];
  let clarification: ChatResponse["clarification"] = null;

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
    } else if (event.type === "answer_delta") {
      answerParts.push(event.content);
    } else if (event.type === "citations") {
      citations = event.items;
    } else if (event.type === "done") {
      requestId = event.request_id;
    }
  }

  return {
    answer: answerParts.join(""),
    table,
    route,
    citations,
    request_id: requestId,
    clarification,
  };
}
