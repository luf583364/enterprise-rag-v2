import { describe, expect, it } from "vitest";
import type { ExecutionTaskProgressV2 } from "@shared/events";
import { validateTaskProgress } from "./sseParser";
import { executionProgressFromStructuredResult, structuredResultFromMessage } from "./messageStructuredResult";

const progress: ExecutionTaskProgressV2 = { schema_version: "execution-task-progress.v2", request_id: "r1",
  agent_run_id: "run-1", sequence: 1, plan_revision: 0, phase: "execution", status: "failed", nodes: [], elapsed_ms: 2500,
  started_at: "2026-11-02T00:00:00Z", operations: [{ operation_id: "op-0123456789abcdef", ordinal: 1,
    kind: "read", status: "failed", label: "Read selected source", elapsed_ms: 2500 }] };

describe("process history contract", () => {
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
