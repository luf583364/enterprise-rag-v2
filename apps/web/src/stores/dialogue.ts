import { defineStore } from "pinia";
import { computed, ref } from "vue";
import { streamChat } from "@/api/chat";
import { sessionsApi } from "@/api/sessions";
import { useAuthStore } from "@/stores/auth";
import type { ChatMessage } from "@/stores/chat";
import { useSettingsStore } from "@/stores/settings";
import type { ChatEvent, ChatTurn } from "@/types/events";
import type { MessageDTO } from "@/types/sessions";
import { createTypewriter, type TypewriterHandle } from "@/utils/typewriter";

const DEFAULT_DIALOGUE_SESSION_ID = "dialogue-default";

export const useDialogueStore = defineStore("dialogue", () => {
  const auth = useAuthStore();
  const settings = useSettingsStore();
  const sessionId = ref(DEFAULT_DIALOGUE_SESSION_ID);
  const messagesBySession = ref<Record<string, ChatMessage[]>>({ [DEFAULT_DIALOGUE_SESSION_ID]: [] });
  const isStreaming = ref(false);
  const inputLocked = computed(() => isStreaming.value);
  const messages = computed(() => currentMessages());
  let activeAssistantId: string | null = null;
  let activeStreamSessionId: string | null = null;
  let abortController: AbortController | null = null;
  let typewriter: TypewriterHandle | null = null;
  const hydratedSessions = new Set<string>();

  function selectSession(targetSessionId: string): boolean {
    ensureSession(targetSessionId);
    if (isStreaming.value) return false;
    sessionId.value = targetSessionId;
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
    message: { role: "user" | "assistant"; content: string; requestId?: string },
  ): Promise<void> {
    try {
      await sessionsApi.appendMessage(targetSessionId, {
        role: message.role,
        content: message.content,
        request_id: message.requestId,
      });
    } catch {
      // best-effort durability — chat must never block or error on this
    }
  }

  async function sendMessage(content: string): Promise<void> {
    const message = content.trim();
    if (!message || isStreaming.value) return;

    abortController = new AbortController();
    const current = currentMessages();
    isStreaming.value = true;
    activeAssistantId = newMessageId("assistant");
    activeStreamSessionId = sessionId.value;
    typewriter = settings.streamingOutputEnabled
      ? createTypewriter((text) => appendAssistantContent(text))
      : null;
    current.push({
      id: newMessageId("user"),
      role: "user",
      content: message,
      citations: [],
      status: "complete",
    });
    hydratedSessions.add(activeStreamSessionId);
    void persistMessage(activeStreamSessionId, { role: "user", content: message });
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
        if (typewriter) {
          typewriter.push(event.content);
        } else {
          appendAssistantContent(event.content);
        }
        break;
      case "table":
        patchAssistant({ table: event });
        break;
      case "citations":
        patchAssistant({ citations: event.items });
        break;
      case "error":
        typewriter?.finish();
        typewriter = null;
        patchAssistant({ content: event.message });
        sealAssistant("error");
        break;
      case "done":
        typewriter?.finish();
        typewriter = null;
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
          requestId: assistant.requestId,
        });
      }
    }
    isStreaming.value = false;
    activeAssistantId = null;
    activeStreamSessionId = null;
  }

  function applyClientError(error: unknown): void {
    typewriter?.finish();
    typewriter = null;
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
