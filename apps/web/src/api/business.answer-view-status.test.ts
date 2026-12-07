import { afterEach, describe, expect, it, vi } from "vitest";
import { runBusinessTurn } from "./business";

type ViewStatus = "ready" | "partial" | "refused" | "failed";
type Rows = "records" | "empty" | "no_table";

function serveView(status: ViewStatus | null, rows: Rows = "records", denied = false,
  rejectionStage: "authorization" | "routing" = "authorization") {
  // Same delivery shape as the real T03 and order+rules captures: canonical
  // AnswerView contains the table; no legacy TableEvent is emitted.
  const blocks = rows === "no_table" ? [] : [{
    kind: "data_table", block_id: "records", order: 0, data_view_id: "approved-records",
    binding: { claim_ids: [], calculation_ids: [], evidence_ids: ["record-evidence"], citation_ids: [] },
    columns: [{ column_id: "order", label: "订单号", value_type: "string" }],
    rows: rows === "empty" ? [] : [{ row_id: "row-1", cells: [{
      column_id: "order", display_value: "RD3601803140042", raw_value: "RD3601803140042",
      status: "supported", evidence_ids: ["record-evidence"],
    }] }],
    row_count: rows === "empty" ? 0 : 1, preview_row_count: rows === "empty" ? 0 : 1,
    overflow: "horizontal_scroll", wrap_cells: true, sticky_header: true,
  }];
  const events = [
    { type: "start", request_id: "answer-view-result", session_id: "s1", timestamp: "2026-09-11T00:00:00Z" },
    { type: "route", route: denied ? "clarify" : "hybrid", reason: denied ? "ROUTE_PLAN_REJECT" : "FORMAL_GOALS",
      terminal_stage: denied ? rejectionStage : undefined,
      flags: { route_plan_disposition: denied ? "reject" : "proceed" } },
    { type: "answer_delta", content: denied
      ? rejectionStage === "authorization" ? "当前授权范围无法完成该请求。" : "当前请求所需的能力尚未就绪，本次未执行。"
      : "已交付核验结果。" },
    { type: "citations", items: [] },
    ...(status ? [{ type: "answer_view", view_model: {
      schema_version: "answer-view-model.v1", request_id: "answer-view-result",
      content_hash: "a".repeat(64), status, blocks, citations: [],
    } }] : []),
    { type: "done", request_id: "answer-view-result", latency_ms: 12 },
  ];
  vi.stubGlobal("fetch", vi.fn().mockResolvedValue(new Response(
    events.map((event) => `event: ${event.type}\ndata: ${JSON.stringify(event)}\n\n`).join(""),
    { headers: { "content-type": "text/event-stream" } },
  )));
}

it.each([
  ["doc", "completed", true, "success"],
  ["db", "completed", true, "success"],
  ["db", "completed", false, "no_data"],
  ["db", "failed", false, "failed"],
] as const)("classifies composite %s / %s / rows=%s as %s", async (route, status, rows, expected) => {
  const events = [
    { type: "start", request_id: "r", session_id: "s1", timestamp: "2026-11-07T00:00:00Z" },
    { type: "route", route, reason: "multi_goal_delivery_v1", flags: {} },
    { type: "answer_delta", content: "合成订单查询结果" },
    { type: "citations", items: rows ? [{ citation_id: "db:1", source_type: "db_row", source_span: "row:1" }] : [] },
    { type: "task_progress", progress: { schema_version: "execution-task-progress.v2", request_id: "r", agent_run_id: null, sequence: 1,
      plan_revision: 0, phase: "delivery", status, nodes: [] } },
    { type: "done", request_id: "r", latency_ms: 12 },
  ];
  vi.stubGlobal("fetch", vi.fn().mockResolvedValue(new Response(events.map((event) =>
    `event: ${event.type}\ndata: ${JSON.stringify(event)}\n\n`).join(""),
    { headers: { "content-type": "text/event-stream" } },
  )));
  try {
    expect((await runBusinessTurn(order())).status).toBe(expected);
  } finally {
    vi.unstubAllGlobals();
  }
});

describe("formal record AnswerView status", () => {
  afterEach(() => { vi.unstubAllGlobals(); });

  it.each(["ready", "partial"] as const)("recognizes %s record tables without constructing a legacy table", async (status) => {
    serveView(status);
    const result = await runBusinessTurn({
      message: "查询订单 RD3601803140042，同时解释相关业务规则", sessionId: "s1", history: [],
    });
    expect(result.status).toBe("success");
    expect(result.kind).toBe("text");
    expect(result.lookup).toBeNull();
    expect(result.raw_response).toMatchObject({ events: expect.arrayContaining([
      expect.objectContaining({ type: "answer_view", view_model: expect.objectContaining({ status }) }),
    ]) });
  });

  it.each([
    ["ready", "empty"], ["partial", "empty"], ["ready", "no_table"], ["partial", "no_table"],
  ] as const)("retains no_data for a %s view with %s", async (status, rows) => {
    serveView(status, rows);
    expect((await runBusinessTurn(order())).status).toBe("no_data");
  });

  it("retains no_data for a real lookup with no formal view or legacy table", async () => {
    serveView(null);
    expect((await runBusinessTurn(order())).status).toBe("no_data");
  });

  it.each(["failed", "refused"] as const)("never makes a %s view successful even with a data table", async (status) => {
    serveView(status);
    expect((await runBusinessTurn(order())).status).toBe("failed");
  });

  it.each(["ready", "partial", "refused", "failed"] as const)("keeps canonical permission rejection ahead of a %s view", async (status) => {
    serveView(status, "records", true);
    const result = await runBusinessTurn(order());
    expect(result.status).toBe("permission_denied");
    expect(result.text).toBe("当前授权范围无法完成该请求。");
    expect(result.diagnostics.error_code).toBe("ROUTE_PLAN_REJECT");
  });

  it("keeps an unavailable attachment capability separate from permission rejection", async () => {
    serveView(null, "no_table", true, "routing");
    const result = await runBusinessTurn({
      message: "分析所选截图", sessionId: "s1", history: [], attachmentRefs: ["attachment-synthetic"],
    });
    expect(result.status).toBe("failed");
    expect(result.text).toBe("当前请求所需的能力尚未就绪，本次未执行。");
    expect(result.lookup).toBeNull();
  });

  it("does not treat a refused knowledge view as success merely because no order identifier exists", async () => {
    serveView("refused", "no_table");
    expect((await runBusinessTurn({ message: "解释业务规则", sessionId: "s1", history: [] })).status).toBe("failed");
  });
});

function order() {
  return { message: "查询订单 RD3601803140042", sessionId: "s1", history: [] };
}
