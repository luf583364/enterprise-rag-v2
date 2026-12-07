import { describe, expect, it } from "vitest";
import { SseParser } from "./sseParser";

const start = 'event: start\ndata: {"type":"start","request_id":"r1","session_id":"s1","timestamp":"t"}\n\n';
const progress = { schema_version: "execution-task-progress.v2", request_id: "r1", agent_run_id: null,
  sequence: 1, plan_revision: 0, phase: "planning", status: "running", nodes: [] };
const block = (value: unknown) => `event: task_progress\ndata: ${JSON.stringify({ type: "task_progress", progress: value })}\n\n`;
const operation = { operation_id: "op-0123456789abcdef", ordinal: 1, kind: "query", status: "running", label: "查询订单" };

describe("negotiated progress parser", () => {
  it.each(["supervisor", "sales", "logistics", "rag"])("preserves operation metadata for %s", actor => {
    const op = { ...operation, actor, parent_operation_id: "op-fedcba9876543210", tool_name: "tool_2".padEnd(64, "a") };
    const payload = { ...progress, agent_run_id: "run-1", operations: [op] };
    expect(new SseParser().feed(start + block(payload))[1]).toEqual({ type: "task_progress", progress: payload });
  });
  it.each([{}, { actor: null, parent_operation_id: null, tool_name: null }])(
    "accepts missing or null operation metadata %j on the wire", metadata => {
      const payload = { ...progress, agent_run_id: "run-1", operations: [{ ...operation, ...metadata }] };
      expect(new SseParser().feed(start + block(payload))[1]).toStrictEqual({ type: "task_progress", progress: payload });
    });
  it.each([
    { actor: "model" }, { actor: ["sales"] },
    { parent_operation_id: "op-0123456789abcdeF" }, { parent_operation_id: "op-123" },
    { parent_operation_id: ["op-fedcba9876543210"] },
    { tool_name: "" }, { tool_name: "Sales" }, { tool_name: "1read" }, { tool_name: "read order" },
    { tool_name: "a".repeat(65) }, { tool_name: ["read"] },
  ])("rejects invalid operation metadata %j on the wire", metadata => {
    const payload = { ...progress, agent_run_id: "run-1", operations: [{ ...operation, ...metadata }] };
    expect(() => new SseParser().feed(start + block(payload))).toThrow("Invalid execution operation progress");
  });
  it.each([undefined, 0, 3])("accepts legacy and bounded windows with omitted count %s", omitted_operation_count => {
    const payload = { ...progress, omitted_operation_count };
    const event = new SseParser().feed(start + block(payload))[1];
    expect(event?.type).toBe("task_progress");
    if (event?.type === "task_progress") expect(event.progress.omitted_operation_count).toBe(omitted_operation_count);
  });
  it.each([-1, null, 1.5, "3", Number.MAX_SAFE_INTEGER + 1])("rejects an invalid omitted count %s", omitted_operation_count => {
    expect(() => new SseParser().feed(start + block({ ...progress, omitted_operation_count }))).toThrow();
  });
  it("accepts progress inside the existing stream and still requires done", () => {
    const parser = new SseParser();
    expect(parser.feed(start + block(progress)).map((e) => e.type)).toEqual(["start", "task_progress"]);
    expect(() => parser.finish()).toThrow();
  });
  it("accepts the server-owned Supervisor plan projection", () => {
    const payload = {
      ...progress,
      agent_run_id: "run-1",
      plan_revision: 1,
      supervisor_plan: {
        schema_version: "supervisor-task-plan-projection.v1",
        plan_hash: "a".repeat(64),
        plan_revision: 1,
        goals: [
          {
            schema_version: "supervisor-goal-projection.v1",
            ordinal: 1,
            goal_id: "sales",
            requirement_id: "sales-requirement",
            goal_type: "business.customer_orders",
            depends_on_goal_ids: [],
          },
          {
            schema_version: "supervisor-goal-projection.v1",
            ordinal: 2,
            goal_id: "shipments",
            requirement_id: "shipment-requirement",
            goal_type: "business.order_shipments",
            depends_on_goal_ids: ["sales"],
          },
        ],
      },
    };
    const event = new SseParser().feed(start + block(payload))[1];
    expect(event?.type).toBe("task_progress");
  });
  it("accepts and validates the server-owned Supervisor state projection", () => {
    const payload = {
      ...progress,
      agent_run_id: "run-1",
      plan_revision: 1,
      supervisor_state: {
        schema_version: "supervisor-task-state-projection.v1",
        request_id: "r1",
        agent_run_id: "run-1",
        attempt: 1,
        plan_hash: "a".repeat(64),
        plan_revision: 1,
        goals: [{
          schema_version: "supervisor-goal-state-projection.v1",
          ordinal: 1,
          goal_id: "sales",
          requirement_id: "sales-requirement",
          goal_type: "business.customer_orders",
          depends_on_goal_ids: [],
          status: "completed",
          result_hash: "b".repeat(64),
        }],
        evidence_status: "completed",
        analysis_status: "completed",
        delivery_status: "completed",
        answer_view_hash: "c".repeat(64),
        content_hash: "d".repeat(64),
      },
    };
    const event = new SseParser().feed(start + block(payload))[1];
    expect(event?.type).toBe("task_progress");
  });
  it("rejects a Supervisor state projection bound to another request", () => {
    const payload = {
      ...progress,
      agent_run_id: "run-1",
      plan_revision: 1,
      supervisor_state: {
        schema_version: "supervisor-task-state-projection.v1",
        request_id: "other-request",
        agent_run_id: "run-1",
        attempt: 1,
        plan_hash: "a".repeat(64),
        plan_revision: 1,
        goals: [{
          schema_version: "supervisor-goal-state-projection.v1",
          ordinal: 1,
          goal_id: "sales",
          requirement_id: "sales-requirement",
          goal_type: "business.customer_orders",
          depends_on_goal_ids: [],
          status: "ready",
        }],
        evidence_status: "pending",
        analysis_status: "pending",
        delivery_status: "pending",
        content_hash: "d".repeat(64),
      },
    };
    expect(() => new SseParser().feed(start + block(payload))).toThrow();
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

  it.each(["limited", "refused", "failed"] as const)(
    "requires a final result for Supervisor %s progress",
    (status) => {
      const parser = new SseParser();
      parser.feed(start + block({ ...progress, status }));
      expect(() =>
        parser.feed('event: done\ndata: {"type":"done","request_id":"r1","latency_ms":1}\n\n'),
      ).toThrow(expect.objectContaining({ code: "stream_incomplete" }));
    },
  );
});
