import { createPinia, setActivePinia } from "pinia";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { useSessionsStore } from "./sessions";
import { useAuthStore } from "./auth";
import { sessionsApi } from "@/api/sessions";
import type { IdentityUser } from "@/types/identity";
import type { SessionDTO } from "@/types/sessions";

describe("sessions store", () => {
  beforeEach(() => {
    setActivePinia(createPinia());
    let id = 0;
    vi.stubGlobal("crypto", {
      randomUUID: () => {
        id += 1;
        return `00000000-0000-4000-8000-${String(id).padStart(12, "0")}`;
      },
    });
  });

  afterEach(() => {
    vi.restoreAllMocks();
    vi.unstubAllGlobals();
  });

  function signIn(): void {
    useAuthStore().user = {
      user_id: "welcome-test", username: "preview", display_name: "Preview",
      status: "ACTIVE", role: "viewer", must_change_password: false,
    } as IdentityUser;
  }

  function remoteSession(session_id = "existing-dialogue", session_type: "dialogue" | "qa" = "dialogue"): SessionDTO {
    return { session_id, session_type, title: session_id, message_revision: 2,
      created_at: "2026-10-22T00:00:00Z", updated_at: "2026-10-22T00:00:00Z" };
  }

  it("opens an empty dialogue at login and retains every existing conversation", async () => {
    signIn();
    const history = [remoteSession(), remoteSession("existing-qa", "qa")];
    vi.spyOn(sessionsApi, "list").mockResolvedValue(history);
    const create = vi.spyOn(sessionsApi, "create").mockImplementation(async request => remoteSession(request.session_id));
    const store = useSessionsStore();

    expect(await store.ensureHydrated(true)).toBe(true);
    expect(store.activeDialogueSessionId).not.toBe("existing-dialogue");
    expect(store.sessions.map(session => session.id)).toEqual(expect.arrayContaining(history.map(session => session.session_id)));
    expect(store.activeQaSessionId).toBe("existing-qa");
    expect(store.sessions.find(session => session.id === "existing-dialogue")).toMatchObject({
      updatedAt: history[0].updated_at, messageRevision: history[0].message_revision,
    });
    expect(create).toHaveBeenCalledTimes(1);
    expect(create).toHaveBeenCalledWith(expect.objectContaining({
      session_id: store.activeDialogueSessionId, session_type: "dialogue",
    }), "");
    expect(store.isPersistedSession(store.activeDialogueSessionId)).toBe(true);
    expect(await store.ensureHydrated()).toBe(true);
    expect(create).toHaveBeenCalledTimes(1);
  });

  it("retains the usual history restoration on direct navigation and refresh", async () => {
    signIn();
    vi.spyOn(sessionsApi, "list").mockResolvedValue([remoteSession()]);
    const create = vi.spyOn(sessionsApi, "create");
    const store = useSessionsStore();
    expect(await store.ensureHydrated()).toBe(true);
    expect(store.activeDialogueSessionId).toBe("existing-dialogue");
    expect(create).not.toHaveBeenCalled();
  });

  it("creates only one placeholder for a new account", async () => {
    signIn();
    vi.spyOn(sessionsApi, "list").mockResolvedValue([]);
    const create = vi.spyOn(sessionsApi, "create").mockImplementation(async request => remoteSession(request.session_id));
    const store = useSessionsStore();
    expect(await store.ensureHydrated(true)).toBe(true);
    expect(store.sessionsByType("dialogue")).toHaveLength(1);
    expect(create).toHaveBeenCalledTimes(1);
  });

  it("does not treat a session failure as a successful welcome initialization", async () => {
    signIn();
    vi.spyOn(sessionsApi, "list").mockResolvedValue([remoteSession()]);
    vi.spyOn(sessionsApi, "create").mockRejectedValue(new Error("offline"));
    const store = useSessionsStore();
    expect(await store.ensureHydrated(true)).toBe(false);
    expect(store.hydrationError).toBeTruthy();
    expect(store.isPersistedSession(store.activeDialogueSessionId)).toBe(false);
    expect(store.sessionsByType("dialogue").some(session => session.id === "existing-dialogue")).toBe(true);
  });

  it("guards session switching while a request is locked", () => {
    const store = useSessionsStore();
    const created = store.createSession();

    expect(store.activeSessionId).toBe(created.id);
    expect(store.selectSession("default", true)).toBe(false);
    expect(store.activeSessionId).toBe(created.id);
    expect(store.selectSession("default", false)).toBe(true);
    expect(store.activeSessionId).toBe("default");
  });

  it("renames and deletes sessions inside their own type", async () => {
    const store = useSessionsStore();
    const qa = store.createSession("qa");
    const dialogue = store.createSession("dialogue");

    expect(await store.renameSession(qa.id, "QA renamed")).toBe(true);
    expect(await store.renameSession(dialogue.id, "Dialogue renamed")).toBe(true);
    expect(store.sessionsByType("qa").some((session) => session.title === "QA renamed")).toBe(true);
    expect(store.sessionsByType("dialogue").some((session) => session.title === "Dialogue renamed")).toBe(true);

    const deleted = store.deleteSession(dialogue.id, false);
    expect(deleted).toMatchObject({
      deleted: true,
      sessionId: dialogue.id,
      type: "dialogue",
      deletedWasActive: true,
    });
    expect(store.activeQaSessionId).toBe(qa.id);
    expect(store.sessionsByType("qa").map((session) => session.id)).toContain(qa.id);
    expect(store.sessionsByType("dialogue").map((session) => session.id)).not.toContain(dialogue.id);
  });

  it("falls back to an empty default session when deleting the last session of a type", () => {
    const store = useSessionsStore();

    const deleted = store.deleteSession("default", false);
    expect(deleted).toMatchObject({
      deleted: true,
      sessionId: "default",
      type: "qa",
      nextSessionId: "default",
      deletedWasActive: true,
    });
    expect(store.activeQaSessionId).toBe("default");
    expect(store.sessionsByType("qa")).toHaveLength(1);
    expect(store.sessionsByType("qa")[0].title).toBe("Default");
  });
});
