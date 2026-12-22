import { describe, expect, it } from "vitest";

import adminApiSource from "@/api/admin.ts?raw";
import publishingApiSource from "@/api/knowledgeBasePublishing.ts?raw";
import source from "./KnowledgeView.vue?raw";

describe("KnowledgeView truthful knowledge-space states", () => {
  it("preserves the card overview and its existing detail transition without a library rail", () => {
    const overview =
      source
        .split('<template v-else-if="canManageKnowledge && !selectedKb">')[1]
        ?.split('<template v-else-if="canManageKnowledge && selectedKb">')[0] ?? "";
    expect(overview).toContain("<h1>知识空间</h1>");
    expect(overview).toContain('class="space-grid"');
    expect(overview).toContain('v-for="kb in knowledgeSpaces"');
    expect(overview).toContain('@click="openSpace(kb)"');
    expect(overview).toContain('@keydown.enter.self.prevent="openSpace(kb)"');
    expect(overview).toContain('@keydown.space.self.prevent="openSpace(kb)"');
    expect(overview).toContain("kb.visibility");
    expect(overview).toContain("kb.description");
    expect(overview).toContain("kb.documentCount");
    expect(overview).toContain("kb.retrievalStatusLabel");
    expect(overview).toContain("kb.createdAt");
    expect(overview).toContain('class="create-space-card"');
    expect(overview).not.toContain("<table");
    expect(overview).not.toContain("<aside");
    expect(source).toContain("await openKb(kb.kb_id)");
    expect(source).toContain("store.selectedKbId = null");
  });

  it("uses shared theme roles for cards while retaining responsive and focus states", () => {
    expect(source).toContain("--kb-green: var(--c-brand)");
    expect(source).toContain("--kb-surface: var(--c-surface-soft)");
    expect(source).toContain("font-family: var(--font-display, var(--font-sans))");
    expect(source).toContain("grid-template-columns: repeat(5, minmax(0, 1fr))");
    expect(source).toContain("grid-template-columns: repeat(4, minmax(0, 1fr))");
    expect(source).toContain("grid-template-columns: repeat(3, minmax(0, 1fr))");
    expect(source).toContain("outline: var(--focus-outline)");
    expect(source).not.toContain("--kb-green: #10735c");
    expect(source).not.toContain("translateY(-8px)");
  });

  it("shows the approved published profile description when it is available", () => {
    const knowledgeSpaces =
      source.match(
        /const knowledgeSpaces = computed<KnowledgeSpace\[\]>\(\(\) => \{[\s\S]*?^\}\);/m,
      )?.[0] ?? "";

    expect(source).toContain("loadManagedKnowledgeProfiles");
    expect(knowledgeSpaces).toContain("publishedKnowledgeProfiles.value[kb.kb_id]");
    expect(knowledgeSpaces).toContain("profile?.description.trim()");
    expect(source).toContain('class="space-description"');
    expect(source).toContain("-webkit-line-clamp: 2;");
  });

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

  it("uses a separate grant-backed read view without calling management APIs", () => {
    expect(source).toContain('auth.hasCapability("knowledge.kb.manage")');
    expect(source).toContain('auth.hasCapability("knowledge.kb.read")');
    expect(source).toContain('auth.hasCapability("knowledge.query.execute")');
    expect(source).toContain("listAccessibleKnowledgeBases");
    expect(source).toContain('v-if="readOnlyMode"');
    expect(source).toContain("可访问知识库");
    expect(source).toContain("当前没有可访问的知识库");
    expect(source).toContain("当前没有可访问的知识库");

    const mounted = source.match(/onMounted\(\(\) => \{[\s\S]*?^\}\);/m)?.[0] ?? "";
    expect(mounted).toContain("if (canManageKnowledge.value)");
    expect(mounted).toContain("loadReadableKnowledgeBases");
    expect(mounted).not.toContain("store.loadKbs");
  });

  it("keeps automatic server-side knowledge routing authoritative", () => {
    expect(source).toContain("@click=\"openReadableDialogue\"");
    expect(source).toContain('router.push("/dialogue")');
    expect(source).not.toContain("router.push(`/dialogue?kb_id=");
  });

  it("distinguishes loading, empty, and failed results without substituting examples", () => {
    expect(source).toContain('class="empty-overview"');
    expect(source).toContain('aria-live="polite"');
    expect(source).toContain("正在读取知识库");
    expect(source).toContain("知识库列表加载失败");
    expect(source).toContain("当前还没有知识库");
    expect(source).not.toContain("示例空间");
  });

  it("shows Release-backed retrieval state instead of a hardcoded algorithm label", () => {
    expect(source).not.toContain("<strong>Hybrid</strong>");
    expect(source).toContain("loadKnowledgeSpaceSummaries");
    expect(source).toContain("knowledgeBasePublishingApi.readiness");
    expect(source).toContain("knowledgeBasePublishingApi.documents");
    expect(source).toContain("kb.retrievalStatusLabel");
    expect(source).toContain("kb.documentCount");
    for (const label of ["读取中", "已发布", "已发布 · 待更新", "待发布", "未发布", "状态未知"]) {
      expect(source).toContain(label);
    }
    expect(source).toContain("knowledgePublicationState(readiness, catalog)");
    expect(source).toContain("releaseDocumentState(file)");
    expect(source).toContain("catalog.duplicate_content_groups");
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
    expect(source).not.toContain('return value.replace(/^\\d+\\s*/, "");');
  });

  it("explains legacy baseline and reprocess failures with actionable text", () => {
    expect(source).toContain('code === "KNOWLEDGE_BASE_BASELINE_REQUIRED"');
    expect(source).toContain("请先重新处理失败文件；全部解析成功后再导入并发布");
    expect(source).toContain('code === "reprocess_failed"');
    expect(source).toContain("请在文件处理记录查看失败原因");
    expect(source).toContain("function parseAdminErrorDetail");
  });

  it("keeps enable and disable text out of the action icon group", () => {
    const actionCell = source.match(/<td class="action-cell"[\s\S]*?<\/td>/)?.[0] ?? "";

    expect(actionCell).not.toContain("toggleEnabled(file)");
    expect(actionCell).not.toContain('{{ file.enabled ? "停" : "启" }}');
  });
});

