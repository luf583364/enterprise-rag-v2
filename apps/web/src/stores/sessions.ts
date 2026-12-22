import { defineStore } from "pinia";
import { computed, ref, watch } from "vue";
import { sessionsApi } from "@/api/sessions";
import { parseNetworkAvailability, NetworkPolicyApiError } from "@/api/networkPolicy";
import { useAuthStore } from "@/stores/auth";
import type { SessionDTO } from "@/types/sessions";
import type { NetworkAvailabilityV1, NetworkPreferenceV1, SessionNetworkBindingV1 } from "@shared/networkPolicy";

export interface ChatSession {
  id: string;
  title: string;
  displayTitle?: string;
  createdAt: string;
  updatedAt?: string;
  messageRevision?: number;
  type: SessionType;
  networkBinding?: SessionNetworkBindingV1 | null;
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
  const isHydrating = ref(false);
  const hydrationError = ref<string | null>(null);
  let hydrationStarted = false;
  let hydrationRequest: Promise<boolean> | null = null;
  const persistedSessionIds = new Set<string>();
  const pendingPersistence = new Map<string, Promise<boolean>>();
  const pendingTitleGeneration = new Set<string>();

  const activeSession = computed(() =>
    sessions.value.find((session) => session.id === activeSessionId.value) ?? sessionsByType("qa")[0],
  );
  const activeDialogueSessionId = computed(() => activeSessionIds.value.dialogue);
  const activeQaSessionId = computed(() => activeSessionIds.value.qa);

