import { createPinia, setActivePinia } from "pinia";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { h } from "vue";
import { renderToString } from "vue/server-renderer";
import MessageBubble from "@/components/MessageBubble.vue";
import { runBusinessTurn } from "@/api/business";
import { SseParser } from "@/utils/sseParser";
import type { ChatEvent } from "@/types/events";
import { useChatStore } from "./chat";

const sessions = vi.hoisted(() => ({ listMessages: vi.fn(), appendMessage: vi.fn() }));
vi.mock("@/api/sessions", () => ({
  sessionsApi: sessions,
  SessionsApiError: class extends Error {},
}));

function failureStream(code: string, message: string, content?: string, includeDone = true): string {
  const events: ChatEvent[] = [
    { type: "start", request_id: "composite-1", session_id: "review", timestamp: "2026-09-11T00:00:00Z" },
    { type: "route", route: "hybrid", reason: "governed_composite", flags: {} },
    ...(content ? [{ type: "answer_delta" as const, content }] : []),
    { type: "error", code, message },
    ...(includeDone ? [{ type: "done" as const, request_id: "composite-1", latency_ms: 12 }] : []),
  ];
  return events.map((event) => `event: ${event.type}\ndata: ${JSON.stringify(event)}\n\n`).join("");
}

function rejectedRouteStream(stage: "authorization" | "execution" = "authorization"): string {
  const events: ChatEvent[] = [
    { type: "start", request_id: "composite-1", session_id: "review", timestamp: "2026-09-11T00:00:00Z" },
    { type: "route", route: "clarify", reason: "ROUTE_PLAN_REJECT", terminal_stage: stage,
      flags: { route_plan_disposition: "reject", retrieval_skipped: true, execution_skipped: true,
        reason_codes: ["ROUTE_PLAN_REJECT", "AUTHORIZED_GOALS_LIMITED"] } },
    { type: "retrieval", planner: "route_plan_guard", table_fact_hits: 0, vector_hits: 0, rerank_hits: 0 },
    { type: "answer_delta", content: "当前授权范围无法完成该请求。" },
    { type: "citations", items: [] },
    { type: "done", request_id: "composite-1", latency_ms: 12 },
  ];
  return events.map((event) => `event: ${event.type}\ndata: ${JSON.stringify(event)}\n\n`).join("");
}

function cancelledStream(): string {
  const events: ChatEvent[] = [
    { type: "start", request_id: "cancel-1", session_id: "review", timestamp: "2026-10-15T00:00:00Z" },
    { type: "route", route: "clarify", reason: "CANCELLED_BY_USER", terminal_stage: "routing",
      flags: { route_plan_disposition: "reject", reason_codes: ["CANCELLED_BY_USER"] } },
    { type: "answer_delta", content: "本次任务已取消。" },
    { type: "citations", items: [] },
    { type: "done", request_id: "cancel-1", latency_ms: 12 },
  ];
  return events.map((event) => `event: ${event.type}\ndata: ${JSON.stringify(event)}\n\n`).join("");
}

