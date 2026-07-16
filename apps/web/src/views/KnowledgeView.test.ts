import { describe, expect, it } from "vitest";

import source from "./KnowledgeView.vue?raw";

describe("KnowledgeView file retrieval switch", () => {
  it("renders the enable control as a switch bound to toggleEnabled", () => {
    expect(source).toContain('class="enable-switch"');
    expect(source).toContain('role="switch"');
    expect(source).toContain(':aria-checked="file.enabled"');
    expect(source).toContain('@click="toggleEnabled(file)"');
  });

  it("keeps enable and disable text out of the action icon group", () => {
    const actionCell = source.match(/<td class="action-cell"[\s\S]*?<\/td>/)?.[0] ?? "";

    expect(actionCell).not.toContain('toggleEnabled(file)');
    expect(actionCell).not.toContain('{{ file.enabled ? "停" : "启" }}');
  });
});

describe("KnowledgeView chunk preview", () => {
  it("opens chunk detail in a dialog from the eye action", () => {
    const actionCell = source.match(/<td class="action-cell"[\s\S]*?<\/td>/)?.[0] ?? "";

    expect(actionCell).toContain('@click="openChunkDialog(file)"');
    expect(actionCell).not.toContain('@click="store.selectFile(file.file_id)"');
    expect(source).toContain('class="chunk-dialog-backdrop"');
    expect(source).toContain('v-if="showChunkDialog"');
  });

  it("keeps the side preview constrained with an internal scroll area", () => {
    expect(source).toContain('class="chunk-card-body"');
    expect(source).toContain(".chunk-card-body");
    expect(source).toContain("overflow-y: auto;");
    expect(source).toContain("max-height: min(640px, calc(100vh - 220px));");
  });
});

describe("KnowledgeView ingestion progress", () => {
  it("uses centralized display status and progress helpers", () => {
    expect(source).toContain('from "@/utils/ingestionProgress"');
    expect(source).toContain("displayStatus(file)");
    expect(source).toContain("displayStage(file)");
    expect(source).toContain("ingestionProgressValue(file)");
  });

  it("animates progress changes in the task center", () => {
    expect(source).toContain("transition: width 0.28s ease;");
  });

  it("refreshes cached task rows from the persisted file after a lifecycle action", () => {
    expect(source).toContain("syncTaskJobsFromFiles");
    expect(source).toContain("status: file.status");
    expect(source).toContain("progress: file.progress");
  });
});
