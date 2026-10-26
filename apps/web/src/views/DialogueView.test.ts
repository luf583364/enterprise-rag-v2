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

  it("keeps the left session rail free of manual routing controls", () => {
    const source = readFileSync(
      fileURLToPath(new URL("./DialogueView.vue", import.meta.url)),
      "utf8",
    );

    expect(source).not.toContain("<template #controls>");
    expect(source).not.toContain("DialogueWorkspaceSettings");
    expect(source).toContain(':busy="dialogue.inputLocked"');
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

  it("personalizes the empty state from formal capabilities and primary department", () => {
    const source = readFileSync(
      fileURLToPath(new URL("./DialogueView.vue", import.meta.url)),
      "utf8",
    );

    expect(source).toContain("buildDialoguePersonalization");
    expect(source).toContain('auth.hasCapability("business.analytics.execute")');
    expect(source).toContain('auth.hasCapability("knowledge.query.execute")');
    expect(source).toContain("auth.user?.primary_department?.display_name");
    expect(source).toContain(":placeholder=\"hasMessages ? dialogueGuide.placeholder");
    expect(source).not.toContain("支持订单精确查询、销售描述性分析与普通对话");
  });

  it("summarizes the first question into a model-generated session title", () => {
    const source = readFileSync(
      fileURLToPath(new URL("./DialogueView.vue", import.meta.url)),
      "utf8",
    );

    expect(source).toContain("generateTitleFromFirstMessage");
    expect(source).toContain("requestGeneratedTitle");
    expect(source).not.toContain("message.slice(0, 24)");
    expect(source).not.toContain("payload.message.slice(0, 24)");
  });

  it("exposes only the active session's attachments from a contextual drawer", () => {
    const source = readFileSync(
      fileURLToPath(new URL("./DialogueView.vue", import.meta.url)),
      "utf8",
    );
    const railSource = readFileSync(
      fileURLToPath(new URL("../components/SessionRail.vue", import.meta.url)),
      "utf8",
    );

    expect(railSource).toContain('<slot name="actions" />');
    expect(source).not.toContain("<template #actions>");
    expect(source).toContain("<template #toolbar>");
    expect(source).toContain('aria-label="查看本会话附件"');
    expect(source).toContain("SessionAttachmentDrawer");
    expect(source).toContain("listChatAttachments(sessionId");
    expect(source).toContain("sessions.isPersistedSession(sessionId)");
    expect(source).toContain('@remove="removeSessionAttachment"');
    expect(source).toContain("Paperclip");
    expect(source).not.toContain("attachment-count");
    expect(source).not.toContain("attachmentCount");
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

  it("keeps a rejected attachment turn available for an explicit retry", () => {
    const source = readFileSync(
      fileURLToPath(new URL("./DialogueView.vue", import.meta.url)),
      "utf8",
    );

    expect(source).toContain("const submittedAttachments = [...composerAttachments.value]");
    expect(source).toContain("composerAttachments.value = submittedAttachments");
    expect(source).toContain("draft.value = payload.message");
  });

});
