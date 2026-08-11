<script setup lang="ts">
import { computed, onMounted, ref, watch } from "vue";
import { useRouter } from "vue-router";
import {
  ArrowLeft,
  BookOpen,
  ChevronLeft,
  ChevronRight,
  Download,
  Eye,
  FileText,
  MessageCircle,
  Plus,
  RefreshCw,
  RotateCw,
  Trash2,
  Upload,
} from "@lucide/vue";

import { adminApi } from "@/api/admin";
import { useAdminStore } from "@/stores/admin";
import { useAuthStore } from "@/stores/auth";
import { useDialogueStore } from "@/stores/dialogue";
import type { AdminFile, AdminKb, FileChunksResponse, IngestionJob } from "@/types/admin";
import { formatAdminFileUploadTime, formatAdminKbCreatedTime } from "@/utils/adminFileFormat";
import { mapWithConcurrency } from "@/utils/boundedBatch";
import {
  KNOWLEDGE_TABLE_PAGE_SIZE,
  clampPage,
  itemsForKnowledgeBase,
  jobsForKnowledgeBase,
  pageCount,
  pageItems,
} from "@/utils/knowledgeViewState";
import {
  ingestionDisplayStage,
  ingestionDisplayStatus,
  ingestionProgressValue,
  ingestionStageLabel,
  ingestionStatusClass,
  ingestionStatusLabel,
  isTerminalIngestionStatus,
} from "@/utils/ingestionProgress";

type FileWithOptionalMeta = AdminFile & {
  size?: number;
  file_size?: number;
};

interface TaskRow {
  id: string;
  fileId: string;
  fileName: string;
  stage: string;
  status: string;
  progress: number;
  error: string | null;
}

type UploadQueueStatus = "queued" | "uploading" | "submitted" | "failed";

interface UploadQueueItem {
  id: string;
  kbId: string;
  file: File;
  company: string;
  status: UploadQueueStatus;
  jobId: string | null;
  error: string | null;
}

interface KnowledgeSpace extends AdminKb {
  description: string;
  visibility: "个人" | "公共";
  createdAt: string;
}

const auth = useAuthStore();
const dialogue = useDialogueStore();
const store = useAdminStore();
const router = useRouter();

const newKbId = ref("");
const newKbName = ref("");
const docCompany = ref("");
const uploadInputRef = ref<HTMLInputElement | null>(null);
const dragging = ref(false);
const uploadItems = ref<UploadQueueItem[]>([]);
const showCreateDialog = ref(false);
const showChunkDialog = ref(false);
const chunkDialogFileId = ref<string | null>(null);
const chunkDialogChunks = ref<FileChunksResponse | null>(null);
const chunkDialogLoading = ref(false);
const chunkDialogError = ref<string | null>(null);
const activeJobs = ref<IngestionJob[]>([]);
const filePage = ref(1);
const taskPage = ref(1);
const UPLOAD_CONCURRENCY = 3;
let uploadSequence = 0;

const selectedKb = computed(
  () => store.kbs.find((kb) => kb.kb_id === store.selectedKbId) ?? null,
);
const selectedFile = computed(() => store.selectedFile);
const chunkDialogFile = computed(
  () => store.files.find((file) => file.file_id === chunkDialogFileId.value) ?? selectedFile.value,
);
const qualityRows = computed(() => Object.entries(store.fileChunks?.quality_stats ?? {}));
const chunkDialogQualityRows = computed(() => Object.entries(chunkDialogChunks.value?.quality_stats ?? {}));
const displayError = computed(() => formatAdminError(store.error));
const uploadQueue = computed(() =>
  itemsForKnowledgeBase(uploadItems.value, store.selectedKbId),
);
const uploading = computed(() =>
  uploadQueue.value.some((item) => item.status === "queued" || item.status === "uploading"),
);
const uploadStats = computed(() => ({
  total: uploadQueue.value.length,
  queued: uploadQueue.value.filter((item) => item.status === "queued").length,
  uploading: uploadQueue.value.filter((item) => item.status === "uploading").length,
  submitted: uploadQueue.value.filter((item) => item.status === "submitted").length,
  failed: uploadQueue.value.filter((item) => item.status === "failed").length,
}));
const uploadSummary = computed(() => {
  const stats = uploadStats.value;
  if (!stats.total) return "";
  if (uploading.value) {
    return `已提交 ${stats.submitted} / ${stats.total}，上传中 ${stats.uploading}，等待 ${stats.queued}`;
  }
  return `共 ${stats.total} 个，已提交处理 ${stats.submitted} 个，失败 ${stats.failed} 个`;
});

const knowledgeSpaces = computed<KnowledgeSpace[]>(() => {
  return store.kbs.map((kb) => ({
    ...kb,
    description: `${kb.kb_id} 下的企业文档、切片和检索证据统一维护。`,
    visibility: "个人",
    createdAt: formatAdminKbCreatedTime(kb),
  }));
});

const readyFiles = computed(
  () => store.files.filter((file) => displayStatus(file) === "ready").length,
);
const taskRows = computed<TaskRow[]>(() => {
  const jobs = jobsForKnowledgeBase(activeJobs.value, store.selectedKbId).map((job) => ({
    id: job.job_id,
    fileId: job.file_id,
    fileName: job.file_name,
    stage: displayStage(job),
    status: displayStatus(job),
    progress: progressFromJob(job),
    error: job.error,
  }));
  const jobFileIds = new Set(jobs.map((job) => job.fileId));
  const fileRows = store.files
    .filter((file) => !jobFileIds.has(file.file_id))
    .map((file) => ({
      id: `file-${file.file_id}`,
      fileId: file.file_id,
      fileName: file.filename,
      stage: displayStage(file),
      status: displayStatus(file),
      progress: progressValue(file),
      error: file.error,
    }));
  return [...jobs, ...fileRows];
});
const filePageCount = computed(() => pageCount(store.files.length));
const taskPageCount = computed(() => pageCount(taskRows.value.length));
const pagedFiles = computed(() => pageItems(store.files, filePage.value));
const pagedTaskRows = computed(() => pageItems(taskRows.value, taskPage.value));

watch(
  () => store.selectedKbId,
  () => {
    filePage.value = 1;
    taskPage.value = 1;
  },
);
watch(
  () => store.files.length,
  (total) => {
    filePage.value = clampPage(filePage.value, total);
  },
);
watch(
  () => taskRows.value.length,
  (total) => {
    taskPage.value = clampPage(taskPage.value, total);
  },
);

onMounted(() => {
  if (auth.hasUsableApiKey) void refreshAll();
});

async function refreshAll(): Promise<void> {
  await store.loadKbs();
  if (store.selectedKbId && store.kbs.some((kb) => kb.kb_id === store.selectedKbId)) {
    await store.selectKb(store.selectedKbId);
  }
}

async function createKb(): Promise<void> {
  const kbId = newKbId.value.trim();
  if (!kbId) return;
  try {
    await adminApi.createKb(store.apiKey, { kb_id: kbId, name: newKbName.value.trim() || kbId });
    newKbId.value = "";
    newKbName.value = "";
    showCreateDialog.value = false;
    await refreshAll();
    await openKb(kbId);
  } catch (caught) {
    store.error = caught instanceof Error ? caught.message : String(caught);
  }
}

function openCreateDialog(): void {
  newKbId.value = "";
  newKbName.value = "";
  showCreateDialog.value = true;
}

function closeCreateDialog(): void {
  showCreateDialog.value = false;
}

async function openKb(kbId: string): Promise<void> {
  await store.selectKb(kbId);
}

async function openSpace(kb: KnowledgeSpace): Promise<void> {
  await openKb(kb.kb_id);
}

function backToOverview(): void {
  store.selectedKbId = null;
  store.selectedFileId = null;
  store.files = [];
  store.fileChunks = null;
}

