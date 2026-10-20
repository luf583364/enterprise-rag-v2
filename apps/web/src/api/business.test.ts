import { afterEach, describe, expect, it, vi, type Mock } from "vitest";

import { freezeAnalysisReport, requestAnalysisDetails, runBusinessTurn } from "./business";

type FetchMock = Mock<[input: RequestInfo | URL, init?: RequestInit], Promise<Response>>;

describe("unified dialogue api", () => {
  it("preserves a silent-stream timeout without automatically resending", async () => {
    vi.useFakeTimers();
    const response = new Response(new ReadableStream(), { headers: { "Content-Type": "text/event-stream" } });
    const fetchMock = mockFetch(() => response);
    vi.stubGlobal("fetch", fetchMock);
    try {
      const pending = runBusinessTurn(turn("查看年度汇总"));
      await vi.advanceTimersByTimeAsync(90_000);
      const result = await pending;
      expect(result.status).toBe("failed");
      expect(result.diagnostics.error_code).toBe("stream_timeout");
      expect(result.text).toContain("结果尚未确认");
      expect(fetchMock).toHaveBeenCalledOnce();
    } finally { vi.useRealTimers(); }
  });
  it.each(['authorization', 'execution'])("preserves a typed %s refusal when an error frame follows", async terminal_stage => {
    vi.stubGlobal('fetch', mockFetch(() => sseResponse([
      event('start', start('refusal')),
      event('route', { type: 'route', route: 'doc', reason: 'TERMINAL_FAILURE',
        flags: { route_plan_disposition: 'reject' }, terminal_stage }),
      event('error', { type: 'error', code: 'failure', message: '安全失败说明' }),
      event('done', { type: 'done', request_id: 'refusal', latency_ms: 1 }),
    ])));
    expect((await runBusinessTurn(turn('受控请求'))).status).toBe(terminal_stage === 'authorization' ? 'permission_denied' : 'failed');
  });
  it.each(['查询订单 RD3601083140042 的交期', '查询订单 RD12345678 的数量', '查询牌号 PV20 的销售记录'])(
    'keeps a server clarification out of no-data status: %s', async question => {
      vi.stubGlobal('fetch', mockFetch(() => sseResponse([
        event('start', start('clarification')),
        event('route', { type: 'route', route: 'clarify', reason: 'ROUTE_PLAN_CLARIFY', flags: {} }),
        event('answer_delta', { type: 'answer_delta', content: '请补充所需条件' }),
        event('done', { type: 'done', request_id: 'clarification', latency_ms: 1 }),
      ])));
      const result = await runBusinessTurn(turn(question));
      expect(result.capability).toBe('clarify');
      expect(result.status).toBe('success');
      expect(result.lookup).toBeNull();
    },
  );
  it("carries only the three network preferences through the real chat transport", async () => {
    const fetchMock = mockFetch(() => sseResponse([
      event("start", start("network-1")), event("done", { type: "done", request_id: "network-1", latency_ms: 1 }),
    ]));
    vi.stubGlobal("fetch", fetchMock);
    await runBusinessTurn({ ...turn("受控问题"), networkBinding: {
      session_id: "s1", actor_id: "private-actor", workspace_id: "private-workspace",
      data_profile_version: "profile", answer_method: "cloud", revision: 2,
      recipient_set_hash: "a".repeat(64), created_at: "2026-09-14T00:00:00Z",
    } });
    const body = JSON.parse(String(fetchMock.mock.calls[0][1]?.body));
    expect(body).toMatchObject({ network_contract_version: "network-policy.v1", answer_method: "cloud", expected_network_binding_revision: 2 });
    expect(body).not.toHaveProperty("networkBinding");
    expect(JSON.stringify(body)).not.toContain("private-actor");
    expect(fetchMock).toHaveBeenCalledTimes(1);
  });

  it("preserves a network conflict code without resending", async () => {
    const fetchMock = mockFetch(() => new Response(JSON.stringify({ detail: { code: "network_context_changed" } }), { status: 409 }));
    vi.stubGlobal("fetch", fetchMock);
    expect((await runBusinessTurn(turn("question"))).diagnostics.error_code).toBe("network_context_changed");
    expect(fetchMock).toHaveBeenCalledTimes(1);
  });
  it.each(["ready", "partial"])("keeps a delivered %s AnswerView with warnings out of failed status", async (status) => {
    vi.stubGlobal("fetch", mockFetch(() => sseResponse([
      event("start", start("attachment-result")),
      event("warning", { type: "warning", code: "attachment_analysis_partial", message: "部分内容" }),
      event("answer_delta", { type: "answer_delta", content: "已核验的附件总结" }),
      event("answer_view", { type: "answer_view", view_model: {
        schema_version: "answer-view-model.v1", request_id: "attachment-result",
        content_hash: "a".repeat(64), status, blocks: [], citations: [],
      } }),
      event("done", { type: "done", request_id: "attachment-result", latency_ms: 1 }),
    ])));
    const result = await runBusinessTurn(turn("总结附件"));
    expect(result.status).toBe("success");
    expect(result.diagnostics.error_code).toBe("attachment_analysis_partial");
    expect(result.raw_response).toHaveProperty("events");
  });

  it.each(["error", "failed_view", "incomplete"])("does not hide %s behind an earlier AnswerView", async (failure) => {
    const items = [
      event("start", start("attachment-error")),
      event("answer_view", { type: "answer_view", view_model: {
        schema_version: "answer-view-model.v1", request_id: "attachment-error",
        content_hash: "a".repeat(64), status: "partial", blocks: [], citations: [],
      } }),
    ];
    if (failure === "error") items.push(event("error", { type: "error", code: "attachment_failed", message: "失败" }));
    if (failure === "failed_view") items.push(event("answer_view", { type: "answer_view", view_model: {
      schema_version: "answer-view-model.v1", request_id: "attachment-error",
      content_hash: "b".repeat(64), status: "failed", blocks: [], citations: [],
    } }));
    if (failure !== "incomplete") items.push(event("done", { type: "done", request_id: "attachment-error", latency_ms: 1 }));
    vi.stubGlobal("fetch", mockFetch(() => sseResponse(items)));
    expect((await runBusinessTurn(turn("总结附件"))).status).toBe("failed");
  });

  it("marks EOF without done as interrupted while preserving received text", async () => {
    vi.stubGlobal("fetch", mockFetch(() => sseResponse([
      event("start", start("interrupted-1")),
      event("answer_delta", { type: "answer_delta", content: "partial answer" }),
    ])));
    const response = await runBusinessTurn(turn("question"));
    expect(response.status).toBe("failed");
    expect(response.text).toContain("partial answer");
    expect(response.text).toContain("中断");
    expect(response.diagnostics.error_code).toBe("stream_incomplete");
    expect(response.diagnostics.request_id).toBe("interrupted-1");
  });

  it("preserves partial text and request identity when the network reader fails", async () => {
    let reads = 0;
    const body = new ReadableStream<Uint8Array>({ pull(controller) {
      if (reads++ === 0) controller.enqueue(new TextEncoder().encode([
        event("start", start("broken-network")),
        event("answer_delta", { type: "answer_delta", content: "network partial" }), "",
      ].join("\n\n")));
      else controller.error(new TypeError("connection lost"));
    } });
    vi.stubGlobal("fetch", mockFetch(() => new Response(body, { headers: { "Content-Type": "text/event-stream" } })));
    const response = await runBusinessTurn(turn("question"));
    expect(response.status).toBe("failed");
    expect(response.text).toContain("network partial");
    expect(response.diagnostics).toMatchObject({ request_id: "broken-network", error_code: "stream_incomplete" });
  });

  it("forwards clarification continuation to the existing chat ingress", async () => {
    const fetchMock = mockFetch(() => sseResponse([
      event("start", start("resume-1")), event("done", { type: "done", request_id: "resume-1", latency_ms: 1 }),
    ]));
    vi.stubGlobal("fetch", fetchMock);
    await runBusinessTurn({ ...turn("2025"), clarificationResume: { pending_route_state_id: "pending-1", resume_token: "a".repeat(32) } });
    expect(JSON.parse(String(fetchMock.mock.calls[0][1]?.body)).clarification_resume).toEqual({ pending_route_state_id: "pending-1", resume_token: "a".repeat(32) });
  });

  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it("submits a descriptive-analysis question once to the governed chat ingress", async () => {
    const fetchMock = mockFetch(() =>
      sseResponse([
        event("start", start("sales-1")),
        event("route", { type: "route", route: "chat", reason: "ROUTE_PLAN_EXECUTION_ADAPTED", flags: {} }),
        event("table", analyticsTable()),
        event("answer_delta", { type: "answer_delta", content: "2024 年 1 月 PP 产品销量已汇总。" }),
        event("citations", { type: "citations", items: [] }),
        event("done", { type: "done", request_id: "sales-1", latency_ms: 9 }),
      ]),
    );
    vi.stubGlobal("fetch", fetchMock);

    const result = await runBusinessTurn(turn("2024年1月 PP 产品销量怎么样？"));

    expect(fetchMock).toHaveBeenCalledTimes(1);
    expect(fetchMock.mock.calls[0][0]).toBe("/api/chat");
    const requestBody = JSON.parse(
      String((fetchMock.mock.calls[0][1] as RequestInit).body),
    ) as Record<string, unknown>;
    expect(requestBody).toMatchObject({
      workspace_mode: "auto",
      execution_progress_version: "execution-task-progress.v2",
    });
    expect(requestBody).not.toHaveProperty("kb_id");
    expect(requestBody).not.toHaveProperty("resource_ids");
    expect(requestBody).not.toHaveProperty("resource_scope_mode");
    expect(requestBody).not.toHaveProperty("collection_name");
    expect(requestBody).not.toHaveProperty("release_id");
    expect(requestBody).not.toHaveProperty("profile_index_version_id");
    expect(result.capability).toBe("descriptive_analytics");
    expect(result.text).toContain("PP 产品销量");
  });

  it("sends public knowledge to the same ingress without a workspace preflight", async () => {
    const fetchMock = mockFetch(() =>
      sseResponse([
        event("start", start("newton-1")),
        event("route", { type: "route", route: "chat", reason: "DIRECT_ANSWER_NO_TOOLS", flags: { retrieval_skipped: true } }),
        event("retrieval", { type: "retrieval", planner: "direct_answer_no_tools", table_fact_hits: 0, vector_hits: 0, rerank_hits: 0 }),
        event("answer_delta", { type: "answer_delta", content: "牛顿第一定律描述物体在合外力为零时保持原有运动状态。" }),
        event("citations", { type: "citations", items: [] }),
        event("done", { type: "done", request_id: "newton-1", latency_ms: 4 }),
      ]),
    );
    vi.stubGlobal("fetch", fetchMock);

    const result = await runBusinessTurn(turn("解释牛顿第一定律"));

    expect(fetchMock).toHaveBeenCalledTimes(1);
    expect(fetchMock.mock.calls[0][0]).toBe("/api/chat");
    expect(result.text).toContain("合外力为零");
    expect(result.citations).toEqual([]);
  });

  it("always leaves workspace routing to the backend", async () => {
    const fetchMock = mockFetch(() => sseResponse([event("start", start("manual-1")), event("done", { type: "done", request_id: "manual-1", latency_ms: 1 })]));
    vi.stubGlobal("fetch", fetchMock);

    await runBusinessTurn(turn("销售额"));

    expect(JSON.parse(String((fetchMock.mock.calls[0][1] as RequestInit).body))).toMatchObject({
      workspace_mode: "auto",
    });
  });

  it("forwards the server-memory turn identifiers without changing the chat endpoint", async () => {
    const fetchMock = mockFetch(() =>
      sseResponse([
        event("start", start("memory-1")),
        event("done", { type: "done", request_id: "memory-1", latency_ms: 1 }),
      ]),
    );
    vi.stubGlobal("fetch", fetchMock);

    await runBusinessTurn({
      ...turn("继续分析"),
      clientCorrelationId: "turn-123",
      expectedSessionRevision: 4,
    });

    expect(JSON.parse(String((fetchMock.mock.calls[0][1] as RequestInit).body))).toMatchObject({
      client_correlation_id: "turn-123",
      expected_session_revision: 4,
    });
  });

  it.each([
    [409, "session_revision_conflict"],
    [422, "server_memory_request_invalid"],
  ])("preserves the typed primary-memory ingress code for HTTP %i", async (status, code) => {
    const fetchMock = mockFetch(
      () =>
        new Response(JSON.stringify({ detail: { code } }), {
          status,
          headers: { "Content-Type": "application/json" },
        }),
    );
    vi.stubGlobal("fetch", fetchMock);

    const result = await runBusinessTurn(turn("primary memory request"));

    expect(result.status).toBe("failed");
    expect(result.diagnostics).toMatchObject({
      http_status: status,
      error_code: code,
    });
  });

  it("ignores poisoned legacy knowledge scope fields on an ordinary chat request", async () => {
    const fetchMock = mockFetch(() => sseResponse([event("start", start("scope-1")), event("done", { type: "done", request_id: "scope-1", latency_ms: 1 })]));
    vi.stubGlobal("fetch", fetchMock);

    const legacyRequest = {
      ...turn("产品说明书怎么安装？"),
      resourceScopeMode: "scoped",
      resourceIds: ["kb-product", "kb-procedure"],
      kbId: "kb-product",
      collection_name: "private-collection",
      release_id: "release-private",
      profile_index_version_id: "profile-private",
    } as Parameters<typeof runBusinessTurn>[0] & Record<string, unknown>;
    await runBusinessTurn(legacyRequest);

    const requestBody = JSON.parse(
      String((fetchMock.mock.calls[0][1] as RequestInit).body),
    ) as Record<string, unknown>;
    expect(requestBody).toMatchObject({ workspace_mode: "auto" });
    for (const field of [
      "kb_id",
      "resource_ids",
      "resource_scope_mode",
      "collection_name",
      "release_id",
      "profile_index_version_id",
    ]) {
      expect(requestBody).not.toHaveProperty(field);
    }
  });

  it("keeps analytics detail and report endpoints available only for result follow-up", async () => {
    const fetchMock = mockFetch(() => new Response(JSON.stringify({ detail_id: "detail-1", rows: [] }), { status: 200, headers: { "Content-Type": "application/json" } }));
    vi.stubGlobal("fetch", fetchMock);

    await requestAnalysisDetails("detail-1");
    await freezeAnalysisReport("detail-1");

    expect(fetchMock.mock.calls.map(([input]) => input)).toEqual([
      "/api/business/analytics/detail-1/details?offset=0&limit=50",
      "/api/business/analytics/detail-1/report",
    ]);
  });
});

function turn(message: string) {
  return { message, sessionId: "s1", history: [] };
}

function start(requestId: string) {
  return { type: "start", request_id: requestId, session_id: "s1", timestamp: "2026-08-13T00:00:00Z" };
}

function analyticsTable() {
  return {
    type: "table",
    columns: ["产品", "销量"],
    rows: [["PP", "120"]],
    table_name: "销量分析",
    source: { version: "table-source.v1", source_kind: "analytics", source_profile: "validation_snapshot", source_id: "sales", source_name: "销售快照" },
  };
}

function event(name: string, data: object): string {
  return `event: ${name}\ndata: ${JSON.stringify(data)}`;
}

function sseResponse(events: string[]): Response {
  return new Response(events.join("\n\n"), { status: 200, headers: { "Content-Type": "text/event-stream" } });
}

function mockFetch(response: () => Response): FetchMock {
  return vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    void input;
    void init;
    return response();
  });
}
