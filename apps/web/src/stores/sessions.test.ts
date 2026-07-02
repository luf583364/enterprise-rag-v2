import { createPinia, setActivePinia } from "pinia";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { useSessionsStore } from "./sessions";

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

  it("guards session switching while a request is locked", () => {
    const store = useSessionsStore();
    const created = store.createSession();

    expect(store.activeSessionId).toBe(created.id);
    expect(store.selectSession("default", true)).toBe(false);
    expect(store.activeSessionId).toBe(created.id);
    expect(store.selectSession("default", false)).toBe(true);
    expect(store.activeSessionId).toBe("default");
  });

  it("renames and deletes sessions inside their own type", () => {
    const store = useSessionsStore();
    const qa = store.createSession("qa");
    const dialogue = store.createSession("dialogue");

    expect(store.renameSession(qa.id, "QA renamed")).toBe(true);
    expect(store.renameSession(dialogue.id, "Dialogue renamed")).toBe(true);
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
