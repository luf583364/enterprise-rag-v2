import { defineStore } from "pinia";
import { computed, ref } from "vue";

export interface ChatSession {
  id: string;
  title: string;
  createdAt: string;
}

const DEFAULT_SESSION_ID = "default";

export const useSessionsStore = defineStore("sessions", () => {
  const sessions = ref<ChatSession[]>([
    {
      id: DEFAULT_SESSION_ID,
      title: "Default",
      createdAt: new Date(0).toISOString(),
    },
  ]);
  const activeSessionId = ref(DEFAULT_SESSION_ID);

  const activeSession = computed(
    () => sessions.value.find((session) => session.id === activeSessionId.value) ?? sessions.value[0],
  );

  function createSession(): ChatSession {
    const next: ChatSession = {
      id: `session-${crypto.randomUUID()}`,
      title: `Session ${sessions.value.length + 1}`,
      createdAt: new Date().toISOString(),
    };
    sessions.value.unshift(next);
    activeSessionId.value = next.id;
    return next;
  }

  function selectSession(sessionId: string, locked: boolean): boolean {
    if (locked || !sessions.value.some((session) => session.id === sessionId)) {
      return false;
    }
    activeSessionId.value = sessionId;
    return true;
  }

  function renameSession(sessionId: string, title: string): void {
    const session = sessions.value.find((item) => item.id === sessionId);
    if (session) {
      session.title = title.trim() || session.title;
    }
  }

  function deleteSession(sessionId: string, locked: boolean): boolean {
    if (locked || sessionId === DEFAULT_SESSION_ID) {
      return false;
    }
    sessions.value = sessions.value.filter((session) => session.id !== sessionId);
    if (activeSessionId.value === sessionId) {
      activeSessionId.value = sessions.value[0]?.id ?? DEFAULT_SESSION_ID;
    }
    return true;
  }

  return {
    sessions,
    activeSessionId,
    activeSession,
    createSession,
    selectSession,
    renameSession,
    deleteSession,
  };
});
