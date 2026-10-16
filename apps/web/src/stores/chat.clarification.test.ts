import { createPinia, setActivePinia } from "pinia";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { useSettingsStore } from "./settings";
import { useChatStore } from "./chat";

const mocks = vi.hoisted(() => ({
  streamChat: vi.fn(),
  appendMessage: vi.fn(),
  memoryCapability: vi.fn(),
  createSession: vi.fn(),
  listMessages: vi.fn(),
}));

vi.mock("@/api/chat", () => ({ streamChat: mocks.streamChat }));
vi.mock("@/api/sessions", () => ({
  SessionsApiError: class SessionsApiError extends Error {
    constructor(
      message: string,
      readonly status: number,
    ) {
      super(message);
    }
  },
  sessionsApi: {
    appendMessage: mocks.appendMessage,
    memoryCapability: mocks.memoryCapability,
    create: mocks.createSession,
    listMessages: mocks.listMessages,
  },
}));

describe("chat QR-09 clarification continuation", () => {
  afterEach(() => { vi.restoreAllMocks(); });
  beforeEach(() => {
    vi.spyOn(Date, "now").mockReturnValue(Date.parse("2026-07-22T00:00:00Z"));
    setActivePinia(createPinia());
    useSettingsStore().setStreamingOutputEnabled(false);
    vi.clearAllMocks();
    mocks.appendMessage.mockResolvedValue({});
    mocks.listMessages.mockResolvedValue([]);
    mocks.memoryCapability.mockResolvedValue({
      session_id: "default",
      enabled: false,
      mode: "disabled",
      session_revision: 0,
      turn_state: "ready",
      client_history_required: true,
      client_message_writes_allowed: true,
      expected_revision_required: false,
    });
    vi.stubGlobal("crypto", { randomUUID: () => "00000000-0000-4000-8000-000000000001" });
  });

  it("stores the one-time token per session and returns it on the next request", async () => {
    let call = 0;
    mocks.streamChat.mockImplementation(async (_request, options) => {
      call += 1;
      options.onEvent({
        type: "start",
        request_id: `request-${call}`,
        session_id: "default",
        timestamp: "2026-07-22T00:00:00Z",
      });
      options.onEvent(
        call === 1
          ? {
              type: "route",
              route: "clarify",
              reason: "ROUTE_PLAN_CLARIFY",
              flags: {},
              clarification: {
                pending_route_state_id: "pending-1",
                resume_token: "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
                attempt: 1,
                max_attempts: 2,
                expires_at: "2026-07-22T12:00:00Z",
              },
            }
          : { type: "route", route: "chat", reason: "resolved", flags: {} },
      );
      options.onEvent({ type: "answer_delta", content: call === 1 ? "请补充时间" : "已完成" });
      options.onEvent({ type: "citations", items: [] });
      options.onEvent({ type: "done", request_id: `request-${call}`, latency_ms: 1 });
      return { status: 200 };
    });

    const store = useChatStore();
    await store.sendMessage("分析销售额");

    expect(store.pendingClarificationsBySession.default).toEqual({
      pending_route_state_id: "pending-1",
      resume_token: "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
      expires_at: "2026-07-22T12:00:00Z",
    });
    expect(JSON.stringify(mocks.appendMessage.mock.calls)).not.toContain(
      "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
    );

    await store.sendMessage("2026年");

    expect(mocks.streamChat.mock.calls[1][0].clarification_resume).toEqual({
      pending_route_state_id: "pending-1",
      resume_token: "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
    });
    expect(store.pendingClarificationsBySession.default).toBeUndefined();
  });

  it.each(["2026-07-22T00:00:00Z", "2026-07-21T23:59:59Z", "invalid-date"])(
    "sends a new question without an expired or malformed resume credential (%s)", async (expiresAt) => {
      const store = useChatStore();
      store.pendingClarificationsBySession.default = {
        pending_route_state_id: "pending-expired",
        resume_token: "x".repeat(32),
        expires_at: expiresAt,
      };
      mocks.streamChat.mockResolvedValue({ status: 200 });
      await store.sendMessage("查询牌号 T03 的订单/销售记录");
      expect(mocks.streamChat.mock.calls[0][0].clarification_resume).toBeUndefined();
      expect(store.pendingClarificationsBySession.default).toBeUndefined();
    },
  );

  it("keeps the original credential and expiry after a retryable reply failure, then clears it on cancellation", () => {
    const store = useChatStore();
    store.beginTurn("default", "查询记录", { persist: false });
    const pending = { pending_route_state_id: "pending-retry", resume_token: "r".repeat(32), expires_at: "2026-07-22T12:00:00Z" };
    store.applyEvent({ type: "route", route: "clarify", reason: "ROUTE_PLAN_CLARIFY", flags: {},
      clarification: { ...pending, attempt: 1, max_attempts: 3 } });
    store.applyEvent({ type: "route", route: "clarify", reason: "ROUTE_PLAN_UNAVAILABLE",
      flags: { route_plan_disposition: "reject", reason_codes: ["SEMANTIC_REPLY_UNAVAILABLE"] } });
    expect(store.pendingClarificationsBySession.default).toEqual(pending);
    store.applyEvent({ type: "route", route: "clarify", reason: "CANCELLED_BY_USER", flags: { route_plan_disposition: "reject" } });
    expect(store.pendingClarificationsBySession.default).toBeUndefined();
  });
});
