import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { describe, expect, it } from "vitest";

describe("Unified dialogue entry boundaries", () => {
  it("redirects the legacy /qa URL to the unified dialogue", () => {
    const routerSource = readFileSync(
      fileURLToPath(new URL("../router/index.ts", import.meta.url)),
      "utf8",
    );
    expect(routerSource).toContain('{ path: "/qa", redirect: "/dialogue" }');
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
