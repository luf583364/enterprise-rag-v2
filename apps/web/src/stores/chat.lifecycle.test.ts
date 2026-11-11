import { createPinia, setActivePinia } from "pinia";
import { nextTick } from "vue";
import { beforeEach, describe, expect, it, vi } from "vitest";
import type { BusinessMessagePayload } from "@shared/business";
import type { IdentityUser } from "@/types/identity";
import type { MessageDTO, SessionDTO, SessionMemoryCapabilityDTO } from "@/types/sessions";

const api = vi.hoisted(() => ({
  list: vi.fn(),
  listMessages: vi.fn(),
  create: vi.fn(),
  appendMessage: vi.fn(),
  memoryCapability: vi.fn(),
  generateTitle: vi.fn(),
  rename: vi.fn(),
  remove: vi.fn(),
  runBusinessTurn: vi.fn(),
  streamChat: vi.fn(),
  recoverReportByRequest: vi.fn(),
}));
vi.mock("@/api/sessions", () => ({ sessionsApi: api, SessionsApiError: class extends Error {} }));
vi.mock("@/api/business", () => ({ runBusinessTurn: api.runBusinessTurn }));
vi.mock("@/api/chat", () => ({ streamChat: api.streamChat }));
vi.mock("@/api/reportExport", () => ({
  recoverReportByRequest: api.recoverReportByRequest,
  recoverCompletedReport: (requestId: string, apiKey: string, signal: AbortSignal) => api.recoverReportByRequest(requestId, { headers: apiKey ? { "X-API-Key": apiKey } : undefined, signal }),
  listReportInteractionTasks: async () => [],
  ReportExportApiError: class extends Error {
    constructor(message: string, readonly status: number) {
      super(message);
    }
  },
}));
import { useAuthStore } from "./auth";
import { useSessionsStore } from "./sessions";
import { useDialogueStore } from "./dialogue";
import { useChatStore } from "./chat";

function deferred<T>() {
  let resolve!: (value: T) => void;
  const promise = new Promise<T>((done) => {
    resolve = done;
  });
  return { promise, resolve };
}
function actor(id: string): IdentityUser {
  return { user_id: id, username: id, status: "ACTIVE" } as IdentityUser;
}
function session(id: string): SessionDTO {
  return {
    session_id: id,
    session_type: "dialogue",
    title: id,
    created_at: "2026-09-05T00:00:00Z",
    updated_at: "2026-09-05T00:00:00Z",
    message_revision: 0,
  };
}
function memory(): SessionMemoryCapabilityDTO {
  return {
    session_id: "A-session",
    enabled: true,
    mode: "primary",
    session_revision: 0,
    turn_state: "ready",
    client_history_required: false,
    client_message_writes_allowed: false,
    expected_revision_required: true,
  };
}
function result(text = "answer"): BusinessMessagePayload {
  return {
    kind: "text",
    capability: "general_chat",
    status: "success",
    text,
    decision: null,
    analytics: null,
    lookup: null,
    source: {
      source_profile: "unknown",
      freshness: "",
      data_as_of: null,
      limitations: [],
      production_binding_enabled: false,
    },
    diagnostics: {
      request_id: "request",
      endpoint: "/api/chat",
      http_status: 200,
      latency_ms: 1,
      error_code: null,
    },
    raw_response: {},
  };
}
async function flush() {
  await new Promise<void>((resolve) => setTimeout(resolve, 0));
}

