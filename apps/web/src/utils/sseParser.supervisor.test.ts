import { readFileSync, readdirSync } from "node:fs";
import { join } from "node:path";
import { createPinia, setActivePinia } from "pinia";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { ChatEvent } from "@/types/events";
import { streamChat } from "@/api/chat";
import { SseParser } from "./sseParser";

const sessions = vi.hoisted(() => ({
  list: vi.fn(), listMessages: vi.fn(), create: vi.fn(), appendMessage: vi.fn(),
  memoryCapability: vi.fn(), generateTitle: vi.fn(), rename: vi.fn(),
}));
vi.mock("@/api/sessions", () => ({
  sessionsApi: sessions, SessionsApiError: class extends Error {},
}));
import { useChatStore } from "@/stores/chat";

interface Replay {
  name: string;
  events: ChatEvent[];
  expected: string;
}

const captured: ChatEvent[] = [
  {
    type: "start", request_id: "req-1", session_id: "session-1",
    timestamp: "2026-11-17T13:56:04.481141+00:00",
  },
  { type: "done", request_id: "req-1", latency_ms: 2442, message_id: null },
];
const evidenceDir = process.env.SUPERVISOR_SSE_EVIDENCE_DIR;
const replays: Replay[] = evidenceDir
  ? readdirSync(evidenceDir).filter(name => name.endsWith(".json")).map(name =>
    JSON.parse(readFileSync(join(evidenceDir, name), "utf8")) as Replay)
  : [{ name: "captured-terminal-projection", events: captured, expected: "success" }];
const modes = ["whole", "event", "byte"] as const;
type Mode = typeof modes[number];

function chunks(events: ChatEvent[], mode: Mode, newline = "\n"): Uint8Array[] {
  const frames = events.map(event =>
    `event: ${event.type}${newline}data: ${JSON.stringify(event)}${newline}${newline}`);
  const encoder = new TextEncoder();
  if (mode === "whole") return [encoder.encode(frames.join(""))];
  const encoded = frames.map(frame => encoder.encode(frame));
  return mode === "event" ? encoded
    : encoded.flatMap(frame => Array.from(frame, byte => Uint8Array.of(byte)));
}

function response(events: ChatEvent[], mode: Mode, newline = "\n"): Response {
  return new Response(new ReadableStream({
    start(controller) {
      for (const chunk of chunks(events, mode, newline)) controller.enqueue(chunk);
      controller.close();
    },
  }), { headers: { "Content-Type": "text/event-stream" } });
}

function sessionId(events: ChatEvent[]): string {
  const start = events.find(event => event.type === "start");
  if (start?.type !== "start" || !start.session_id) throw new Error("capture missing session");
  return start.session_id;
}

function deferred<Value>() {
  let resolve!: (value: Value) => void;
  const promise = new Promise<Value>(complete => { resolve = complete; });
  return { promise, resolve };
}

beforeEach(() => {
  setActivePinia(createPinia());
  vi.resetAllMocks();
  sessions.list.mockResolvedValue([]);
  sessions.listMessages.mockResolvedValue([]);
  sessions.create.mockImplementation(async session_id => ({
    session_id, session_type: "dialogue", title: session_id, message_revision: 0,
    created_at: "2026-11-17T00:00:00Z", updated_at: "2026-11-17T00:00:00Z",
  }));
  sessions.appendMessage.mockResolvedValue({});
  sessions.memoryCapability.mockImplementation(async session_id => ({
    session_id, enabled: true, mode: "primary", session_revision: 0, turn_state: "ready",
    client_history_required: false, client_message_writes_allowed: false,
    expected_revision_required: true,
  }));
});

afterEach(() => { vi.unstubAllGlobals(); });