describe("safe failure delivery across chat consumers", () => {
  beforeEach(() => {
    setActivePinia(createPinia());
    vi.resetAllMocks();
    sessions.listMessages.mockResolvedValue([]);
    sessions.appendMessage.mockResolvedValue({});
  });
  afterEach(() => { vi.unstubAllGlobals(); });

  it.each([
    ["governed_database_access_denied", "当前账号没有权限完成订单与规则的组合查询。"],
    ["knowledge_base_access_revoked", "知识库访问权限已变化，无法完成本次组合查询。"],
    ["governed_composite_delivery_failed", "本次查询未完成，请稍后重试。"],
  ])("shows %s in the bubble and keeps failure after done", async (code, message) => {
    const store = useChatStore();
    store.beginTurn("review", "查询订单并解释相关规则", { persist: false });
    const parser = new SseParser();
    for (const event of [...parser.feed(failureStream(code, message)), ...parser.finish()]) {
      store.applyEvent(event);
    }
    const assistant = store.messages[1];
    expect(assistant.status).toBe("error");
    expect(store.isStreaming).toBe(false);
    expect(assistant.content).toBe(message);
    expect(assistant.traceSnapshot?.error).toContain(code);
    const html = await renderToString(h(MessageBubble, { message: assistant }));
    expect(html).toContain(message);
    expect(html).not.toContain("暂无可展示文本");
    expect(html).not.toContain(code);
    expect(assistant.answerView).toBeNull();
    expect(assistant.table).toBeNull();
    expect(assistant.citations).toEqual([]);
  });

  it("retains already displayed text without replacing it with an error or diagnostic code", () => {
    const store = useChatStore();
    store.beginTurn("review", "问题", { persist: false });
    store.applyEvent({ type: "answer_delta", content: "已经收到的回答内容。" });
    store.applyEvent({ type: "error", code: "safe_failure", message: "请求未完成，请重试。" });
    store.applyEvent({ type: "done", request_id: "composite-1", latency_ms: 12 });
    expect(store.messages[1]).toMatchObject({ content: "已经收到的回答内容。", status: "error" });
  });

  it("recovers the account answer-method denial from a live error event", async () => {
    const store = useChatStore();
    store.beginTurn("review", "问题", { persist: false });
    for (const event of new SseParser().feed(failureStream("network_permission_denied", "执行状态已保留。"))) {
      store.applyEvent(event);
    }
    const html = await renderToString(h(MessageBubble, { message: store.messages[1] }));
    expect(html).toContain("当前账号未获准使用此回答方式");
    expect(html).not.toContain("业务权限");
  });

  it("clears an already displayed fragment when the bounded observation is revoked", async () => {
    const message = "当前权限或资料状态不允许继续查看。";
    const raw = failureStream("agent_scope_changed", message, "合成受限正文", false);
    const response = () => new Response(raw, { headers: {
      "content-type": "text/event-stream", "x-agent-run-id": "owned-run",
    } });
    vi.stubGlobal("fetch", vi.fn().mockImplementation(response));
    const result = await runBusinessTurn({ message: "", sessionId: "review", history: [] },
      { observeRunId: "owned-run" });
    expect(result).toMatchObject({
      status: "permission_denied", text: message, lookup: null, citations: [],
      diagnostics: { request_id: "composite-1", error_code: "agent_scope_changed" },
    });
    expect(JSON.stringify(result)).not.toContain("合成受限正文");

    const store = useChatStore();
    store.beginTurn("review", "问题", { persist: false });
    for (const event of new SseParser().feed(raw)) store.applyEvent(event);
    expect(store.messages[1]).toMatchObject({ content: message, status: "error", citations: [] });
    expect(await renderToString(h(MessageBubble, { message: store.messages[1] }))).not.toContain("合成受限正文");
  });

  it("the active dialogue adapter also preserves a rejected composite as visible failure", async () => {
    const message = "当前账号没有权限完成订单与规则的组合查询。";
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(new Response(
      failureStream("governed_database_access_denied", message),
      { headers: { "content-type": "text/event-stream" } },
    )));
    const result = await runBusinessTurn({
      message: "查询订单 RD3601803140042 并解释相关规则", sessionId: "review", history: [],
    });
    expect(result.status).toBe("failed");
    expect(result.text).toBe(message);
    expect(result.lookup).toBeNull();
    expect(result.citations).toEqual([]);
    expect(result.diagnostics.error_code).toBe("governed_database_access_denied");
  });

  it("keeps received answer text and its limitations when a later transport error arrives", async () => {
    const text = "已核验的部分内容。【1】\n\n限制：资料尚未覆盖全部问题。";
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(new Response(
      failureStream("stream_interrupted", "连接已中断。", text),
      { headers: { "content-type": "text/event-stream" } },
    )));
    const result = await runBusinessTurn({ message: "问题", sessionId: "review", history: [] });
    expect(result.status).toBe("failed");
    expect(result.text).toBe(text);
    expect(result.diagnostics.error_code).toBe("stream_interrupted");
  });

  it.each(["查询订单 RD3601803140042 并解释相关规则", "查询销售记录并解释相关规则"])(
    "preserves the server's authorization rejection without ErrorEvent for %s", async (message) => {
      vi.stubGlobal("fetch", vi.fn().mockResolvedValue(new Response(rejectedRouteStream(),
        { headers: { "content-type": "text/event-stream" } })));
      const result = await runBusinessTurn({ message, sessionId: "review", history: [] });
      expect(result.status).toBe("permission_denied");
      expect(result.text).toBe("当前授权范围无法完成该请求。");
      expect(result.diagnostics.error_code).toBe("ROUTE_PLAN_REJECT");
      expect(result.lookup).toBeNull();
      expect(result.citations).toEqual([]);
    },
  );

  it("does not mislabel an execution-stage rejection as missing permission", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(new Response(rejectedRouteStream("execution"),
      { headers: { "content-type": "text/event-stream" } })));
    const result = await runBusinessTurn({ message: "查询记录并解释规则", sessionId: "review", history: [] });
    expect(result.status).toBe("failed");
  });

  it("the ordinary chat consumer also treats canonical reject plus done as failure", () => {
    const store = useChatStore();
    store.beginTurn("review", "查询订单并解释规则", { persist: false });
    const parser = new SseParser();
    for (const event of [...parser.feed(rejectedRouteStream()), ...parser.finish()]) store.applyEvent(event);
    expect(store.messages[1]).toMatchObject({ content: "当前授权范围无法完成该请求。", status: "error" });
    expect(store.trace.error).toBe("");
  });

  it("completes an explicit cancellation in both consumers without a failure or no-data status", async () => {
    const store = useChatStore();
    store.beginTurn("review", "取消订单 RD3601803140042 的查询", { persist: false });
    const parser = new SseParser();
    for (const event of [...parser.feed(cancelledStream()), ...parser.finish()]) store.applyEvent(event);
    expect(store.messages[1]).toMatchObject({ content: "本次任务已取消。", status: "complete" });
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(new Response(cancelledStream(),
      { headers: { "content-type": "text/event-stream" } })));
    const result = await runBusinessTurn({ message: "取消订单 RD3601803140042 的查询", sessionId: "review", history: [] });
    expect(result.status).toBe("success");
    expect(result.diagnostics.error_code).toBeNull();
    expect(result.citations).toEqual([]);
  });

  it("keeps a real error after a cancellation route as failure", () => {
    const store = useChatStore();
    store.beginTurn("review", "取消", { persist: false });
    store.applyEvent({ type: "route", route: "clarify", reason: "CANCELLED_BY_USER", flags: { route_plan_disposition: "reject" } });
    store.applyEvent({ type: "error", code: "server_memory_write_failed", message: "会话保存失败。" });
    store.applyEvent({ type: "done", request_id: "cancel-1", latency_ms: 12 });
    expect(store.messages[1].status).toBe("error");
  });

  it("restores the server-persisted refusal text without turning it into a successful answer", async () => {
    const message = "当前授权范围无法完成该请求。";
    sessions.listMessages.mockResolvedValue([{
      message_id: "failed-history", role: "assistant", content: message, citations: [],
      delivery_status: "failed", structured_result: null, request_id: "composite-1",
      created_at: "2026-09-11T00:00:00Z",
    }]);
    const store = useChatStore();
    store.selectSession("saved");
    await vi.waitFor(() => expect(store.messages).toHaveLength(1));
    expect(store.messages[0]).toMatchObject({ content: message, status: "error" });
    const html = await renderToString(h(MessageBubble, { message: store.messages[0] }));
    expect(html).toContain(message);
    expect(html).toContain("这次回答没有完成");
    expect(html).toContain('role="alert"');
    expect(sessions.appendMessage).not.toHaveBeenCalled();
  });
});
