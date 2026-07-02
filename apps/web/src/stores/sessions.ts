import { defineStore } from "pinia";
import { computed, ref } from "vue";

export interface ChatSession {
  id: string;
  title: string;
  createdAt: string;
  type: SessionType;
}

export type SessionType = "dialogue" | "qa";

const DEFAULT_QA_SESSION_ID = "default";
const DEFAULT_DIALOGUE_SESSION_ID = "dialogue-default";

export const useSessionsStore = defineStore("sessions", () => {
  const sessions = ref<ChatSession[]>([
    {
      id: DEFAULT_QA_SESSION_ID,
      title: "Default",
      createdAt: new Date(0).toISOString(),
      type: "qa",
    },
    {
      id: DEFAULT_DIALOGUE_SESSION_ID,
      title: "普通对话",
      createdAt: new Date(0).toISOString(),
      type: "dialogue",
    },
  ]);
  const activeSessionIds = ref<Record<SessionType, string>>({
    dialogue: DEFAULT_DIALOGUE_SESSION_ID,
    qa: DEFAULT_QA_SESSION_ID,
  });
  const activeSessionId = computed(() => activeSessionIds.value.qa);

  const activeSession = computed(() =>
    sessions.value.find((session) => session.id === activeSessionId.value) ?? sessionsByType("qa")[0],
  );
  const activeDialogueSessionId = computed(() => activeSessionIds.value.dialogue);
  const activeQaSessionId = computed(() => activeSessionIds.value.qa);

  function sessionsByType(type: SessionType): ChatSession[] {
    return sessions.value.filter((session) => session.type === type);
  }

  function activeSessionFor(type: SessionType): ChatSession {
    return (
      sessions.value.find((session) => session.id === activeSessionIds.value[type] && session.type === type) ??
      sessionsByType(type)[0]
    );
  }

  function createSession(type: SessionType = "qa"): ChatSession {
    const count = sessionsByType(type).length + 1;
    const next: ChatSession = {
      id: `session-${crypto.randomUUID()}`,
      title: type === "dialogue" ? `智能对话 ${count}` : `智能问答 ${count}`,
      createdAt: new Date().toISOString(),
      type,
    };
    sessions.value.unshift(next);
    activeSessionIds.value[type] = next.id;
    return next;
  }

  function selectSession(sessionId: string, locked: boolean): boolean {
    const session = sessions.value.find((item) => item.id === sessionId);
    if (locked || !session) {
      return false;
    }
    activeSessionIds.value[session.type] = sessionId;
    return true;
  }

  function renameSession(sessionId: string, title: string): void {
    const session = sessions.value.find((item) => item.id === sessionId);
    if (session) {
      session.title = title.trim() || session.title;
    }
  }

  function deleteSession(sessionId: string, locked: boolean): boolean {
    const session = sessions.value.find((item) => item.id === sessionId);
    if (
      locked ||
      !session ||
      sessionId === DEFAULT_QA_SESSION_ID ||
      sessionId === DEFAULT_DIALOGUE_SESSION_ID
    ) {
      return false;
    }
    sessions.value = sessions.value.filter((session) => session.id !== sessionId);
    if (activeSessionIds.value[session.type] === sessionId) {
      activeSessionIds.value[session.type] = sessionsByType(session.type)[0]?.id ?? defaultSessionId(session.type);
    }
    return true;
  }

  function defaultSessionId(type: SessionType): string {
    return type === "dialogue" ? DEFAULT_DIALOGUE_SESSION_ID : DEFAULT_QA_SESSION_ID;
  }

  return {
    sessions,
    activeSessionId,
    activeDialogueSessionId,
    activeQaSessionId,
    activeSession,
    activeSessionFor,
    sessionsByType,
    createSession,
    selectSession,
    renameSession,
    deleteSession,
  };
});
