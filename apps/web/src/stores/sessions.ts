import { defineStore } from "pinia";
import { computed, ref } from "vue";
import { sessionsApi } from "@/api/sessions";
import { useAuthStore } from "@/stores/auth";
import type { SessionDTO } from "@/types/sessions";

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
  const auth = useAuthStore();
  const sessions = ref<ChatSession[]>([defaultSession("qa"), defaultSession("dialogue")]);
  const activeSessionIds = ref<Record<SessionType, string>>({
    dialogue: DEFAULT_DIALOGUE_SESSION_ID,
    qa: DEFAULT_QA_SESSION_ID,
  });
  const activeSessionId = computed(() => activeSessionIds.value.qa);
  let hydrationStarted = false;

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
    // API-first + local fallback (P1-2 plan doc): the local session is
    // already usable; mirroring to the server is best-effort and must never
    // block or fail the local create (backend 501 / offline both silent).
    void sessionsApi
      .create(
        { session_id: next.id, session_type: next.type, title: next.title },
        auth.normalizedApiKey,
      )
      .catch(() => {});
    return next;
  }

  /** Hydrate the local session list from the server once per app load. Silently
   * keeps the local-only defaults when the backend 501s or is unreachable. */
  async function ensureHydrated(): Promise<void> {
    if (hydrationStarted) {
      return;
    }
    hydrationStarted = true;
    try {
      const remote = await sessionsApi.list(undefined, auth.normalizedApiKey);
      if (remote.length === 0) {
        return;
      }
      sessions.value = remote.map(toChatSession);
      for (const type of ["dialogue", "qa"] as SessionType[]) {
        const newest = sessionsByType(type)[0];
        if (newest) {
          activeSessionIds.value[type] = newest.id;
        }
      }
    } catch {
      // backend 501 or offline — keep the local-only default sessions
    }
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
    void sessionsApi
      .rename(sessionId, { title: nextTitle }, auth.normalizedApiKey)
      .catch(() => {});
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

    void sessionsApi.remove(sessionId, auth.normalizedApiKey).catch(() => {});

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
    ensureHydrated,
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

function toChatSession(dto: SessionDTO): ChatSession {
  return {
    id: dto.session_id,
    title: dto.title,
    createdAt: dto.created_at,
    type: dto.session_type,
  };
}
