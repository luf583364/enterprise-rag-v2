import { createPinia, setActivePinia } from "pinia";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import type { BusinessMessagePayload } from "@shared/business";
import type { AnswerViewModelV1 } from "@shared/answer-view-model";
import type { ExecutionTaskProgressV2 } from "@shared/events";
import type { ChatEvent } from "@/types/events";
import type { IdentityUser } from "@/types/identity";
import type { MessageDTO } from "@/types/sessions";

const { appendMessage, createSession, listMessages, listSessions, memoryCapability, runBusinessTurn } = vi.hoisted(() => ({
  appendMessage: vi.fn(),
  createSession: vi.fn(),
  listMessages: vi.fn(),
  listSessions: vi.fn(),
  memoryCapability: vi.fn(),
  runBusinessTurn: vi.fn(),
}));

vi.mock("@/api/business", () => ({ runBusinessTurn }));
vi.mock("@/api/sessions", () => ({
  SessionsApiError: class SessionsApiError extends Error {
    constructor(message: string, readonly status: number) {
      super(message);
    }
  },
  sessionsApi: {
    listMessages,
    list: listSessions,
    appendMessage,
    create: createSession,
    memoryCapability,
  },
}));

import { useDialogueStore } from "./dialogue";
import { useAuthStore } from "./auth";
import { useSessionsStore } from "./sessions";

