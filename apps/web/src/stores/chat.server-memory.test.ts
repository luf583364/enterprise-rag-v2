import { createPinia, setActivePinia } from "pinia";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { useSettingsStore } from "./settings";
import { useChatStore } from "./chat";

const mocks = vi.hoisted(() => ({
  streamChat: vi.fn(),
  appendMessage: vi.fn(),
  memoryCapability: vi.fn(),
  createSession: vi.fn(),
  listMessages: vi.fn(),
}));

vi.mock("@/api/chat", () => ({
  streamChat: mocks.streamChat,
}));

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

describe("chat server memory policy", () => {
  beforeEach(() => {
    setActivePinia(createPinia());
    useSettingsStore().setStreamingOutputEnabled(false);
    vi.clearAllMocks();
    mocks.appendMessage.mockResolvedValue({});
    mocks.createSession.mockResolvedValue({});
    mocks.listMessages.mockResolvedValue([]);
    vi.stubGlobal("crypto", { randomUUID: () => "00000000-0000-4000-8000-000000000001" });
    mocks.streamChat.mockImplementation(async (_request, options) => {
      options.onEvent({
        type: "start",
        request_id: "request-1",
        session_id: "default",
        timestamp: "2026-07-20T00:00:00Z",
      });
      options.onEvent({ type: "answer_delta", content: "server answer" });
      options.onEvent({
        type: "table",
        table_name: "销售订单明细",
        columns: ["订单号", "订单状态"],
        rows: [["RD3601803140042", "已完结"]],
      });
      options.onEvent({
        type: "citations",
        items: [
          {
            citation_id: "c1",
            source_type: "chunk",
            file_id: "file-1",
            file_name: "事业合伙人协议.docx",
            page: 2,
            preview_text: "签署前必须落地的十项事项",
          },
        ],
      });
      options.onEvent({ type: "done", request_id: "request-1", latency_ms: 1 });
      return { status: 200 };
    });
  });

  it("primary omits browser history and never appends user or assistant", async () => {
    mocks.memoryCapability.mockResolvedValue({
      session_id: "default",
      enabled: true,
      mode: "primary",
      session_revision: 4,
      turn_state: "ready",
      client_history_required: false,
      client_message_writes_allowed: false,
      expected_revision_required: true,
    });
    const store = useChatStore();
    store.messagesBySession.default.push({
      id: "old-user",
      role: "user",
      content: "browser-only history",
      citations: [],
      status: "complete",
    });

    await store.sendMessage("current question");

    expect(mocks.streamChat).toHaveBeenCalledOnce();
    const request = mocks.streamChat.mock.calls[0][0];
    expect(request.history).toBeUndefined();
    expect(request.client_correlation_id).toBe(
      "turn-00000000-0000-4000-8000-000000000001",
    );
    expect(request.expected_session_revision).toBe(4);
    for (const field of [
      "kb_id",
      "resource_ids",
      "resource_scope_mode",
      "collection_name",
      "release_id",
      "profile_index_version_id",
    ]) {
      expect(request).not.toHaveProperty(field);
    }
    expect(mocks.appendMessage).not.toHaveBeenCalled();
    expect(store.messages.at(-1)?.content).toBe("server answer");
  });

  it("shadow keeps client history and the existing best-effort mirror", async () => {
    mocks.memoryCapability.mockResolvedValue({
      session_id: "default",
      enabled: true,
      mode: "shadow",
      session_revision: 2,
      turn_state: "ready",
      client_history_required: true,
      client_message_writes_allowed: true,
      expected_revision_required: false,
    });
    const store = useChatStore();
    store.messagesBySession.default.push({
      id: "old-user",
      role: "user",
      content: "trusted browser history",
      citations: [],
      status: "complete",
    });

    await store.sendMessage("current question");
    await vi.waitFor(() => expect(mocks.appendMessage).toHaveBeenCalledTimes(2));

    const request = mocks.streamChat.mock.calls[0][0];
    expect(request.history).toEqual([
      { role: "user", content: "trusted browser history" },
    ]);
    expect(request.client_correlation_id).toBeUndefined();
    expect(request.expected_session_revision).toBeUndefined();
    const assistantWrite = mocks.appendMessage.mock.calls.find(
      ([, payload]) => payload.role === "assistant",
    );
    expect(assistantWrite?.[1]).toMatchObject({
      role: "assistant",
      content: "server answer",
      request_id: "request-1",
      citations: [
        {
          citation_id: "c1",
          source_type: "chunk",
          file_id: "file-1",
          file_name: "事业合伙人协议.docx",
          page: 2,
        },
      ],
      structured_result: {
        version: "message-structured-result.v1",
        blocks: [
          {
            kind: "table",
            payload: {
              type: "table",
              table_name: "销售订单明细",
              columns: ["订单号", "订单状态"],
              rows: [["RD3601803140042", "已完结"]],
            },
          },
        ],
      },
    });
  });

  it("hydrates persisted citations and table after selecting a session again", async () => {
    mocks.listMessages.mockResolvedValue([
      {
        message_id: "assistant-persisted",
        session_id: "restored-session",
        role: "assistant",
        content: "restored answer",
        citations: [
          {
            citation_id: "c7",
            source_type: "chunk",
            file_id: "file-7",
            file_name: "标准.pdf",
            page: 7,
            preview_text: "GM3035 性能指标",
          },
        ],
        structured_result: {
          version: "message-structured-result.v1",
          blocks: [
            {
              kind: "table",
              payload: {
                type: "table",
                table_name: "性能指标",
                columns: ["型号", "拉伸强度"],
                rows: [["GM3035", "3000~<3500 MPa"]],
              },
            },
          ],
        },
        request_id: "request-7",
        ordinal: 2,
        session_revision: null,
        idempotent_replay: false,
        delivery_status: "complete",
        error_code: null,
        created_at: "2026-07-21T00:00:00Z",
      },
    ]);
    const store = useChatStore();

    expect(store.selectSession("restored-session")).toBe(true);
    await vi.waitFor(() => expect(store.messages).toHaveLength(1));

    expect(store.messages[0].citations).toEqual([
      expect.objectContaining({
        citation_id: "c7",
        file_name: "标准.pdf",
        page: 7,
      }),
    ]);
    expect(store.messages[0].table).toEqual({
      type: "table",
      table_name: "性能指标",
      columns: ["型号", "拉伸强度"],
      rows: [["GM3035", "3000~<3500 MPa"]],
      presentation: undefined,
    });
  });
});
