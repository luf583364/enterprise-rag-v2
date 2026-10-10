/** Prompt shortcuts only: choosing an entry does not pin or authorize execution. */
export interface ChatSkillShortcutV1 {
  skillId: string;
  displayName: string;
  safeDescription: string;
  prompt: string;
  available: boolean;
  reasonCode: "skill_chat_path_unavailable" | "knowledge_scope_empty" | null;
}

export interface ChatSkillShortcutsV1 {
  contractVersion: "chat-skill-shortcuts.v1";
  entries: ChatSkillShortcutV1[];
}
