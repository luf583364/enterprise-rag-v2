import { describe, expect, it } from "vitest";

import source from "./KnowledgeView.vue?raw";

describe("KnowledgeView truthful knowledge-space states", () => {
  it("renders only knowledge spaces returned by the admin store", () => {
    const knowledgeSpaces = source.match(
      /const knowledgeSpaces = computed<KnowledgeSpace\[\]>\(\(\) => \{[\s\S]*?^\}\);/m,
    )?.[0] ?? "";

    expect(knowledgeSpaces).toContain("return store.kbs.map");
    expect(source).not.toContain("demoSpaces");
    expect(source).not.toContain('kb_id: "test-database"');
    expect(source).not.toContain('kb_id: "public-knowledge"');
    expect(source).not.toContain("kb.demo");
  });

  it("distinguishes loading, empty, and failed results without substituting examples", () => {
    expect(source).toContain('class="empty-overview"');
    expect(source).toContain('aria-live="polite"');
    expect(source).toContain("正在读取知识库");
    expect(source).toContain("知识库列表加载失败");
    expect(source).toContain("当前还没有知识库");
    expect(source).toContain("不会使用示例空间替代真实结果");
  });
});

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

  it("keeps dialog preview data local so closing it does not leave the side panel open", () => {
    const openChunkDialog = source.match(/async function openChunkDialog[\s\S]*?^}/m)?.[0] ?? "";
    const closeChunkDialog = source.match(/function closeChunkDialog[\s\S]*?^}/m)?.[0] ?? "";

    expect(openChunkDialog).toContain("adminApi.fileChunks");
    expect(openChunkDialog).not.toContain("store.selectFile");
    expect(closeChunkDialog).toContain("chunkDialogFileId.value = null");
    expect(closeChunkDialog).toContain("chunkDialogChunks.value = null");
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

describe("KnowledgeView batch upload", () => {
  it("accepts every selected or dropped file instead of only the first one", () => {
    expect(source).toContain("multiple");
    expect(source).toContain("Array.from(input.files ?? [])");
    expect(source).toContain("Array.from(event.dataTransfer?.files ?? [])");
    expect(source).toContain("startUploadBatch(files)");
  });

  it("uses bounded concurrency and preserves per-file outcomes", () => {
    expect(source).toContain('from "@/utils/boundedBatch"');
    expect(source).toContain("const UPLOAD_CONCURRENCY = 3");
    expect(source).toContain("mapWithConcurrency(items, UPLOAD_CONCURRENCY");
    for (const status of ["queued", "uploading", "submitted", "failed"]) {
      expect(source).toContain(status);
    }
    expect(source).toContain("retryFailedUploads");
  });

  it("renders an accessible upload queue with truthful async wording", () => {
    expect(source).toContain('class="upload-queue"');
    expect(source).toContain('aria-live="polite"');
    expect(source).toContain("已提交处理");
    expect(source).not.toContain("全部处理完成");
  });
});
