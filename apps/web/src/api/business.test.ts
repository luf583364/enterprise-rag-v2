import { afterEach, describe, expect, it, vi } from "vitest";

import { freezeAnalysisReport, requestAnalysisDetails, runBusinessTurn } from "./business";
import type { BusinessAnalyticsResponse } from "@shared/analytics";

describe("business api orchestration", () => {
  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it("uses the structured endpoint for descriptive analytics", async () => {
    const fetchMock = routedFetch(async (input: RequestInfo | URL, init?: RequestInit) => {
      void input;
      void init;
      return new Response(JSON.stringify(analyticsResponse()), {
        status: 200,
        headers: { "Content-Type": "application/json", "X-Request-ID": "analytics-req" },
      });
    });
    vi.stubGlobal("fetch", fetchMock);

    const result = await runBusinessTurn(turn("2025年12月销售额是多少？"));

    expect(fetchMock).toHaveBeenCalledTimes(2);
    expect(fetchMock.mock.calls[0][0]).toBe("/api/workspace/route");
    expect(fetchMock.mock.calls[1][0]).toBe("/api/business/analytics");
    expect(result.kind).toBe("analytics");
    expect(result.analytics?.result?.kpis[0].value).toBe("33775.89");
    expect(result.diagnostics.request_id).toBe("analytics-req");
    expect(result.source.source_profile).toBe("validation_snapshot");
  });

  it("routes a knowledge decision through the unchanged RAG chat pipeline", async () => {
    const fetchMock = routedFetch(
      async () =>
        sseResponse([
          event("start", {
            type: "start",
            request_id: "knowledge-1",
            session_id: "s1",
            timestamp: "2026-07-15T00:00:00Z",
          }),
          event("answer_delta", { type: "answer_delta", content: "根据产品说明书。" }),
          event("citations", {
            type: "citations",
            items: [
              {
                citation_id: "c1",
                source_type: "chunk",
                file_id: "f1",
                file_name: "产品说明书.pdf",
                page: 2,
                table_id: null,
                score: 0.9,
                source_span: null,
                preview_text: "安装步骤",
              },
            ],
          }),
          event("done", { type: "done", request_id: "knowledge-1", latency_ms: 12 }),
        ]),
      "knowledge",
    );
    vi.stubGlobal("fetch", fetchMock);

    const answerDeltas: string[] = [];
    const forwardedEvents: string[] = [];
    const routingDecisions: string[] = [];
    const result = await runBusinessTurn(
      {
        ...turn("产品说明书中的安装步骤是什么？"),
        kbId: "kb-product",
      },
      {
        onAnswerDelta: (content) => answerDeltas.push(content),
        onChatEvent: (sseEvent) => forwardedEvents.push(sseEvent.type),
        onWorkspaceRoute: (response) => routingDecisions.push(response.decision.route),
      },
    );

    expect(result.workspace_route).toBe("knowledge");
    expect(answerDeltas).toEqual(["根据产品说明书。"]);
    expect(forwardedEvents).toEqual(["start", "answer_delta", "citations", "done"]);
    expect(routingDecisions).toEqual(["knowledge"]);
    expect(result.citations?.[0].file_name).toBe("产品说明书.pdf");
    const requestBody = JSON.parse(String((fetchMock.mock.calls[1][1] as RequestInit).body));
    expect(requestBody.workspace_mode).toBe("knowledge");
    expect(requestBody.kb_id).toBe("kb-product");
    expect(requestBody.routing_trace_id).toBe("workspace-route-1");
  });

  it("treats an SSE error followed by done as a failed knowledge result", async () => {
    const fetchMock = routedFetch(
      async () =>
        sseResponse([
          event("start", {
            type: "start",
            request_id: "knowledge-error-1",
            session_id: "s1",
            timestamp: "2026-08-10T00:00:00Z",
          }),
          event("error", {
            type: "error",
            code: "authorized_resource_retrieval_unavailable",
            message: "授权知识资源暂时无法检索，请稍后重试。",
          }),
          event("done", {
            type: "done",
            request_id: "knowledge-error-1",
            latency_ms: 12,
          }),
        ]),
      "knowledge",
    );
    vi.stubGlobal("fetch", fetchMock);

    const result = await runBusinessTurn(turn("制度内容是什么？"));

    expect(result.status).toBe("failed");
    expect(result.text).toBe("授权知识资源暂时无法检索，请稍后重试。");
    expect(result.diagnostics).toMatchObject({
      request_id: "knowledge-error-1",
      error_code: "authorized_resource_retrieval_unavailable",
    });
  });

  it("keeps a dated report-content query on the selected knowledge base", async () => {
    const fetchMock = routedFetch(
      async (input) => {
        expect(input).toBe("/api/chat");
        return sseResponse([
          event("start", {
            type: "start",
            request_id: "knowledge-report-1",
            session_id: "s1",
            timestamp: "2026-07-29T00:00:00Z",
          }),
          event("answer_delta", { type: "answer_delta", content: "周报内容摘要。" }),
          event("done", { type: "done", request_id: "knowledge-report-1", latency_ms: 8 }),
        ]);
      },
      "knowledge",
    );
    vi.stubGlobal("fetch", fetchMock);

    const result = await runBusinessTurn({
      ...turn("聚丙烯20250316周报的内容"),
      kbId: "kb-data-related",
      routingPreference: "knowledge",
    });

    expect(fetchMock).toHaveBeenCalledTimes(2);
    expect(fetchMock.mock.calls.map(([input]) => input)).toEqual([
      "/api/workspace/route",
      "/api/chat",
    ]);
    const routeBody = JSON.parse(String((fetchMock.mock.calls[0][1] as RequestInit).body));
    const chatBody = JSON.parse(String((fetchMock.mock.calls[1][1] as RequestInit).body));
    expect(routeBody.message).toBe("聚丙烯20250316周报的内容");
    expect(routeBody.routing_preference).toBe("knowledge");
    expect(chatBody.workspace_mode).toBe("knowledge");
    expect(chatBody.kb_id).toBe("kb-data-related");
    expect(result.workspace_route).toBe("knowledge");
    expect(result.text).toBe("周报内容摘要。");
  });

  it("keeps retrieval progress transient instead of persisting it in the final answer", async () => {
    const fetchMock = routedFetch(
      async () =>
        sseResponse([
          event("start", {
            type: "start",
            request_id: "knowledge-progress-1",
            session_id: "s1",
            timestamp: "2026-07-17T00:00:00Z",
          }),
          event("answer_delta", {
            type: "answer_delta",
            content:
              "\u6b63\u5728\u68c0\u7d22\u77e5\u8bc6\u5e93\u5e76\u6574\u7406\u56de\u7b54\uff0c\u8bf7\u7a0d\u5019...",
          }),
          event("answer_delta", { type: "answer_delta", content: "final answer" }),
          event("done", { type: "done", request_id: "knowledge-progress-1", latency_ms: 12 }),
        ]),
      "knowledge",
    );
    vi.stubGlobal("fetch", fetchMock);

    const answerDeltas: string[] = [];
    const result = await runBusinessTurn(turn("document question"), {
      onAnswerDelta: (content) => answerDeltas.push(content),
    });

    expect(answerDeltas).toEqual(["final answer"]);
    expect(result.text).toBe("final answer");
  });

  it("uses automatic authorized-resource selection when no scope is specified", async () => {
    const fetchMock = routedFetch(
      async () =>
        sseResponse([
          event("start", {
            type: "start",
            request_id: "knowledge-unbound",
            session_id: "s1",
            timestamp: "2026-07-15T00:00:00Z",
          }),
          event("answer_delta", { type: "answer_delta", content: "未绑定知识库。" }),
          event("done", { type: "done", request_id: "knowledge-unbound", latency_ms: 4 }),
        ]),
      "knowledge",
    );
    vi.stubGlobal("fetch", fetchMock);

    const result = await runBusinessTurn({ ...turn("你好"), kbId: null });

    const routeBody = JSON.parse(String((fetchMock.mock.calls[0][1] as RequestInit).body));
    const chatBody = JSON.parse(String((fetchMock.mock.calls[1][1] as RequestInit).body));
    expect(routeBody.kb_id).toBeNull();
    expect(chatBody.kb_id).toBeNull();
    expect(routeBody.resource_scope_mode).toBe("auto");
    expect(chatBody.resource_scope_mode).toBe("auto");
    expect(result.source.source_name).toBe("自动选择授权资源");
  });

  it("sends a multi-resource hard scope without projecting an invalid legacy kb_id", async () => {
    const fetchMock = routedFetch(
      async () =>
        sseResponse([
          event("start", {
            type: "start",
            request_id: "knowledge-scoped",
            session_id: "s1",
            timestamp: "2026-07-15T00:00:00Z",
          }),
          event("retrieval", {
            type: "retrieval",
            planner: "hybrid",
            table_fact_hits: 0,
            vector_hits: 1,
            rerank_hits: 1,
            resource_selection: {
              schema_version: "resource-selection-trace.v1",
              selection_mode: "scoped",
              strategy: "explicit_scope_ranked",
              outcome: "selected",
              selector_version: "authorized-resource-selector.v1",
              catalog_hash: "a".repeat(64),
              hard_scope_applied: true,
              candidate_count: 2,
              selected_count: 2,
              max_selected: 2,
              selected_resources: [
                { resource_id: "kb-procurement", name: "采购制度" },
                { resource_id: "kb-finance", name: "财务制度" },
              ],
              searched_resource_ids: ["kb-procurement", "kb-finance"],
              hit_resource_ids: ["kb-procurement"],
              failed_resource_ids: [],
              reason_codes: ["RESOURCE_SELECTION_EXPLICIT_SCOPE"],
              duration_ms: 3,
            },
          }),
          event("answer_delta", { type: "answer_delta", content: "审批要求。" }),
          event("done", { type: "done", request_id: "knowledge-scoped", latency_ms: 8 }),
        ]),
      "knowledge",
    );
    vi.stubGlobal("fetch", fetchMock);

    const result = await runBusinessTurn({
      ...turn("审批要求"),
      resourceScopeMode: "scoped",
      resourceIds: ["kb-procurement", "kb-finance"],
    });

    const routeBody = JSON.parse(String((fetchMock.mock.calls[0][1] as RequestInit).body));
    const chatBody = JSON.parse(String((fetchMock.mock.calls[1][1] as RequestInit).body));
    expect(routeBody.resource_ids).toEqual(["kb-procurement", "kb-finance"]);
    expect(chatBody.resource_ids).toEqual(["kb-procurement", "kb-finance"]);
    expect(chatBody.kb_id).toBeNull();
    expect(result.source.source_name).toBe("采购制度、财务制度");
    expect(result.source.freshness).toContain("命中 1 个");
  });

  it("keeps backend clarification options instead of falling through to chat", async () => {
    const response = analyticsResponse();
    response.decision = {
      capability: "clarify",
      confidence: "rule",
      plan: null,
      reason: "missing_time_range",
    };
    response.result = null;
    response.warnings = ["analytics_plan_missing"];
    response.clarifications = [
      {
        option_id: "latest_year_total",
        label: "查看 2020 年销售额",
        message: "2020年销售额是多少？",
      },
    ];
    const fetchMock = routedFetch(
      async () =>
        new Response(JSON.stringify(response), {
          status: 200,
          headers: { "Content-Type": "application/json" },
        }),
    );
    vi.stubGlobal("fetch", fetchMock);

    const result = await runBusinessTurn(turn("销售额是多少？"));

    expect(fetchMock).toHaveBeenCalledTimes(2);
    expect(result.capability).toBe("clarify");
    expect(result.analytics?.clarifications?.[0].message).toBe("2020年销售额是多少？");
  });

  it("uses business SSE directly for an exact lookup and aggregates its table", async () => {
    const fetchMock = routedFetch(async (input: RequestInfo | URL, init?: RequestInit) => {
      void init;
      if (input === "/api/business/analytics") {
        return analyticsCapabilityResponse("business_lookup");
      }
      return sseResponse([
        event("start", {
          type: "start",
          request_id: "lookup-1",
          session_id: "s1",
          timestamp: "2026-07-13T00:00:00Z",
        }),
        event("table", {
          type: "table",
          columns: ["order_id"],
          rows: [["SM2024010001"]],
          table_name: "订单查询",
          source: {
            version: "table-source.v1",
            source_kind: "database",
            source_profile: "production",
            source_id: "sales_db",
            source_name: "sales_db",
          },
        }),
        event("answer_delta", { type: "answer_delta", content: "查询到 1 条订单记录。" }),
        event("done", { type: "done", request_id: "lookup-1", latency_ms: 9 }),
      ]);
    });
    vi.stubGlobal("fetch", fetchMock);

    const result = await runBusinessTurn(turn("查一下订单 SM2024010001"));

    expect(result.kind).toBe("lookup");
    expect(result.capability).toBe("business_lookup");
    expect(result.lookup?.rows).toEqual([["SM2024010001"]]);
    expect(result.diagnostics.endpoint).toBe("/api/chat");
    expect(result.diagnostics.request_id).toBe("lookup-1");
    expect(result.source).toMatchObject({
      source_profile: "production",
      source_name: "sales_db",
      production_binding_enabled: true,
    });
    const requestBody = JSON.parse(String((fetchMock.mock.calls[2][1] as RequestInit).body));
    expect(requestBody.workspace_mode).toBe("business");
  });

  it("hands non-analytics decisions with stale analytics clarifications to the governed chat route", async () => {
    const response = analyticsResponse();
    response.decision = {
      capability: "general_chat",
      confidence: "rule",
      plan: null,
      reason: "no_analytics_signal",
    };
    response.result = null;
    response.narrative = "请补充您希望处理的业务问题，例如订单、销售统计或报表需求。";
    response.warnings = ["analytics_plan_missing"];
    response.clarifications = [
      {
        option_id: "latest_year_total",
        label: "查看最近年度销售额",
        message: "最近年度销售额是多少？",
      },
    ];
    const fetchMock = routedFetch(async (input: RequestInfo | URL) => {
      if (input === "/api/business/analytics") {
        return new Response(JSON.stringify(response), {
          status: 200,
          headers: { "Content-Type": "application/json" },
        });
      }
      return sseResponse([
        event("start", {
          type: "start",
          request_id: "lookup-from-business-mode",
          session_id: "s1",
          timestamp: "2026-07-23T00:00:00Z",
        }),
        event("table", {
          type: "table",
          columns: ["order_id"],
          rows: [["RD3601803140042"]],
          table_name: "订单查询",
          source: {
            version: "table-source.v1",
            source_kind: "database",
            source_profile: "production",
            source_id: "sales_db",
            source_name: "sales_db",
          },
        }),
        event("answer_delta", { type: "answer_delta", content: "查到 1 条记录。" }),
        event("done", {
          type: "done",
          request_id: "lookup-from-business-mode",
          latency_ms: 9,
        }),
      ]);
    });
    vi.stubGlobal("fetch", fetchMock);

    const result = await runBusinessTurn({
      ...turn("查一下订单RD3601803140042的订单信息"),
      routingPreference: "analytics",
      kbId: "previously-selected-kb",
    });

    expect(fetchMock).toHaveBeenCalledTimes(3);
    expect(fetchMock.mock.calls.map(([input]) => input)).toEqual([
      "/api/workspace/route",
      "/api/business/analytics",
      "/api/chat",
    ]);
    expect(result.kind).toBe("lookup");
    expect(result.capability).toBe("business_lookup");
    expect(result.text).toBe("查到 1 条记录。");
    expect(result.lookup?.rows).toEqual([["RD3601803140042"]]);
    expect(result.source.source_name).toBe("sales_db");
    const requestBody = JSON.parse(String((fetchMock.mock.calls[2][1] as RequestInit).body));
    expect(requestBody.workspace_mode).toBe("business");
    expect(requestBody.kb_id).toBeNull();
    expect(requestBody.routing_trace_id).toBe("workspace-route-1");
  });

  it("maps an empty exact lookup to no_data", async () => {
    vi.stubGlobal(
      "fetch",
      routedFetch(async (input) =>
        input === "/api/business/analytics"
          ? analyticsCapabilityResponse("business_lookup")
          : sseResponse([
              event("start", {
                type: "start",
                request_id: "lookup-empty",
                session_id: "s1",
                timestamp: "2026-07-13T00:00:00Z",
              }),
              event("answer_delta", { type: "answer_delta", content: "未找到该订单。" }),
              event("done", { type: "done", request_id: "lookup-empty", latency_ms: 3 }),
            ]),
      ),
    );

    const result = await runBusinessTurn(turn("查一下订单 RD1731801090025"));
    expect(result.status).toBe("no_data");
    expect(result.lookup).toBeNull();
  });

  it("maps capability_not_ready from the real warning code", async () => {
    vi.stubGlobal(
      "fetch",
      routedFetch(async (input) =>
        input === "/api/business/analytics"
          ? analyticsCapabilityResponse("report_generation")
          : sseResponse([
              event("start", {
                type: "start",
                request_id: "report-1",
                session_id: "s1",
                timestamp: "2026-07-13T00:00:00Z",
              }),
              event("warning", {
                type: "warning",
                code: "capability_not_ready",
                message: "尚未开放",
              }),
              event("answer_delta", { type: "answer_delta", content: "该业务能力尚未开放。" }),
              event("done", { type: "done", request_id: "report-1", latency_ms: 2 }),
            ]),
      ),
    );

    const result = await runBusinessTurn(turn("生成销售月报"));
    expect(result.capability).toBe("report_generation");
    expect(result.status).toBe("capability_not_ready");
    expect(result.diagnostics.error_code).toBe("capability_not_ready");
  });

  it("keeps a resolved relative-period report on the verified analysis path", async () => {
    vi.stubGlobal(
      "fetch",
      routedFetch(async (input) => {
        if (input === "/api/business/analytics") {
          const response = analyticsResponse();
          response.decision.capability = "report_generation";
          response.decision.plan!.time_range = {
            period_type: "month",
            start: "2020-03-01",
            end: "2020-03-31",
            timezone: "Asia/Shanghai",
          };
          return new Response(JSON.stringify(response), {
            status: 200,
            headers: { "Content-Type": "application/json" },
          });
        }
        throw new Error(`unexpected request: ${String(input)}`);
      }),
    );

    const result = await runBusinessTurn(turn("生成上个月销售报表"));

    expect(result.kind).toBe("analytics");
    expect(result.capability).toBe("report_generation");
    expect(result.decision?.plan?.time_range).toEqual({
      period_type: "month",
      start: "2020-03-01",
      end: "2020-03-31",
      timezone: "Asia/Shanghai",
    });
  });

  it("does not present permission denial as no_data", async () => {
    vi.stubGlobal(
      "fetch",
      routedFetch(async () => new Response("forbidden", { status: 403 })),
    );

    const result = await runBusinessTurn(turn("2025年12月销售额是多少？"));
    expect(result.status).toBe("permission_denied");
    expect(result.status).not.toBe("no_data");
    expect(result.diagnostics.http_status).toBe(403);
  });

  it("maps analytics_execution_failed to source_unavailable", async () => {
    const response = analyticsResponse();
    response.result = null;
    response.warnings = ["analytics_execution_failed"];
    response.narrative = "描述性分析暂时不可用，请稍后重试。";
    vi.stubGlobal(
      "fetch",
      routedFetch(
        async () =>
          new Response(JSON.stringify(response), {
            status: 200,
            headers: { "Content-Type": "application/json" },
          }),
      ),
    );

    const result = await runBusinessTurn(turn("2025年12月销售额是多少？"));
    expect(result.status).toBe("source_unavailable");
  });

  it("loads only a server-bound detail handle with paging parameters", async () => {
    const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      void input;
      void init;
      return new Response(
        JSON.stringify({
          detail_id: "detail-1",
          plan_id: "plan-1",
          source_version: "snapshot:1",
          data_as_of: "2025-12-31T23:59:59+08:00",
          total_rows: 7,
          columns: ["sale_date", "order_id"],
          page_size: 50,
          offset: 2,
          limit: 2,
          rows: [["2025-12-03", "SM3"]],
        }),
        { status: 200, headers: { "Content-Type": "application/json" } },
      );
    });
    vi.stubGlobal("fetch", fetchMock);

    const page = await requestAnalysisDetails("detail-1", {
      apiKey: "secret",
      offset: 2,
      limit: 2,
    });

    expect(page.rows).toEqual([["2025-12-03", "SM3"]]);
    expect(fetchMock.mock.calls[0][0]).toBe(
      "/api/business/analytics/detail-1/details?offset=2&limit=2",
    );
    expect((fetchMock.mock.calls[0][1] as RequestInit).headers).toMatchObject({
      "X-API-Key": "secret",
    });
  });

  it("freezes an existing analysis handle before export", async () => {
    const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      void input;
      void init;
      return new Response(
        JSON.stringify({
          report_id: "report-1",
          report_type: "analysis_result",
          period_type: "month",
          period_start: "2025-12-01",
          period_end: "2025-12-31",
          data_as_of: "2025-12-31T23:59:59+08:00",
          created_at: "2026-07-15T10:00:00+08:00",
          created_by: "owner",
          created_by_role: "admin",
          status: "ready",
          content_hash: "hash",
          is_latest: true,
        }),
        { status: 200, headers: { "Content-Type": "application/json" } },
      );
    });
    vi.stubGlobal("fetch", fetchMock);

    const report = await freezeAnalysisReport("detail-1", {
      apiKey: "secret",
      createdBy: "owner",
    });

    expect(report.report_id).toBe("report-1");
    expect(fetchMock.mock.calls[0][0]).toBe("/api/business/analytics/detail-1/report");
    expect(JSON.parse(String((fetchMock.mock.calls[0][1] as RequestInit).body))).toEqual({
      created_by: "owner",
    });
  });
});

