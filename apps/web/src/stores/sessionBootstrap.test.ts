import { createPinia, setActivePinia } from "pinia";
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { beforeEach, describe, expect, it, vi } from "vitest";

const { create, list, listMessages } = vi.hoisted(() => ({
  create: vi.fn(),
  list: vi.fn(),
  listMessages: vi.fn(),
}));

vi.mock("@/api/sessions", () => ({
  sessionsApi: {
    appendMessage: vi.fn(),
    create,
    list,
    listMessages,
    remove: vi.fn(),
    rename: vi.fn(),
  },
}));

vi.mock("@/api/business", () => ({ runBusinessTurn: vi.fn() }));

import { useAuthStore } from "@/stores/auth";
import { useDialogueStore } from "@/stores/dialogue";
import { useSessionsStore } from "@/stores/sessions";

const appShellSource = readFileSync(
  fileURLToPath(new URL("../components/AppShell.vue", import.meta.url)),
  "utf8",
);

const admin = {
  user_id: "user-1",
  username: "admin",
  display_name: "系统管理员",
  email: null,
  department: "信息部",
  primary_department_id: null,
  primary_department: null,
  phone: null,
  position: null,
  timezone: "Asia/Shanghai",
  language: "zh-CN",
  role: "admin" as const,
  status: "ACTIVE" as const,
  is_active: true,
  status_changed_at: null,
  status_changed_by: null,
  must_change_password: false,
  failed_login_count: 0,
  locked_until: null,
  last_login_at: null,
  created_at: null,
  updated_at: null,
};

describe("authenticated session bootstrap", () => {
  beforeEach(() => {
    setActivePinia(createPinia());
    vi.stubGlobal("crypto", {
      randomUUID: vi.fn(() => "00000000-0000-4000-8000-000000000123"),
    });
    create.mockReset();
    create.mockImplementation(async (request) => ({
      ...request,
      created_at: "2026-08-11T00:00:00Z",
    }));
    list.mockReset();
    list.mockResolvedValue([]);
    listMessages.mockReset();
    listMessages.mockResolvedValue([]);
  });

  it("does not request session state before authentication completes", async () => {
    const sessions = useSessionsStore();

    await sessions.ensureHydrated();

    expect(list).not.toHaveBeenCalled();
    expect(listMessages).not.toHaveBeenCalled();
    expect(appShellSource).toContain("auth.isAuthenticated");
  });

  it("creates a user-scoped unique session before reading its empty history", async () => {
    const auth = useAuthStore();
    auth.user = admin;
    const sessions = useSessionsStore();
    const dialogue = useDialogueStore();

    await sessions.ensureHydrated();
    const activeSessionId = sessions.activeDialogueSessionId;
    dialogue.selectSession(activeSessionId);
    await vi.waitFor(() => expect(listMessages).toHaveBeenCalledTimes(1));

    expect(list).toHaveBeenCalledTimes(1);
    expect(activeSessionId).toBe("session-00000000-0000-4000-8000-000000000123");
    expect(sessions.isPersistedSession(activeSessionId)).toBe(true);
    expect(create).toHaveBeenCalledTimes(1);
    expect(listMessages).toHaveBeenCalledWith(activeSessionId, "");
    expect(dialogue.messages).toEqual([]);
  });

  it("never sends shared placeholder IDs to the server", async () => {
    const auth = useAuthStore();
    auth.user = admin;
    const sessions = useSessionsStore();

    const persisted = await sessions.ensurePersistedSession("dialogue-default");

    expect(persisted).toBe(false);
    expect(create).not.toHaveBeenCalled();
    expect(sessions.isPersistedSession("dialogue-default")).toBe(false);
  });
});