describe("dialogue business result isolation", () => {
  afterEach(() => { vi.restoreAllMocks(); });
  beforeEach(() => {
    setActivePinia(createPinia());
    appendMessage.mockReset();
    appendMessage.mockResolvedValue(null);
    createSession.mockReset();
    createSession.mockResolvedValue(null);
    listMessages.mockReset();
    listMessages.mockResolvedValue([]);
    listSessions.mockReset();
    listSessions.mockResolvedValue([]);
    memoryCapability.mockReset();
    memoryCapability.mockResolvedValue({
      session_id: "dialogue-default",
      enabled: false,
      mode: "disabled",
      session_revision: 0,
      turn_state: "ready",
      client_history_required: true,
      client_message_writes_allowed: true,
      expected_revision_required: false,
    });
    runBusinessTurn.mockReset();
    runBusinessTurn.mockImplementation(async ({ sessionId }: { sessionId: string }) =>
      payload(sessionId),
    );
  });

  it("passes explicit attachment refresh and retains all original references", async () => {
    const store = useDialogueStore();
    await store.sendMessage("分析附件", ["att-a", "att-b"], undefined, true);
    expect(runBusinessTurn).toHaveBeenCalledWith(expect.objectContaining({
      attachmentAnalysisRefresh: true, attachmentRefs: ["att-a", "att-b"],
    }), expect.anything());
    expect(store.messages[1].attachmentAnalysisRequest).toEqual({
      message: "分析附件", attachment_refs: ["att-a", "att-b"],
    });
  });

  it("keeps request-bound task progress on the active assistant", async () => {
    const progress: ExecutionTaskProgressV2 = {
      schema_version: "execution-task-progress.v2",
      request_id: "dialogue-progress",
      agent_run_id: "run-1",
      sequence: 4,
      plan_revision: 1,
      phase: "analysis",
      status: "running",
      nodes: [],
    };
    runBusinessTurn.mockImplementationOnce(async ({ sessionId }, options) => {
      options.onChatEvent?.({
        type: "start",
        request_id: progress.request_id,
        session_id: sessionId,
        timestamp: "2026-09-20T00:00:00Z",
      });
      options.onChatEvent?.({ type: "task_progress", progress });
      return payload(sessionId);
    });
    const store = useDialogueStore();

    await store.sendMessage("分析附件");

    expect(store.messages[1].executionProgress).toEqual(progress);
  });

  it.each([false, true])("resumes only an unexpired clarification (expired=%s)", async (expired) => {
    const now = Date.parse("2026-09-10T09:00:00Z");
    const clock = vi.spyOn(Date, "now").mockReturnValue(now);
    const credential = { pending_route_state_id: "pending-test", resume_token: "x".repeat(32) };
    runBusinessTurn.mockImplementationOnce(async ({ sessionId }, options) => {
      options.onChatEvent({
        type: "route", route: "clarify", reason: "ROUTE_PLAN_CLARIFY", flags: {},
        clarification: { ...credential, expires_at: new Date(now + 60_000).toISOString(), attempt: 1, max_attempts: 2 },
      });
      return payload(sessionId);
    });
    const store = useDialogueStore();
    await store.sendMessage("查询订单");
    clock.mockReturnValue(now + (expired ? 60_000 : 30_000));
    await store.sendMessage("查询牌号 T03 的订单/销售记录");
    expect(runBusinessTurn.mock.calls[1][0].clarificationResume).toEqual(expired ? undefined : credential);
    expect(JSON.stringify(appendMessage.mock.calls)).not.toContain(credential.resume_token);
  });

  it("keeps structured results isolated when sessions switch", async () => {
    const store = useDialogueStore();
    store.selectSession("business-s1");
    await store.sendMessage("本月销售额");
    expect(store.latestBusinessPayload?.text).toBe("business-s1-result");

    expect(store.selectSession("business-s2")).toBe(true);
    expect(store.latestBusinessPayload).toBeNull();
    await store.sendMessage("本月订单数");
    expect(store.latestBusinessPayload?.text).toBe("business-s2-result");

    expect(store.selectSession("business-s1")).toBe(true);
    expect(store.latestBusinessPayload?.text).toBe("business-s1-result");
    expect(store.messagesBySession["business-s2"][1].business?.text).toBe("business-s2-result");
  });

  it("keeps a background response on its source session and marks it unread", async () => {
    let resolveTurn: ((value: BusinessMessagePayload) => void) | undefined;
    let emitEvent: ((event: ChatEvent) => void) | undefined;
    runBusinessTurn.mockImplementationOnce(
      async (
        _request: unknown,
        options: { onChatEvent?: (event: ChatEvent) => void },
      ) => {
        emitEvent = options.onChatEvent;
        return await new Promise<BusinessMessagePayload>((resolve) => {
          resolveTurn = resolve;
        });
      },
    );
    const store = useDialogueStore();
    store.selectSession("background-s1");

    const pending = store.sendMessage("后台生成回答");
    await Promise.resolve();
    expect(store.selectSession("foreground-s2")).toBe(true);
    expect(store.messages).toHaveLength(0);

    emitEvent?.({
      type: "start",
      request_id: "background-request",
      session_id: "background-s1",
      timestamp: "2026-08-25T00:00:00Z",
    });
    expect(store.trace.requestId).toBe("");
    expect(store.messagesBySession["background-s1"][1].traceSnapshot?.requestId).toBe(
      "background-request",
    );

    resolveTurn?.(payload("background-s1"));
    await pending;

    expect(store.messages).toHaveLength(0);
    expect(store.messagesBySession["background-s1"][1]).toMatchObject({
      content: "background-s1-result",
      status: "complete",
    });
    expect(store.unreadSessionIds).toContain("background-s1");

    expect(store.selectSession("background-s1")).toBe(true);
    expect(store.unreadSessionIds).not.toContain("background-s1");
    expect(store.messages[1].content).toBe("background-s1-result");
  });

  it("always releases the input lock after a failed result", async () => {
    runBusinessTurn.mockResolvedValueOnce({
      ...payload("s1"),
      status: "failed",
      text: "授权知识资源暂时无法检索，请稍后重试。",
      diagnostics: {
        ...payload("s1").diagnostics,
        error_code: "authorized_resource_retrieval_unavailable",
      },
    });
    const store = useDialogueStore();
    store.selectSession("s1");

    await store.sendMessage("触发异常");

    expect(store.isStreaming).toBe(false);
    expect(store.inputLocked).toBe(false);
    expect(store.messages[1].status).toBe("error");
    expect(store.messages[1].content).toBe("授权知识资源暂时无法检索，请稍后重试。");
    expect(store.messages[1].content).not.toContain("未返回答案内容");
  });

  it("does not feed a failed round back into the next routing history", async () => {
    runBusinessTurn.mockResolvedValueOnce({
      ...payload("s1"),
      status: "failed",
      text: "授权知识资源暂时无法检索，请稍后重试。",
      diagnostics: {
        ...payload("s1").diagnostics,
        error_code: "authorized_resource_retrieval_unavailable",
      },
    });
    const store = useDialogueStore();
    store.selectSession("s1");

    await store.sendMessage("公司的年休假制度是什么样的啊？");
    await store.sendMessage("公司的年休假制度是什么样的啊？");

    expect(runBusinessTurn).toHaveBeenLastCalledWith(
      expect.objectContaining({ history: [] }),
      expect.any(Object),
    );
  });

  it("renders immediate pending feedback and applies streamed knowledge deltas", async () => {
    vi.useFakeTimers();
    let resolveTurn: ((value: BusinessMessagePayload) => void) | undefined;
    let emitDelta: ((content: string) => void) | undefined;
    runBusinessTurn.mockImplementationOnce(
      async (
        _request: unknown,
        options: {
          onStatus?: (status: "planning") => void;
          onAnswerDelta?: (content: string) => void;
        },
      ) => {
        options.onStatus?.("planning");
        emitDelta = options.onAnswerDelta;
        return await new Promise<BusinessMessagePayload>((resolve) => {
          resolveTurn = resolve;
        });
      },
    );
    const store = useDialogueStore();

    const request = store.sendMessage("产品说明书中的安装步骤是什么？");
    await Promise.resolve();

    expect(store.messages[0].content).toBe("产品说明书中的安装步骤是什么？");
    expect(store.messages[1].business?.text).toContain("正在识别业务能力");
    expect(store.inputLocked).toBe(true);

    emitDelta?.("根据产品说明书，先连接电源。");
    vi.advanceTimersByTime(40);
    expect(store.messages[1].business?.text).toContain("根据产品");

    resolveTurn?.(payload("dialogue-default"));
    await vi.runAllTimersAsync();
    await request;
    expect(store.inputLocked).toBe(false);
    vi.useRealTimers();
  });

  it("projects only actual routing and SSE events into the assistant trace", async () => {
    let resolveTurn: ((value: BusinessMessagePayload) => void) | undefined;
    runBusinessTurn.mockImplementationOnce(
      async (
        _request: unknown,
        options: {
          onChatEvent?: (event: ChatEvent) => void;
        },
      ) => {
        options.onChatEvent?.({
          type: "start",
          request_id: "request-1",
          session_id: "dialogue-default",
          timestamp: "2026-07-16T00:00:00Z",
        });
        options.onChatEvent?.({
          type: "context",
          dialogue_act: "new_question",
          standalone_query: "产品怎么安装",
          inherits_previous_turn: false,
        });
        options.onChatEvent?.({
          type: "route",
          route: "doc",
          reason: "knowledge_scope",
          flags: {},
        });
        options.onChatEvent?.({
          type: "retrieval",
          planner: "hybrid",
          table_fact_hits: 0,
          vector_hits: 3,
          rerank_hits: 2,
        });
        options.onChatEvent?.({
          type: "answer_delta",
          content: "正在检索知识库并整理回答，请稍等",
        });
        return await new Promise<BusinessMessagePayload>((resolve) => {
          resolveTurn = resolve;
        });
      },
    );
    const store = useDialogueStore();

    const pending = store.sendMessage("产品怎么安装");
    await Promise.resolve();

    const streaming = store.messages[1];
    expect(streaming.activity).toBe("retrieving");
    expect(streaming.traceSnapshot).toMatchObject({
      requestId: "request-1",
      route: { route: "doc" },
      retrieval: { vector_hits: 3, rerank_hits: 2 },
    });

    resolveTurn?.(payload("dialogue-default"));
    await pending;

    expect(store.messages[1].activity).toBeUndefined();
    expect(store.messages[1].traceSnapshot?.latencyMs).toBe(1);
    expect(store.messages[1].status).toBe("complete");
  });

  it("does not create a workspace preflight trace before the chat SSE timeline", async () => {
    let resolveTurn: ((value: BusinessMessagePayload) => void) | undefined;
    runBusinessTurn.mockImplementationOnce(
      async (
        _request: unknown,
        _options: unknown,
      ) => {
        void _options;
        return await new Promise<BusinessMessagePayload>((resolve) => {
          resolveTurn = resolve;
        });
      },
    );
    const store = useDialogueStore();

    const pending = store.sendMessage("产品怎么安装");
    await Promise.resolve();

    expect(store.trace.workspaceTraceId).toBe("");
    expect(store.trace.requestId).toBe("");
    expect(store.trace.route).toBeNull();

    resolveTurn?.(payload("dialogue-default"));
    await pending;
  });

  it("turns a completed zero-hit response into a readable refusal", async () => {
    runBusinessTurn.mockImplementationOnce(
      async (
        _request: unknown,
        options: {
          onChatEvent?: (event: ChatEvent) => void;
        },
      ) => {
        options.onChatEvent?.({
          type: "start",
          request_id: "empty-request-1",
          session_id: "dialogue-default",
          timestamp: "2026-07-23T00:00:00Z",
        });
        options.onChatEvent?.({
          type: "context",
          dialogue_act: "new_question",
          standalone_query: "不存在的知识",
          inherits_previous_turn: false,
        });
        options.onChatEvent?.({
          type: "route",
          route: "doc",
          reason: "knowledge_scope",
          flags: {},
        });
        options.onChatEvent?.({
          type: "retrieval",
          planner: "hybrid",
          table_fact_hits: 0,
          vector_hits: 0,
          rerank_hits: 0,
        });
        options.onChatEvent?.({
          type: "done",
          request_id: "empty-request-1",
          latency_ms: 10,
        });
        return { ...payload("dialogue-default"), text: "" };
      },
    );
    const store = useDialogueStore();

    await store.sendMessage("不存在的知识");

    expect(store.messages[1].content).toBe("未在知识库中找到相关信息。");
    expect(store.messages[1].status).toBe("complete");
  });

  it("leaves routing preference to the backend orchestrator", async () => {
    const store = useDialogueStore();
    await store.sendMessage("分析2020年销售额");

    expect(runBusinessTurn).toHaveBeenCalledWith(
      expect.not.objectContaining({ routingPreference: expect.anything() }),
      expect.any(Object),
    );
  });

  it("uses the server-owned memory turn contract for an authenticated dialogue", async () => {
    vi.stubGlobal("crypto", { randomUUID: () => "00000000-0000-4000-8000-000000000001" });
    authenticate();
    listSessions.mockResolvedValueOnce([
      {
        session_id: "dialogue-primary",
        session_type: "dialogue",
        title: "智能对话",
        message_revision: 4,
        created_at: "2026-09-03T00:00:00Z",
        updated_at: "2026-09-03T00:00:00Z",
      },
    ]);
    memoryCapability.mockResolvedValueOnce({
      session_id: "dialogue-primary",
      enabled: true,
      mode: "primary",
      session_revision: 4,
      turn_state: "ready",
      client_history_required: false,
      client_message_writes_allowed: false,
      expected_revision_required: true,
    });
    const sessions = useSessionsStore();
    await sessions.ensureHydrated();
    const store = useDialogueStore();
    store.selectSession("dialogue-primary");

    await store.sendMessage("继续分析附件");

    expect(runBusinessTurn).toHaveBeenLastCalledWith(
      expect.objectContaining({
        history: [],
        clientCorrelationId: "turn-00000000-0000-4000-8000-000000000001",
        expectedSessionRevision: 4,
      }),
      expect.any(Object),
    );
    expect(appendMessage).not.toHaveBeenCalled();
  });

  it("bounds persisted session history to the workspace routing contract", async () => {
    const store = useDialogueStore();
    store.messagesBySession[store.sessionId] = Array.from({ length: 24 }, (_, index) => ({
      id: `history-${index}`,
      role: index % 2 === 0 ? ("user" as const) : ("assistant" as const),
      content: `turn-${index}`,
      citations: [],
      status: "complete" as const,
    }));

    await store.sendMessage("latest-turn");

    expect(runBusinessTurn).toHaveBeenLastCalledWith(
      expect.objectContaining({
        history: Array.from({ length: 20 }, (_, index) => ({
          role: (index + 4) % 2 === 0 ? "user" : "assistant",
          content: `turn-${index + 4}`,
        })),
      }),
      expect.any(Object),
    );
  });

  it("never carries knowledge scope state into an ordinary dialogue turn", async () => {
    const store = useDialogueStore();
    await store.sendMessage("产品如何安装？");
    const request = runBusinessTurn.mock.calls.at(-1)?.[0] as Record<string, unknown>;
    for (const field of [
      "kbId",
      "resourceIds",
      "resourceScopeMode",
      "collectionName",
      "releaseId",
      "profileIndexVersionId",
    ]) {
      expect(request).not.toHaveProperty(field);
    }
    expect(store).not.toHaveProperty("kbId");
    expect(store).not.toHaveProperty("resourceIds");
    expect(store).not.toHaveProperty("resourceScopeMode");
  });

  it("renders and persists an evidence-driven answer view without table wording", async () => {
    const view = answerView();
    runBusinessTurn.mockImplementationOnce(
      async (
        _request: unknown,
        options: { onChatEvent?: (event: ChatEvent) => void },
      ) => {
        options.onChatEvent?.({ type: "answer_view", view_model: view });
        return payload("dialogue-default");
      },
    );
    authenticate();
    const sessions = useSessionsStore();
    await sessions.ensureHydrated();
    const activeSessionId = sessions.activeDialogueSessionId;
    const store = useDialogueStore();
    store.selectSession(activeSessionId);

    await store.sendMessage("Y40呢");
    await flushTasks();

    expect(store.messages[1].answerView?.blocks[0]).toMatchObject({
      kind: "data_table",
      row_count: 1,
    });
    expect(appendMessage).toHaveBeenCalledWith(
      activeSessionId,
      expect.objectContaining({
        role: "assistant",
        structured_result: {
          version: "message-structured-result.v2",
          answer_view_model: view,
        },
      }),
      "",
    );
  });

  it("restores a persisted answer view after session hydration", async () => {
    const view = answerView();
    authenticate();
    listSessions.mockResolvedValueOnce([
      {
        session_id: "persisted-session",
        session_type: "dialogue",
        title: "智能对话",
        created_at: "2026-08-11T00:00:00Z",
      },
    ]);
    listMessages.mockResolvedValueOnce([
      messageDto("persisted-session", {
        version: "message-structured-result.v2",
        answer_view_model: view,
      }),
    ]);
    const sessions = useSessionsStore();
    await sessions.ensureHydrated();
    const store = useDialogueStore();

    store.selectSession("persisted-session");
    await vi.waitFor(() => expect(store.messages).toHaveLength(1));

    expect(store.messages[0].answerView).toEqual(view);
  });

  it("restores a failed server-memory turn as failed and excludes it from history", async () => {
    authenticate();
    listSessions.mockResolvedValueOnce([
      {
        session_id: "failed-session",
        session_type: "dialogue",
        title: "智能对话",
        created_at: "2026-09-03T02:01:00Z",
      },
    ]);
    listMessages.mockResolvedValueOnce([
      {
        message_id: "failed-user-turn",
        session_id: "failed-session",
        role: "user",
        content: "公司的年休假制度是什么样的啊？",
        citations: null,
        structured_result: null,
        request_id: null,
        ordinal: 1,
        session_revision: 1,
        idempotent_replay: false,
        delivery_status: "failed",
        error_code: "chat_pipeline_error",
        created_at: "2026-09-03T02:01:00Z",
      } satisfies MessageDTO,
    ]);
    const sessions = useSessionsStore();
    await sessions.ensureHydrated();
    const store = useDialogueStore();

    store.selectSession("failed-session");
    await vi.waitFor(() => expect(store.messages).toHaveLength(1));
    expect(store.messages[0].status).toBe("error");

    await store.sendMessage("请重新查询年休假制度");
    expect(runBusinessTurn).toHaveBeenLastCalledWith(
      expect.objectContaining({ history: [] }),
      expect.any(Object),
    );
  });

  it("does not probe or create an unknown local-only session", async () => {
    authenticate();
    const store = useDialogueStore();

    store.selectSession("missing-session");
    await flushTasks();

    expect(createSession).not.toHaveBeenCalled();
    expect(listMessages).not.toHaveBeenCalled();
  });

  it("explains a no-candidate result without asking the user to choose a knowledge base", async () => {
    runBusinessTurn.mockImplementationOnce(
      async (_request: unknown, options: { onChatEvent?: (event: ChatEvent) => void }) => {
        options.onChatEvent?.({
          type: "retrieval",
          planner: "hybrid",
          table_fact_hits: 0,
          vector_hits: 0,
          rerank_hits: 0,
          resource_selection: {
            schema_version: "resource-selection-trace.v1",
            selection_mode: "auto",
            strategy: "deterministic_ranked",
            outcome: "no_candidate",
            selector_version: "authorized-resource-selector.v1",
            catalog_hash: "a".repeat(64),
            hard_scope_applied: false,
            candidate_count: 0,
            selected_count: 0,
            max_selected: 10,
            selected_resources: [],
            searched_resource_ids: [],
            hit_resource_ids: [],
            failed_resource_ids: [],
            reason_codes: ["RESOURCE_SELECTION_NO_CANDIDATE"],
            duration_ms: 1,
          },
        });
        return { ...payload("dialogue-default"), text: "" };
      },
    );
    const store = useDialogueStore();

    await store.sendMessage("查询企业制度");

    expect(store.messages[1].content).toBe(
      "当前账号暂无可查询的已发布知识资源，请联系管理员。",
    );
    expect(store.messages[1].content).not.toContain("选择知识库");
  });
  it("retries a primary-memory turn once after synchronizing a newer revision", async () => {
    authenticate();
    await hydratePrimaryDialogueSession("primary-retry");
    memoryCapability
      .mockResolvedValueOnce(primaryCapability("primary-retry", 2))
      .mockResolvedValueOnce(primaryCapability("primary-retry", 4));
    runBusinessTurn
      .mockResolvedValueOnce(failedPayload("session_revision_conflict"))
      .mockResolvedValueOnce(payload("primary-retry"));
    const store = useDialogueStore();
    store.selectSession("primary-retry");

    const accepted = await store.sendMessage("retry after concurrent update");

    expect(accepted).toBe(true);
    expect(runBusinessTurn).toHaveBeenCalledTimes(2);
    expect(runBusinessTurn.mock.calls[0][0]).toMatchObject({
      sessionId: "primary-retry",
      expectedSessionRevision: 2,
    });
    expect(runBusinessTurn.mock.calls[1][0]).toMatchObject({
      sessionId: "primary-retry",
      expectedSessionRevision: 4,
    });
    expect(store.messages).toHaveLength(2);
    expect(store.messages.map((message) => message.role)).toEqual(["user", "assistant"]);
    expect(store.submissionError).toBeNull();
  });

  it("reconciles reused analysis with persisted history without a duplicate optimistic pair", async () => {
    authenticate();
    await hydratePrimaryDialogueSession("reuse");
    memoryCapability.mockResolvedValueOnce(primaryCapability("reuse", 2));
    const result = payload("reuse");
    result.diagnostics.error_code = "attachment_analysis_reused";
    runBusinessTurn.mockResolvedValueOnce(result);
    listMessages.mockResolvedValue([messageDto("reuse", null)]);
    const store = useDialogueStore();
    store.selectSession("reuse");
    await store.sendMessage("same attachment", ["att-a"]);
    expect(runBusinessTurn).toHaveBeenCalledTimes(1);
    expect(store.messages).toHaveLength(1);
    expect(store.messages[0].id).toBe("assistant-persisted");
  });

  it("removes the optimistic pair when primary ingress rejects it", async () => {
    authenticate();
    await hydratePrimaryDialogueSession("primary-invalid");
    memoryCapability.mockResolvedValueOnce(primaryCapability("primary-invalid", 2));
    runBusinessTurn.mockResolvedValueOnce(failedPayload("server_memory_request_invalid"));
    const store = useDialogueStore();
    store.selectSession("primary-invalid");

    const accepted = await store.sendMessage("do not leave a ghost turn");

    expect(accepted).toBe(false);
    expect(store.messages).toEqual([]);
    expect(store.submissionError).toContain("刷新页面");
    expect(store.inputLocked).toBe(false);
  });

  it("does not append a user message when the primary-memory capability cannot be verified", async () => {
    authenticate();
    await hydratePrimaryDialogueSession("primary-unavailable");
    memoryCapability.mockRejectedValueOnce(new Error("capability unavailable"));
    const store = useDialogueStore();
    store.selectSession("primary-unavailable");

    const accepted = await store.sendMessage("do not send without a memory contract");

    expect(accepted).toBe(false);
    expect(runBusinessTurn).not.toHaveBeenCalled();
    expect(store.messages).toEqual([]);
    expect(store.submissionError).toContain("未发送本次消息");
    expect(store.inputLocked).toBe(false);
  });
});