async function removeKb(kb: AdminKb): Promise<void> {
  if (!window.confirm(`确认删除知识库？\n${kb.name || kb.kb_id} (${kb.kb_id})`)) return;
  try {
    await adminApi.deleteKb(store.apiKey, kb.kb_id);
    if (store.selectedKbId === kb.kb_id) backToOverview();
    await refreshAll();
  } catch (caught) {
    store.error = caught instanceof Error ? caught.message : String(caught);
  }
}

function bindSelectedKbToDialogue(): void {
  if (!selectedKb.value) return;
  dialogue.setKnowledgeBase(selectedKb.value.kb_id);
  void router.push("/dialogue");
}

function openUploadPicker(): void {
  if (!store.selectedKbId || uploading.value) return;
  uploadInputRef.value?.click();
}

function onFileSelected(event: Event): void {
  const input = event.target as HTMLInputElement;
  const files = Array.from(input.files ?? []);
  if (files.length) void startUploadBatch(files);
  input.value = "";
}

function onDrop(event: DragEvent): void {
  dragging.value = false;
  if (uploading.value) return;
  const files = Array.from(event.dataTransfer?.files ?? []);
  if (files.length) void startUploadBatch(files);
}

function onDragOver(): void {
  if (!uploading.value) dragging.value = true;
}

async function startUploadBatch(files: File[]): Promise<void> {
  if (!store.selectedKbId) {
    store.error = "请先选择知识库。";
    return;
  }
  const company = docCompany.value.trim();
  const kbId = store.selectedKbId;
  const items = files.map<UploadQueueItem>((file) => ({
    id: `upload-${Date.now()}-${uploadSequence += 1}`,
    kbId,
    file,
    company,
    status: "queued",
    jobId: null,
    error: null,
  }));
  uploadItems.value = [
    ...uploadItems.value.filter((item) => item.kbId !== kbId),
    ...items,
  ];
  await submitUploadItems(items);
  if (docCompany.value.trim() === company) docCompany.value = "";
}

async function submitUploadItems(items: UploadQueueItem[]): Promise<void> {
  const kbId = items[0]?.kbId;
  if (!kbId || !items.length) return;
  if (items.some((item) => item.kbId !== kbId)) {
    throw new Error("同一上传批次不能跨知识库。");
  }
  store.error = null;

  const results = await mapWithConcurrency(items, UPLOAD_CONCURRENCY, async (item) => {
    patchUploadItem(item.id, { status: "uploading", error: null });
    try {
      const job = await adminApi.uploadDocument(store.apiKey, kbId, item.file, item.company);
      patchUploadItem(item.id, { status: "submitted", jobId: job.job_id });
      upsertJob(job);
      void pollJobUntilDone(job.job_id);
      return job;
    } catch (caught) {
      patchUploadItem(item.id, { status: "failed", error: uploadErrorMessage(caught) });
      throw caught;
    }
  });

  const batchMessages: string[] = [];
  if (store.selectedKbId === kbId) {
    try {
      await store.selectKb(kbId);
    } catch (caught) {
      batchMessages.push(`文件已提交，但文件列表刷新失败：${uploadErrorMessage(caught)}`);
    }
  }
  const failed = results.filter((result) => result.status === "rejected").length;
  if (failed) {
    batchMessages.unshift(`批量上传完成：${items.length - failed} 个文件已提交处理，${failed} 个文件失败。失败原因已保留在上传队列中。`);
  }
  store.error = batchMessages.length ? batchMessages.join(" ") : null;
}

async function retryFailedUploads(): Promise<void> {
  if (uploading.value) return;
  const failedItems = uploadQueue.value.filter((item) => item.status === "failed");
  for (const item of failedItems) patchUploadItem(item.id, { status: "queued", error: null });
  await submitUploadItems(failedItems);
}

function clearUploadQueue(): void {
  const kbId = store.selectedKbId;
  if (!uploading.value && kbId) {
    uploadItems.value = uploadItems.value.filter((item) => item.kbId !== kbId);
  }
}

function patchUploadItem(id: string, patch: Partial<UploadQueueItem>): void {
  const item = uploadItems.value.find((candidate) => candidate.id === id);
  if (item) Object.assign(item, patch);
}

function uploadStatusLabel(status: UploadQueueStatus): string {
  return {
    queued: "等待上传",
    uploading: "上传中",
    submitted: "已提交处理",
    failed: "上传失败",
  }[status];
}

function uploadErrorMessage(caught: unknown): string {
  const normalized = formatAdminError(caught instanceof Error ? caught.message : String(caught)) ?? "上传失败";
  try {
    const payload = JSON.parse(normalized) as { detail?: string | { message?: string } };
    if (typeof payload.detail === "string") return payload.detail;
    if (payload.detail?.message) return payload.detail.message;
  } catch {
    // Non-JSON errors already contain the most useful safe message.
  }
  return normalized;
}

async function pollJobUntilDone(jobId: string, intervalMs = 500, maxAttempts = 320): Promise<void> {
  for (let attempt = 0; attempt < maxAttempts; attempt += 1) {
    await sleep(intervalMs);
    let job: IngestionJob;
    try {
      job = await adminApi.getJob(store.apiKey, jobId);
    } catch {
      return;
    }
    upsertJob(job);
    if (isTerminalStatus(job.status)) {
      if (store.selectedKbId === job.kb_id) await store.selectKb(job.kb_id);
      if (store.selectedFileId === job.file_id) await store.loadFileDetail(job.file_id);
      return;
    }
  }
}

async function lifecycle(action: () => Promise<unknown>): Promise<void> {
  try {
    await action();
    const selected = store.selectedFileId;
    if (store.selectedKbId) {
      await store.selectKb(store.selectedKbId);
      syncTaskJobsFromFiles();
    }
    if (selected && store.files.some((file) => file.file_id === selected)) {
      await store.selectFile(selected);
    }
  } catch (caught) {
    store.error = caught instanceof Error ? caught.message : String(caught);
  }
}

function syncTaskJobsFromFiles(): void {
  const filesById = new Map(store.files.map((file) => [file.file_id, file]));
  activeJobs.value = activeJobs.value.map((job) => {
    const file = filesById.get(job.file_id);
    if (!file) return job;
    return {
      ...job,
      status: file.status,
      error: file.error,
      stage: file.stage,
      progress: file.progress,
    };
  });
}

function toggleEnabled(file: AdminFile): void {
  void lifecycle(() => adminApi.setEnabled(store.apiKey, file.file_id, !file.enabled));
}

async function openChunkDialog(file: AdminFile): Promise<void> {
  chunkDialogFileId.value = file.file_id;
  showChunkDialog.value = true;
  chunkDialogChunks.value = null;
  chunkDialogError.value = null;
  chunkDialogLoading.value = true;
  try {
    const chunks = await adminApi.fileChunks(store.apiKey, file.file_id);
    if (chunkDialogFileId.value === file.file_id) {
      chunkDialogChunks.value = chunks;
    }
  } catch (caught) {
    if (chunkDialogFileId.value === file.file_id) {
      chunkDialogError.value = formatAdminError(caught instanceof Error ? caught.message : String(caught));
    }
  } finally {
    if (chunkDialogFileId.value === file.file_id) {
      chunkDialogLoading.value = false;
    }
  }
}

function closeChunkDialog(): void {
  showChunkDialog.value = false;
  chunkDialogFileId.value = null;
  chunkDialogChunks.value = null;
  chunkDialogError.value = null;
  chunkDialogLoading.value = false;
}

function reprocess(file: AdminFile): void {
  void lifecycle(() => adminApi.reprocessFile(store.apiKey, file.file_id));
}

function remove(file: AdminFile): void {
  if (!window.confirm(`确认删除文件？\n${file.filename}`)) return;
  void lifecycle(() => adminApi.deleteFile(store.apiKey, file.file_id));
}

