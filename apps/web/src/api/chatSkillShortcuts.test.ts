import { afterEach, describe, expect, it, vi } from "vitest";
import { fetchChatSkillShortcuts } from "./chatSkillShortcuts";

const entry = { skillId: "knowledge.answer-policy", displayName: "授权知识问答", safeDescription: "授权范围内回答",
  prompt: "请根据知识库回答：", available: true, reasonCode: null };
afterEach(() => { vi.unstubAllGlobals(); });

describe("chat skill shortcuts", () => {
  it("reads a current-session, uncached projection without credentials in query parameters", async () => {
    const fetch = vi.fn().mockResolvedValue(new Response(JSON.stringify({ contractVersion: "chat-skill-shortcuts.v1", entries: [entry] })));
    vi.stubGlobal("fetch", fetch);
    const signal = new AbortController().signal;
    expect(await fetchChatSkillShortcuts(signal)).toEqual([entry]);
    expect(fetch).toHaveBeenCalledWith("/api/chat/skills", { credentials: "same-origin", signal, cache: "no-store" });
  });
  it.each([
    { contractVersion: "admin-catalog.v1", entries: [entry] },
    { contractVersion: "chat-skill-shortcuts.v1", entries: [entry, entry] },
    { contractVersion: "chat-skill-shortcuts.v1", entries: [{ ...entry, available: "yes" }] },
    { contractVersion: "chat-skill-shortcuts.v1", entries: [{ ...entry, reasonCode: "private_error" }] },
    { contractVersion: "chat-skill-shortcuts.v1", entries: [null] },
  ])("rejects malformed or non-chat metadata without manufacturing a menu", async body => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(new Response(JSON.stringify(body))));
    await expect(fetchChatSkillShortcuts(new AbortController().signal)).rejects.toThrow("格式不正确");
  });
  it("reports the disabled entry explicitly instead of presenting installed packages as callable", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(new Response(JSON.stringify({ detail: "feature disabled: FF_V2_CHAT_SKILL_SHORTCUTS_V1" }), { status: 503 })));
    await expect(fetchChatSkillShortcuts(new AbortController().signal)).rejects.toThrow("尚未开放");
  });
});