async function hydratePrimaryDialogueSession(sessionId: string): Promise<void> {
  listSessions.mockResolvedValueOnce([
    {
      session_id: sessionId,
      session_type: "dialogue",
      title: "Primary dialogue",
      created_at: "2026-09-04T00:00:00Z",
    },
  ]);
  await useSessionsStore().ensureHydrated();
}

function primaryCapability(sessionId: string, revision: number) {
  return {
    session_id: sessionId,
    enabled: true,
    mode: "primary" as const,
    session_revision: revision,
    turn_state: "ready" as const,
    client_history_required: false,
    client_message_writes_allowed: false,
    expected_revision_required: true,
  };
}

function failedPayload(errorCode: string): BusinessMessagePayload {
  return {
    ...payload("primary-failed"),
    status: "failed",
    text: "request rejected before persistence",
    diagnostics: {
      ...payload("primary-failed").diagnostics,
      http_status: errorCode === "server_memory_request_invalid" ? 422 : 409,
      error_code: errorCode,
    },
  };
}

function authenticate(): void {
  const user: IdentityUser = {
    user_id: "user-1",
    username: "admin",
    display_name: "admin",
    email: null,
    department: null,
    primary_department_id: null,
    primary_department: null,
    phone: null,
    position: null,
    timezone: "Asia/Shanghai",
    language: "zh-CN",
    role: "admin",
    status: "ACTIVE",
    is_active: true,
    status_changed_at: null,
    status_changed_by: null,
    must_change_password: false,
    failed_login_count: 0,
    locked_until: null,
    last_login_at: null,
    created_at: null,
    updated_at: null,
  };
  useAuthStore().user = user;
}

