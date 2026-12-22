import { createPinia, setActivePinia } from "pinia";
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { beforeEach, describe, expect, it, vi } from "vitest";

const { create, list, listMessages, rename, generateTitle } = vi.hoisted(() => ({
  create: vi.fn(),
  list: vi.fn(),
  listMessages: vi.fn(),
  rename: vi.fn(),
  generateTitle: vi.fn(),
}));

vi.mock("@/api/sessions", async (importOriginal) => ({
  ...await importOriginal<typeof import("@/api/sessions")>(),
  sessionsApi: {
    pendingTask: vi.fn().mockResolvedValue({ schema_version: "pending-task-view.v1", enabled: false, status: "none", task: null }),
    appendMessage: vi.fn(),
    create,
    list,
    listMessages,
    remove: vi.fn(),
    rename,
    generateTitle,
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
    rename.mockReset();
    rename.mockImplementation(async (sessionId, input) => ({ session_id: sessionId, title: input.title }));
    generateTitle.mockReset();
    generateTitle.mockResolvedValue({ title: "考勤文件要点", source: "model" });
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

  it("surfaces a failed history bootstrap and allows it to be retried", async () => {
    const auth = useAuthStore();
    auth.user = admin;
    list.mockRejectedValueOnce(new Error("service unavailable"));
    const sessions = useSessionsStore();

    await expect(sessions.ensureHydrated()).resolves.toBe(false);
    expect(sessions.hydrationError).toBe("历史会话暂时无法加载，请检查服务后重试。");

    list.mockResolvedValueOnce([]);
    await expect(sessions.ensureHydrated()).resolves.toBe(true);
    expect(sessions.hydrationError).toBeNull();
  });

  it("does not hide a failed message-history request behind an empty conversation", async () => {
    const auth = useAuthStore();
    auth.user = admin;
    const sessions = useSessionsStore();
    const dialogue = useDialogueStore();
    await sessions.ensureHydrated();
    const activeSessionId = sessions.activeDialogueSessionId;
    listMessages.mockRejectedValueOnce(new Error("service unavailable"));

    dialogue.selectSession(activeSessionId);
    await vi.waitFor(() => expect(dialogue.historyLoadError).not.toBeNull());
    expect(dialogue.historyLoadError).toBe("该会话历史暂时无法加载，请检查服务后重试。");

    listMessages.mockResolvedValueOnce([]);
    await dialogue.retryHistoryLoad();
    expect(dialogue.historyLoadError).toBeNull();
  });

  it.each(["", "智能对话 2"])("persists a concise model title from initial title %s without copying the first question", async (title) => {
    const auth = useAuthStore();
    auth.user = admin;
    const sessions = useSessionsStore();
    const created = sessions.createSession("dialogue");
    await vi.waitFor(() => expect(sessions.isPersistedSession(created.id)).toBe(true));
    created.title = title;

    const applied = await sessions.generateTitleFromFirstMessage(
      created.id,
      "请分析考勤4.png，并按文件概述、核心内容和重要结论输出",
      created.title,
    );

    expect(applied).toBe(true);
    expect(created.title).toBe("考勤文件要点");
    expect(generateTitle).toHaveBeenCalledWith(
      created.id,
      "请分析考勤4.png，并按文件概述、核心内容和重要结论输出", title,
      "",
    );
    expect(rename).not.toHaveBeenCalled();

    list.mockResolvedValueOnce([{
      session_id: created.id, session_type: "dialogue", title: "考勤文件要点",
      created_at: created.createdAt, updated_at: created.createdAt,
    }]);
    const reloadedPinia = createPinia();
    useAuthStore(reloadedPinia).user = admin;
    const reloaded = useSessionsStore(reloadedPinia);
    await reloaded.ensureHydrated();
    expect(reloaded.activeSessionFor("dialogue").title).toBe("考勤文件要点");
  });

  it("waits for session creation and keeps the old title until a rename succeeds", async () => {
    useAuthStore().user = admin;
    const sessions = useSessionsStore();
    const created = sessions.createSession("dialogue");
    const original = created.title;
    rename.mockRejectedValueOnce(new Error("save failed"));

    const pending = sessions.renameSession(created.id, "新名称");
    expect(rename).not.toHaveBeenCalled();
    expect(await pending).toBe(false);
    expect(rename).toHaveBeenCalledTimes(1);
    expect(created.title).toBe(original);
    expect(await sessions.renameSession(created.id, "  新名称  ")).toBe(true);
    expect(created.title).toBe("新名称");
  });

  it("does not overwrite a manual rename while the model title is pending", async () => {
    const auth = useAuthStore();
    auth.user = admin;
    const sessions = useSessionsStore();
    const created = sessions.createSession("dialogue");
    await vi.waitFor(() => expect(sessions.isPersistedSession(created.id)).toBe(true));
    let resolveSuggestion!: (value: { title: string; source: "model" }) => void;
    generateTitle.mockReturnValueOnce(
      new Promise((resolve) => {
        resolveSuggestion = resolve;
      }),
    );
    const generated = sessions.generateTitleFromFirstMessage(
      created.id,
      "请总结人事制度",
      created.title,
    );
    await vi.waitFor(() => expect(generateTitle).toHaveBeenCalled());

    expect(await sessions.renameSession(created.id, "我手动设置的标题")).toBe(true);
    resolveSuggestion({ title: "人事制度总结", source: "model" });

    expect(await generated).toBe(false);
    expect(created.title).toBe("我手动设置的标题");
  });
});
