import { describe, expect, it } from "vitest";

import adminApiSource from "@/api/admin.ts?raw";
import publishingApiSource from "@/api/knowledgeBasePublishing.ts?raw";
import source from "./KnowledgeView.vue?raw";

describe("KnowledgeView truthful knowledge-space states", () => {
  it("never injects a management knowledge-base id into the ordinary dialogue", () => {
    expect(source).not.toContain("dialogue.setKnowledgeBase");
  });

  it("renders only knowledge spaces returned by the admin store", () => {
    const knowledgeSpaces =
      source.match(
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

  it("shows Release-backed retrieval state instead of a hardcoded algorithm label", () => {
    expect(source).not.toContain("<strong>Hybrid</strong>");
    expect(source).toContain("loadKnowledgeSpaceSummaries");
    expect(source).toContain("knowledgeBasePublishingApi.readiness");
    expect(source).toContain("knowledgeBasePublishingApi.documents");
    expect(source).toContain("kb.retrievalStatusLabel");
    expect(source).toContain("kb.documentCount");
    for (const label of ["读取中", "已生效", "待发布", "未发布", "状态未知"]) {
      expect(source).toContain(label);
    }
  });
});

describe("KnowledgeView file retrieval switch", () => {
  it("keeps the direct enable control only as a legacy rollback path", () => {
    expect(source).toContain('class="enable-switch"');
    expect(source).toContain('role="switch"');
    expect(source).toContain(':aria-checked="file.enabled"');
    expect(source).toContain('@click="toggleEnabled(file)"');
    expect(source).toContain('v-if="releaseManagementEnabled"');
    expect(source).toContain("当前采用版本发布管理，不能直接启停单个文件");
    expect(source).toContain('v-else\n                      class="enable-switch"');
  });

  it("reuses the switch for a Release-backed candidate change", () => {
    const managedControl =
      source.match(/<template v-if="releaseManagementEnabled">[\s\S]*?<\/template>/)?.[0] ?? "";

    expect(managedControl).toContain('class="enable-switch"');
    expect(managedControl).toContain('role="switch"');
    expect(managedControl).toContain(':aria-checked="file.enabled"');
    expect(managedControl).toContain('@click="toggleEnabled(file)"');
    expect(managedControl).not.toContain('aria-disabled="true"');
    expect(managedControl).toContain("待导入");
    const toggle = source.match(/function toggleEnabled[\s\S]*?^}/m)?.[0] ?? "";
    expect(toggle).toContain("adminApi.setEnabled");
    expect(toggle).toContain("file.kb_id");
    expect(adminApiSource).toContain("kb_id=${encodeURIComponent(kbId)}");
  });

  it("maps the release-pipeline rejection to a safe Chinese explanation", () => {
    expect(source).toContain("KNOWLEDGE_BASE_RELEASE_PIPELINE_UNSUPPORTED_OPERATION");
    expect(source).toContain("当前 API 尚未加载版本化启停能力");
    expect(source).not.toContain("return value.replace(/^\\d+\\s*/, \"\");");
  });

  it("keeps enable and disable text out of the action icon group", () => {
    const actionCell = source.match(/<td class="action-cell"[\s\S]*?<\/td>/)?.[0] ?? "";

    expect(actionCell).not.toContain("toggleEnabled(file)");
    expect(actionCell).not.toContain('{{ file.enabled ? "停" : "启" }}');
  });
});

describe("KnowledgeView chunk preview", () => {
  it("keeps the full file action set available for Release-backed documents", () => {
    const actionCell = source.match(/<td class="action-cell"[\s\S]*?<\/td>/)?.[0] ?? "";
    const selectDisplayedFile =
      source.match(/function selectDisplayedFile[\s\S]*?^}/m)?.[0] ?? "";

    expect(actionCell).toContain('@click="openChunkDialog(file)"');
    expect(actionCell).toContain('@click="download(file)"');
    expect(actionCell).toContain('@click="reprocess(file)"');
    expect(actionCell).toContain('@click="remove(file)"');
    expect(actionCell).not.toContain("file.source !== 'release'");
    expect(actionCell).toContain("发布后可查看切片");
    expect(actionCell).toContain(":disabled=\"file.source === 'release' && file.status !== 'ready'\"");
    expect(selectDisplayedFile).toContain("store.selectFile(file.file_id)");
    expect(selectDisplayedFile).not.toContain('file.source !== "release"');
  });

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
    expect(openChunkDialog).toContain("file.kb_id");
    expect(openChunkDialog).not.toContain("store.selectFile");
    expect(closeChunkDialog).toContain("chunkDialogFileId.value = null");
    expect(closeChunkDialog).toContain("chunkDialogChunks.value = null");
  });

  it("scopes every Release document action to its owning knowledge base", () => {
    expect(source).toContain("adminApi.fileChunks(store.apiKey, file.file_id, file.kb_id)");
    expect(source).toContain("adminApi.downloadFile(store.apiKey, file.file_id, file.kb_id)");
    expect(source).toContain("adminApi.reprocessFile(store.apiKey, file.file_id, file.kb_id)");
    expect(source).toContain("adminApi.deleteFile(store.apiKey, file.file_id, file.kb_id)");
    expect(adminApiSource).toContain("kb_id=${encodeURIComponent(kbId)}");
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

describe("KnowledgeView one-click Release publishing", () => {
  it("shows one bounded publish action instead of exposing internal version ids", () => {
    expect(source).toContain("knowledgeBasePublishingApi.readiness");
    expect(source).toContain("knowledgeBasePublishingApi.publish");
    expect(source).toContain("构建并激活");
    expect(source).toContain("确认画像并发布");
    expect(source).not.toContain("请输入 ContentVersion ID");
    expect(source).not.toContain("请输入 Release ID");
  });

  it("requires explicit human confirmation for the first profile", () => {
    expect(source).toContain('v-model="profileDescription"');
    expect(source).toContain('v-model="profileConfirmed"');
    expect(source).toContain("我已检查并确认以上画像");
    expect(source).toContain("human_confirmed: true");
  });

  it("uses full-width wrapping tag editors for profile classification fields", () => {
    expect(source).toContain("ProfileTagEditor");
    expect(source).toContain('v-model="profileRoutingTerms"');
    expect(source).toContain('v-model="profileBusinessDomains"');
    expect(source).toContain('v-model="profileEntityTypes"');
    expect(source).toContain(':max-items="64"');
    expect(source).toContain(':max-items="32"');
    expect(source).not.toContain("profile-form-grid");
  });

  it("refreshes publish readiness when a pending upload reaches a terminal state", () => {
    const polling = source.match(/async function pollJobUntilDone[\s\S]*?^}/m)?.[0] ?? "";

    expect(polling).toContain("loadPublishReadiness(job.kb_id)");
  });

  it("renders the authoritative Release document catalog instead of an empty legacy list", () => {
    expect(source).toContain("knowledgeBasePublishingApi.documents");
    expect(source).toContain("const displayedFiles = computed");
    expect(source).toContain("documentCatalog.value?.chunk_count");
    expect(source).toContain("chunk_count: item.chunk_count");
    expect(source).toContain("displayedFiles.length");
    expect(source).toContain("displayedFiles.value");
  });

  it("keeps verified legacy files visible until they are imported into the Release catalog", () => {
    expect(source).toContain('publishReadiness.value?.status === "no_content"');
    expect(source).toContain("catalog.document_count === 0");
    expect(source).toContain("return store.files");
    expect(source).toContain('readiness.status === "no_content" ? kb.file_count');
  });

  it("keeps completed Release documents visible in the task center after refresh", () => {
    expect(source).toContain("const fileRows = displayedFiles.value");
    expect(source).toContain("当前处理任务与当前 Release 文件记录");
    expect(source).toContain("暂无处理或发布记录");
  });
});

describe("KnowledgeView temporary legacy import", () => {
  it("previews and imports verified legacy files without auto publishing", () => {
    expect(source).toContain("knowledgeBasePublishingApi.legacyImportPreview");
    expect(source).toContain("knowledgeBasePublishingApi.importLegacyFiles");
    expect(source).toContain("临时：导入");
    expect(source).toContain("不会自动发布或激活");
    expect(source).toContain("preview.plan_hash");
    expect(publishingApiSource).toContain("expected_plan_hash: expectedPlanHash");
  });
});

describe("KnowledgeView governance access control", () => {
  it("shows access control only to a real administrator session", () => {
    expect(source).toContain("KnowledgeBaseAccessControl");
    expect(source).toContain('v-if="auth.isAdmin"');
    expect(source).toContain(':kb-id="selectedKb.kb_id"');
  });
});
