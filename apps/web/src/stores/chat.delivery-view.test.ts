import { createPinia, setActivePinia } from "pinia";
import { createSSRApp, h } from "vue";
import { renderToString } from "@vue/server-renderer";
import { beforeEach, describe, expect, it, vi } from "vitest";

import MessageBubble from "@/components/MessageBubble.vue";
import type { AnswerViewModelV1 } from "@shared/answer-view-model";
import { useSettingsStore } from "./settings";
import { useChatStore, type ChatMessage } from "./chat";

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

const answerView: AnswerViewModelV1 = {
  schema_version: "answer-view-model.v1",
  view_model_id: "view-1",
  delivery_plan_ref: {
    artifact_id: "plan-1",
    revision: 1,
    artifact_hash: "b".repeat(64),
  },
  request_id: "request-1",
  trace_id: "request-1",
  status: "ready",
  locale: "zh-CN",
  timezone: "Asia/Shanghai",
  data_as_of: "2026-07-27T00:00:00+08:00",
  blocks: [
    {
      block_id: "summary-1",
      kind: "summary",
      label: "摘要",
      order: 1,
      binding: {
        claim_ids: ["claim-1"],
        data_view_ids: [],
        comparison_matrix_ids: [],
        calculation_ids: [],
        limitation_ids: [],
        evidence_ids: ["evidence-1"],
      },
      citation_ids: ["citation-1"],
      visibility: "primary",
      headline: "已验证结果",
      body: "这是由同一 AnswerViewModel 恢复的内容。",
    },
  ],
  citations: [
    {
      schema_version: "citation-item.v2",
      citation_id: "citation-1",
      evidence_id: "evidence-1",
      source_type: "chunk",
      file_id: "file-1",
      file_name: "source.md",
      preview_text: "verified source",
    },
  ],
  artifacts: [],
  capabilities: [],
  reason_codes: ["ANALYSIS_VERIFIED"],
  created_at: "2026-07-27T00:00:00+08:00",
  content_hash: "a".repeat(64),
};

