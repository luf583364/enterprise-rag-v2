import { createPinia, setActivePinia } from "pinia";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import type { BusinessMessagePayload } from "@shared/business";
import type { AnswerViewModelV1 } from "@shared/answer-view-model";
import type { ExecutionTaskProgressV2 } from "@shared/events";
import type { ChatEvent } from "@/types/events";
import type { OfficeSkillRunEventV1 } from "@shared/chat";
import type { IdentityUser } from "@/types/identity";
import type { MessageDTO } from "@/types/sessions";

const { appendMessage, createSession, listMessages, listSessions, memoryCapability, runBusinessTurn, pendingTask, recoverPendingTask, reportTasks, reportState, recoverReport, cancelReport } = vi.hoisted(() => ({
  appendMessage: vi.fn(),
  createSession: vi.fn(),
  listMessages: vi.fn(),
  listSessions: vi.fn(),
  memoryCapability: vi.fn(),
  runBusinessTurn: vi.fn(),
  pendingTask: vi.fn(),
  recoverPendingTask: vi.fn(),
  reportTasks: vi.fn(),
  reportState: vi.fn(),
  recoverReport: vi.fn(),
  cancelReport: vi.fn(),
}));

vi.mock("@/api/business", () => ({ runBusinessTurn }));
vi.mock("@/api/reportExport", async importOriginal => ({
  ...await importOriginal<typeof import("@/api/reportExport")>(),
  listReportInteractionTasks: reportTasks,
  reportInteractionState: reportState,
  recoverReportByRequest: recoverReport,
  cancelReportInteraction: cancelReport,
}));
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
    pendingTask,
    recoverPendingTask,
  },
}));