describe("chat identity and request lifecycle", () => {
  beforeEach(() => {
    setActivePinia(createPinia());
    vi.resetAllMocks();
    api.list.mockResolvedValue([session("A-session"), session("B-session")]);
    api.listMessages.mockResolvedValue([]);
    api.create.mockResolvedValue({});
    api.appendMessage.mockResolvedValue({});
    api.memoryCapability.mockResolvedValue(memory());
    api.runBusinessTurn.mockResolvedValue(result());
  });
  it("keeps permission refusal visible and out of successful dialogue history", async () => {
    api.memoryCapability.mockResolvedValue({
      ...memory(), mode: "shadow", client_history_required: true,
      client_message_writes_allowed: true, expected_revision_required: false,
    });
    api.runBusinessTurn.mockResolvedValueOnce({
      ...result("当前授权范围无法完成该请求。"), status: "permission_denied",
    });
    const dialogue = useDialogueStore();
    dialogue.selectSession("A-session");
    await flush();
    await dialogue.sendMessage("查询未授权订单并解释规则");
    expect(dialogue.messages.at(-1)).toMatchObject({
      content: "当前授权范围无法完成该请求。", status: "error",
      business: { status: "permission_denied" },
    });
    expect(dialogue.inputLocked).toBe(false);
    expect(api.appendMessage.mock.calls.filter((call) => call[1].role === "assistant")).toHaveLength(0);
    await dialogue.sendMessage("一个有权限的新问题");
    expect(api.runBusinessTurn.mock.calls[1][0].history).toEqual([]);
  });
  it("rejects a previous actor's late list after the new actor has hydrated and clears both message caches", async () => {
    const auth = useAuthStore(),
      sessions = useSessionsStore(),
      dialogue = useDialogueStore(),
      chat = useChatStore();
    auth.user = actor("A");
    await nextTick();
    await sessions.ensureHydrated();
    dialogue.selectSession("A-session");
    await dialogue.sendMessage("A private question");
    chat.appendAssistantNotice("A private QA answer");
    auth.clearSession();
    await nextTick();
    auth.user = actor("A");
    await nextTick();
    const late = deferred<SessionDTO[]>();
    api.list.mockReturnValueOnce(late.promise);
    const oldRequest = sessions.ensureHydrated();
    auth.clearSession();
    await nextTick();
    auth.user = actor("B");
    await nextTick();
    api.list.mockResolvedValueOnce([session("B-session")]);
    await sessions.ensureHydrated();
    late.resolve([session("A-session")]);
    expect(await oldRequest).toBe(false);
    expect(sessions.activeDialogueSessionId).toBe("B-session");
    expect(sessions.sessions.map((item) => item.id)).not.toContain("A-session");
    expect(JSON.stringify(dialogue.messagesBySession)).not.toContain("A private");
    expect(JSON.stringify(chat.messagesBySession)).not.toContain("A private");
  });
  it.each(["dialogue", "chat"] as const)(
    "ignores late %s history after an identity change",
    async (kind) => {
      const auth = useAuthStore(),
        sessions = useSessionsStore();
      auth.user = actor("A");
      await nextTick();
      await sessions.ensureHydrated();
      const late = deferred<MessageDTO[]>();
      api.listMessages.mockReturnValueOnce(late.promise);
      const store = kind === "dialogue" ? useDialogueStore() : useChatStore();
      store.selectSession("A-session");
      await flush();
      auth.user = actor("B");
      await nextTick();
      late.resolve([
        {
          message_id: "private",
          session_id: "A-session",
          role: "assistant",
          content: "private A transcript",
          citations: [],
          delivery_status: "complete",
        } as unknown as MessageDTO,
      ]);
      await flush();
      expect(JSON.stringify(store.messagesBySession)).not.toContain("private A transcript");
    },
  );
  it("binds preparation, stream and final trace to the submitted session while viewing another", async () => {
    const auth = useAuthStore();
    auth.user = actor("A");
    const sessions = useSessionsStore();
    await sessions.ensureHydrated();
    const dialogue = useDialogueStore();
    dialogue.selectSession("A-session");
    await flush();
    const ready = deferred<SessionMemoryCapabilityDTO>();
    api.memoryCapability.mockReturnValueOnce(ready.promise);
    api.runBusinessTurn.mockImplementationOnce(async (_request, options) => {
      options.onChatEvent({
        type: "start",
        request_id: "A-request",
        session_id: "A-session",
        timestamp: "now",
      });
      return result();
    });
    const pending = dialogue.sendMessage("question for A");
    expect(dialogue.inputLocked).toBe(true);
    dialogue.selectSession("B-session");
    ready.resolve(memory());
    await pending;
    expect(dialogue.messagesBySession["B-session"]).toEqual([]);
    expect(dialogue.messagesBySession["A-session"][0].content).toBe("question for A");
    expect(dialogue.messagesBySession["A-session"][1]).toMatchObject({
      status: "complete",
      traceSnapshot: { sessionId: "A-session" },
    });
    expect(api.runBusinessTurn.mock.calls[0][0].sessionId).toBe("A-session");
  });
  it.each(["dialogue", "chat"] as const)(
    "does not submit stale %s preparation under a new identity",
    async (kind) => {
      const auth = useAuthStore();
      auth.user = actor("A");
      const sessions = useSessionsStore();
      await sessions.ensureHydrated();
      const store = kind === "dialogue" ? useDialogueStore() : useChatStore();
      store.selectSession("A-session");
      await flush();
      const ready = deferred<SessionMemoryCapabilityDTO>();
      api.memoryCapability.mockReturnValueOnce(ready.promise);
      const pending = store.sendMessage("private A prompt");
      await flush();
      auth.clearSession();
      auth.user = actor("B");
      await nextTick();
      ready.resolve(memory());
      await pending;
      expect(api.runBusinessTurn).not.toHaveBeenCalled();
      expect(api.streamChat).not.toHaveBeenCalled();
      expect(JSON.stringify(store.messagesBySession)).not.toContain("private A prompt");
      expect(store.inputLocked).toBe(false);
    },
  );
  it("aborts an old stream and ignores late callbacks and finally while the new actor is streaming", async () => {
    const auth = useAuthStore();
    auth.user = actor("A");
    const sessions = useSessionsStore();
    await sessions.ensureHydrated();
    const dialogue = useDialogueStore();
    dialogue.selectSession("A-session");
    await flush();
    const late = deferred<BusinessMessagePayload>();
    api.runBusinessTurn.mockReturnValueOnce(late.promise);
    const oldRequest = dialogue.sendMessage("old prompt");
    await flush();
    const oldOptions = api.runBusinessTurn.mock.calls[0][1];
    auth.clearSession();
    auth.user = actor("B");
    await nextTick();
    await sessions.ensureHydrated();
    dialogue.selectSession("B-session");
    await flush();
    const current = deferred<BusinessMessagePayload>();
    api.runBusinessTurn.mockReturnValueOnce(current.promise);
    const newRequest = dialogue.sendMessage("new prompt");
    await flush();
    expect(oldOptions.signal.aborted).toBe(true);
    oldOptions.onAnswerDelta("private old delta");
    oldOptions.onChatEvent({ type: "route", route: "chat", reason: "old", flags: {} });
    late.resolve(result("old final"));
    await oldRequest;
    expect(dialogue.inputLocked).toBe(true);
    expect(JSON.stringify(dialogue.messagesBySession)).not.toContain("old");
    current.resolve(result("new final"));
    await newRequest;
    expect(dialogue.messages[1].content).toBe("new final");
  });
  it("recovers a report completed after its SSE connection drops", async () => {
    const chat = useChatStore();
    api.streamChat.mockImplementationOnce(async (_request, options) => {
      options.onEvent({
        type: "start",
        request_id: "report-request-1",
        session_id: "default",
        timestamp: "now",
      });
      options.onEvent({
        type: "task_progress",
        progress: {
          schema_version: "execution-task-progress.v2",
          request_id: "report-request-1",
          agent_run_id: "run-1",
          sequence: 2,
          plan_revision: 1,
          phase: "delivery",
          status: "running",
          nodes: [],
        },
      });
      throw new Error("stream disconnected");
    });
    api.recoverReportByRequest.mockResolvedValueOnce({
      request_id: "report-request-1",
      report_id: "report:v4",
      revision: 1,
      secure_report_path: "/api/reports/report%3Av4/preview.html?revision=1",
    });

    await chat.sendMessage("生成销售日报");

    expect(api.recoverReportByRequest).toHaveBeenCalledWith(
      "report-request-1",
      expect.objectContaining({ signal: expect.any(AbortSignal) }),
    );
    expect(chat.messages[1]).toMatchObject({
      status: "complete",
      requestId: "report-request-1",
    });
    expect(chat.messages[1].content).toContain("preview.html?revision=1");
  });
  it("tries one bounded recovery after start even before task progress", async () => {
    const chat = useChatStore();
    api.streamChat.mockImplementationOnce(async (_request, options) => {
      options.onEvent({
        type: "start",
        request_id: "report-request-before-progress",
        session_id: "default",
        timestamp: "now",
      });
      throw new Error("stream disconnected before progress");
    });
    api.recoverReportByRequest.mockResolvedValueOnce({
      request_id: "report-request-before-progress",
      report_id: "report:v4",
      revision: 1,
      secure_report_path: "/api/reports/report%3Av4/preview.html?revision=1",
    });

    await chat.sendMessage("生成销售日报");

    expect(api.recoverReportByRequest).toHaveBeenCalledTimes(1);
    expect(chat.messages[1]).toMatchObject({
      status: "complete",
      requestId: "report-request-before-progress",
    });
  });
  it("passes clarification only to its own session next turn and clears it after resolution", async () => {
    const dialogue = useDialogueStore();
    dialogue.selectSession("A-session");
    const clarification = {
      pending_route_state_id: "pending-A",
      resume_token: "a".repeat(32),
      attempt: 1,
      max_attempts: 2,
      expires_at: "2099-01-01T00:00:00Z",
    };
    api.runBusinessTurn.mockImplementationOnce(async (_request, options) => {
      options.onChatEvent({
        type: "route",
        route: "clarify",
        reason: "clarify",
        flags: {},
        clarification,
      });
      return result("please provide a year");
    });
    await dialogue.sendMessage("annual sales");
    dialogue.selectSession("B-session");
    await dialogue.sendMessage("another topic");
    expect(api.runBusinessTurn.mock.calls[1][0].clarificationResume).toBeUndefined();
    dialogue.selectSession("A-session");
    api.runBusinessTurn.mockImplementationOnce(async (_request, options) => {
      options.onChatEvent({ type: "route", route: "chat", reason: "resolved", flags: {} });
      return result();
    });
    await dialogue.sendMessage("2025");
    expect(api.runBusinessTurn.mock.calls[2][0].clarificationResume).toEqual({
      pending_route_state_id: "pending-A",
      resume_token: "a".repeat(32),
    });
    await dialogue.sendMessage("new question");
    expect(api.runBusinessTurn.mock.calls[3][0].clarificationResume).toBeUndefined();
  });

  it.each(["dialogue", "chat"] as const)(
    "cancels deleted %s preparation without recreating the deleted session",
    async (kind) => {
      const auth = useAuthStore();
      auth.user = actor("A");
      const sessions = useSessionsStore();
      await sessions.ensureHydrated();
      const store = kind === "dialogue" ? useDialogueStore() : useChatStore();
      store.selectSession("A-session");
      await flush();
      const ready = deferred<SessionMemoryCapabilityDTO>();
      api.memoryCapability.mockReturnValueOnce(ready.promise);
      const pending = store.sendMessage("deleted prompt");
      await flush();
      store.deleteSessionData("A-session", "B-session");
      ready.resolve(memory());
      await pending;
      expect(api.runBusinessTurn).not.toHaveBeenCalled();
      expect(api.streamChat).not.toHaveBeenCalled();
      expect(store.messagesBySession["A-session"]).toBeUndefined();
      expect(store.inputLocked).toBe(false);
    },
  );

  it.each(["dialogue", "chat"] as const)(
    "ignores cancelled %s callbacks and finally after a new request starts",
    async (kind) => {
      const auth = useAuthStore();
      auth.user = actor("A");
      const sessions = useSessionsStore();
      await sessions.ensureHydrated();
      const store = kind === "dialogue" ? useDialogueStore() : useChatStore();
      store.selectSession("A-session");
      await flush();
      const runtime = kind === "dialogue" ? api.runBusinessTurn : api.streamChat;
      const oldResult = deferred<BusinessMessagePayload>();
      runtime.mockReturnValueOnce(oldResult.promise);
      const oldRequest = store.sendMessage("old question");
      await flush();
      const oldOptions = runtime.mock.calls[0][1];
      store.abortStream();
      const currentResult = deferred<BusinessMessagePayload>();
      runtime.mockReturnValueOnce(currentResult.promise);
      const currentRequest = store.sendMessage("new question");
      await flush();
      expect(oldOptions.signal.aborted).toBe(true);
      if (kind === "dialogue") oldOptions.onAnswerDelta("late private answer");
      else oldOptions.onEvent({ type: "answer_delta", content: "late private answer" });
      oldResult.resolve(result());
      await oldRequest;
      expect(store.inputLocked).toBe(true);
      expect(JSON.stringify(store.messagesBySession)).not.toContain("late private answer");
      if (kind === "chat") {
        const options = runtime.mock.calls[1][1];
        options.onEvent({ type: "answer_delta", content: "new answer" });
        options.onEvent({ type: "done", request_id: "new", latency_ms: 1 });
      }
      currentResult.resolve(result("new answer"));
      await currentRequest;
      expect(store.messages.at(-1)?.content).toBe("new answer");
      expect(store.inputLocked).toBe(false);
    },
  );

  it("drops a previous actor's late title suggestion before issuing a rename", async () => {
    const auth = useAuthStore();
    auth.user = actor("A");
    const sessions = useSessionsStore();
    await sessions.ensureHydrated();
    const suggestion = deferred<{ title: string }>();
    api.generateTitle.mockReturnValueOnce(suggestion.promise);
    const pending = sessions.generateTitleFromFirstMessage(
      "A-session",
      "private A prompt",
      "A-session",
    );
    await flush();
    auth.clearSession();
    auth.user = actor("B");
    suggestion.resolve({ title: "private title" });
    expect(await pending).toBe(false);
    expect(api.rename).not.toHaveBeenCalled();
    expect(JSON.stringify(sessions.sessions)).not.toContain("private title");
  });
});
