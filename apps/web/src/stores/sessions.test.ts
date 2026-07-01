import { createPinia, setActivePinia } from "pinia";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { useSessionsStore } from "./sessions";

describe("sessions store", () => {
  beforeEach(() => {
    setActivePinia(createPinia());
    vi.stubGlobal("crypto", { randomUUID: () => "00000000-0000-4000-8000-000000000001" });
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
});
