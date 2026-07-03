import { defineStore } from "pinia";
import { computed, ref } from "vue";
import { streamChat } from "@/api/chat";
import { sessionsApi } from "@/api/sessions";
import { useAuthStore } from "@/stores/auth";
import type {
  ChatEvent,
  ChatTurn,
  CitationItem,
  ContextEvent,
  RetrievalEvent,
  RouteEvent,
  TableEvent,
  WarningEvent,
} from "@/types/events";
import type { MessageDTO } from "@/types/sessions";

export type MessageRole = "user" | "assistant";
export type MessageStatus = "streaming" | "complete" | "error";

export interface ChatMessage {
  id: string;
  role: MessageRole;
  content: string;
  requestId?: string;
  status?: MessageStatus;
  citations: CitationItem[];
  table?: TableEvent | null;
}

export interface TraceState {
  requestId: string;
  sessionId: string;
  context: ContextEvent | null;
  route: RouteEvent | null;
  retrieval: RetrievalEvent | null;
  warnings: WarningEvent[];
  error: string;
  latencyMs: number | null;
}

const DEFAULT_SESSION_ID = "default";

export const useChatStore = defineStore("chat", () => {
  const auth = useAuthStore();
  const sessionId = ref(DEFAULT_SESSION_ID);
  const kbId = ref("kb1");
  const messagesBySession = ref<Record<string, ChatMessage[]>>({ [DEFAULT_SESSION_ID]: [] });
  const messages = computed(() => currentMessages());
  const trace = ref<TraceState>(emptyTrace(DEFAULT_SESSION_ID));
  const isStreaming = ref(false);
  const inputLocked = computed(() => isStreaming.value);

  let activeAssistantId: string | null = null;
  let activeStreamSessionId: string | null = null;
  let abortController: AbortController | null = null;
  const hydratedSessions = new Set<string>();

  function selectSession(targetSessionId: string): boolean {
    ensureSession(targetSessionId);
    if (isStreaming.value && targetSessionId !== activeStreamSessionId) {
      return false;
    }
    sessionId.value = targetSessionId;
    trace.value = emptyTrace(targetSessionId);
    activeAssistantId = null;
    void hydrateMessages(targetSessionId);
    return true;
  }

  /** Best-effort load of server-persisted history (P1-2) — only fills in when
   * this session has no local messages yet, never clobbers in-flight state. */
  async function hydrateMessages(targetSessionId: string): Promise<void> {
    if (hydratedSessions.has(targetSessionId)) {
      return;
    }
    hydratedSessions.add(targetSessionId);
    if ((messagesBySession.value[targetSessionId]?.length ?? 0) > 0) {
      return;
    }
    try {
      const remote = await sessionsApi.listMessages(targetSessionId);
      if (remote.length > 0 && (messagesBySession.value[targetSessionId]?.length ?? 0) === 0) {
        messagesBySession.value[targetSessionId] = remote.map(toChatMessage);
      }
    } catch {
      // backend 501 / offline / unknown session — stay on local-only history
    }
  }

  async function persistMessage(
    targetSessionId: string,
    message: { role: MessageRole; content: string; citations?: CitationItem[]; requestId?: string },
  ): Promise<void> {
    try {
      await sessionsApi.appendMessage(targetSessionId, {
        role: message.role,
        content: message.content,
        citations: message.citations,
        request_id: message.requestId,
      });
    } catch {
      // best-effort durability — chat must never block or error on this
    }
  }

  function beginTurn(targetSessionId: string, content: string): void {
    ensureSession(targetSessionId);
    sessionId.value = targetSessionId;
    trace.value = emptyTrace(targetSessionId);
    isStreaming.value = true;
    activeAssistantId = newMessageId("assistant");
    activeStreamSessionId = targetSessionId;

    currentMessages().push({
      id: newMessageId("user"),
      role: "user",
      content,
      citations: [],
      status: "complete",
    });
    hydratedSessions.add(targetSessionId);
    void persistMessage(targetSessionId, { role: "user", content });

    currentMessages().push({
      id: activeAssistantId,
      role: "assistant",
      content: "",
      citations: [],
      table: null,
      status: "streaming",
    });
  }

  async function sendMessage(content: string): Promise<void> {
    const message = content.trim();
    if (!message || isStreaming.value) {
      return;
    }

    abortController = new AbortController();
    beginTurn(sessionId.value, message);

    try {
      await streamChat(
        {
          message,
          session_id: sessionId.value,
          kb_id: kbId.value.trim() || null,
          history: toHistory(currentMessages().slice(0, -2)),
          stream: true,
        },
        {
          apiKey: auth.normalizedApiKey,
          signal: abortController.signal,
          onEvent: applyEvent,
        },
      );
    } catch (error) {
      applyClientError(error);
    } finally {
      abortController = null;
    }
  }

  function abortStream(): void {
    abortController?.abort();
    const assistant = activeAssistant();
    if (assistant && assistant.status === "streaming") {
      assistant.status = "error";
      if (!assistant.content) {
        assistant.content = "请求已中断。";
      }
    }
    isStreaming.value = false;
    activeAssistantId = null;
    activeStreamSessionId = null;
  }

  function applyEvent(event: ChatEvent): void {
    switch (event.type) {
      case "start":
        trace.value.requestId = event.request_id;
        trace.value.sessionId = event.session_id;
        patchAssistant({ requestId: event.request_id });
        break;
      case "context":
        trace.value.context = event;
        break;
      case "route":
        trace.value.route = event;
        break;
      case "retrieval":
        trace.value.retrieval = event;
        break;
      case "answer_delta":
        appendAssistantContent(event.content);
        break;
      case "table":
        patchAssistant({ table: event });
        break;
      case "citations":
        patchAssistant({ citations: event.items });
        break;
      case "warning":
        trace.value.warnings.push(event);
        break;
      case "error":
        trace.value.error = `${event.code}: ${event.message}`;
        sealAssistant("error");
        break;
      case "done":
        trace.value.requestId = event.request_id;
        trace.value.latencyMs = event.latency_ms;
        sealAssistant("complete");
        break;
    }
  }

  function latestAssistant(): ChatMessage | null {
    return [...messages.value].reverse().find((message) => message.role === "assistant") ?? null;
  }

  function appendAssistantNotice(content: string, status: MessageStatus = "complete"): void {
    currentMessages().push({
      id: newMessageId("assistant"),
      role: "assistant",
      content,
      citations: [],
      table: null,
      status,
    });
  }

  function deleteSessionData(targetSessionId: string, nextSessionId: string): void {
    delete messagesBySession.value[targetSessionId];
    sessionId.value = nextSessionId;
    ensureSession(nextSessionId);
    trace.value = emptyTrace(nextSessionId);
    activeAssistantId = null;
    activeStreamSessionId = null;
  }

  function applyClientError(error: unknown): void {
    trace.value.error = error instanceof Error ? error.message : String(error);
    const assistant = activeAssistant();
    if (assistant && !assistant.content) {
      assistant.content = "请求失败，请稍后重试。";
    }
    sealAssistant("error");
  }

  function appendAssistantContent(content: string): void {
    const assistant = activeAssistant();
    if (!assistant || assistant.status !== "streaming") {
      return;
    }
    assistant.content += content;
  }

  function patchAssistant(patch: Partial<ChatMessage>): void {
    const assistant = activeAssistant();
    if (!assistant) {
      return;
    }
    Object.assign(assistant, patch);
  }

  function sealAssistant(status: MessageStatus): void {
    const assistant = activeAssistant();
    const targetSessionId = activeStreamSessionId ?? sessionId.value;
    if (assistant) {
      assistant.status = status;
      if (!assistant.content && status === "complete") {
        assistant.content = "已完成，但没有生成可展示内容。";
      }
      if (status === "complete") {
        void persistMessage(targetSessionId, {
          role: "assistant",
          content: assistant.content,
          citations: assistant.citations,
          requestId: assistant.requestId,
        });
      }
    }
    isStreaming.value = false;
    activeAssistantId = null;
    activeStreamSessionId = null;
  }

  function activeAssistant(): ChatMessage | null {
    if (!activeAssistantId) {
      return latestAssistant();
    }
    const targetSessionId = activeStreamSessionId ?? sessionId.value;
    return messagesBySession.value[targetSessionId]?.find((message) => message.id === activeAssistantId) ?? null;
  }

  function ensureSession(targetSessionId: string): void {
    if (!messagesBySession.value[targetSessionId]) {
      messagesBySession.value[targetSessionId] = [];
    }
  }

  function currentMessages(): ChatMessage[] {
    ensureSession(sessionId.value);
    return messagesBySession.value[sessionId.value];
  }

  return {
    sessionId,
    kbId,
    messages,
    messagesBySession,
    trace,
    isStreaming,
    inputLocked,
    selectSession,
    beginTurn,
    sendMessage,
    abortStream,
    applyEvent,
    latestAssistant,
    appendAssistantNotice,
    deleteSessionData,
  };
});

function emptyTrace(sessionId: string): TraceState {
  return {
    requestId: "",
    sessionId,
    context: null,
    route: null,
    retrieval: null,
    warnings: [],
    error: "",
    latencyMs: null,
  };
}

function toHistory(messages: ChatMessage[]): ChatTurn[] {
  return messages
    .filter((message) => message.content)
    .map((message) => ({ role: message.role, content: message.content }));
}

function newMessageId(prefix: MessageRole): string {
  return `${prefix}-${crypto.randomUUID()}`;
}

function toChatMessage(dto: MessageDTO): ChatMessage {
  return {
    id: dto.message_id,
    role: dto.role,
    content: dto.content,
    requestId: dto.request_id ?? undefined,
    status: "complete",
    citations: dto.citations ?? [],
  };
}