async function download(file: AdminFile): Promise<void> {
  try {
    const blob = await adminApi.downloadFile(store.apiKey, file.file_id);
    const url = URL.createObjectURL(blob);
    const link = document.createElement("a");
    link.href = url;
    link.download = file.filename;
    document.body.appendChild(link);
    link.click();
    link.remove();
    URL.revokeObjectURL(url);
  } catch (caught) {
    store.error = caught instanceof Error ? caught.message : String(caught);
  }
}

function upsertJob(job: IngestionJob): void {
  const index = activeJobs.value.findIndex((item) => item.job_id === job.job_id);
  if (index === -1) {
    activeJobs.value.unshift(job);
    activeJobs.value = activeJobs.value.slice(0, 20);
    return;
  }
  activeJobs.value[index] = job;
}

function statusClass(value: string): string {
  return ingestionStatusClass(value);
}

function statusLabel(value: string, enabled = true): string {
  return ingestionStatusLabel(value, enabled);
}

function stageLabel(value: string | null | undefined): string {
  return ingestionStageLabel(value);
}

function parseMethod(file: AdminFile): string {
  const type = file.content_type.toLowerCase();
  const suffix = file.filename.includes(".") ? file.filename.split(".").pop()?.toLowerCase() : "";
  if (type.includes("pdf") || suffix === "pdf") return "PDF 文本解析";
  if (type.includes("sheet") || ["xls", "xlsx", "csv"].includes(suffix ?? "")) return "表格解析";
  if (type.includes("word") || ["doc", "docx"].includes(suffix ?? "")) return "文档解析";
  if (type.includes("markdown") || suffix === "md") return "Markdown 解析";
  if (type.includes("text") || suffix === "txt") return "纯文本解析";
  return "通用解析";
}

function fileSize(file: AdminFile): string {
  const meta = file as FileWithOptionalMeta;
  const bytes = meta.size_bytes ?? meta.file_size ?? meta.size;
  if (typeof bytes !== "number" || Number.isNaN(bytes)) return "-";
  return fileBytes(bytes);
}

