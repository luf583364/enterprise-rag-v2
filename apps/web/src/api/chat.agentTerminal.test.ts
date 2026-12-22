import { readFileSync, readdirSync } from "node:fs";
import { join } from "node:path";
import { afterEach, expect, it, vi } from "vitest";
import { streamChat } from "@/api/chat";
import { runBusinessTurn } from "@/api/business";
import type { ChatEvent } from "@/types/events";

afterEach(() => { vi.unstubAllGlobals(); });

const start = { type: "start", request_id: "terminal", session_id: "owned-session", timestamp: "2026-11-14T00:00:00Z" } as const;
const answer = { type: "answer_delta", content: "已核验的中文内容。" } as const;
const done = { type: "done", request_id: "terminal", latency_ms: 1 } as const;
const cases: { name: string; events: ChatEvent[]; expected: string }[] = [
  { name: "completed", events: [start, answer, done], expected: "success" },
  { name: "failed", events: [start, answer, { type: "error", code: "SYNTHETIC_FAILURE", message: "本次未完成" }, done], expected: "failed" },
  { name: "unconfirmed", events: [start, answer], expected: "failed" },
];
// Optional replay of actual isolated backend journals, without a production dependency on test output.
const evidenceDir = process.env.AGENT_TERMINAL_EVIDENCE_DIR;
if (evidenceDir) for (const name of readdirSync(evidenceDir).filter(name => name.endsWith(".json"))) {
  cases.push({ name, ...JSON.parse(readFileSync(join(evidenceDir, name), "utf8")) });
}

function response(events: { type: string }[], split: string) {
  const encoder = new TextEncoder();
  const frames = events.map(event => `event: ${event.type}\ndata: ${JSON.stringify(event)}\n\n`);
  let chunks = frames.map(frame => encoder.encode(frame));
  if (split === "whole") chunks = [encoder.encode(frames.join(""))];
  if (split === "byte") chunks = chunks.flatMap(chunk => Array.from(chunk, byte => Uint8Array.of(byte)));
  return new Response(new ReadableStream({ start(controller) {
    chunks.forEach(chunk => controller.enqueue(chunk));
    controller.close();
  } }), { headers: { "Content-Type": "text/event-stream" } });
}

it.each(cases.flatMap(test => ["whole", "event", "byte"].map(split => ({ ...test, split }))))(
  "$name: identical outcome with $split chunks", async ({ events, expected, split }) => {
    vi.stubGlobal("fetch", vi.fn(async () => response(events, split)));
    const received: ChatEvent[] = [];
    const sessionId = events.find(event => event.type === "start")!.session_id!;
    const transport = streamChat({ message: "查看结果", session_id: sessionId }, { onEvent: event => received.push(event) });
    if (events.at(-1)?.type === "done") {
      await expect(transport).resolves.toEqual({ status: 200 });
      expect(received).toEqual(events);
    } else await expect(transport).rejects.toMatchObject({ code: "stream_incomplete" });
    const result = await runBusinessTurn({ message: "查看结果", sessionId, history: [] });
    expect(result.status).toBe(expected);
    expect(result.diagnostics.error_code).not.toBe("sse_contract_invalid");
  },
);

it("keeps strict rejection of business events after done in a received block", async () => {
  vi.stubGlobal("fetch", vi.fn(async () => response([start, done, answer], "whole")));
  await expect(streamChat({ message: "查看结果", session_id: "owned-session" }, { onEvent: () => {} }))
    .rejects.toMatchObject({ code: "sse_contract_invalid" });
});

it.each(["missing explanation", "foreign completion", "missing completion"])(
  "keeps an incomplete rejection distinguishable from a business failure: %s", async scenario => {
    const events: ChatEvent[] = [
      start,
      { type: "task_progress", progress: { schema_version: "execution-task-progress.v2", request_id: start.request_id,
        agent_run_id: null, sequence: 1, plan_revision: 0, phase: "execution", status: "failed", nodes: [] } },
      { type: "route", route: "clarify", reason: "TOOL_TIMEOUT", terminal_stage: "execution",
        flags: { route_plan_disposition: "reject" } },
    ];
    if (scenario !== "missing explanation") events.push(answer);
    if (scenario !== "missing completion") events.push({ ...done, request_id: scenario === "foreign completion" ? "another" : start.request_id });
    vi.stubGlobal("fetch", vi.fn(async () => response(events, "event")));
    const result = await runBusinessTurn({ message: "查看结果", sessionId: start.session_id, history: [] });
    expect(result.diagnostics.error_code).toBe("stream_incomplete");
  },
);
