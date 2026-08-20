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
      "./KnowledgeView.vue",
    ].map((path) => readFileSync(fileURLToPath(new URL(path, import.meta.url)), "utf8"));

    for (const source of navigationSources) {
      expect(source).not.toContain('"/qa"');
    }
  });

  it("keeps the dialogue entry fixed to document Primary", () => {
    const source = readFileSync(
      fileURLToPath(new URL("./DialogueView.vue", import.meta.url)),
      "utf8",
    );

    expect(source).toContain("Document Primary · Governed RAG");
    expect(source).not.toContain("DialogueWorkspaceSettings");
    expect(source).not.toContain("<template #controls>");
    expect(source).toContain(':busy="dialogue.isStreaming"');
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
