import { afterEach, describe, expect, it, vi } from "vitest";
import type { ChatEvent, RouteEvent } from "@/types/events";
import { runBusinessTurn } from "./business";

afterEach(() => { vi.unstubAllGlobals(); });

describe("execution rejection status", () => {
  it.each([
    { reason: "MULTI_GOAL_EXECUTION_REFUSED", disposition: "reject", stage: "execution", error: false, expected: "failed" },
    { reason: "MULTI_GOAL_EXECUTION_REFUSED", disposition: "reject", stage: "execution", error: true, expected: "failed" },
    { reason: "MULTI_GOAL_EXECUTION_REFUSED", goalCode: "GOAL_KNOWLEDGE_ACCESS_OR_LINEAGE_INVALID", disposition: "reject", stage: "execution", error: true, expected: "failed" },
    { reason: "MULTI_GOAL_EXECUTION_REFUSED", goalCode: "GOAL_EXECUTION_PERMISSION_DENIED", disposition: "reject", stage: "execution", error: true, expected: "permission_denied" },
    { reason: "GOAL_EXECUTION_PERMISSION_DENIED", disposition: "reject", stage: "execution", error: false, expected: "permission_denied" },
    { reason: "ROUTE_PLAN_REJECT", disposition: "reject", stage: "authorization", error: false, expected: "permission_denied" },
    { reason: "MULTI_GOAL_EXECUTION_FAILED", disposition: "reject", stage: "execution", error: false, expected: "failed" },
    { reason: "MULTI_GOAL_EXECUTION_FAILED", disposition: "reject", stage: "execution", error: true, expected: "failed" },
    { reason: "ROUTE_PLAN_REJECT", disposition: "reject", stage: "execution", error: false, expected: "failed" },
    { reason: "MULTI_GOAL_EXECUTION_REFUSED", disposition: "proceed", stage: "execution", error: false, expected: "success" },
    { reason: "MULTI_GOAL_EXECUTION_REFUSED", disposition: "reject", stage: "routing", error: false, expected: "failed" },
    { reason: "CANCELLED_BY_USER", disposition: "reject", stage: "execution", error: false, expected: "success" },
    { reason: "CANCELLED_BY_USER", disposition: "reject", stage: "execution", error: true, expected: "failed" },
  ] as const)("$reason / $disposition / $stage / $goalCode / error=$error becomes $expected", async test => {
    const { reason, disposition, stage, error, expected } = test;
    const goalCode = "goalCode" in test ? test.goalCode : null;
    const route: RouteEvent = {
      type: "route", route: "clarify", reason, terminal_stage: stage,
      flags: {
        route_plan_disposition: disposition,
        reason_codes: ["MULTI_GOAL_EXECUTION_REFUSED"],
      },
    };
    const events: ChatEvent[] = [
      { type: "start", request_id: "execution-status", session_id: "s1", timestamp: "2026-11-17T00:00:00Z" },
      ...(disposition === "reject" && reason !== "CANCELLED_BY_USER" ? [{
        type: "task_progress", progress: {
          schema_version: "execution-task-progress.v2", request_id: "execution-status", agent_run_id: "run1",
          sequence: 1, plan_revision: 1, phase: "execution", status: goalCode ? "refused" : "failed", nodes: [],
          supervisor_state: goalCode ? {
            schema_version: "supervisor-task-state-projection.v1", request_id: "execution-status", agent_run_id: "run1",
            attempt: 1, plan_revision: 1, plan_hash: "a".repeat(64), content_hash: "b".repeat(64),
            evidence_status: "pending", analysis_status: "pending", delivery_status: "refused",
            goals: [{ schema_version: "supervisor-goal-state-projection.v1", ordinal: 1, goal_id: "g1",
              requirement_id: "r1", goal_type: "knowledge.question_answer", depends_on_goal_ids: [],
              status: "refused", reason_code: goalCode }],
          } : null,
        },
      } satisfies ChatEvent] : []),
      route,
      { type: "answer_delta", content: "受控终态说明。" },
      ...(error ? [{ type: "error", code: "TERMINAL_FAILURE", message: "终态错误。" } as const] : []),
      { type: "done", request_id: "execution-status", latency_ms: 1 },
    ];
    const fetchMock = vi.fn(async () => new Response(events.map(event =>
      `event: ${event.type}\ndata: ${JSON.stringify(event)}\n\n`).join(""),
    { headers: { "Content-Type": "text/event-stream" } }));
    vi.stubGlobal("fetch", fetchMock);
    const received: ChatEvent[] = [];
    const result = await runBusinessTurn({
      message: "查询订单并解释规则", sessionId: "s1", history: [],
    }, { onChatEvent: event => received.push(event) });
    expect(result.status).toBe(expected);
    expect(result.diagnostics.error_code).toBe(error ? "TERMINAL_FAILURE"
      : disposition === "reject" && reason !== "CANCELLED_BY_USER" ? reason : null);
    expect(result.text).toBe("受控终态说明。");
    expect(result.citations).toEqual([]);
    expect(result.lookup).toBeNull();
    expect(result.raw_response).toEqual({ events });
    expect(received).toEqual(events);
    expect(fetchMock).toHaveBeenCalledOnce();
  });
});