import { useDialogueStore } from "./dialogue";
import { useAuthStore } from "./auth";
import { useSessionsStore } from "./sessions";
import { ReportExportApiError } from "@/api/reportExport";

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
    pendingTask.mockReset();
    pendingTask.mockResolvedValue({ schema_version: "pending-task-view.v1", enabled: false, status: "none", task: null });
    recoverPendingTask.mockReset();
    reportTasks.mockReset();
    reportTasks.mockResolvedValue([]);
    reportState.mockReset();
    recoverReport.mockReset();
    cancelReport.mockReset();
    cancelReport.mockResolvedValue({ state: "cancelled" });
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

  it.each(["failed", "interrupted", "cancelled"])("can send the same question after reopening a %s run", async status => {
    authenticate();
    const session = "agent-session", question = "Tell me about the company";
    const old = { ...messageDto(session, null), role: "user", content: question, delivery_status: "failed" };
    listSessions.mockResolvedValueOnce([{ session_id: session, session_type: "dialogue", title: "Agent", created_at: old.created_at }]);
    listMessages.mockResolvedValueOnce([old]);
    memoryCapability.mockResolvedValue({ ...primaryCapability(session, 1), turn_state: status === "interrupted" ? "in_progress" : "ready" });
    const task = { run_id: "original-run", request_id: "original-request", status, created_at: Date.now() / 1000, deadline: null, model_calls: 18 };
    const fetcher = vi.spyOn(globalThis, "fetch").mockImplementation(async () => new Response(JSON.stringify([task])));
    await useSessionsStore().ensureHydrated();
    const store = useDialogueStore();
    store.selectSession(session);
    await vi.waitFor(() => expect(reportTasks).toHaveBeenCalledWith(session, expect.anything()));
    expect(store.inputLocked).toBe(false);
    expect(store.messages.map(message => message.id)).toEqual([old.message_id]);
    expect(store.messages[0].status).toBe("error");
    expect(runBusinessTurn).not.toHaveBeenCalled();
    expect(await store.sendMessage(question)).toBe(true);
    expect(runBusinessTurn).toHaveBeenCalledTimes(1);
    expect(runBusinessTurn).toHaveBeenCalledWith(expect.objectContaining({
      message: question, sessionId: session, clientCorrelationId: expect.stringMatching(/^turn-/),
    }), expect.not.objectContaining({ observeRunId: expect.anything() }));
    expect(fetcher.mock.calls.every(([, options]) => !options?.method || options.method === "GET")).toBe(true);
  });

  it.each([false, true])("keeps one saved answer when reopening a resumed task (stale summary: %s)", async (staleSummary) => {
    authenticate();
    const session = "resumed-session";
    const saved = { ...messageDto(session, null), request_id: "second-attempt" };
    listSessions.mockResolvedValueOnce([{ session_id: session, session_type: "dialogue", title: "Resumed", created_at: saved.created_at }]);
    listMessages.mockResolvedValueOnce([saved]);
    const fetcher = vi.spyOn(globalThis, "fetch").mockImplementation(async () => new Response(JSON.stringify([{
      run_id: "same-run", request_id: staleSummary ? "first-attempt" : saved.request_id,
      status: "completed", created_at: Date.now() / 1000, deadline: null, model_calls: 0,
    }])));
    runBusinessTurn.mockImplementation(async (_request, options) => {
      expect(options.observeRunId).toBe("same-run");
      options.onChatEvent({ type: "start", request_id: saved.request_id, session_id: session, timestamp: saved.created_at });
      options.onAnswerDelta("Existing answer replay");
      const result = payload(session);
      result.diagnostics.request_id = saved.request_id;
      return result;
    });

    await useSessionsStore().ensureHydrated();
    const store = useDialogueStore();
    for (let opening = 1; opening <= 2; opening++) {
      store.selectSession(session);
      await vi.waitFor(() => expect(reportTasks).toHaveBeenCalledTimes(opening));
      expect(store.messages.map(message => message.id)).toEqual([saved.message_id]);
      expect(store.messages[0].content).toBe(saved.content);
    }
    expect(runBusinessTurn).toHaveBeenCalledTimes(staleSummary ? 2 : 0);
    expect(fetcher.mock.calls.every(([, options]) => !options?.method || options.method === "GET")).toBe(true);
    expect(appendMessage).not.toHaveBeenCalled();
  });

  it("sends cancellation to the server task instead of only aborting observation", async () => {
    const fetcher = vi.spyOn(globalThis,"fetch").mockResolvedValue(new Response("{}"));
    let finish!: (value:BusinessMessagePayload)=>void;
    runBusinessTurn.mockImplementationOnce((_request,options)=>{
      options.onRun("cancel-run"); return new Promise(resolve=>{finish=resolve;});
    });
    const store=useDialogueStore(), pending=store.sendMessage("run");
    await vi.waitFor(()=>expect(runBusinessTurn).toHaveBeenCalledTimes(1));
    store.abortStream();
    expect(fetcher).toHaveBeenCalledWith("/api/chat/agent-runs/cancel-run/cancel",{method:"POST"});
    finish(payload(store.sessionId));await pending;
  });

  it("keeps legacy skill events bound to the submitting session", async () => {
    const store = useDialogueStore();
    const event = officeRun(store.sessionId, `${store.sessionId}-request`);
    runBusinessTurn.mockImplementationOnce(async (request, options) => {
      options.onChatEvent({ type: "start", request_id: event.request_id, session_id: request.sessionId, timestamp: "2026-10-22T00:00:00Z" });
      options.onChatEvent({ ...event, session_id: "another-session" });
      expect(store.messages.at(-1)?.officeSkillRun).toBeUndefined();
      options.onChatEvent(event);
      return { ...payload(request.sessionId), text: "" };
    });
    await store.sendMessage("整理会议资料");
    expect(store.messages.at(-1)?.officeSkillRun).toEqual(event);
    expect(store.messages.at(-1)?.content).not.toContain("未返回答案");
    expect(runBusinessTurn.mock.calls[0][0].skillSelection).toBeUndefined();
    await store.sendMessage("普通提问");
    expect(runBusinessTurn.mock.calls[1][0].skillSelection).toBeUndefined();
  });

  it.each([false, true])("restores only session-bound persisted skill runs (mismatch=%s)", async mismatch => {
    authenticate();
    listSessions.mockResolvedValueOnce([{ session_id: "skill-session", session_type: "dialogue", title: "技能验证", created_at: "2026-10-22T00:00:00Z" }]);
    const event = officeRun(mismatch ? "another-session" : "skill-session", "request-y40");
    event.status = "succeeded";
    event.artifacts = [{ artifact_id: "copy", filename: "result-copy-unrecalculated.xlsx",
      media_type: "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", size_bytes: 100,
      sha256: "a".repeat(64), verified_content_hash: "b".repeat(64) }];
    event.workbook_summary = { input_rows: 3, output_rows: 2, matched_count: 1, changed_count: 1, unresolved_count: 1 };
    listMessages.mockResolvedValueOnce([messageDto("skill-session", { version: "message-structured-result.v1", blocks: [], office_skill_run: event })]);
    await useSessionsStore().ensureHydrated();
    const store = useDialogueStore();
    store.selectSession("skill-session");
    await vi.waitFor(() => expect(store.messages).toHaveLength(1));
    expect(store.messages[0].officeSkillRun).toEqual(mismatch ? undefined : event);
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

  it.each(["error", "answer_view"])("seals a published %s failure before transport cleanup finishes", async kind => {
    let finish!: (value: BusinessMessagePayload) => void;
    runBusinessTurn.mockImplementationOnce(({ sessionId }, options) => {
      options.onChatEvent({ type: "start", request_id: "terminal-failure", session_id: sessionId, timestamp: "2026-10-20T00:00:00Z" });
      if (kind === "error") options.onChatEvent({ type: "error", code: "EXECUTION_FAILED", message: "本次处理未完成" });
      else options.onChatEvent({ type: "answer_view", view_model: {
        schema_version: "answer-view-model.v1", request_id: "terminal-failure", content_hash: "a".repeat(64),
        status: "failed", blocks: [], citations: [],
      } });
      return new Promise<BusinessMessagePayload>(resolve => { finish = resolve; });
    });
    const store = useDialogueStore();
    const pending = store.sendMessage("查看年度汇总");
    await vi.waitFor(() => expect(store.messages[1]?.status).toBe("error"));
    expect(store.inputLocked).toBe(true);
    finish({ ...payload("failed"), status: "failed" });
    await pending;
    expect(store.inputLocked).toBe(false);
    expect(store.messages[1].status).toBe("error");
  });

  it.each(["egress_source_denied", "stream_incomplete"])("unlocks after %s and sends identical text as a fresh request", async code => {
    authenticate();
    const session = "agent-session", question = "Tell me about the company";
    listSessions.mockResolvedValueOnce([{ session_id: session, session_type: "dialogue", title: "Agent", created_at: "2026-11-02T00:00:00Z" }]);
    memoryCapability.mockResolvedValue(primaryCapability(session, 0));
    const fetcher = vi.spyOn(globalThis, "fetch").mockResolvedValue(new Response("[]"));
    await useSessionsStore().ensureHydrated();
    const store = useDialogueStore();
    store.selectSession(session);
    await vi.waitFor(() => expect(reportTasks).toHaveBeenCalled());
    runBusinessTurn.mockResolvedValueOnce({
      ...payload(session), status: "failed",
      diagnostics: { ...payload(session).diagnostics, request_id: "failed-request", error_code: code },
    });

    expect(await store.sendMessage(question)).toBe(true);
    expect(store.messages.at(-1)?.status).toBe("error");
    expect(store.inputLocked).toBe(false);
    expect(store.isStreaming).toBe(false);
    expect(fetcher.mock.calls.some(([url]) => String(url).includes("/api/reports/"))).toBe(false);
    expect(await store.sendMessage(question)).toBe(true);
    const [first, second] = runBusinessTurn.mock.calls.map(([request]) => request);
    expect(first.clientCorrelationId).toMatch(/^turn-/);
    expect(second.clientCorrelationId).toMatch(/^turn-/);
    expect(second.clientCorrelationId).not.toBe(first.clientCorrelationId);
    expect(second.message).toBe(first.message);
  });

  it("clears partial answer, evidence and trace when a bounded stream loses access", async () => {
    const text = "当前权限或资料状态不允许继续查看。";
    runBusinessTurn.mockImplementationOnce(async ({ sessionId }, options) => {
      options.onChatEvent({ type: "start", request_id: "revoked", session_id: sessionId, timestamp: "2026-11-14T00:00:00Z" });
      options.onAnswerDelta("合成受限正文");
      options.onChatEvent({ type: "citations", items: [{ source_type: "chunk", citation_id: "synthetic-protected-source" }] });
      options.onChatEvent({ type: "retrieval", planner: "synthetic-private", table_fact_hits: 0, vector_hits: 1, rerank_hits: 0 });
      options.onChatEvent({ type: "error", code: "agent_scope_changed", message: text });
      return { ...payload("revoked"), status: "permission_denied", text, citations: [] };
    });
    const store = useDialogueStore();
    await store.sendMessage("查看之前的回答");
    expect(store.messages[1]).toMatchObject({
      status: "error", content: text, citations: [], traceSnapshot: { retrieval: null },
    });
    expect(JSON.stringify(store.messages[1])).not.toContain("synthetic-private");
  });

  it("keeps a live clarification without querying the refresh-only recovery path", async () => {
    authenticate();
    listSessions.mockResolvedValueOnce([{ session_id: "live-pending", session_type: "dialogue", title: "继续任务", created_at: "2026-12-03T00:00:00Z" }]);
    await useSessionsStore().ensureHydrated();
    const store = useDialogueStore();
    store.selectSession("live-pending");
    await vi.waitFor(() => expect(pendingTask).toHaveBeenCalled());
    pendingTask.mockClear();
    pendingTask.mockResolvedValue({ schema_version: "pending-task-view.v1", enabled: true, status: "unavailable", task: null });
    const credential = { pending_route_state_id: "live-legacy", resume_token: "x".repeat(32) };
    runBusinessTurn.mockImplementationOnce(async ({ sessionId }, options) => {
      options.onChatEvent({ type: "route", route: "clarify", reason: "ROUTE_PLAN_CLARIFY", flags: {},
        clarification: { ...credential, expires_at: new Date(Date.now() + 60_000).toISOString(), attempt: 1, max_attempts: 3 } });
      return payload(sessionId);
    });
    await store.sendMessage("它呢");
    expect(store.pendingTaskReady).toBe(true);
    expect(pendingTask).not.toHaveBeenCalled();
    await store.sendMessage("补充实际对象");
    expect(runBusinessTurn.mock.calls[1][0].clarificationResume).toEqual(credential);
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
    expect(store.pendingClarification).toEqual({ messageId: store.messages[1].id, expiresAt: new Date(now + 60_000).toISOString() });
    expect(store.pendingClarification).not.toHaveProperty('resume_token');
    store.selectSession('another-session');
    expect(store.pendingClarification).toBeNull();
    store.selectSession('dialogue-default');
    clock.mockReturnValue(now + (expired ? 60_000 : 30_000));
    await store.sendMessage("查询牌号 T03 的订单/销售记录");
    expect(runBusinessTurn.mock.calls[1][0].clarificationResume).toEqual(expired ? undefined : credential);
    expect(JSON.stringify(appendMessage.mock.calls)).not.toContain(credential.resume_token);
  });

  it("retains the pending goal after a pre-routing failure, then clears it on a route event", async () => {
    const credential = { pending_route_state_id: "subject-retry", resume_token: "r".repeat(32) };
    runBusinessTurn.mockImplementationOnce(async ({ sessionId }, options) => {
      options.onChatEvent({ type: "route", route: "clarify", reason: "SUBJECT_CLARIFICATION_REQUIRED", flags: {},
        clarification: { ...credential, attempt: 1, max_attempts: 3,
          expires_at: new Date(Date.now() + 60_000).toISOString() } });
      return payload(sessionId);
    }).mockImplementationOnce(async ({ sessionId }) => {
      const result = payload(sessionId);
      result.status = "failed";
      result.diagnostics.error_code = "QUERY_HISTORY_SELECTION_UNAVAILABLE";
      return result;
    }).mockImplementationOnce(async ({ sessionId }, options) => {
      options.onChatEvent({ type: "route", route: "doc", reason: "SUBJECT_SELECTED", flags: {} });
      const result = payload(sessionId);
      result.status = "failed";
      result.diagnostics.error_code = "GOAL_EVIDENCE_SUBJECT_UNVERIFIED";
      return result;
    });
    const store = useDialogueStore();
    await store.sendMessage("查询样本企业负责人");
    await store.sendMessage("材料公司的负责人");
    await store.sendMessage("样本科技有限公司");
    expect(runBusinessTurn.mock.calls[1][0].clarificationResume).toEqual(credential);
    expect(runBusinessTurn.mock.calls[2][0].clarificationResume).toEqual(credential);
    await store.sendMessage("独立问题");
    expect(runBusinessTurn.mock.calls[3][0].clarificationResume).toBeUndefined();
  });

  it("retries a semantic reply failure with the same pending credential", async () => {
    const credential = { pending_route_state_id: "reply-retry", resume_token: "r".repeat(32) };
    runBusinessTurn.mockImplementationOnce(async ({ sessionId }, options) => {
      options.onChatEvent({ type: "route", route: "clarify", reason: "ROUTE_PLAN_CLARIFY", flags: {},
        clarification: { ...credential, attempt: 1, max_attempts: 3, expires_at: new Date(Date.now() + 60_000).toISOString() } });
      return payload(sessionId);
    }).mockImplementationOnce(async ({ sessionId }, options) => {
      options.onChatEvent({ type: "route", route: "clarify", reason: "ROUTE_PLAN_UNAVAILABLE",
        flags: { route_plan_disposition: "reject", reason_codes: ["SEMANTIC_REPLY_UNAVAILABLE"] } });
      const result = payload(sessionId);
      result.status = "failed";
      return result;
    });
    const store = useDialogueStore();
    await store.sendMessage("查询记录");
    await store.sendMessage("2023年");
    await store.sendMessage("2023年");
    expect(runBusinessTurn.mock.calls[1][0].clarificationResume).toEqual(credential);
    expect(runBusinessTurn.mock.calls[2][0].clarificationResume).toEqual(credential);
  });

  it("binds subject buttons to their message/session and consumes the choice once", async () => {
    const now = Date.parse("2026-10-14T01:00:00Z");
    vi.spyOn(Date, "now").mockReturnValue(now);
    const credential = { pending_route_state_id: "subject-pending", resume_token: "s".repeat(32) };
    runBusinessTurn.mockImplementationOnce(async ({ sessionId }, options) => {
      options.onChatEvent({ type: "route", route: "clarify", reason: "SUBJECT_CLARIFICATION_REQUIRED", flags: {},
        clarification: { ...credential, attempt: 1, max_attempts: 3, expires_at: new Date(now + 60_000).toISOString(),
          subject_choice: { schema_version: "subject-choice.v1", question: "你指的是哪家公司？",
            options: [{ option_id: "one", label: "样本科技有限公司" }, { option_id: "two", label: "样本材料有限公司" }],
            all_option_id: "all" } } });
      return payload(sessionId);
    });
    const store = useDialogueStore();
    store.selectSession("subject-A");
    await store.sendMessage("查询样本企业负责人");
    expect(store.subjectChoice?.messageId).toBe(store.messages[1].id);
    store.selectSession("subject-B");
    expect(store.subjectChoice).toBeNull();
    expect(await store.chooseSubject("subject-pending", "one")).toBe(false);
    store.selectSession("subject-A");
    expect(await store.chooseSubject("subject-pending", "invented")).toBe(false);
    expect(await store.chooseSubject("subject-pending", "one")).toBe(true);
    expect(runBusinessTurn.mock.calls[1][0].clarificationResume).toEqual({ ...credential, selected_option_id: "one" });
    expect(await store.chooseSubject("subject-pending", "one")).toBe(false);
    expect(runBusinessTurn).toHaveBeenCalledTimes(2);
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

  it("lets B submit while A runs and A completion cannot unlock B", async () => {
    const pending = new Map<string, { finish: (value: BusinessMessagePayload) => void; options: { onAnswerDelta: (text: string) => void } }>();
    runBusinessTurn.mockImplementation((request, options) => new Promise(resolve => {
      pending.set(request.sessionId, { finish: resolve, options });
    }));
    const store = useDialogueStore();
    store.selectSession("A");
    const first = store.sendMessage("A question");
    await vi.waitFor(() => expect(pending.has("A")).toBe(true));
    store.selectSession("B");
    try {
      expect(store.inputLocked).toBe(false);
      const second = store.sendMessage("B question");
      await vi.waitFor(() => expect(pending.has("B")).toBe(true));
      expect(store.inputLocked).toBe(true);
      expect(store.runningSessionIds.sort()).toEqual(["A", "B"]);
      expect(await store.sendMessage("B duplicate")).toBe(false);
      pending.get("A")!.options.onAnswerDelta("A partial");
      expect(store.messagesBySession.A[1].content).toBe("A partial");
      expect(store.messagesBySession.B[1].content).toBe("");
      pending.get("A")!.finish(payload("A"));
      await first;
      expect(store.runningSessionIds).toEqual(["B"]);
      expect(store.inputLocked).toBe(true);
      expect(store.messagesBySession.A[1].status).toBe("complete");
      pending.get("B")!.finish(payload("B"));
      await second;
      expect(store.runningSessionIds).toEqual([]);
      expect(store.inputLocked).toBe(false);
      expect(store.messagesBySession.B[1].content).toBe("B-result");
    } finally {
      pending.get("A")?.finish(payload("A"));
      pending.get("B")?.finish(payload("B"));
      await first;
    }
  });

  it("cancel and late A completion cannot affect B or a replacement A request", async () => {
    const pending: { finish: (value: BusinessMessagePayload) => void; options: {
      signal: AbortSignal; onAnswerDelta: (text: string) => void;
    } }[] = [];
    runBusinessTurn.mockImplementation((_request, options) => new Promise(resolve => {
      pending.push({ finish: resolve, options });
    }));
    const store = useDialogueStore();
    store.selectSession("A");
    const first = store.sendMessage("A first");
    store.selectSession("B");
    const second = store.sendMessage("B first");
    store.abortStream("A");
    expect(pending[0].options.signal.aborted).toBe(true);
    expect(pending[1].options.signal.aborted).toBe(false);
    expect(store.inputLocked).toBe(true);
    expect(store.messagesBySession.A[1].status).toBe("error");
    store.selectSession("A");
    const replacement = store.sendMessage("A replacement");
    pending[0].options.onAnswerDelta("late A data");
    pending[0].finish(payload("stale"));
    expect(await first).toBe(false);
    expect(store.inputLocked).toBe(true);
    expect(store.messages[3].content).toBe("");
    pending[1].options.onAnswerDelta("B still running");
    expect(store.messagesBySession.B[1].content).toBe("B still running");
    pending[2].finish(payload("replacement"));
    await replacement;
    expect(store.runningSessionIds).toEqual(["B"]);
    pending[1].finish(payload("B"));
    await second;
  });

  it("isolates failures and cancels all owned runs on identity change", async () => {
    const pending: { finish: (value: BusinessMessagePayload) => void; fail: (error: Error) => void;
      options: { signal: AbortSignal; onAnswerDelta: (text: string) => void } }[] = [];
    runBusinessTurn.mockImplementation((_request, options) => new Promise((resolve, reject) => {
      pending.push({ finish: resolve, fail: reject, options });
    }));
    const store = useDialogueStore();
    store.selectSession("A");
    const first = store.sendMessage("A first");
    store.selectSession("B");
    const second = store.sendMessage("B first");
    pending[0].options.onAnswerDelta("A received text");
    pending[0].fail(new Error("A transport failed"));
    await first;
    expect(store.inputLocked).toBe(true);
    expect(store.messagesBySession.A[1].content).toBe("A received text");
    expect(store.messagesBySession.A[1].traceSnapshot?.error).toBe("A transport failed");
    store.selectSession("A");
    const third = store.sendMessage("A retry");
    store.queueMessage("A private waiting text");
    store.selectSession("B");
    store.queueMessage("B private waiting text");
    store.selectSession("A");
    store.draft = "private next draft";
    useAuthStore().clearSession();
    expect(pending[1].options.signal.aborted).toBe(true);
    expect(pending[2].options.signal.aborted).toBe(true);
    expect(store.runningSessionIds).toEqual([]);
    expect(store.draft).toBe("");
    expect(store.queuedMessages).toEqual([]);
    pending[1].options.onAnswerDelta("stale B data");
    pending[1].finish(payload("B"));
    pending[2].finish(payload("A"));
    await Promise.all([second, third]);
    expect(Object.values(store.messagesBySession).flat()).toEqual([]);
  });

  it("keeps drafts per session and removes only the deleted session draft", () => {
    const store = useDialogueStore();
    store.selectSession("A");
    store.draft = "A draft";
    store.selectSession("B");
    expect(store.draft).toBe("");
    store.draft = "B draft";
    store.selectSession("A");
    expect(store.draft).toBe("A draft");
    store.deleteSessionData("B", "A");
    expect(store.draft).toBe("A draft");
    store.selectSession("B");
    expect(store.draft).toBe("");
  });

  it("queues editable text per session and sends it only after its own response completes", async () => {
    const pending: { session: string; message: string; finish: (value: BusinessMessagePayload) => void }[] = [];
    runBusinessTurn.mockImplementation((request) => new Promise(resolve => {
      pending.push({ session: request.sessionId, message: request.message, finish: resolve });
    }));
    const store = useDialogueStore();
    store.selectSession("A");
    const first = store.sendMessage("A first");
    store.queueMessage("A next");
    const queuedId = store.queuedMessages[0].id;
    store.editQueuedMessage(queuedId);
    store.updateQueuedMessage(queuedId, "A edited");
    store.selectSession("B");
    expect(store.queuedMessages).toEqual([]);
    const second = store.sendMessage("B first");
    pending[0].finish(payload("A"));
    await first;
    expect(pending).toHaveLength(2);
    store.selectSession("A");
    expect(store.queuedMessages[0].content).toBe("A edited");
    store.saveQueuedMessage(queuedId);
    await vi.waitFor(() => expect(pending).toHaveLength(3));
    expect(pending[2]).toMatchObject({ session: "A", message: "A edited" });
    expect(store.queuedMessages).toEqual([]);
    store.selectSession("B");
    expect(store.inputLocked).toBe(true);
    pending[2].finish(payload("A"));
    pending[1].finish(payload("B"));
    await second;
    await vi.waitFor(() => expect(store.runningSessionIds).toEqual([]));
  });

  it("automatically drains waiting text in order, while a failed response preserves later text", async () => {
    const pending: { message: string; finish: (value: BusinessMessagePayload) => void }[] = [];
    runBusinessTurn.mockImplementation((request) => new Promise(resolve => {
      pending.push({ message: request.message, finish: resolve });
    }));
    const store = useDialogueStore();
    const first = store.sendMessage("first");
    store.queueMessage("delete this");
    store.deleteQueuedMessage(store.queuedMessages[0].id);
    store.queueMessage("second");
    store.queueMessage("third");
    expect(pending).toHaveLength(1);
    pending[0].finish(payload("first"));
    await first;
    // Completion consumers (including title generation) must still see this turn.
    expect(store.messages.at(-1)?.status).toBe("complete");
    await vi.waitFor(() => expect(pending[1]?.message).toBe("second"));
    pending[1].finish({ ...payload("second"), status: "failed" });
    await vi.waitFor(() => expect(store.inputLocked).toBe(false));
    expect(pending).toHaveLength(2);
    expect(store.queuedMessages[0]).toMatchObject({ content: "third", error: expect.any(String) });
    store.resumeQueuedMessages();
    await vi.waitFor(() => expect(pending[2]?.message).toBe("third"));
    pending[2].finish(payload("third"));
    await vi.waitFor(() => expect(store.inputLocked).toBe(false));
  });

  it("cancel pauses the original session buffer without dispatching it", async () => {
    let finish!: (value: BusinessMessagePayload) => void;
    runBusinessTurn.mockImplementationOnce(() => new Promise(resolve => { finish = resolve; }));
    const store = useDialogueStore();
    const current = store.sendMessage("current");
    store.queueMessage("waiting");
    store.abortStream();
    finish(payload("late"));
    await current;
    expect(runBusinessTurn).toHaveBeenCalledTimes(1);
    expect(store.queuedMessages[0]).toMatchObject({ content: "waiting", error: expect.any(String) });
    store.deleteQueuedMessage(store.queuedMessages[0].id);
    expect(store.queuedMessages).toEqual([]);
  });

  it("pauses queued questions for clarification and lets a direct supplement use the pending credential", async () => {
    const credential = { pending_route_state_id: "waiting", resume_token: "r".repeat(32) };
    let finish!: () => void;
    runBusinessTurn.mockImplementationOnce(async ({ sessionId }, options) => {
      await new Promise<void>(resolve => { finish = resolve; });
      options.onChatEvent({ type: "route", route: "clarify", reason: "ROUTE_PLAN_CLARIFY", flags: {},
        clarification: { ...credential, attempt: 1, max_attempts: 3, expires_at: new Date(Date.now() + 60_000).toISOString() } });
      return payload(sessionId);
    });
    const store = useDialogueStore();
    const current = store.sendMessage("查询资料");
    store.queueMessage("另一件事");
    finish();
    await current;
    await new Promise(resolve => setTimeout(resolve, 10));
    expect(runBusinessTurn).toHaveBeenCalledTimes(1);
    expect(store.queuedMessages[0].error).toContain("已保留");
    store.queueMessage("第三件事");
    store.resumeQueuedMessages();
    store.deleteQueuedMessage(store.queuedMessages[0].id);
    expect(runBusinessTurn).toHaveBeenCalledTimes(1);
    expect(await store.sendMessage("补充实际条件")).toBe(true);
    expect(runBusinessTurn.mock.calls[1][0]).toMatchObject({ message: "补充实际条件", clarificationResume: credential });
    expect(store.queuedMessages[0].content).toBe("第三件事");
  });

  it("cancels a pending task through its server credential without deleting the draft or queued text", async () => {
    const credential = { pending_route_state_id: "cancel-waiting", resume_token: "r".repeat(32) };
    runBusinessTurn.mockImplementationOnce(async ({ sessionId }, options) => {
      options.onChatEvent({ type: "route", route: "clarify", reason: "ROUTE_PLAN_CLARIFY", flags: {},
        clarification: { ...credential, attempt: 1, max_attempts: 3, expires_at: new Date(Date.now() + 60_000).toISOString() } });
      return payload(sessionId);
    });
    const store = useDialogueStore();
    await store.sendMessage("查询资料");
    store.draftsBySession[store.sessionId] = "尚未发送的草稿";
    expect(await store.cancelPendingTask()).toBe(true);
    expect(runBusinessTurn.mock.calls[1][0]).toMatchObject({ message: "取消当前任务", clarificationResume: credential });
    expect(store.draftsBySession[store.sessionId]).toBe("尚未发送的草稿");
    store.selectSession("another");
    expect(await store.cancelPendingTask()).toBe(false);
    expect(runBusinessTurn).toHaveBeenCalledTimes(2);
  });

  it("keeps received text on stop and ignores subsequent callbacks", async () => {
    let finish!: (result: BusinessMessagePayload) => void;
    let options!: Parameters<typeof runBusinessTurn>[1];
    runBusinessTurn.mockImplementationOnce((_request, callbacks) => {
      options = callbacks;
      return new Promise(resolve => { finish = resolve; });
    });
    const store = useDialogueStore();
    const current = store.sendMessage("读取资料");
    options.onAnswerDelta("已核验的第一段");
    store.abortStream();
    expect(options.signal.aborted).toBe(true);
    const stopped = store.messages[1];
    expect(stopped.content).toContain("已核验的第一段");
    expect(stopped.business?.diagnostics.error_code).toBe("client_stream_stopped");
    options.onAnswerDelta("不应显示的迟到段落");
    finish(payload("late"));
    await current;
    expect(stopped.content).not.toContain("迟到");
    expect(store.inputLocked).toBe(false);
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

  it("restores pending metadata after refresh and sends the next reply with the recovered credential", async () => {
    authenticate();
    listSessions.mockResolvedValueOnce([{ session_id: "recovery", session_type: "dialogue", title: "继续任务", created_at: "2026-10-16T00:00:00Z" }]);
    listMessages.mockResolvedValueOnce([messageDto("recovery", null)]);
    const expires = new Date(Date.now() + 60_000).toISOString();
    const task = { pending_route_state_id: "pending-recovery", revision: "a".repeat(64), goals: [{ ordinal: 1, goal_type: "business.order.lookup", missing_requirements: ["time_scope"] }], question: "请补充时间范围。", expires_at: expires, attempt: 2, max_attempts: 3 };
    pendingTask.mockResolvedValue({ schema_version: "pending-task-view.v1", enabled: true, status: "awaiting_input", task });
    recoverPendingTask.mockResolvedValue({ pending_route_state_id: task.pending_route_state_id, resume_token: "r".repeat(32), expires_at: expires, attempt: 2, max_attempts: 3 });
    await useSessionsStore().ensureHydrated();
    const store = useDialogueStore();
    store.selectSession("recovery");
    await vi.waitFor(() => expect(store.pendingTask).toEqual(task));
    expect(runBusinessTurn).not.toHaveBeenCalled();
    expect(await store.recoverPendingTask()).toBe(true);
    expect(runBusinessTurn).not.toHaveBeenCalled();
    await store.sendMessage("2025年7月");
    expect(runBusinessTurn.mock.calls[0][0].clarificationResume).toEqual({ pending_route_state_id: task.pending_route_state_id, resume_token: "r".repeat(32) });
  });

  it("recovers an accepted report after refresh without resubmitting the business query", async () => {
    authenticate();
    listSessions.mockResolvedValueOnce([{ session_id: "report-session", session_type: "dialogue", title: "销售报告", created_at: "2026-10-19T00:00:00Z" }]);
    const task = { schema_version: "report-interaction-state.v1", request_id: "accepted-report", state: "rendering", analysis_ready: true, updated_at: "2026-10-19T00:00:00Z", summary_view: null };
    reportTasks.mockResolvedValueOnce([task]);
    reportState.mockResolvedValueOnce({ ...task, state: "ready" });
    recoverReport.mockResolvedValueOnce({ request_id: task.request_id, report_id: "report-1", revision: 1, secure_report_path: "/api/reports/report-1/preview.html?revision=1" });
    await useSessionsStore().ensureHydrated();
    const store = useDialogueStore();
    store.selectSession("report-session");
    await vi.waitFor(() => expect(store.messages.at(-1)?.content).toContain("/api/reports/report-1/preview.html"));
    expect(store.messages.at(-1)?.requestId).toBe(task.request_id);
    expect(runBusinessTurn).not.toHaveBeenCalled();
    expect(cancelReport).not.toHaveBeenCalled();
  });

  it.each(["revoked", "identity"])("does not expose restored report data after %s", async change => {
    authenticate();
    listSessions.mockResolvedValueOnce([{ session_id: "report-session", session_type: "dialogue", title: "销售报告", created_at: "2026-10-19T00:00:00Z" }]);
    reportTasks.mockResolvedValueOnce([{ request_id: "accepted-report", state: "rendering", analysis_ready: true, updated_at: "2026-10-19T00:00:00Z" }]);
    let finish!: (value: unknown) => void;
    if (change === "revoked") reportState.mockRejectedValueOnce(new ReportExportApiError("denied", 403));
    else reportState.mockImplementationOnce(() => new Promise(resolve => { finish = resolve; }));
    await useSessionsStore().ensureHydrated();
    const store = useDialogueStore();
    store.selectSession("report-session");
    await vi.waitFor(() => expect(reportState).toHaveBeenCalled());
    if (change === "identity") {
      useAuthStore().clearSession();
      finish({ state: "ready", summary_view: answerView() });
      await flushTasks();
      expect(store.messages).toHaveLength(0);
    } else {
      await vi.waitFor(() => expect(store.messages.at(-1)?.content).toContain("当前权限无法恢复"));
      expect(store.messages.at(-1)?.answerView).toBeUndefined();
    }
    expect(recoverReport).not.toHaveBeenCalled();
    expect(cancelReport).not.toHaveBeenCalled();
  });

  it("sends explicit Stop to the original report task", async () => {
    let started!: () => void;
    const accepted = new Promise<void>(resolve => { started = resolve; });
    runBusinessTurn.mockImplementationOnce(({ sessionId }, options) => new Promise(resolve => {
      options.onChatEvent({ type: "start", request_id: "stop-report", session_id: sessionId, timestamp: "2026-10-19T00:00:00Z" });
      options.onChatEvent({ type: "route", route: "analytics", reason: "REPORT_TASK_ACCEPTED", flags: { report_task: true } });
      options.signal.addEventListener("abort", () => resolve(payload(sessionId)), { once: true });
      started();
    }));
    const store = useDialogueStore();
    const running = store.sendMessage("生成销售报告");
    await accepted;
    store.abortStream();
    await running;
    expect(cancelReport).toHaveBeenCalledWith("stop-report", expect.anything());
    expect(store.messages.at(-1)?.business?.diagnostics.error_code).toBe("client_stream_stopped");
  });

  it.each(["identity", "session", "deletion"])("discards recovery credentials after a %s change", async (change) => {
    authenticate();
    listSessions.mockResolvedValueOnce([{ session_id: "recovery", session_type: "dialogue", title: "继续任务", created_at: "2026-10-16T00:00:00Z" }]);
    pendingTask.mockResolvedValue({ schema_version: "pending-task-view.v1", enabled: true, status: "awaiting_input", task: { pending_route_state_id: "pending-recovery", revision: "a".repeat(64), goals: [{ ordinal: 1, goal_type: "knowledge.question_answer", missing_requirements: ["entity"] }], question: "请补充对象。", expires_at: new Date(Date.now() + 60_000).toISOString(), attempt: 1, max_attempts: 3 } });
    await useSessionsStore().ensureHydrated();
    const store = useDialogueStore();
    store.selectSession("recovery");
    await vi.waitFor(() => expect(store.pendingTask).not.toBeNull());
    let finish!: (value: unknown) => void;
    recoverPendingTask.mockImplementationOnce(() => new Promise(resolve => { finish = resolve; }));
    const recovering = store.recoverPendingTask();
    expect(store.inputLocked).toBe(true);
    if (change === "identity") useAuthStore().clearSession();
    else if (change === "deletion") store.deleteSessionData("recovery", "recovery");
    else store.selectSession("another");
    finish({ pending_route_state_id: "pending-recovery", resume_token: "r".repeat(32), expires_at: new Date(Date.now() + 60_000).toISOString() });
    expect(await recovering).toBe(false);
    expect(store.pendingTaskReady).toBe(false);
    expect(runBusinessTurn).not.toHaveBeenCalled();
  });

  it.each(["ready", "partial", "refused", "failed"] as const)("restores a persisted %s answer view after session hydration", async status => {
    const view = { ...answerView(), status };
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
    expect(store.messages[0].status).toBe(["failed", "refused"].includes(status) ? "error" : "complete");
  });

  it.each(["request-y40", "other-request"])("restores only the current request's execution refusal for %s", async requestId => {
    authenticate();
    const session = "refusal";
    listSessions.mockResolvedValueOnce([{ session_id: session, session_type: "dialogue", title: "拒绝", created_at: "2026-08-11T00:00:00Z" }]);
    listMessages.mockResolvedValueOnce([messageDto(session, {
      version: "message-structured-result.v1", blocks: [],
      execution_progress: {
        schema_version: "execution-task-progress.v2", request_id: requestId, agent_run_id: null,
        plan_revision: 0, sequence: 1, phase: "execution", status: "refused", nodes: [],
      },
    })]);
    await useSessionsStore().ensureHydrated();
    const store = useDialogueStore();
    store.selectSession(session);
    await vi.waitFor(() => expect(store.messages).toHaveLength(1));
    expect(store.messages[0].status).toBe(requestId === "request-y40" ? "error" : "complete");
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

  it.each([
    ["stream_interrupted", "failed", "stream_incomplete"],
    ["chat_pipeline_error", "failed", undefined],
    ["egress_source_denied", "failed", undefined],
    ["stream_interrupted", "complete", undefined],
  ] as const)("restores transport metadata only for an interrupted %s turn with status %s", async (error, status, transport) => {
    authenticate();
    listSessions.mockResolvedValueOnce([
      { session_id: "restored", session_type: "dialogue", title: "智能对话", created_at: "2026-09-03T02:01:00Z" },
    ]);
    listMessages.mockResolvedValueOnce([
      { ...messageDto("restored", null), role: "user", delivery_status: status, error_code: error },
    ]);
    await useSessionsStore().ensureHydrated();
    const store = useDialogueStore();
    store.selectSession("restored");
    await vi.waitFor(() => expect(store.messages).toHaveLength(1));
    expect(store.messages[0].transportError).toBe(transport);
    expect(store.messages[0].errorCode).toBe(status === "failed" ? error : undefined);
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

function officeRun(sessionId: string, requestId: string): OfficeSkillRunEventV1 {
  return { type: "office_skill_run", contract_version: "office-skill-run.v1", request_id: requestId,
    run_id: "run-1", session_id: sessionId, status: "queued", error_code: null, artifacts: [],
    skill_pin: { skill_id: "minutes", revision: 1, skill_version: "1.0", content_hash: "a".repeat(64) } };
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
