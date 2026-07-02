import { defineStore } from "pinia";
import { computed, ref } from "vue";

export interface ChatSession {
  id: string;
  title: string;
  createdAt: string;
  type: SessionType;
}

export type SessionType = "dialogue" | "qa";

export interface DeleteSessionResult {
  deleted: boolean;
  sessionId: string;
  type: SessionType | null;
  nextSessionId: string | null;
  deletedWasActive: boolean;
}

const DEFAULT_QA_SESSION_ID = "default";
const DEFAULT_DIALOGUE_SESSION_ID = "dialogue-default";

export const useSessionsStore = defineStore("sessions", () => {
  const sessions = ref<ChatSession[]>([defaultSession("qa"), defaultSession("dialogue")]);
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

  function renameSession(sessionId: string, title: string): boolean {
    const session = sessions.value.find((item) => item.id === sessionId);
    const nextTitle = title.trim();
    if (!session || !nextTitle) {
      return false;
    }
    session.title = nextTitle;
    return true;
  }

  function deleteSession(sessionId: string, locked: boolean): DeleteSessionResult {
    const session = sessions.value.find((item) => item.id === sessionId);
    if (locked || !session) {
      return {
        deleted: false,
        sessionId,
        type: session?.type ?? null,
        nextSessionId: null,
        deletedWasActive: false,
      };
    }

    const type = session.type;
    const typedSessions = sessionsByType(type);
    const typedIndex = typedSessions.findIndex((item) => item.id === sessionId);
    const deletedWasActive = activeSessionIds.value[type] === sessionId;
    const remainingTypedSessions = typedSessions.filter((item) => item.id !== sessionId);
    let nextSession = deletedWasActive
      ? remainingTypedSessions[Math.min(typedIndex, remainingTypedSessions.length - 1)] ?? null
      : sessions.value.find((item) => item.id === activeSessionIds.value[type] && item.type === type) ?? null;

    sessions.value = sessions.value.filter((item) => item.id !== sessionId);

    if (!nextSession) {
      nextSession = defaultSession(type);
      sessions.value.unshift(nextSession);
    }

    if (
      deletedWasActive ||
      !sessions.value.some((item) => item.id === activeSessionIds.value[type] && item.type === type)
    ) {
      activeSessionIds.value[type] = nextSession.id;
    }

    return {
      deleted: true,
      sessionId,
      type,
      nextSessionId: activeSessionIds.value[type],
      deletedWasActive,
    };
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

function defaultSession(type: SessionType): ChatSession {
  return {
    id: type === "dialogue" ? DEFAULT_DIALOGUE_SESSION_ID : DEFAULT_QA_SESSION_ID,
    title: type === "dialogue" ? "普通对话" : "Default",
    createdAt: new Date(0).toISOString(),
    type,
  };
}