describe("captured Supervisor SSE", () => {
  it.each(replays)("$name has one terminal done and no later business event", ({ events }) => {
    const terminal = events.findIndex(event => event.type === "done");
    expect(terminal).toBe(events.length - 1);
    expect(events.filter(event => event.type === "done")).toHaveLength(1);
    expect(events[0].type).toBe("start");
  });

  const partitionCases = replays.flatMap(replay => modes.flatMap(mode =>
    ["\n", "\r\n"].map(newline => ({ ...replay, mode, newline }))));
  it.each(partitionCases)("$name preserves every event with $mode / %j", async ({
    events, mode, newline,
  }) => {
    const parser = new SseParser();
    const decoder = new TextDecoder();
    const parsed = chunks(events, mode, newline).flatMap(chunk =>
      parser.feed(decoder.decode(chunk, { stream: true })));
    parsed.push(...parser.feed(decoder.decode()), ...parser.finish());
    expect(parsed).toEqual(events);
    vi.stubGlobal("fetch", vi.fn(async () => response(events, mode, newline)));
    const received: ChatEvent[] = [];
    await expect(streamChat({
      message: "回放已保存的受控任务", session_id: sessionId(events),
    }, { onEvent: event => received.push(event) })).resolves.toEqual({ status: 200 });
    expect(received).toEqual(events);
  });

  it.each(replays)("$name rejects a received business event after done", ({ events }) => {
    const parser = new SseParser();
    parser.feed(new TextDecoder().decode(chunks(events, "whole")[0]));
    parser.finish();
    const late = events.find(event => event.type === "answer_delta"
      || event.type === "task_progress") ?? events[0];
    expect(() => parser.feed(new TextDecoder().decode(chunks([late], "whole")[0])))
      .toThrow("event emitted after done");
  });

  it.each(replays.flatMap(replay => modes.map(mode => ({ ...replay, mode }))))(
    "$name produces the same chat message with $mode chunks", async ({ events, expected, mode }) => {
      vi.stubGlobal("fetch", vi.fn(async () => response(events, mode)));
      const store = useChatStore();
      store.selectSession(sessionId(events));
      await store.sendMessage("回放已保存的受控任务");
      const message = store.messages.at(-1)!;
      expect(message.status).toBe(expected === "permission_denied" ? "error" : "complete");
      const answer = events.filter(event => event.type === "answer_delta")
        .map(event => event.content).join("");
      if (answer) expect(message.content).toBe(answer);
      else expect(message.content).not.toBe("");
      const citations = events.find(event => event.type === "citations");
      if (citations?.type === "citations") expect(message.citations).toEqual(citations.items);
      const progress = events.filter(event => event.type === "task_progress").at(-1);
      if (progress?.type === "task_progress") expect(message.executionProgress).toEqual(progress.progress);
      expect(store.isStreaming).toBe(false);
    },
  );

  it.each(replays)("$name ignores already pending bytes and done after local cancellation", async ({
    events,
  }) => {
    const split = Math.max(1, events.findIndex(event => event.type === "answer_delta") + 1);
    const waiting = deferred<void>();
    const late = deferred<ReadableStreamReadResult<Uint8Array>>();
    let first = true;
    const reader = {
      read: vi.fn(() => {
        if (first) {
          first = false;
          return Promise.resolve({ done: false, value: chunks(events.slice(0, split), "whole")[0] });
        }
        waiting.resolve();
        return late.promise;
      }),
      cancel: vi.fn(async () => {}),
      releaseLock: vi.fn(),
    };
    const stream = new Response(null, { headers: { "Content-Type": "text/event-stream" } });
    Object.defineProperty(stream, "body", { value: { getReader: () => reader } });
    vi.stubGlobal("fetch", vi.fn(async () => stream));
    const store = useChatStore();
    store.selectSession(sessionId(events));
    const pending = store.sendMessage("回放并停止受控任务");
    await waiting.promise;
    store.abortStream();
    const stopped = store.messages.at(-1)!;
    const content = stopped.content;
    const latency = stopped.traceSnapshot?.latencyMs;
    expect(stopped.status).toBe("error");
    late.resolve({ done: false, value: chunks(events.slice(split), "whole")[0] });
    await pending;
    expect(stopped.content).toBe(content);
    expect(stopped.status).toBe("error");
    expect(stopped.traceSnapshot?.latencyMs).toBe(latency);
    expect(store.isStreaming).toBe(false);
    expect(reader.cancel).toHaveBeenCalled();
    expect(reader.releaseLock).toHaveBeenCalledOnce();
  });
});
