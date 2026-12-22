import { describe, expect, it } from "vitest";
import type { ExecutionTaskProgressV2 } from "@shared/events";
import { validateTaskProgress } from "./sseParser";
import { executionProgressFromStructuredResult, structuredResultFromMessage } from "./messageStructuredResult";

const progress: ExecutionTaskProgressV2 = { schema_version: "execution-task-progress.v2", request_id: "r1",
  agent_run_id: "run-1", sequence: 1, plan_revision: 0, phase: "execution", status: "failed", nodes: [], elapsed_ms: 2500,
  started_at: "2026-11-02T00:00:00Z", operations: [{ operation_id: "op-0123456789abcdef", ordinal: 1,
    kind: "read", status: "failed", label: "Read selected source", elapsed_ms: 2500 }] };

describe("process history contract", () => {
  it("retains only well-formed observations on completed operations", () => {
    const op = { ...progress.operations![0]!, status: "completed" as const,
      observation: { kind: "matches" as const, count: 17, unmatched: 4 } };
    const snapshot = { ...progress, operations: [op] };
    expect(executionProgressFromStructuredResult(structuredResultFromMessage({ executionProgress: snapshot }), "r1")).toEqual(snapshot);
    for (const observation of [{ kind: "matches", count: 5 }, { kind: "orders", count: -1 },
      { kind: "orders", count: "7" }, { kind: "unknown", count: 4 }, { kind: "metrics", count: 4, unmatched: 2 }]) {
      const saved = structuredResultFromMessage({ executionProgress: snapshot });
      const invalid = JSON.parse(JSON.stringify(saved));
      invalid.execution_progress.operations[0].observation = observation;
      expect(executionProgressFromStructuredResult(invalid, "r1")).toBeUndefined();
    }
  });
  it.each([
    {}, { actor: null, parent_operation_id: null, tool_name: null },
    { actor: "sales" as const, parent_operation_id: "op-fedcba9876543210", tool_name: "business_lookup" },
  ])("round-trips optional operation metadata %j without filling missing fields", metadata => {
    const snapshot = { ...progress, operations: [{ ...progress.operations![0]!, ...metadata }] };
    const saved = structuredResultFromMessage({ executionProgress: snapshot });
    expect(executionProgressFromStructuredResult(JSON.parse(JSON.stringify(saved)), "r1")).toStrictEqual(snapshot);
  });
  it.each([{ actor: "unknown" }, { parent_operation_id: "op-bad" }, { tool_name: "RAW TOOL" }])(
    "discards stored progress with invalid operation metadata %j", metadata => {
      const saved = { version: "message-structured-result.v1", blocks: [], execution_progress: {
        ...progress, operations: [{ ...progress.operations![0]!, ...metadata }],
      } };
      expect(executionProgressFromStructuredResult(JSON.parse(JSON.stringify(saved)), "r1")).toBeUndefined();
    });
  it("preserves the bounded operation window and omitted count on refresh", () => {
    const window = { ...progress, omitted_operation_count: 17 };
    const saved = structuredResultFromMessage({ executionProgress: window });
    expect(executionProgressFromStructuredResult(saved, "r1")).toEqual(window);
  });
  it("restores the same snapshot only for its own message request, with legacy compatibility", () => {
    const saved = structuredResultFromMessage({ executionProgress: progress });
    expect(executionProgressFromStructuredResult(saved, "r1")).toEqual(progress);
    expect(executionProgressFromStructuredResult(saved, "other")).toBeUndefined();
    expect(executionProgressFromStructuredResult(null, "r1")).toBeUndefined();
  });
  it.each([
    { elapsed_ms: -1 }, { started_at: "not-a-time" }, { agent_run_id: null },
    { operations: [progress.operations![0]!, progress.operations![0]!] },
    { operations: [{ ...progress.operations![0]!, label: "x".repeat(161) }] },
    { operations: [{ ...progress.operations![0]!, started_at: "2026-11-02T00:00:02Z", finished_at: "2026-11-02T00:00:01Z" }] },
  ])("rejects invalid operation metadata %j", patch => {
    expect(() => validateTaskProgress({ type: "task_progress", progress: { ...progress, ...patch } })).toThrow();
  });
});
