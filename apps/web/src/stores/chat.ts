import { defineStore } from "pinia";
import { computed, ref } from "vue";
import { streamChat } from "@/api/chat";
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
  const sessionId = ref(DEFAULT_SESSION_ID);
  const kbId = ref("kb1");
  const messages = ref<ChatMessage[]>([]);
  const trace = ref<TraceState>(emptyTrace(DEFAULT_SESSION_ID));
  const isStreaming = ref(false);
  const inputLocked = computed(() => isStreaming.value);

  let activeAssistantId: string | null = null;
  let abortController: AbortController | null = null;

  function beginTurn(targetSessionId: string, content: string): void {
    sessionId.value = targetSessionId;
    trace.value = emptyTrace(targetSessionId);
    isStreaming.value = true;
    activeAssistantId = newMessageId("assistant");

    messages.value.push({
      id: newMessageId("user"),
      role: "user",
      content,
      citations: [],
      status: "complete",
    });
    messages.value.push({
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
          history: toHistory(messages.value.slice(0, -2)),
          stream: true,
        },
        {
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
    if (assistant) {
      assistant.status = status;
      if (!assistant.content && status === "complete") {
        assistant.content = "已完成，但没有生成可展示内容。";
      }
    }
    isStreaming.value = false;
    activeAssistantId = null;
  }

  function activeAssistant(): ChatMessage | null {
    if (!activeAssistantId) {
      return latestAssistant();
    }
    return messages.value.find((message) => message.id === activeAssistantId) ?? null;
  }

  return {
    sessionId,
    kbId,
    messages,
    trace,
    isStreaming,
    inputLocked,
    beginTurn,
    sendMessage,
    abortStream,
    applyEvent,
    latestAssistant,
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
