import { defineStore } from "pinia";
import { computed, ref } from "vue";
import { streamChat } from "@/api/chat";
import { useAuthStore } from "@/stores/auth";
import type { ChatMessage } from "@/stores/chat";
import type { ChatEvent, ChatTurn } from "@/types/events";

const DEFAULT_DIALOGUE_SESSION_ID = "dialogue-default";

export const useDialogueStore = defineStore("dialogue", () => {
  const auth = useAuthStore();
  const sessionId = ref(DEFAULT_DIALOGUE_SESSION_ID);
  const messagesBySession = ref<Record<string, ChatMessage[]>>({ [DEFAULT_DIALOGUE_SESSION_ID]: [] });
  const isStreaming = ref(false);
  const inputLocked = computed(() => isStreaming.value);
  const messages = computed(() => currentMessages());
  let activeAssistantId: string | null = null;
  let activeStreamSessionId: string | null = null;
  let abortController: AbortController | null = null;

  function selectSession(targetSessionId: string): boolean {
    ensureSession(targetSessionId);
    if (isStreaming.value) return false;
    sessionId.value = targetSessionId;
    activeAssistantId = null;
    return true;
  }

  async function sendMessage(content: string): Promise<void> {
    const message = content.trim();
    if (!message || isStreaming.value) return;

    abortController = new AbortController();
    const current = currentMessages();
    isStreaming.value = true;
    activeAssistantId = newMessageId("assistant");
    activeStreamSessionId = sessionId.value;
    current.push({
      id: newMessageId("user"),
      role: "user",
      content: message,
      citations: [],
      status: "complete",
    });
    current.push({
      id: activeAssistantId,
      role: "assistant",
      content: "",
      citations: [],
      table: null,
      status: "streaming",
    });

    try {
      await streamChat(
        {
          message,
          session_id: sessionId.value,
          kb_id: null,
          history: toHistory(current.slice(0, -2)),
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

  function applyEvent(event: ChatEvent): void {
    switch (event.type) {
      case "answer_delta":
        appendAssistantContent(event.content);
        break;
      case "table":
        patchAssistant({ table: event });
        break;
      case "citations":
        patchAssistant({ citations: event.items });
        break;
      case "error":
        patchAssistant({ content: event.message });
        sealAssistant("error");
        break;
      case "done":
        patchAssistant({ requestId: event.request_id });
        sealAssistant("complete");
        break;
      default:
        break;
    }
  }

  function ensureSession(targetSessionId: string): void {
    if (!messagesBySession.value[targetSessionId]) {
      messagesBySession.value[targetSessionId] = [];
    }
  }

  function deleteSessionData(targetSessionId: string, nextSessionId: string): void {
    delete messagesBySession.value[targetSessionId];
    sessionId.value = nextSessionId;
    ensureSession(nextSessionId);
    activeAssistantId = null;
    activeStreamSessionId = null;
  }

  function currentMessages(): ChatMessage[] {
    ensureSession(sessionId.value);
    return messagesBySession.value[sessionId.value];
  }

  function activeAssistant(): ChatMessage | null {
    if (!activeAssistantId) {
      return null;
    }
    const targetSessionId = activeStreamSessionId ?? sessionId.value;
    return messagesBySession.value[targetSessionId]?.find((message) => message.id === activeAssistantId) ?? null;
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

  function sealAssistant(status: "complete" | "error"): void {
    const assistant = activeAssistant();
    if (assistant) {
      assistant.status = status;
      if (!assistant.content && status === "complete") {
        assistant.content = "已完成，但没有生成可展示内容。";
      }
    }
    isStreaming.value = false;
    activeAssistantId = null;
    activeStreamSessionId = null;
  }

  function applyClientError(error: unknown): void {
    const assistant = activeAssistant();
    if (assistant && !assistant.content) {
      assistant.content = error instanceof Error ? error.message : "请求失败，请稍后重试。";
    }
    sealAssistant("error");
  }

  return {
    sessionId,
    messages,
    messagesBySession,
    isStreaming,
    inputLocked,
    selectSession,
    sendMessage,
    deleteSessionData,
  };
});

function toHistory(messages: ChatMessage[]): ChatTurn[] {
  return messages
    .filter((message) => message.content)
    .map((message) => ({ role: message.role, content: message.content }));
}

function newMessageId(role: "user" | "assistant"): string {
  return `${role}-${crypto.randomUUID()}`;
}
