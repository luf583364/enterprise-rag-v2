import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { describe, expect, it } from "vitest";

describe("Unified dialogue entry boundaries", () => {
  it("does not retain the removed legacy single-KB entry", () => {
    const routerSource = readFileSync(
      fileURLToPath(new URL("../router/index.ts", import.meta.url)),
      "utf8",
    );
    expect(routerSource).not.toContain('path: "/qa"');
    expect(routerSource).not.toContain('import ChatView from "@/views/ChatView.vue"');
  });

  it("keeps every visible conversation action on /dialogue", () => {
    const navigationSources = [
      "../components/AppShell.vue",
      "./HomeView.vue",
      "./BusinessView.vue",
      "./KnowledgeView.vue",
    ].map((path) => readFileSync(fileURLToPath(new URL(path, import.meta.url)), "utf8"));

    for (const source of navigationSources) {
      expect(source).not.toContain('"/qa"');
    }
  });

  it("places workspace routing controls in the left session rail", () => {
    const source = readFileSync(
      fileURLToPath(new URL("./DialogueView.vue", import.meta.url)),
      "utf8",
    );

    expect(source).toContain("<template #controls>");
    expect(source).toContain("DialogueWorkspaceSettings");
    expect(source).toContain(':busy="dialogue.isStreaming"');
    expect(source).toContain("sessions.selectSession(sessionId, attachmentUploadBusy.value)");
    expect(source).toContain(':unread-session-ids="dialogue.unreadSessionIds"');
    expect(source).toContain("show-conversation-navigator");
    expect(source).toContain('<Transition name="session-workspace" mode="out-in">');
    expect(source).toContain(':key="sessions.activeDialogueSessionId"');
    expect(source).toContain("transition: opacity 160ms ease");
    expect(source).not.toContain("dialogue-workspace-head");
    expect(source).not.toContain("DHE WORKSPACE");
    expect(source).not.toContain("统一理解与受控执行");
    expect(source).not.toContain("sessions.selectSession(sessionId, dialogue.isStreaming)");
    expect(source).not.toContain("listKnowledgeBases");
    expect(source).not.toContain("dialogue.resourceScopeMode");
    expect(source).not.toContain("dialogue.resourceIds");
    expect(source).not.toContain("update:resource-scope-mode");
    expect(source).not.toContain("update:selected-resource-ids");
    expect(source).not.toContain("route.query.kb_id");
  });

  it("opens the reusable evidence drawer only from a citation click", () => {
    const source = readFileSync(
      fileURLToPath(new URL("./DialogueView.vue", import.meta.url)),
      "utf8",
    );

    expect(source).toContain("ChatEvidencePanel");
    expect(source).toContain('@open-citation-source="openCitationSource"');
    expect(source).toContain("function openCitationSource");
    expect(source).toContain("compact");
    expect(source).toContain(':trace="evidenceTrace"');
    expect(source).toContain('@open-processing="openProcessing"');
    expect(source).toContain("function openProcessing");
    expect(source).not.toContain("AnalysisContextPanel");
  });

});