describe("chat D5 delivery view", () => {
  beforeEach(() => {
    setActivePinia(createPinia());
    useSettingsStore().setStreamingOutputEnabled(false);
    vi.clearAllMocks();
    mocks.appendMessage.mockResolvedValue({});
    mocks.createSession.mockResolvedValue({});
    mocks.listMessages.mockResolvedValue([]);
    mocks.memoryCapability.mockResolvedValue({
      session_id: "default",
      enabled: true,
      mode: "shadow",
      session_revision: 0,
      turn_state: "ready",
      client_history_required: true,
      client_message_writes_allowed: true,
      expected_revision_required: false,
    });
    vi.stubGlobal("crypto", { randomUUID: () => "00000000-0000-4000-8000-000000000001" });
  });

  it.each(["failed", "refused", "partial", "ready"] as const)(
    "keeps the AnswerView %s outcome when transport finishes", status => {
      const store = useChatStore();
      store.beginTurn("default", "question", { persist: false });
      store.applyEvent({ type: "start", request_id: "request-1", session_id: "default", timestamp: "2026-07-27T00:00:00Z" });
      store.applyEvent({ type: "answer_delta", content: "compatible text" });
      store.applyEvent({ type: "answer_view", view_model: { ...answerView, status } });
      store.applyEvent({ type: "done", request_id: "request-1", latency_ms: 4 });
      expect(store.messages[1].status).toBe(["failed", "refused"].includes(status) ? "error" : "complete");
      expect(store.messages[1].answerView?.status).toBe(status);
    },
  );

  it("renders the same AnswerView DOM from live SSE and hydrated v2 history", async () => {
    const live = useChatStore();
    live.beginTurn("default", "question", { persist: false });
    live.applyEvent({
      type: "start",
      request_id: "request-1",
      session_id: "default",
      timestamp: "2026-07-27T00:00:00Z",
    });
    live.applyEvent({ type: "answer_delta", content: "compatible text" });
    live.applyEvent({ type: "answer_view", view_model: answerView });
    live.applyEvent({ type: "done", request_id: "request-1", latency_ms: 1234 });
    const liveMessage = live.messages.at(-1)!;
    const liveDom = await renderMessage(liveMessage);

    setActivePinia(createPinia());
    useSettingsStore().setStreamingOutputEnabled(false);
    mocks.listMessages.mockResolvedValue([
      {
        message_id: "assistant-remote",
        session_id: "restored",
        role: "assistant",
        content: "compatible text",
        citations: [],
        structured_result: {
          version: "message-structured-result.v2",
          answer_view_model: answerView,
        },
        request_id: "request-1",
        ordinal: 2,
        session_revision: 2,
        idempotent_replay: false,
        delivery_status: "complete",
        error_code: null,
        created_at: "2026-07-27T00:00:00Z",
      },
    ]);
    const hydrated = useChatStore();
    hydrated.selectSession("restored");
    await vi.waitFor(() => expect(hydrated.messages).toHaveLength(1));
    const hydratedDom = await renderMessage(hydrated.messages[0]);

    expect(hydrated.messages[0].answerView).toEqual(answerView);
    const recordedTime = /<span class="message__duration"[^>]*>用时 1\.2 秒<\/span>/;
    expect(liveDom).toMatch(recordedTime);
    expect(hydratedDom).not.toContain('class="message__duration"');
    expect(hydratedDom).toBe(liveDom.replace(/<button[^>]*class="message__processing"[\s\S]*?<\/button>/, "<!---->"));
  });

  it.each(["refused", "failed", "partial", "ready"] as const)(
    "restores the AnswerView %s outcome even when history records transport completion", async status => {
      mocks.listMessages.mockResolvedValueOnce([{ message_id: "saved", role: "assistant", content: "compatible text",
        delivery_status: "complete", citations: [], structured_result: { version: "message-structured-result.v2",
          answer_view_model: { ...answerView, status } }, request_id: "request-1", created_at: "2026-07-27T00:00:00Z" }]);
      const store = useChatStore();
      store.selectSession("saved");
      await vi.waitFor(() => expect(store.messages).toHaveLength(1));
      expect(store.messages[0].status).toBe(["refused", "failed"].includes(status) ? "error" : "complete");
      expect(store.messages[0].answerView?.status).toBe(status);
      expect(store.messages[0].executionProgress).toBeFalsy();
      const html = await renderToString(h(MessageBubble, { message: store.messages[0], reportMode: true }));
      const processing = html.match(/<button[^>]*class="message__processing"[\s\S]*?<\/button>/)?.[0];
      expect(processing).toContain({ ready: "回答已完成", partial: "部分交付", refused: "已拒绝", failed: "交付失败" }[status]);
      expect(processing?.includes("<svg")).toBe(status === "ready");
    },
  );

  it("restores the saved denial on the original failed user turn", async () => {
    mocks.listMessages.mockResolvedValueOnce([{ message_id: "failed-user", role: "user", content: "原问题",
      delivery_status: "failed", error_code: "source_not_readable", citations: [], structured_result: null,
      created_at: "2026-07-27T00:00:00Z" }]);
    const store = useChatStore();
    store.selectSession("saved-error");
    await vi.waitFor(() => expect(store.messages).toHaveLength(1));
    const html = await renderToString(h(MessageBubble, { message: store.messages[0] }));
    expect(html).toContain("原问题");
    expect(html).toContain("当前无法读取所选资料");
    expect(html).not.toContain("重新发送这条问题");
  });

  it.each(["partial", "ready"] as const)("does not let a saved %s view mask an interrupted message", async status => {
    mocks.listMessages.mockResolvedValueOnce([{ message_id: "saved-error", role: "assistant", content: "retained content",
      delivery_status: "failed", error_code: "stream_interrupted", citations: [],
      structured_result: { version: "message-structured-result.v2", answer_view_model: { ...answerView, status } },
      request_id: "request-1", created_at: "2026-07-27T00:00:00Z" }]);
    const store = useChatStore();
    store.selectSession("saved-error");
    await vi.waitFor(() => expect(store.messages).toHaveLength(1));
    expect(store.messages[0].status).toBe("error");
    const html = await renderToString(h(MessageBubble, { message: store.messages[0], reportMode: true }));
    const processing = html.match(/<button[^>]*class="message__processing"[\s\S]*?<\/button>/)?.[0];
    expect(processing).toContain(status === "partial" ? "部分交付" : "回答已完成");
    expect(html).toContain("连接已中断");
    expect(processing).not.toContain("<svg");
  });

  it("persists message-structured-result.v2 on the compatibility writer path", async () => {
    mocks.streamChat.mockImplementation(async (_request, options) => {
      options.onEvent({
        type: "start",
        request_id: "request-1",
        session_id: "default",
        timestamp: "2026-07-27T00:00:00Z",
      });
      options.onEvent({ type: "answer_delta", content: "compatible text" });
      options.onEvent({ type: "answer_view", view_model: answerView });
      options.onEvent({ type: "done", request_id: "request-1", latency_ms: 4 });
    });
    const store = useChatStore();

    await store.sendMessage("question");
    await vi.waitFor(() => expect(mocks.appendMessage).toHaveBeenCalledTimes(2));
    const assistantWrite = mocks.appendMessage.mock.calls.find(
      ([, payload]) => payload.role === "assistant",
    );

    expect(assistantWrite?.[1].structured_result).toEqual({
      version: "message-structured-result.v2",
      answer_view_model: answerView,
    });
  });

  it("keeps temporary attachments inside the verified AnswerView renderer", async () => {
    const attachmentView: AnswerViewModelV1 = {
      ...answerView,
      citations: [
        {
          ...answerView.citations[0],
          source_type: "temporary_attachment",
          file_name: "考勤制度.png",
        },
      ],
    };
    const html = await renderMessage({
      id: "attachment-answer",
      role: "assistant",
      content: "## 结论\n\n考勤制度的关键要求已经整理。\n\n## 核心发现\n\n- 未审批请假视为旷工。",
      citations: [],
      answerView: attachmentView,
      status: "complete",
    });

    const reportClasses = html
      .match(/<section class="([^"]+)" aria-label="附件分析报告"/)?.[1]
      .split(" ");
    expect(reportClasses).toEqual(expect.arrayContaining(["answer-view", "is-document"]));
    expect(html).not.toContain("已验证交付");
    expect(html).toContain("这是由同一 AnswerViewModel 恢复的内容。");
    expect(html).not.toContain("考勤制度的关键要求已经整理。");
    expect(html).not.toContain("未审批请假视为旷工。");
    expect(html).not.toContain('class="safe-markdown"');
  });
});

async function renderMessage(message: ChatMessage) {
  return renderToString(
    createSSRApp({
      render: () => h(MessageBubble, { message }),
    }),
  );
}