function turn(message: string) {
  return { message, sessionId: "s1", history: [] };
}

function analyticsResponse(): BusinessAnalyticsResponse {
  return {
    decision: {
      capability: "descriptive_analytics" as const,
      confidence: "rule" as const,
      reason: "rule_match",
      plan: {
        plan_id: "plan-1",
        analysis_type: "total" as const,
        metric_ids: ["sales_amount_total"],
        dimension_ids: [],
        time_range: {
          period_type: "month" as const,
          start: "2025-12-01",
          end: "2025-12-31",
          timezone: "Asia/Shanghai",
        },
        comparison: "none" as const,
        comparison_time_range: null,
        granularity: null,
        top_n: null,
        filters: {},
        requested_by_role: "admin",
      },
    },
    result: {
      plan_id: "plan-1",
      generated_at: "2026-07-13T00:00:00Z",
      data_as_of: "2025-12-31T23:59:59+08:00",
      kpis: [{ metric_id: "sales_amount_total", value: "33775.89" }],
      charts: [],
      tables: [],
      row_count: 7,
      source_query_ids: ["analytics-1"],
      narrative_facts: {},
    },
    narrative: "【核心指标】销售额 33775.89。",
    narrative_mode: "template" as const,
    fallback_used: false,
    warnings: [] as string[],
    source: {
      source_profile: "validation_snapshot",
      source_name: "LF_CESHI 销售物流对账快照",
      production_binding_enabled: false,
      limitations: ["真实测试表只读快照"],
    },
  };
}

