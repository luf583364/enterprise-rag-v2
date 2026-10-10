import type { ChatSkillShortcutV1 } from "@shared/chatSkillShortcuts";

export async function fetchChatSkillShortcuts(signal: AbortSignal): Promise<ChatSkillShortcutV1[]> {
  const response = await fetch("/api/chat/skills", { credentials: "same-origin", signal, cache: "no-store" });
  const body = await response.json().catch(() => null);
  if (!response.ok) {
    if (response.status === 503 && body?.detail === "feature disabled: FF_V2_CHAT_SKILL_SHORTCUTS_V1") {
      throw new Error("技能快捷入口尚未开放");
    }
    throw new Error(response.status === 401 || response.status === 403
      ? "请重新登录并确认技能访问权限" : "技能列表暂不可用，请重试");
  }
  if (body?.contractVersion !== "chat-skill-shortcuts.v1" || !Array.isArray(body.entries) ||
      body.entries.length > 32 || body.entries.some((item: ChatSkillShortcutV1) => !item ||
        ![item.skillId, item.displayName, item.safeDescription, item.prompt].every(value =>
          typeof value === "string" && value.trim().length > 0 && value.length <= 1000) ||
        typeof item.available !== "boolean" ||
        ![null, "skill_chat_path_unavailable", "knowledge_scope_empty"].includes(item.reasonCode)) ||
      new Set(body.entries.map((item: ChatSkillShortcutV1) => item.skillId)).size !== body.entries.length) {
    throw new Error("技能列表格式不正确，请重试");
  }
  return body.entries;
}
