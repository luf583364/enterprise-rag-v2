import { defineStore } from "pinia";
import { computed, ref } from "vue";
import type { ChatMessage } from "@/stores/chat";

const DEFAULT_DIALOGUE_SESSION_ID = "dialogue-default";

export const useDialogueStore = defineStore("dialogue", () => {
  const sessionId = ref(DEFAULT_DIALOGUE_SESSION_ID);
  const messagesBySession = ref<Record<string, ChatMessage[]>>({ [DEFAULT_DIALOGUE_SESSION_ID]: [] });
  const isStreaming = ref(false);
  const inputLocked = computed(() => isStreaming.value);
  const messages = computed(() => currentMessages());

  function selectSession(targetSessionId: string): boolean {
    ensureSession(targetSessionId);
    if (isStreaming.value) return false;
    sessionId.value = targetSessionId;
    return true;
  }

  async function sendMessage(content: string): Promise<void> {
    const message = content.trim();
    if (!message || isStreaming.value) return;

    const current = currentMessages();
    current.push({
      id: newMessageId("user"),
      role: "user",
      content: message,
      citations: [],
      status: "complete",
    });
    current.push({
      id: newMessageId("assistant"),
      role: "assistant",
      content:
        "普通智能对话后端接口尚未接入。当前页面不会调用知识库、数据库或企业问答接口；接入独立 LLM 对话接口后，这里将展示模型回复。",
      citations: [],
      table: null,
      status: "error",
    });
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
    messages,
    messagesBySession,
    isStreaming,
    inputLocked,
    selectSession,
    sendMessage,
  };
});

function newMessageId(role: "user" | "assistant"): string {
  return `${role}-${crypto.randomUUID()}`;
}