function fileBytes(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(2)} KB`;
  return `${(bytes / 1024 / 1024).toFixed(2)} MB`;
}

function uploadTime(file: AdminFile): string {
  return formatAdminFileUploadTime(file);
}

function progressValue(file: AdminFile): number {
  return ingestionProgressValue(file);
}

function progressFromJob(job: IngestionJob): number {
  return ingestionProgressValue(job);
}

function isTerminalStatus(value: string): boolean {
  return isTerminalIngestionStatus(value);
}

function displayStatus(item: AdminFile | IngestionJob | null | undefined): string {
  return ingestionDisplayStatus(item ?? {});
}

function displayStage(item: AdminFile | IngestionJob | null | undefined): string {
  return ingestionDisplayStage(item ?? {});
}

function shortId(value: string): string {
  return value.length > 14 ? `${value.slice(0, 14)}...` : value;
}

function formatAdminError(value: string | null): string | null {
  if (!value) return null;
  const featureMatch = value.match(/feature disabled:\s*([A-Z0-9_]+)/i);
  if (featureMatch) return `知识库管理能力暂未启用：${featureMatch[1]}`;
  return value.replace(/^\d+\s*/, "");
}

function sleep(ms: number): Promise<void> {
  return new Promise((resolve) => setTimeout(resolve, ms));
}
</script>

<template>
  <section class="knowledge-page">
    <p v-if="!auth.hasUsableApiKey" class="notice">
      当前账号没有知识库管理权限，请联系管理员调整角色。
    </p>
    <p v-else-if="displayError" class="notice danger">{{ displayError }}</p>

    <template v-if="auth.hasUsableApiKey && !selectedKb">
      <header class="kb-hero">
        <div>
          <span class="hero-eyebrow">Knowledge Spaces</span>
          <h1>把文档变成 Agent 可调用的知识现场</h1>
          <p>支持异步管道、Small-to-Big 切片、混合检索与引用追溯。</p>
        </div>
        <div class="hero-actions">
          <button class="ghost-btn" type="button" :disabled="store.loading" @click="refreshAll">
            <RefreshCw :size="16" />
            <span>{{ store.loading ? "刷新中" : "刷新" }}</span>
          </button>
          <button class="primary-btn create-top-btn" type="button" @click="openCreateDialog()">
            <Plus :size="16" />
            <span>新建知识库</span>
          </button>
        </div>
      </header>

      <main class="space-grid">
        <article
          v-for="kb in knowledgeSpaces"
          :key="kb.kb_id"
          class="space-card"
          role="button"
          tabindex="0"
          @click="openSpace(kb)"
          @keydown.enter.prevent="openSpace(kb)"
        >
          <div class="space-card-top">
            <span class="space-icon"><BookOpen :size="22" /></span>
            <span class="space-badge" :class="{ public: kb.visibility === '公共' }">{{ kb.visibility }}</span>
            <button class="more-btn" type="button" title="删除知识库" @click.stop="removeKb(kb)">
              <Trash2 :size="16" />
            </button>
          </div>
          <h2>{{ kb.name || kb.kb_id }}</h2>
          <p>{{ kb.description }}</p>
          <div class="space-metrics">
            <span>
              <small>文档</small>
              <strong>{{ kb.file_count }}</strong>
            </span>
            <span>
              <small>检索</small>
              <strong>Hybrid</strong>
            </span>
          </div>
          <footer>
            <span>创建于 {{ kb.createdAt }}</span>
            <b>打开 <ChevronRight :size="15" /></b>
          </footer>
        </article>

        <section v-if="store.loading && !knowledgeSpaces.length" class="empty-overview" aria-live="polite">
          <span class="empty-icon"><RefreshCw :size="24" aria-hidden="true" /></span>
          <strong>正在读取知识库</strong>
          <p>正在从管理服务获取当前账号可管理的真实知识空间。</p>
        </section>

        <section v-else-if="!knowledgeSpaces.length" class="empty-overview" aria-live="polite">
          <span class="empty-icon"><BookOpen :size="24" aria-hidden="true" /></span>
          <strong>{{ displayError ? "知识库列表加载失败" : "当前还没有知识库" }}</strong>
          <p v-if="displayError">请检查服务状态后重试；页面不会使用示例空间替代真实结果。</p>
          <p v-else>创建第一个知识空间后，真实的文档与检索状态会显示在这里。</p>
        </section>

        <button v-if="!store.loading" class="create-space-card" type="button" @click="openCreateDialog()">
          <span class="create-plus"><Plus :size="42" /></span>
          <h2>创建新的知识空间</h2>
          <p>为一组文档建立独立检索范围。</p>
          <span class="create-card-action">点击填写信息</span>
        </button>
      </main>
    </template>

    <template v-else-if="auth.hasUsableApiKey && selectedKb">
      <header class="detail-hero">
        <button class="back-btn" type="button" @click="backToOverview">
          <ArrowLeft :size="17" />
          <span>知识库列表</span>
        </button>
        <div class="detail-title">
          <span>{{ selectedKb.kb_id }}</span>
          <h1>{{ selectedKb.name || selectedKb.kb_id }}</h1>
          <p>查看该知识库的文件、解析方式、切片状态和处理任务。</p>
        </div>
        <div class="detail-actions">
          <button class="ghost-btn" type="button" :disabled="store.loading" @click="refreshAll">
            <RefreshCw :size="15" />
            刷新
          </button>
          <button class="primary-btn" type="button" @click="bindSelectedKbToDialogue">
            <MessageCircle :size="15" />
            进入智能对话
          </button>
        </div>
      </header>

      <section class="kb-summary">
        <article>
          <span>文件总数</span>
          <strong>{{ store.files.length }}</strong>
        </article>
        <article>
          <span>已解析</span>
          <strong>{{ readyFiles }}</strong>
        </article>
        <article>
          <span>切片数</span>
          <strong>{{ store.files.reduce((sum, file) => sum + (file.chunk_count ?? 0), 0) }}</strong>
        </article>
        <article>
          <span>处理中任务</span>
          <strong>{{ taskRows.filter((row) => !isTerminalStatus(row.status)).length }}</strong>
        </article>
      </section>

      <section
        class="upload-panel"
        :class="{ dragging, disabled: !store.selectedKbId || uploading }"
        @dragover.prevent="onDragOver"
        @dragleave.prevent="dragging = false"
        @drop.prevent="onDrop"
      >
        <input
          ref="uploadInputRef"
          class="file-input"
          type="file"
          multiple
          accept=".txt,.md,.pdf,.doc,.docx,.xls,.xlsx,.csv"
          :disabled="!store.selectedKbId || uploading"
          @change="onFileSelected"
        >
        <button class="upload-area" type="button" :disabled="!store.selectedKbId || uploading" @click="openUploadPicker">
          <span><Upload :size="26" /></span>
          <strong>{{ uploading ? "正在批量上传并提交处理..." : "拖拽多个文件到这里，或点击批量上传" }}</strong>
          <small>支持多选；txt、md、pdf、doc、docx、xls、xlsx、csv</small>
        </button>
        <label>
          来源公司
          <input v-model="docCompany" type="text" placeholder="可选">
        </label>

        <section v-if="uploadQueue.length" class="upload-queue" aria-live="polite">
          <header>
            <div>
              <strong>本次上传</strong>
              <span>{{ uploadSummary }}</span>
            </div>
            <div class="queue-actions">
              <button v-if="uploadStats.failed && !uploading" type="button" @click="retryFailedUploads">
                重试失败项
              </button>
              <button type="button" :disabled="uploading" @click="clearUploadQueue">清空记录</button>
            </div>
          </header>
          <ul>
            <li v-for="item in uploadQueue" :key="item.id">
              <FileText :size="17" aria-hidden="true" />
              <span class="queue-file">
                <strong :title="item.file.name">{{ item.file.name }}</strong>
                <small>{{ fileBytes(item.file.size) }}</small>
              </span>
              <span class="queue-status" :class="item.status">{{ uploadStatusLabel(item.status) }}</span>
              <small v-if="item.error" class="queue-error" :title="item.error">{{ item.error }}</small>
            </li>
          </ul>
        </section>
      </section>

      <section class="workbench-grid">
        <article class="file-card">
          <div class="section-head">
            <div>
              <h2>文件信息</h2>
              <p>每个文件的解析、切片与启用状态。</p>
            </div>
            <button class="ghost-btn" type="button" @click="store.refreshFiles">
              <RefreshCw :size="14" />
              刷新
            </button>
          </div>
          <div class="table-wrap">
            <table>
              <thead>
                <tr>
                  <th class="file-name-col">文件名</th>
                  <th>大小</th>
                  <th>状态</th>
                  <th>解析方式</th>
                  <th>切片</th>
                  <th class="upload-time-col">上传时间</th>
                  <th class="enable-col">检索</th>
                  <th>操作</th>
                </tr>
              </thead>
              <tbody>
                <tr
                  v-for="file in pagedFiles"
                  :key="file.file_id"
                  :class="{ active: file.file_id === store.selectedFileId, disabled: !file.enabled }"
                  @click="store.selectFile(file.file_id)"
                >
                  <td class="file-name-cell">
                    <FileText :size="17" />
                    <span>
                      <strong :title="file.filename">{{ file.filename }}</strong>
                      <small :title="file.file_id">{{ shortId(file.file_id) }}</small>
                    </span>
                  </td>
                  <td>{{ fileSize(file) }}</td>
                  <td>
                    <span class="status" :class="file.enabled ? statusClass(displayStatus(file)) : 'neutral'">
                      {{ statusLabel(displayStatus(file), file.enabled) }}
                    </span>
                  </td>
                  <td>
                    <span class="parse-method">{{ parseMethod(file) }}</span>
                    <small>{{ stageLabel(displayStage(file)) }}</small>
                  </td>
                  <td>{{ file.chunk_count ?? "-" }}</td>
                  <td>{{ uploadTime(file) }}</td>
                  <td class="enable-cell" @click.stop>
                    <button
                      class="enable-switch"
                      :class="{ active: file.enabled }"
                      type="button"
                      role="switch"
                      :aria-checked="file.enabled"
                      :title="file.enabled ? '停用检索' : '启用检索'"
                      @click="toggleEnabled(file)"
                    >
                      <span class="switch-knob" aria-hidden="true" />
                      <span class="sr-only">{{ file.enabled ? "停用检索" : "启用检索" }}</span>
                    </button>
                  </td>
                  <td class="action-cell" @click.stop>
                    <button class="icon-action" type="button" title="查看切片" @click="openChunkDialog(file)">
                      <Eye :size="16" />
                    </button>
                    <button class="icon-action" type="button" title="下载原文件" @click="download(file)">
                      <Download :size="16" />
                    </button>
                    <button class="icon-action" type="button" title="重新处理" @click="reprocess(file)">
                      <RotateCw :size="16" />
                    </button>
                    <button class="icon-action danger" type="button" title="删除文件" @click="remove(file)">
                      <Trash2 :size="16" />
                    </button>
                  </td>
                </tr>
                <tr v-if="!store.files.length">
                  <td class="empty-row" colspan="8">当前知识库暂无文件。</td>
                </tr>
              </tbody>
            </table>
          </div>
          <nav
            v-if="store.files.length > KNOWLEDGE_TABLE_PAGE_SIZE"
            class="table-pagination"
            aria-label="文件信息分页"
          >
            <span>共 {{ store.files.length }} 条，每页 {{ KNOWLEDGE_TABLE_PAGE_SIZE }} 条</span>
            <div>
              <button
                type="button"
                :disabled="filePage <= 1"
                aria-label="文件信息上一页"
                @click="filePage -= 1"
              >
                <ChevronLeft :size="15" />
                上一页
              </button>
              <b>第 {{ filePage }} / {{ filePageCount }} 页</b>
              <button
                type="button"
                :disabled="filePage >= filePageCount"
                aria-label="文件信息下一页"
                @click="filePage += 1"
              >
                下一页
                <ChevronRight :size="15" />
              </button>
            </div>
          </nav>
        </article>

        <aside v-if="selectedFile" class="chunk-card">
          <div class="section-head compact">
            <div>
              <h2>{{ selectedFile.filename }}</h2>
              <p>{{ selectedFile.file_id }}</p>
            </div>
            <span class="status" :class="statusClass(displayStatus(selectedFile))">
              {{ statusLabel(displayStatus(selectedFile)) }}
            </span>
          </div>
          <div class="chunk-card-body">
            <div class="chunk-summary">
              <span>切片数</span>
              <strong>{{ store.fileChunks?.chunks.length ?? selectedFile.chunk_count ?? 0 }}</strong>
            </div>
            <div v-if="qualityRows.length" class="quality-grid">
              <div v-for="[key, value] in qualityRows" :key="key">
                <span>{{ key }}</span>
                <strong>{{ value }}</strong>
              </div>
            </div>
            <ol v-if="store.fileChunks?.chunks.length" class="chunk-list">
              <li v-for="chunk in store.fileChunks.chunks" :key="chunk.chunk_id">
                <strong>{{ chunk.chunk_type || "chunk" }} · {{ chunk.source_span || "-" }}</strong>
                <p>{{ chunk.text_preview }}</p>
              </li>
            </ol>
            <p v-else class="empty-text">暂无切片详情。</p>
          </div>
        </aside>
      </section>

      <section class="task-card">
        <div class="section-head">
          <div>
            <h2>任务中心</h2>
            <p>展示当前知识库文件处理状态，上传中的任务会实时刷新。</p>
          </div>
          <button class="ghost-btn" type="button" @click="store.refreshFiles">
            <RefreshCw :size="14" />
            刷新
          </button>
        </div>
        <div class="table-wrap task-table">
          <table>
            <thead>
              <tr>
                <th>任务</th>
                <th>文件ID</th>
                <th>阶段</th>
                <th>状态</th>
                <th>进度</th>
                <th>失败原因</th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="task in pagedTaskRows" :key="task.id">
                <td>{{ shortId(task.id) }}</td>
                <td>{{ shortId(task.fileId) }}</td>
                <td>{{ stageLabel(task.stage) }}</td>
                <td>
                  <span class="status" :class="statusClass(task.status)">{{ statusLabel(task.status) }}</span>
                </td>
                <td class="progress-cell">
                  <span class="progress-track"><i :style="{ width: `${task.progress}%` }" /></span>
                  <b>{{ task.progress }}%</b>
                </td>
                <td>{{ task.error || "-" }}</td>
              </tr>
              <tr v-if="!taskRows.length">
                <td class="empty-row" colspan="6">暂无处理任务。</td>
              </tr>
            </tbody>
          </table>
        </div>
        <nav
          v-if="taskRows.length > KNOWLEDGE_TABLE_PAGE_SIZE"
          class="table-pagination"
          aria-label="任务中心分页"
        >
          <span>共 {{ taskRows.length }} 条，每页 {{ KNOWLEDGE_TABLE_PAGE_SIZE }} 条</span>
          <div>
            <button
              type="button"
              :disabled="taskPage <= 1"
              aria-label="任务中心上一页"
              @click="taskPage -= 1"
            >
              <ChevronLeft :size="15" />
              上一页
            </button>
            <b>第 {{ taskPage }} / {{ taskPageCount }} 页</b>
            <button
              type="button"
              :disabled="taskPage >= taskPageCount"
              aria-label="任务中心下一页"
              @click="taskPage += 1"
            >
              下一页
              <ChevronRight :size="15" />
            </button>
          </div>
        </nav>
      </section>
    </template>

    <div v-if="showChunkDialog" class="chunk-dialog-backdrop" @click.self="closeChunkDialog">
      <section class="chunk-dialog" role="dialog" aria-modal="true" aria-labelledby="chunk-dialog-title">
        <header>
          <div>
            <span>Chunk Preview</span>
            <h2 id="chunk-dialog-title">{{ chunkDialogFile?.filename || "切片详情" }}</h2>
            <p>{{ chunkDialogFile?.file_id || "-" }}</p>
          </div>
          <button class="dialog-close" type="button" aria-label="关闭" @click="closeChunkDialog">×</button>
        </header>

        <div class="chunk-dialog-meta">
          <span>
            <small>切片数</small>
            <strong>{{ chunkDialogChunks?.chunks.length ?? chunkDialogFile?.chunk_count ?? 0 }}</strong>
          </span>
          <span>
            <small>状态</small>
            <strong>{{ chunkDialogFile ? statusLabel(displayStatus(chunkDialogFile), chunkDialogFile.enabled) : "-" }}</strong>
          </span>
        </div>

        <div class="chunk-dialog-body">
          <div v-if="chunkDialogQualityRows.length" class="quality-grid chunk-dialog-quality">
            <div v-for="[key, value] in chunkDialogQualityRows" :key="key">
              <span>{{ key }}</span>
              <strong>{{ value }}</strong>
            </div>
          </div>
          <p v-if="chunkDialogLoading" class="empty-text">正在加载切片详情...</p>
          <p v-else-if="chunkDialogError" class="empty-text danger-text">{{ chunkDialogError }}</p>
          <ol v-else-if="chunkDialogChunks?.chunks.length" class="chunk-dialog-list">
            <li v-for="chunk in chunkDialogChunks.chunks" :key="chunk.chunk_id">
              <strong>{{ chunk.chunk_type || "chunk" }} · {{ chunk.source_span || "-" }}</strong>
              <p>{{ chunk.text_preview }}</p>
            </li>
          </ol>
          <p v-else class="empty-text">暂无切片详情。</p>
        </div>
      </section>
    </div>

    <div v-if="showCreateDialog" class="create-dialog-backdrop" @click.self="closeCreateDialog">
      <form class="create-dialog" role="dialog" aria-modal="true" aria-labelledby="create-kb-title" @submit.prevent="createKb">
        <header>
          <div>
            <span>New knowledge space</span>
            <h2 id="create-kb-title">创建新的知识空间</h2>
            <p>填写知识库标识和显示名称，创建后即可上传文件进入解析流程。</p>
          </div>
          <button class="dialog-close" type="button" aria-label="关闭" @click="closeCreateDialog">×</button>
        </header>

        <label>
          kb_id
          <input v-model="newKbId" autocomplete="off" placeholder="例如 product-manuals">
        </label>
        <label>
          名称
          <input v-model="newKbName" autocomplete="off" placeholder="例如 产品手册库">
        </label>

        <footer>
          <button class="ghost-btn" type="button" @click="closeCreateDialog">取消</button>
          <button class="primary-btn" type="submit" :disabled="!newKbId.trim()">
            <Plus :size="15" />
            创建知识库
          </button>
        </footer>
      </form>
    </div>
  </section>
</template>

<style scoped>
.knowledge-page {
  --kb-bg: #f7f5ef;
  --kb-surface: #fffefa;
  --kb-surface-soft: #f2efe7;
  --kb-border: rgba(43, 48, 39, 0.12);
  --kb-border-strong: rgba(25, 111, 87, 0.34);
  --kb-text: #1f231f;
  --kb-sub: #62675f;
  --kb-muted: #8c9088;
  --kb-green: #10735c;
  --kb-green-soft: #e4f2ec;
  --kb-blue-soft: #edf4fb;
  --kb-amber: #ad741a;
  --kb-amber-soft: #fff5dd;
  --kb-red: #bc4b43;
  --kb-red-soft: #fae9e6;
  --kb-shadow: 0 18px 46px rgba(37, 35, 29, 0.08);

  min-height: 100vh;
  background:
    radial-gradient(circle at 46% -8%, rgba(255, 255, 255, 0.92), transparent 26%),
    linear-gradient(180deg, #fbfaf6 0%, var(--kb-bg) 42%);
  color: var(--kb-text);
  padding: var(--workspace-pad-y) var(--workspace-pad-x) 56px;
}

.notice {
  margin: 0 0 14px;
  border: 1px solid var(--kb-border);
  border-radius: 8px;
  background: var(--kb-surface);
  color: var(--kb-sub);
  padding: 12px 14px;
}

.notice.danger {
  border-color: rgba(188, 75, 67, 0.32);
  color: var(--kb-red);
  background: var(--kb-red-soft);
}

.kb-hero,
.detail-hero {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 20px;
  min-height: 178px;
  border: 0;
  border-radius: 8px;
  background: rgba(255, 254, 250, 0.82);
  box-shadow: 0 16px 52px rgba(42, 39, 31, 0.06);
  padding: 34px 38px;
}

.kb-hero .hero-eyebrow,
.detail-title span {
  color: var(--kb-green);
  font-size: 12px;
  font-weight: 800;
  letter-spacing: 0.14em;
  text-transform: uppercase;
}

.kb-hero h1,
.detail-title h1 {
  margin: 14px 0 10px;
  color: var(--kb-text);
  font-size: clamp(30px, 3.4vw, 44px);
  line-height: 1.12;
  letter-spacing: 0;
  text-wrap: balance;
}

.kb-hero p,
.detail-title p {
  max-width: 760px;
  margin: 0;
  color: var(--kb-sub);
  font-size: 15px;
  line-height: 1.7;
}

.hero-actions {
  display: flex;
  flex: none;
  align-items: center;
  gap: 12px;
}

.create-top-btn {
  min-width: 154px;
}

.upload-panel input {
  width: 100%;
  min-width: 0;
  border: 0;
  outline: 0;
  background: transparent;
  color: var(--kb-text);
  font-size: 14px;
}

.kb-summary {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: 12px;
}

.kb-summary article {
  border: 1px solid var(--kb-border);
  border-radius: 8px;
  background: rgba(255, 254, 250, 0.78);
  padding: 12px 14px;
}

.kb-summary span {
  display: block;
  color: var(--kb-muted);
  font-size: 12px;
}

.kb-summary strong {
  display: block;
  margin-top: 4px;
  color: var(--kb-text);
  font-size: 22px;
  line-height: 1;
}

.space-grid {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(300px, 340px));
  justify-content: start;
  gap: 20px;
  margin-top: 16px;
}

.space-card,
.create-space-card,
.file-card,
.chunk-card,
.task-card {
  border: 1px solid var(--kb-border);
  border-radius: 14px;
  background: var(--kb-surface);
  box-shadow: 0 10px 26px rgba(37, 35, 29, 0.04);
}

.space-card {
  position: relative;
  display: grid;
  gap: 13px;
  min-height: 310px;
  padding: 20px;
  cursor: pointer;
  overflow: hidden;
  transition:
    transform 0.22s ease,
    border-color 0.22s ease,
    box-shadow 0.22s ease,
    background 0.22s ease;
}

.space-card::before {
  content: "";
  position: absolute;
  inset: 0;
  background: linear-gradient(135deg, rgba(16, 115, 92, 0.08), transparent 46%);
  opacity: 0;
  pointer-events: none;
  transition: opacity 0.22s ease;
}

.space-card:hover,
.space-card:focus-visible {
  transform: translateY(-8px);
  border-color: var(--kb-border-strong);
  background: #fffefa;
  box-shadow: 0 24px 52px rgba(21, 91, 73, 0.16);
  outline: none;
}

.space-card:hover::before,
.space-card:focus-visible::before {
  opacity: 1;
}

.space-card-top,
.section-head,
.detail-actions {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 14px;
}

.space-card-top {
  justify-content: flex-start;
}

.space-icon,
.create-plus {
  display: grid;
  place-items: center;
  width: 52px;
  height: 52px;
  border-radius: 13px;
  background: var(--kb-green-soft);
  color: var(--kb-green);
  transition: transform 0.22s ease, box-shadow 0.22s ease;
}

.space-card:hover .space-icon,
.space-card:focus-visible .space-icon {
  transform: scale(1.06);
  box-shadow: 0 10px 24px rgba(16, 115, 92, 0.13);
}

.space-badge {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  min-width: 44px;
  height: 28px;
  margin-left: auto;
  border: 1px solid var(--kb-border);
  border-radius: 999px;
  background: #f3f1ea;
  color: var(--kb-sub);
  padding: 0 10px;
  font-size: 12px;
  font-weight: 750;
}

.space-badge.public {
  border-color: rgba(16, 115, 92, 0.18);
  background: var(--kb-green-soft);
  color: var(--kb-green);
}

.more-btn,
.icon-action {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 30px;
  height: 30px;
  border: 0;
  border-radius: 8px;
  background: transparent;
  color: var(--kb-muted);
}

.more-btn:hover,
.icon-action:hover {
  background: var(--kb-green-soft);
  color: var(--kb-green);
}

.space-card h2,
.create-space-card h2,
.section-head h2 {
  margin: 0;
  color: var(--kb-text);
  font-size: 22px;
  line-height: 1.25;
}

.space-card p,
.create-space-card p,
.section-head p {
  margin: 0;
  color: var(--kb-sub);
  font-size: 14px;
  line-height: 1.58;
}

.space-metrics {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 10px;
}

.space-metrics span {
  border-radius: 12px;
  background: #f8f7f2;
  padding: 12px;
}

.space-metrics small,
.space-card footer span {
  display: block;
  color: var(--kb-muted);
  font-size: 12px;
}

.space-metrics strong {
  display: block;
  margin-top: 4px;
  color: var(--kb-text);
  font-size: 22px;
}

.space-card footer {
  display: flex;
  align-items: center;
  justify-content: space-between;
  margin-top: auto;
}

.space-card footer b {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  color: var(--kb-green);
  font-size: 13px;
}

.create-space-card {
  position: relative;
  display: grid;
  align-content: center;
  justify-items: center;
  gap: 12px;
  min-height: 310px;
  border-style: dashed;
  border-width: 2px;
  border-color: rgba(31, 35, 31, 0.78);
  appearance: none;
  padding: 20px;
  color: var(--kb-text);
  text-align: center;
  box-shadow: none;
  transition:
    transform 0.22s ease,
    border-color 0.22s ease,
    box-shadow 0.22s ease,
    background 0.22s ease;
}

.create-space-card:hover,
.create-space-card:focus-visible {
  transform: translateY(-8px);
  border-color: var(--kb-green);
  background: rgba(255, 254, 250, 0.95);
  box-shadow: 0 24px 52px rgba(21, 91, 73, 0.13);
  outline: none;
}

.create-space-card .create-plus {
  width: 64px;
  height: 64px;
  background: transparent;
  color: var(--kb-text);
}

.create-card-action {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  min-width: 132px;
  height: 36px;
  border-radius: 12px;
  background: var(--kb-green);
  color: #fff;
  padding: 0 14px;
  font-size: 13px;
  font-weight: 800;
  box-shadow: 0 10px 22px rgba(16, 115, 92, 0.16);
}

.create-dialog-backdrop,
.chunk-dialog-backdrop {
  position: fixed;
  inset: 0;
  z-index: 80;
  display: grid;
  place-items: center;
  background: rgba(31, 35, 31, 0.32);
  padding: 24px;
}

.create-dialog,
.chunk-dialog {
  display: grid;
  gap: 16px;
  width: min(520px, 100%);
  border: 1px solid rgba(255, 255, 255, 0.72);
  border-radius: 12px;
  background: rgba(255, 254, 250, 0.98);
  box-shadow: 0 28px 72px rgba(31, 35, 31, 0.24);
  padding: 22px;
}

.chunk-dialog {
  width: min(860px, calc(100vw - 40px));
  max-height: min(760px, calc(100vh - 48px));
  grid-template-rows: auto auto minmax(0, 1fr);
}

.create-dialog header,
.chunk-dialog header,
.create-dialog footer {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 14px;
}

.create-dialog header span {
  color: var(--kb-green);
  font-size: 11px;
  font-weight: 850;
  letter-spacing: 0.12em;
  text-transform: uppercase;
}

.chunk-dialog header span {
  color: var(--kb-green);
  font-size: 11px;
  font-weight: 850;
  letter-spacing: 0.12em;
  text-transform: uppercase;
}

.create-dialog h2,
.chunk-dialog h2,
.create-dialog p {
  margin: 0;
}

.create-dialog h2 {
  margin-top: 6px;
  color: var(--kb-text);
  font-size: 24px;
  line-height: 1.2;
}

.chunk-dialog h2 {
  margin-top: 6px;
  color: var(--kb-text);
  font-size: 24px;
  line-height: 1.22;
}

.create-dialog p {
  margin-top: 8px;
  color: var(--kb-sub);
  font-size: 13px;
  line-height: 1.6;
}

.chunk-dialog p {
  margin: 6px 0 0;
  color: var(--kb-sub);
  font-size: 13px;
  line-height: 1.55;
}

.chunk-dialog-meta {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 10px;
}

.chunk-dialog-meta span {
  border: 1px solid var(--kb-border);
  border-radius: 8px;
  background: #fbfaf5;
  padding: 12px;
}

.chunk-dialog-meta small {
  display: block;
  color: var(--kb-muted);
  font-size: 12px;
}

.chunk-dialog-meta strong {
  display: block;
  margin-top: 4px;
  color: var(--kb-text);
  font-size: 18px;
}

.chunk-dialog-body {
  min-height: 0;
  overflow: hidden auto;
  padding-right: 4px;
}

.chunk-dialog-list {
  display: grid;
  gap: 10px;
  margin: 0;
  padding: 0;
  list-style: none;
}

.chunk-dialog-quality {
  margin: 0 0 12px;
}

.chunk-dialog-list li {
  border: 1px solid var(--kb-border);
  border-radius: 8px;
  background: #fbfaf5;
  padding: 12px;
}

.chunk-dialog-list strong {
  color: var(--kb-text);
  font-size: 12px;
}

.chunk-dialog-list p {
  margin-top: 7px;
  color: var(--kb-sub);
  font-size: 13px;
  line-height: 1.65;
}

.create-dialog label {
  display: grid;
  gap: 7px;
  color: var(--kb-sub);
  font-size: 13px;
  font-weight: 700;
}

.create-dialog input {
  height: 42px;
  border: 1px solid var(--kb-border);
  border-radius: 8px;
  background: #fff;
  color: var(--kb-text);
  padding: 0 12px;
  font-size: 14px;
}

.create-dialog input:focus {
  border-color: var(--kb-border-strong);
  box-shadow: 0 0 0 3px rgba(16, 115, 92, 0.08);
  outline: none;
}

.create-dialog footer {
  align-items: center;
  justify-content: flex-end;
  margin-top: 4px;
}

.dialog-close {
  flex: none;
  width: 34px;
  height: 34px;
  border: 1px solid var(--kb-border);
  border-radius: 8px;
  background: #fff;
  color: var(--kb-sub);
  font-size: 22px;
  line-height: 1;
}

.dialog-close:hover {
  border-color: var(--kb-border-strong);
  background: var(--kb-green-soft);
  color: var(--kb-green);
}

.create-space-card input,
.upload-panel label {
  height: 38px;
  border: 1px solid var(--kb-border);
  border-radius: 8px;
  background: #fff;
  padding: 0 11px;
}

.create-space-card button,
.primary-btn,
.ghost-btn,
.back-btn {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  gap: 8px;
  height: 38px;
  border-radius: 8px;
  padding: 0 14px;
  font-size: 13px;
  font-weight: 700;
}

.create-space-card button,
.primary-btn {
  border: 1px solid var(--kb-green);
  background: var(--kb-green);
  color: #fff;
  box-shadow: 0 10px 20px rgba(16, 115, 92, 0.14);
}

.create-space-card button:disabled,
.primary-btn:disabled {
  border-color: #d4d1c7;
  background: #d4d1c7;
  color: #777b72;
  box-shadow: none;
  cursor: not-allowed;
}

.ghost-btn,
.back-btn {
  border: 1px solid var(--kb-border);
  background: var(--kb-surface);
  color: var(--kb-sub);
}

.ghost-btn:hover,
.back-btn:hover {
  border-color: var(--kb-border-strong);
  background: var(--kb-green-soft);
  color: var(--kb-green);
}

.detail-hero {
  align-items: flex-start;
  margin-bottom: 16px;
}

.detail-title {
  flex: 1;
  min-width: 0;
}

.kb-summary {
  margin-bottom: 16px;
}

.upload-panel {
  display: grid;
  grid-template-columns: minmax(0, 1fr) 260px;
  gap: 14px;
  align-items: stretch;
  margin-bottom: 16px;
}

.file-input {
  display: none;
}

.upload-area {
  display: grid;
  grid-template-columns: 42px minmax(0, 1fr);
  column-gap: 12px;
  row-gap: 3px;
  align-items: center;
  min-height: 86px;
  border: 1px dashed rgba(16, 115, 92, 0.34);
  border-radius: 8px;
  background: rgba(255, 254, 250, 0.84);
  color: var(--kb-text);
  padding: 16px;
  text-align: left;
}

.upload-area span {
  grid-row: span 2;
  display: grid;
  place-items: center;
  width: 42px;
  height: 42px;
  border-radius: 8px;
  background: var(--kb-green-soft);
  color: var(--kb-green);
}

.upload-area small {
  color: var(--kb-muted);
}

.upload-panel.dragging .upload-area,
.upload-area:hover:not(:disabled) {
  border-color: var(--kb-green);
  box-shadow: 0 0 0 4px rgba(16, 115, 92, 0.08);
}

.upload-panel label {
  display: grid;
  align-content: center;
  gap: 4px;
  height: auto;
  color: var(--kb-muted);
  font-size: 12px;
}

.upload-panel.disabled .upload-area {
  opacity: 0.68;
}

.upload-queue {
  grid-column: 1 / -1;
  min-width: 0;
  border: 1px solid var(--kb-border);
  border-radius: 10px;
  background: var(--kb-surface);
  padding: 12px;
}

.upload-queue > header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  margin-bottom: 10px;
}

.upload-queue > header > div:first-child {
  display: grid;
  gap: 3px;
}

.upload-queue > header strong {
  color: var(--kb-text);
  font-size: 13px;
}

.upload-queue > header span {
  color: var(--kb-muted);
  font-size: 11px;
}

.queue-actions {
  display: flex;
  align-items: center;
  gap: 7px;
}

.queue-actions button {
  min-height: 30px;
  border: 1px solid var(--kb-border);
  border-radius: 7px;
  background: #fff;
  color: var(--kb-sub);
  padding: 0 10px;
  font-size: 11px;
  font-weight: 700;
}

.queue-actions button:hover:not(:disabled) {
  border-color: var(--kb-border-strong);
  background: var(--kb-green-soft);
  color: var(--kb-green);
}

.queue-actions button:disabled {
  cursor: not-allowed;
  opacity: 0.55;
}

.upload-queue ul {
  display: grid;
  gap: 7px;
  max-height: 240px;
  margin: 0;
  padding: 0;
  overflow-y: auto;
  list-style: none;
}

.upload-queue li {
  display: grid;
  grid-template-columns: 20px minmax(0, 1fr) auto;
  gap: 5px 9px;
  align-items: center;
  min-width: 0;
  border-radius: 8px;
  background: #f8f7f2;
  padding: 9px 10px;
  color: var(--kb-sub);
}

.queue-file {
  display: grid;
  gap: 2px;
  min-width: 0;
}

.queue-file strong,
.queue-file small,
.queue-error {
  overflow-wrap: anywhere;
}

.queue-file strong {
  color: var(--kb-text);
  font-size: 12px;
  line-height: 1.4;
}

.queue-file small {
  color: var(--kb-muted);
  font-size: 10px;
}

.queue-status {
  border-radius: 999px;
  background: var(--kb-surface-soft);
  color: var(--kb-sub);
  padding: 4px 8px;
  font-size: 11px;
  font-weight: 750;
  white-space: nowrap;
}

.queue-status.uploading {
  background: var(--kb-amber-soft);
  color: var(--kb-amber);
}

.queue-status.submitted {
  background: var(--kb-green-soft);
  color: var(--kb-green);
}

.queue-status.failed {
  background: var(--kb-red-soft);
  color: var(--kb-red);
}

.queue-error {
  grid-column: 2 / -1;
  color: var(--kb-red);
  font-size: 11px;
  line-height: 1.45;
}

.workbench-grid {
  display: grid;
  grid-template-columns: minmax(0, 1fr);
  gap: 16px;
}

.workbench-grid:has(.chunk-card) {
  grid-template-columns: minmax(0, 1fr) minmax(340px, 420px);
}

.file-card,
.chunk-card,
.task-card {
  min-width: 0;
  padding: 18px;
}

.chunk-card {
  align-self: start;
  display: flex;
  flex-direction: column;
  max-height: min(640px, calc(100vh - 220px));
  overflow: hidden;
}

.chunk-card-body {
  min-height: 0;
  overflow-y: auto;
  padding-right: 4px;
}

.task-card {
  margin-top: 16px;
}

.section-head {
  margin-bottom: 14px;
}

.section-head.compact {
  align-items: flex-start;
}

.table-wrap {
  overflow: auto;
  border: 1px solid var(--kb-border);
  border-radius: 8px;
}

.table-pagination {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 14px;
  margin-top: 12px;
  color: var(--kb-muted);
  font-size: 12px;
}

.table-pagination > div {
  display: flex;
  align-items: center;
  gap: 10px;
}

.table-pagination b {
  min-width: 88px;
  color: var(--kb-sub);
  text-align: center;
}

.table-pagination button {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  gap: 4px;
  min-width: 76px;
  height: 34px;
  border: 1px solid var(--kb-border);
  border-radius: 8px;
  background: var(--kb-surface);
  color: var(--kb-sub);
  padding: 0 10px;
  font-size: 12px;
  font-weight: 700;
}

.table-pagination button:hover:not(:disabled) {
  border-color: var(--kb-border-strong);
  background: var(--kb-green-soft);
  color: var(--kb-green);
}

.table-pagination button:disabled {
  cursor: not-allowed;
  opacity: 0.45;
}

table {
  width: 100%;
  min-width: 1120px;
  border-collapse: collapse;
  table-layout: fixed;
  font-size: 13px;
}

th,
td {
  height: 54px;
  border-bottom: 1px solid var(--kb-border);
  color: var(--kb-sub);
  padding: 0 12px;
  text-align: left;
  vertical-align: middle;
}

th {
  position: sticky;
  top: 0;
  z-index: 1;
  background: var(--kb-surface);
  color: var(--kb-text);
  font-weight: 800;
}

tbody tr:hover,
tbody tr.active {
  background: rgba(228, 242, 236, 0.45);
}

tbody tr.disabled {
  opacity: 0.68;
}

.file-name-col {
  width: 320px;
}

.upload-time-col {
  width: 170px;
}

.enable-col {
  width: 92px;
  text-align: center;
}

.enable-cell {
  text-align: center;
}

.file-name-cell {
  display: flex;
  align-items: center;
  gap: 10px;
  color: var(--kb-text);
}

.file-name-cell span,
.file-name-cell strong,
.file-name-cell small {
  display: block;
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.file-name-cell span {
  flex: 1;
}

.file-name-cell small,
td small {
  margin-top: 3px;
  color: var(--kb-muted);
  font-size: 11px;
}

.parse-method {
  display: block;
  color: var(--kb-text);
  font-weight: 700;
}

.status {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  max-width: 116px;
  height: 24px;
  border-radius: 999px;
  padding: 0 9px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  font-size: 12px;
  font-weight: 800;
}

.status.success {
  background: var(--kb-green-soft);
  color: var(--kb-green);
}

.status.warning {
  background: var(--kb-amber-soft);
  color: var(--kb-amber);
}

.status.danger {
  background: var(--kb-red-soft);
  color: var(--kb-red);
}

.status.neutral {
  background: var(--kb-surface-soft);
  color: var(--kb-sub);
}

.action-cell {
  display: flex;
  align-items: center;
  gap: 6px;
  height: 54px;
  white-space: nowrap;
}

.enable-switch {
  position: relative;
  display: inline-flex;
  width: 38px;
  height: 22px;
  border: 0;
  border-radius: 999px;
  background: #cfd6d1;
  padding: 0;
  vertical-align: middle;
  box-shadow: inset 0 0 0 1px rgba(31, 35, 31, 0.08);
  transition:
    background 0.16s ease,
    box-shadow 0.16s ease;
}

.enable-switch.active {
  background: #18b49d;
  box-shadow: inset 0 0 0 1px rgba(12, 129, 109, 0.12);
}

.enable-switch:focus-visible {
  outline: 2px solid rgba(24, 180, 157, 0.34);
  outline-offset: 3px;
}

.switch-knob {
  position: absolute;
  top: 3px;
  left: 3px;
  width: 16px;
  height: 16px;
  border-radius: 999px;
  background: #fffefa;
  box-shadow: 0 2px 6px rgba(31, 35, 31, 0.18);
  transition: transform 0.16s ease;
}

.enable-switch.active .switch-knob {
  transform: translateX(16px);
}

.icon-action.danger:hover {
  background: var(--kb-red-soft);
  color: var(--kb-red);
}

.empty-row {
  height: 120px;
  text-align: center;
  color: var(--kb-muted);
}

.chunk-summary {
  display: flex;
  align-items: center;
  justify-content: space-between;
  border-top: 1px solid var(--kb-border);
  border-bottom: 1px solid var(--kb-border);
  padding: 14px 0;
}

.chunk-summary span {
  color: var(--kb-muted);
  font-size: 13px;
}

.chunk-summary strong {
  color: var(--kb-green);
  font-size: 28px;
}

.quality-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 10px;
  margin-top: 14px;
}

.quality-grid div,
.chunk-list li {
  border: 1px solid var(--kb-border);
  border-radius: 8px;
  background: #fbfaf5;
  padding: 10px;
}

.quality-grid span {
  color: var(--kb-muted);
  font-size: 12px;
}

.quality-grid strong {
  display: block;
  margin-top: 4px;
  color: var(--kb-text);
}

.chunk-list {
  display: grid;
  gap: 10px;
  margin: 14px 0 0;
  padding: 0;
  list-style: none;
}

.chunk-list strong {
  color: var(--kb-text);
  font-size: 12px;
}

.chunk-list p,
.empty-text {
  margin: 6px 0 0;
  color: var(--kb-sub);
  font-size: 12px;
  line-height: 1.55;
}

.danger-text {
  color: var(--kb-red);
}

.task-table table {
  min-width: 900px;
}

.progress-cell {
  display: flex;
  align-items: center;
  gap: 10px;
}

.progress-track {
  display: block;
  width: 150px;
  height: 7px;
  border-radius: 999px;
  background: var(--kb-surface-soft);
  overflow: hidden;
}

.progress-track i {
  display: block;
  height: 100%;
  border-radius: inherit;
  background: linear-gradient(90deg, #16987d, #4fb59e);
  transition: width 0.28s ease;
}

.progress-cell b {
  color: var(--kb-sub);
  font-size: 12px;
}

.empty-overview {
  display: grid;
  grid-column: 1 / -1;
  place-items: center;
  gap: 9px;
  min-height: 190px;
  border: 1px solid var(--kb-border);
  border-radius: 14px;
  background: rgba(255, 254, 250, 0.78);
  color: var(--kb-muted);
  padding: 28px;
  text-align: center;
}

.empty-overview strong {
  color: var(--kb-text);
  font-size: 16px;
}

.empty-overview p {
  max-width: 520px;
  margin: 0;
  line-height: 1.65;
}

.empty-icon {
  display: grid;
  place-items: center;
  width: 48px;
  height: 48px;
  border-radius: 12px;
  background: var(--kb-green-soft);
  color: var(--kb-green);
}

@media (max-width: 1180px) {
  .upload-panel,
  .workbench-grid:has(.chunk-card) {
    grid-template-columns: 1fr;
  }

  .kb-summary {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
}

@media (max-width: 720px) {
  .knowledge-page {
    padding: 18px;
  }

  .table-pagination {
    align-items: flex-start;
    flex-direction: column;
  }

  .kb-hero,
  .detail-hero {
    align-items: flex-start;
    flex-direction: column;
    padding: 22px;
  }

  .kb-summary {
    grid-template-columns: 1fr;
  }

  .upload-queue > header {
    align-items: flex-start;
    flex-direction: column;
  }
}
</style>