describe("KnowledgeView chunk preview", () => {
  it("labels candidate uploads separately from published chunk counts", () => {
    expect(source).toContain('documentCatalog ? "已发布切片" : "切片"');
    expect(source).toContain("原文件已保存");
    expect(source).toContain('file.enabled ? "发布时构建索引" : "候选已停用"');
  });

  it("keeps the full file action set available for Release-backed documents", () => {
    const actionCell = source.match(/<td class="action-cell"[\s\S]*?<\/td>/)?.[0] ?? "";
    const selectDisplayedFile = source.match(/function selectDisplayedFile[\s\S]*?^}/m)?.[0] ?? "";

    expect(actionCell).toContain('@click="openChunkDialog(file)"');
    expect(actionCell).toContain('@click="download(file)"');
    expect(actionCell).toContain('@click="reprocess(file)"');
    expect(actionCell).toContain('@click="remove(file)"');
    expect(actionCell).not.toContain("file.source !== 'release'");
    expect(actionCell).toContain("预览待发布切片");
    expect(actionCell).not.toContain(
      ":disabled=\"file.source === 'release' && file.status !== 'ready'\"",
    );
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
    expect(closeChunkDialog).toContain("chunkDialogFile.value = null");
    expect(closeChunkDialog).toContain("chunkDialogChunks.value = null");
  });

  it("scopes every Release document action to its owning knowledge base", () => {
    expect(source).toContain("adminApi.fileChunks(store.apiKey, file.file_id, file.kb_id, revision)");
    expect(adminApiSource).toContain("candidate_revision_id=${encodeURIComponent(candidateRevisionId)}");
    expect(source).toContain("adminApi.downloadFile(store.apiKey, file.file_id, file.kb_id)");
    expect(source).toContain("adminApi.reprocessFile(store.apiKey, file.file_id, file.kb_id)");
    expect(source).toContain("adminApi.deleteFile(store.apiKey, file.file_id, file.kb_id)");
    expect(source).not.toContain("删除后整库将暂停自动检索");
    expect(source).toContain("adminApi.archiveFile(store.apiKey, file.kb_id, file.file_id)");
    expect(source).toContain("adminApi.restoreFile(store.apiKey, kb, file)");
    expect(source).toContain("adminApi.purgeFile(store.apiKey, kb, file, name)");
    expect(source).toContain("name !== file.display_name");
    expect(source).toContain('file.purging ? "继续清理"');
    expect(source).toContain("提交成功后立即停止检索");
    expect(source).toContain("!catalog.content_version_id && catalog.document_count === 0");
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

  it("queues rejected files locally and submits only validated files", () => {
    expect(source).toContain('from "@/utils/uploadFileValidation"');
    expect(source).toContain("const error = validateUploadFile(file)");
    expect(source).toContain('status: error ? "failed" : "queued"');
    expect(source).toContain('items.filter((item) => item.status === "queued")');
    expect(source).toContain('item.status === "failed" && validateUploadFile(item.file) === null');
    expect(source).toContain('v-if="retryableUploadItems.length && !uploading"');
    expect(source).toContain(':accept="UPLOAD_FILE_ACCEPT"');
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
    expect(source).toContain("首次发布");
    expect(source).toContain("发布更新");
    expect(source).not.toContain("请输入 ContentVersion ID");
    expect(source).not.toContain("请输入 Release ID");
  });

  it("requires explicit human confirmation for the first profile", () => {
    expect(source).toContain('v-model="profileDescription"');
    expect(source).toContain('v-model="profileConfirmed"');
    expect(source).toContain("我已检查并确认以上画像");
    expect(source).toContain("human_confirmed: true");
  });

  it("auto-loads an editable profile draft but never auto-confirms it", () => {
    expect(source).toContain("knowledgeBasePublishingApi.profileSuggestion");
    expect(source).toContain("void loadProfileSuggestion(kbId)");
    expect(source).toContain("profileConfirmed.value = false");
    expect(source).toContain("自动画像草稿暂时不可用，你仍可手动填写并发布");
    expect(source).toContain("疑似偏离主主题");
    expect(source).toContain("重新生成");
    expect(source).not.toContain("profileConfirmed.value = true");
  });

  it("binds the reviewed profile and publish request to the exact candidate manifest", () => {
    expect(source).toContain(
      "suggestion.content_version_id !== readiness.candidate_content_version_id",
    );
    expect(source).toContain(
      "suggestion.content_manifest_hash !== readiness.candidate_content_manifest_hash",
    );
    expect(source).toContain("expected_content_version_id: readiness.candidate_content_version_id");
    expect(source).toContain(
      "expected_content_manifest_hash: readiness.candidate_content_manifest_hash",
    );
    expect(source).toContain("model_access_snapshot_id: embeddingSelection.model_access_snapshot_id");
    expect(source).toContain("network_mode: embeddingSelection.network_mode");
  });

  it("uses the active immutable model release without guessing an ambiguous network mode", () => {
    expect(source).toContain("modelAccessApi.state()");
    expect(source).toContain("modelAccessApi.release(activeReleaseId)");
    expect(source).toContain('binding.purpose_id === "embedding"');
    expect(source).toContain("publishEmbeddingOptions.value.length === 1");
    expect(source).toContain(':model-value="publishEmbeddingNetworkMode"');
    expect(source).toContain('@update:model-value="selectPublishEmbeddingNetworkMode"');
    expect(source).toContain("publishEmbeddingOptions.value.find((item) => item.network_mode === value)");
    expect(source).toContain("当前活动模型版本没有可用的 Embedding 配置");
    expect(source).toContain("!publishEmbeddingSelection");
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

  it("shows only concrete files and keeps resolvable non-success history", () => {
    const taskRows =
      source.match(/const taskRows = computed<TaskRow\[\]>\([\s\S]*?^\}\);/m)?.[0] ?? "";

    expect(taskRows).toContain("jobsForKnowledgeBase(activeJobs.value, store.selectedKbId)");
    expect(taskRows).toContain("persistedChangeJobs.value");
    expect(taskRows).toContain("displayedFiles.value");
    expect(taskRows).toContain("liveJobIds.has(job.change_job_id)");
    expect(taskRows).toContain("job.target_document_id");
    expect(taskRows).toContain('job.status !== "succeeded"');
    expect(taskRows).toContain("releaseFilesById.has(job.target_document_id)");
    expect(taskRows).not.toContain("changeJobTitle(job)");
    expect(taskRows).toContain("liveFileIds.has(file.file_id)");
    expect(taskRows).toContain("return [...liveRows, ...historyRows, ...releaseRows]");
    expect(source).toContain("knowledgeBasePublishingApi.changeJobs");
    expect(source).toContain("历史处理记录读取失败，请稍后刷新");
    expect(source).toContain("仅显示可关联到具体文件的处理记录");
    expect(source).toContain("<th>文件</th>");
    expect(source).not.toContain("<th>文件 / 任务</th>");
    expect(publishingApiSource).toContain("/jobs?kb_id=");
  });

  it("centers task metadata headers and cells while keeping file identity left aligned", () => {
    expect(source).toContain(".task-table th:not(:first-child)");
    expect(source).toContain(".task-table td:not(:first-child)");
    expect(source).toContain(".task-table .progress-cell");
    expect(source).toContain("justify-content: center;");
  });
});

describe("KnowledgeView temporary legacy import", () => {
  it("previews and imports verified legacy files without auto publishing", () => {
    expect(source).toContain("knowledgeBasePublishingApi.legacyImportPreview");
    expect(source).toContain("knowledgeBasePublishingApi.importLegacyFiles");
    expect(source).toContain('个历史文件`');
    expect(source).toContain("不会自动发布或激活");
    expect(source).toContain("preview.plan_hash");
    expect(publishingApiSource).toContain("expected_plan_hash: expectedPlanHash");
  });
});

describe("KnowledgeView governance access control", () => {
  it("keeps archived files on a separate, paginated management tab", () => {
    const nav = source.slice(source.indexOf('<nav class="detail-nav"'), source.indexOf('aria-label="文件统计"'));
    expect(nav).toContain(`@click="detailPanel = 'archive'"`);
    expect(source).not.toContain("showFileArchive");
    const files = source.slice(source.indexOf('class="workbench-grid"'), source.indexOf("<KnowledgeBaseAccessControl"));
    expect(files).not.toContain("archivedFiles");
    expect(source).toContain(`v-if="detailPanel === 'archive'"`);
    expect(source).toContain('aria-label="文件归档分页"');
    expect(source).toContain("rows.slice(0, KNOWLEDGE_TABLE_PAGE_SIZE)");
  });

  it("separates routine file work, grants and history and keeps failed uploads visible", () => {
    for (const panel of ["files", "access", "history"]) {
      expect(source).toContain(`@click="detailPanel = '${panel}'"`);
      expect(source).toContain(`v-show="detailPanel === '${panel}'"`);
    }
    expect(source).toContain('v-if="uploading || uploadStats.failed"');
    expect(source).toContain('@click="retryFailedUploads"');
    expect(source).not.toContain("shortId(file.file_id)");
  });

  it("shows access control only to a session with grant-read capability", () => {
    expect(source).toContain("KnowledgeBaseAccessControl");
    expect(source).toContain("v-if=\"auth.hasCapability('authorization.grant.read')\"");
    expect(source).toContain(':kb-id="selectedKb.kb_id"');
  });
});
