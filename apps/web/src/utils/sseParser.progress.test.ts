import { describe, expect, it } from "vitest";
import { SseParser } from "./sseParser";

const start = 'event: start\ndata: {"type":"start","request_id":"r1","session_id":"s1","timestamp":"t"}\n\n';
const progress = { schema_version: "execution-task-progress.v2", request_id: "r1", agent_run_id: null,
  sequence: 1, plan_revision: 0, phase: "planning", status: "running", nodes: [] };
const block = (value: unknown) => `event: task_progress\ndata: ${JSON.stringify({ type: "task_progress", progress: value })}\n\n`;

describe("negotiated progress parser", () => {
  it("accepts progress inside the existing stream and still requires done", () => {
    const parser = new SseParser();
    expect(parser.feed(start + block(progress)).map((e) => e.type)).toEqual(["start", "task_progress"]);
    expect(() => parser.finish()).toThrow();
  });
  it.each([{ ...progress, sequence: 0 }, { ...progress, phase: "raw_tool" },
    { ...progress, nodes: [{ node_id: "secret-kb", ordinal: 1, status: "completed" }] },
    { ...progress, nodes: null }])("rejects invalid progress", (payload) => {
    expect(() => new SseParser().feed(start + block(payload))).toThrow();
  });
  it("rejects progress after an error or done", () => {
    for (const terminal of [{ type: "error", code: "failed", message: "failed" },
      { type: "done", request_id: "r1", latency_ms: 1 }]) {
      const parser = new SseParser();
      parser.feed(start + `event: ${terminal.type}\ndata: ${JSON.stringify(terminal)}\n\n`);
      expect(() => parser.feed(block(progress))).toThrow();
    }
  });
});