  watch(
    () => auth.identityRevision,
    () => {
      hydrationStarted = false;
      hydrationRequest = null;
      isHydrating.value = false;
      hydrationError.value = null;
      persistedSessionIds.clear();
      pendingPersistence.clear();
      pendingTitleGeneration.clear();
      sessions.value = [defaultSession("qa"), defaultSession("dialogue")];
      activeSessionIds.value = {
        dialogue: DEFAULT_DIALOGUE_SESSION_ID,
        qa: DEFAULT_QA_SESSION_ID,
      };
    },
    { flush: "sync" },
  );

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
    const next = uniqueSession(type, count);
    sessions.value.unshift(next);
    activeSessionIds.value[type] = next.id;
    // API-first + local fallback (P1-2 plan doc): the local session is
    // already usable; mirroring to the server is best-effort and must never
    // block or fail the local create (backend 501 / offline both silent).
    void ensurePersistedSession(next.id);
    return next;
  }

  async function createNetworkSession(preference: NetworkPreferenceV1): Promise<ChatSession> {
    const revision = auth.identityRevision;
    const remote = await sessionsApi.create({ session_type: "dialogue", network_preference: preference });
    if (revision !== auth.identityRevision) throw new Error("identity_changed");
    if (!remote.network_binding || remote.network_binding.session_id !== remote.session_id ||
        remote.network_binding.answer_method !== preference.answer_method ||
        (preference.answer_model_entry_id &&
          remote.network_binding.answer_model_entry_id !== preference.answer_model_entry_id)) {
      throw new Error("network_binding_missing");
    }
    const next = toChatSession(remote);
    persistedSessionIds.add(next.id);
    hydrationError.value = null;
    sessions.value.unshift(next);
    return next;
  }

  async function updateNetworkSession(
    sessionId: string,
    preference: NetworkPreferenceV1,
    expectedBindingRevision: number,
  ): Promise<ChatSession & { availability?: NetworkAvailabilityV1 }> {
    const revision = auth.identityRevision;
    const remote = await sessionsApi.updateNetworkBinding(
      sessionId,
      {
        network_preference: preference,
        expected_binding_revision: expectedBindingRevision,
      },
      auth.normalizedApiKey,
    );
    if (revision !== auth.identityRevision) throw new Error("identity_changed");
    if (
      !remote.network_binding ||
      remote.session_id !== sessionId ||
      remote.network_binding.session_id !== sessionId ||
      remote.network_binding.answer_method !== preference.answer_method ||
      (preference.answer_model_entry_id &&
        remote.network_binding.answer_model_entry_id !== preference.answer_model_entry_id) ||
      remote.network_binding.revision <= expectedBindingRevision
    ) {
      throw new Error("network_binding_missing");
    }
    const index = sessions.value.findIndex(item => item.id === sessionId);
    if (index < 0) throw new Error("session_missing");
    const next = toChatSession(remote);
    sessions.value[index] = next;
    // Only this PUT may supply the confirmed catalog. Never persist it in the session list.
    const catalog = remote.network_availability;
    if (catalog && catalog.network_binding_revision === remote.network_binding.revision) {
      try {
        const availability = parseNetworkAvailability(catalog);
        if (availability.methods.some(item => item.answer_method === preference.answer_method && item.available)) {
          return { ...next, availability };
        }
      } catch (error) {
        // A missing or malformed optimization falls back to the session-specific GET.
        if (!(error instanceof NetworkPolicyApiError)) throw error;
      }
    }
    return next;
  }

  /** Hydrate the local session list from the server once per app load. Silently
   * keeps the local-only defaults when the backend 501s or is unreachable. */
  async function ensureHydrated(startNewDialogue = false): Promise<boolean> {
    if (!auth.isAuthenticated) return false;
    if (hydrationRequest) {
      const hydrated = await hydrationRequest;
      if (!startNewDialogue || !hydrated) return hydrated;
    }
    if (hydrationStarted && !startNewDialogue) return true;
    const request = hydrateSessionList(startNewDialogue);
    hydrationRequest = request;
    try {
      return await request;
    } finally {
      if (hydrationRequest === request) hydrationRequest = null;
    }
  }

  async function hydrateSessionList(startNewDialogue: boolean): Promise<boolean> {
    const revision = auth.identityRevision;
    hydrationStarted = true;
    isHydrating.value = true;
    hydrationError.value = null;
    try {
      const remote = await sessionsApi.list(undefined, auth.normalizedApiKey);
      if (revision !== auth.identityRevision) return false;
      persistedSessionIds.clear();
      remote.forEach((session) => persistedSessionIds.add(session.session_id));
      const hydrated = remote.map(toChatSession);
      if (startNewDialogue) {
        hydrated.unshift(uniqueSession("dialogue", hydrated.filter(session => session.type === "dialogue").length + 1));
      }
      for (const type of ["dialogue", "qa"] as SessionType[]) {
        if (!hydrated.some((session) => session.type === type)) {
          hydrated.push(type === "dialogue" ? uniqueSession(type, 1) : defaultSession(type));
        }
      }
      sessions.value = hydrated;
      for (const type of ["dialogue", "qa"] as SessionType[]) {
        const newest =
          (type === "dialogue" && startNewDialogue ? sessionsByType(type)[0] :
            sessionsByType(type).find((session) => isPersistedSession(session.id))) ??
          sessionsByType(type)[0];
        if (newest) {
          activeSessionIds.value[type] = newest.id;
        }
      }
      // The dialogue workspace always has a local empty-state placeholder.
      // Persist it before any message-history GET so a missing default never
      // produces a deliberate 404 in the browser console.
      if (!(await ensurePersistedSession(activeSessionIds.value.dialogue))) {
        if (revision !== auth.identityRevision) return false;
        hydrationStarted = false;
        hydrationError.value = "会话暂时无法同步到服务端，请检查服务后重试。";
        return false;
      }
      return revision === auth.identityRevision;
    } catch {
      if (revision !== auth.identityRevision) return false;
      // backend 501 or offline — keep the local-only default sessions
      hydrationStarted = false;
      hydrationError.value = "历史会话暂时无法加载，请检查服务后重试。";
      return false;
    } finally {
      if (revision === auth.identityRevision) isHydrating.value = false;
    }
  }

  function isPersistedSession(sessionId: string): boolean {
    return persistedSessionIds.has(sessionId);
  }

  async function ensurePersistedSession(sessionId: string): Promise<boolean> {
    const revision = auth.identityRevision;
    if (!auth.isAuthenticated || isPersistedSession(sessionId)) {
      return auth.isAuthenticated && isPersistedSession(sessionId);
    }
    if (sessionId === DEFAULT_DIALOGUE_SESSION_ID || sessionId === DEFAULT_QA_SESSION_ID) {
      return false;
    }
    const local = sessions.value.find((session) => session.id === sessionId);
    if (!local) return false;
    const pending = pendingPersistence.get(sessionId);
    if (pending) return pending;

    const request = (async () => {
      try {
        await sessionsApi.create(
          { session_id: local.id, session_type: local.type, title: local.title },
          auth.normalizedApiKey,
        );
        if (revision !== auth.identityRevision) return false;
        persistedSessionIds.add(sessionId);
        return true;
      } catch (error) {
        if (revision !== auth.identityRevision) return false;
        if (hasHttpStatus(error, 409)) {
          persistedSessionIds.add(sessionId);
          return true;
        }
        return false;
      } finally {
        if (revision === auth.identityRevision) pendingPersistence.delete(sessionId);
      }
    })();
    pendingPersistence.set(sessionId, request);
    return request;
  }

  function selectSession(sessionId: string, locked: boolean): boolean {
    const session = sessions.value.find((item) => item.id === sessionId);
    if (locked || !session) {
      return false;
    }
    activeSessionIds.value[session.type] = sessionId;
    return true;
  }

  async function renameSession(sessionId: string, title: string): Promise<boolean> {
    const session = sessions.value.find((item) => item.id === sessionId);
    const nextTitle = title.trim();
    if (!session || !nextTitle) return false;
    if (auth.isAuthenticated) {
      const revision = auth.identityRevision;
      if (!(await ensurePersistedSession(sessionId)) || revision !== auth.identityRevision) return false;
      try {
        const saved = await sessionsApi.rename(sessionId, { title: nextTitle }, auth.normalizedApiKey);
        if (revision !== auth.identityRevision || saved.session_id !== sessionId || saved.title !== nextTitle) return false;
      } catch {
        return false;
      }
    }
    const current = sessions.value.find(item => item.id === sessionId);
    if (!current) return false;
    current.title = nextTitle;
    return true;
  }

  async function generateTitleFromFirstMessage(
    sessionId: string,
    firstMessage: string,
    expectedTitle: string,
  ): Promise<boolean> {
    const revision = auth.identityRevision;
    const message = firstMessage.trim();
    const session = sessions.value.find((item) => item.id === sessionId);
    if (
      !auth.isAuthenticated ||
      !message ||
      !session ||
      session.type !== "dialogue" ||
      session.title !== expectedTitle ||
      pendingTitleGeneration.has(sessionId)
    ) {
      return false;
    }
    pendingTitleGeneration.add(sessionId);
    try {
      if (!(await ensurePersistedSession(sessionId))) return false;
      if (revision !== auth.identityRevision) return false;
      const saved = await sessionsApi.generateTitle(sessionId, message, expectedTitle, auth.normalizedApiKey);
      if (revision !== auth.identityRevision) return false;
      const current = sessions.value.find((item) => item.id === sessionId);
      const nextTitle = saved.title.trim();
      // A manual rename made while the model was working always wins.
      if (!current || current.title !== expectedTitle || !nextTitle) return false;
      current.title = nextTitle;
      return true;
    } catch {
      return false;
    } finally {
      if (revision === auth.identityRevision) pendingTitleGeneration.delete(sessionId);
    }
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

    if (auth.isAuthenticated && isPersistedSession(sessionId)) {
      const revision = auth.identityRevision;
      void sessionsApi
        .remove(sessionId, auth.normalizedApiKey)
        .then(() => {
          if (revision === auth.identityRevision) persistedSessionIds.delete(sessionId);
        })
        .catch(() => {});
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
    isHydrating,
    hydrationError,
    activeSessionFor,
    sessionsByType,
    createSession,
    createNetworkSession,
    updateNetworkSession,
    selectSession,
    renameSession,
    generateTitleFromFirstMessage,
    deleteSession,
    ensureHydrated,
    ensurePersistedSession,
    isPersistedSession,
  };
});

function hasHttpStatus(error: unknown, expected: number): boolean {
  return (
    typeof error === "object" &&
    error !== null &&
    "status" in error &&
    (error as { status?: unknown }).status === expected
  );
}

function defaultSession(type: SessionType): ChatSession {
  return {
    id: type === "dialogue" ? DEFAULT_DIALOGUE_SESSION_ID : DEFAULT_QA_SESSION_ID,
    title: type === "dialogue" ? "普通对话" : "Default",
    createdAt: new Date(0).toISOString(),
    type,
  };
}

function uniqueSession(type: SessionType, count: number): ChatSession {
  return {
    id: `session-${crypto.randomUUID()}`,
    title: type === "dialogue" ? `智能对话 ${count}` : `智能问答 ${count}`,
    createdAt: new Date().toISOString(),
    type,
  };
}

function toChatSession(dto: SessionDTO): ChatSession {
  return {
    id: dto.session_id,
    title: dto.title,
    displayTitle: dto.display_title ?? undefined,
    createdAt: dto.created_at,
    updatedAt: dto.updated_at,
    messageRevision: dto.message_revision,
    type: dto.session_type,
    networkBinding: dto.network_binding,
  };
}