function event(name: string, data: object): string {
  return `event: ${name}\ndata: ${JSON.stringify(data)}`;
}

function sseResponse(events: string[]): Response {
  return new Response(events.join("\n\n"), {
    status: 200,
    headers: { "Content-Type": "text/event-stream" },
  });
}

function routedFetch(
  handler: (input: RequestInfo | URL, init?: RequestInit) => Promise<Response>,
  route: "analytics" | "knowledge" | "hybrid" = "analytics",
) {
  return vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    if (input === "/api/workspace/route") {
      return workspaceRouteResponse(route);
    }
    return handler(input, init);
  });
}

function workspaceRouteResponse(
  route: "analytics" | "knowledge" | "hybrid" = "analytics",
): Response {
  return new Response(
    JSON.stringify({
      trace_id: "workspace-route-1",
      decision: {
        route,
        decision_source: "rule",
        confidence: 0.99,
        reason_codes: ["ANALYTICS_METRIC_SIGNAL"],
        fallback_used: false,
        rule_version: "workspace-intent-rules-v2",
        hybrid_plan: null,
      },
    }),
    { status: 200, headers: { "Content-Type": "application/json" } },
  );
}

function analyticsCapabilityResponse(
  capability: "business_lookup" | "report_generation",
): Response {
  const response = analyticsResponse();
  response.decision = {
    capability,
    confidence: "rule",
    plan: null,
    reason: "capability_rule_match",
  };
  response.result = null;
  response.narrative = "";
  return new Response(JSON.stringify(response), {
    status: 200,
    headers: { "Content-Type": "application/json" },
  });
}