function payload(sessionId: string): BusinessMessagePayload {
  return {
    kind: "text",
    capability: "general_chat",
    status: "success",
    text: `${sessionId}-result`,
    decision: null,
    analytics: null,
    lookup: null,
    source: {
      source_profile: "unknown",
      freshness: "不涉及结构化数据查询",
      data_as_of: null,
      limitations: [],
      production_binding_enabled: false,
    },
    diagnostics: {
      request_id: `${sessionId}-request`,
      endpoint: "/api/chat",
      http_status: 200,
      latency_ms: 1,
      error_code: null,
    },
    raw_response: {},
  };
}

function answerView(): AnswerViewModelV1 {
  return {
    schema_version: "answer-view-model.v1",
    view_model_id: "view-y40",
    delivery_plan_ref: {
      artifact_id: "delivery-plan-y40",
      revision: 1,
      artifact_hash: "hash-plan-y40",
    },
    request_id: "request-y40",
    trace_id: "trace-y40",
    status: "ready",
    locale: "zh-CN",
    timezone: "Asia/Shanghai",
    blocks: [
      {
        kind: "data_table",
        block_id: "table-y40",
        order: 0,
        binding: {
        claim_ids: [],
        data_view_ids: ["data-view-y40"],
        comparison_matrix_ids: [],
        limitation_ids: [],
        evidence_ids: ["evidence-y40"],
        calculation_ids: [],
      },
        citation_ids: [],
        visibility: "primary",
        data_view_id: "data-view-y40",
        columns: [
          {
            column_id: "brand",
            label: "牌号",
            value_type: "string",
            width_hint: "normal",
          },
        ],
        rows: [
          {
            row_id: "row-y40",
            cells: [
              {
                column_id: "brand",
                value: "Y40",
                formatted_value: "Y40",
                status: "supported",
                citation_ids: [],
              },
            ],
          },
        ],
        row_count: 1,
        preview_row_count: 1,
        overflow: "horizontal_scroll",
        wrap_cells: true,
        sticky_header: true,
      },
    ],
    citations: [],
    artifacts: [],
    capabilities: [],
    reason_codes: ["EVIDENCE_TABLE_PROJECTED"],
    created_at: "2026-07-28T10:00:00+08:00",
    content_hash: "hash-y40",
  };
}

function messageDto(
  sessionId: string,
  structuredResult: MessageDTO["structured_result"],
): MessageDTO {
  return {
    message_id: "assistant-persisted",
    session_id: sessionId,
    role: "assistant",
    content: "Y40 的记录如下。",
    citations: [],
    structured_result: structuredResult,
    request_id: "request-y40",
    ordinal: 1,
    session_revision: 1,
    idempotent_replay: false,
    delivery_status: "complete",
    error_code: null,
    created_at: "2026-07-28T10:00:00+08:00",
  };
}

async function flushTasks(): Promise<void> {
  await Promise.resolve();
  await Promise.resolve();
  await Promise.resolve();
  await Promise.resolve();
}
