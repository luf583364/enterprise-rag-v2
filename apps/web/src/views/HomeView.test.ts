import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { describe, expect, it } from "vitest";

const source = readFileSync(fileURLToPath(new URL("./HomeView.vue", import.meta.url)), "utf-8");
const shellSource = readFileSync(
  fileURLToPath(new URL("../components/AppShell.vue", import.meta.url)),
  "utf-8",
);

describe("HomeView visual workspace", () => {
  it("personalizes a compact workspace from server-authorized capabilities", () => {
    expect(shellSource).toContain('class="workspace-atmosphere" aria-hidden="true"');
    expect(shellSource).toContain('class="workspace-grid"');
    expect(shellSource).toContain("workspace-orbit-a");
    expect(source).toContain("const exampleQuestions");
    expect(source).toContain("buildDialoguePersonalization");
    expect(source).toContain("dialogueGuide.subtitle");
    expect(source).toContain(":placeholder=\"dialogueGuide.placeholder\"");
    expect(source).toContain('class="home-topbar"');
    expect(source).toContain('class="home-context"');
    expect(source).toContain('class="runtime-status"');
    expect(source).toContain('auth.hasCapability("knowledge.query.execute")');
    expect(source).toContain('auth.hasCapability("business.analytics.execute")');
    expect(source).toContain('auth.hasCapability("system.runtime.read")');
    expect(source).toContain("listAccessibleKnowledgeBases");
    expect(source).toContain("accessibleKnowledgeCatalogVisibility");
    expect(source).toContain("accessibleKnowledgeTitle");
    expect(source).toContain("catalog_visibility");
    expect(source).toContain('v-if="canViewRuntime"');
    expect(source).toContain('v-if="canUseKnowledge"');
    expect(source).toContain("已授权知识库");
    expect(source).toContain('title: "文件解读"');
    expect(source).toContain("上传图片、PDF、Word 或 Excel 文档并提炼内容");
    expect(source).toContain('class="feature-grid"');
    expect(source).toContain('v-for="card in featureCards"');
    expect(source).toContain("repeat(auto-fit, minmax(min(100%, 240px), 1fr))");
    expect(source).not.toContain("fallbackKpis");
    expect(source).not.toContain("systemItems");
    expect(shellSource).toContain("mask-image");
  });

  it("uses a wide responsive module grid without changing module semantics", () => {
    expect(source).toContain("max-width: var(--workspace-wide, 1680px)");
    expect(source).toContain("grid-template-columns: repeat(12, minmax(0, 1fr))");
    expect(source.match(/grid-column: span 6/g)).toHaveLength(2);
    expect(source).toContain("@media (max-width: 1180px)");
    expect(source).toContain("align-items: stretch");
  });
});
