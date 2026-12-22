<script setup lang="ts">
import ConsoleDialog from "@/modules/console/components/ConsoleDialog.vue";
import ConsoleRefreshButton from "@/modules/console/components/ConsoleRefreshButton.vue";
import { computed, nextTick, onMounted, ref, watch } from "vue";
import { useRoute, useRouter } from "vue-router";
import {
  AlertTriangle,
  Archive,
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
  Rocket,
  Search,
  Tags,
  SlidersHorizontal,
  RotateCw,
  Sparkles,
  Trash2,
  Upload,
} from "@lucide/vue";

import { adminApi } from "@/api/admin";
import { listAccessibleKnowledgeBases, type ReadableKnowledgeBase } from "@/api/knowledgeBases";
import { knowledgeBasePublishingApi, publishDocumentError } from "@/api/knowledgeBasePublishing";
import { modelAccessApi } from "@/api/modelAccess";
import KnowledgeBaseAccessControl from "@/components/KnowledgeBaseAccessControl.vue";
import KnowledgePublicationDates from "@/components/KnowledgePublicationDates.vue";
import KnowledgeRetrievalPreview from "@/components/KnowledgeRetrievalPreview.vue";
import ProfileTagEditor from "@/components/ui/ProfileTagEditor.vue";
import AppSelect from "@/components/ui/AppSelect.vue";
import AppActionMenu from "@/components/ui/AppActionMenu.vue";
import type { AppSelectValue } from "@/components/ui/select";
import { useAdminStore } from "@/stores/admin";
import { useAuthStore } from "@/stores/auth";
import { useAppDialog } from "@/composables/useAppDialog";
import type { AdminFile, AdminKb, ArchivedFile, ArchivedKb, FileChunksResponse, IngestionJob } from "@/types/admin";
import type {
  KnowledgeBaseChangeJob,
  KnowledgeBaseDocumentCatalog,
  KnowledgeBaseDocumentTopicSuggestions,
  KnowledgeBaseLegacyImportPreview,
  KnowledgeBaseProfileSuggestion,
  KnowledgeBasePublishReadiness,
  KnowledgeBasePublishResult,
  PublishKnowledgeBaseRequest,
} from "@/types/knowledgeBasePublishing";
import { formatAdminFileUploadTime, formatAdminKbCreatedTime } from "@/utils/adminFileFormat";
import { mapWithConcurrency } from "@/utils/boundedBatch";
import { normalizedProfileTerms } from "@/utils/profileTerms";
import { UPLOAD_FILE_ACCEPT, validateUploadFile } from "@/utils/uploadFileValidation";
import {
  KNOWLEDGE_TABLE_PAGE_SIZE,
  clampPage,
  itemsForKnowledgeBase,
  jobsForKnowledgeBase,
  pageCount,
  pageItems,
  knowledgePublicationState,
  releaseDocumentState,
  type KnowledgeSpaceRetrievalStatus,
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
  status: UploadQueueStatus;
  jobId: string | null;
  error: string | null;
}

type ActiveEmbeddingSelection = Pick<
  PublishKnowledgeBaseRequest,
  "model_access_snapshot_id" | "network_mode"
>;

const ACTIVE_EMBEDDING_REQUIRED_MESSAGE =
  "当前活动模型版本没有可用的 Embedding 配置。请先在平台配置的模型配置中完成配置并发布。";

interface KnowledgeSpaceSummary {
  documentCount: number;
  retrievalStatus: KnowledgeSpaceRetrievalStatus;
}

interface KnowledgeSpace extends AdminKb {
  description: string;
  visibility: "个人" | "公共";
  createdAt: string;
  documentCount: number;
  retrievalStatus: KnowledgeSpaceRetrievalStatus;
  retrievalStatusLabel: string;
}

const auth = useAuthStore();
const ask = useAppDialog();
const store = useAdminStore();
const router = useRouter();
const route = useRoute();
const canManageKnowledge = computed(
  () => auth.hasApiKey || (auth.hasUsableApiKey && auth.hasCapability("knowledge.kb.manage")),
);
const canReadKnowledge = computed(
  () => auth.hasCapability("knowledge.kb.read") && auth.hasCapability("knowledge.query.execute"),
);
const readOnlyMode = computed(() => !canManageKnowledge.value && canReadKnowledge.value);
const readableKnowledgeBases = ref<ReadableKnowledgeBase[]>([]);
const readableKnowledgeLoading = ref(false);
const readableKnowledgeError = ref("");
const readableKnowledgeUnavailableCount = ref(0);
const publishedKnowledgeProfiles = ref<Record<string, ReadableKnowledgeBase>>({});

const uploadInputRef = ref<HTMLInputElement | null>(null);
const dragging = ref(false);
const uploadItems = ref<UploadQueueItem[]>([]);
const showChunkDialog = ref(false);
const chunkDialogFile = ref<AdminFile | null>(null);
let chunkDialogRequest = 0;
const chunkDialogChunks = ref<FileChunksResponse | null>(null);
const chunkDialogLoading = ref(false);
const chunkDialogError = ref<string | null>(null);
const activeJobs = ref<IngestionJob[]>([]);
const persistedChangeJobs = ref<KnowledgeBaseChangeJob[]>([]);
const taskHistoryError = ref<string | null>(null);
const detailPanel = ref<"files" | "access" | "history" | "archive">("files");
const filePage = ref(1);
const taskPage = ref(1);
const publishReadiness = ref<KnowledgeBasePublishReadiness | null>(null);
const documentCatalog = ref<KnowledgeBaseDocumentCatalog | null>(null);
const legacyImportPreview = ref<KnowledgeBaseLegacyImportPreview | null>(null);
const legacyImportLoading = ref(false);
const publishLoading = ref(false);
const publishError = ref<string | null>(null);
const publishResult = ref<KnowledgeBasePublishResult | null>(null);
const publishEmbeddingOptions = ref<(ActiveEmbeddingSelection & { modelLabel: string })[]>([]);
const publishEmbeddingNetworkMode = ref<ActiveEmbeddingSelection["network_mode"] | "">("");
function selectPublishEmbeddingNetworkMode(value: AppSelectValue): void {
  const selection = publishEmbeddingOptions.value.find((item) => item.network_mode === value);
  if (selection) publishEmbeddingNetworkMode.value = selection.network_mode;
}
const publishEmbeddingLoadError = ref<string | null>(null);
const publishEmbeddingLoading = ref(false);
const publishEmbeddingSelection = computed(
  () =>
    publishEmbeddingOptions.value.find(
      (item) => item.network_mode === publishEmbeddingNetworkMode.value,
    ) ?? null,
);
const showPublishDialog = ref(false);
const showTopics = ref(false);
const topicSearch = ref("");
const previewHeading = ref<HTMLElement>();
let previewTrigger: HTMLElement | null = null;
const publishBusinessDates = ref<NonNullable<PublishKnowledgeBaseRequest["business_dates"]>>([]);
const publishDocumentTopics = ref<Record<string, string>>({});
const suggestedTopics = ref<Record<string, string>>({});
const unapprovedTopicDocuments = ref(new Set<string>());
const topicSuggestionLoading = ref(false);
const topicSuggestionError = ref(false);
const topicSuggestionRetry = ref(0);
const topicDisclosure = ref<KnowledgeBaseDocumentTopicSuggestions["disclosure"]>(null);
const reviewingDocument = ref("");
const topicReviewBusy = computed(() => !!reviewingDocument.value);
const topicReviewNotice = ref("");
let topicReviewController: AbortController | undefined;
const candidateReviewDocuments = computed(() =>
  documentCatalog.value?.content_version_id === publishReadiness.value?.candidate_content_version_id
    ? documentCatalog.value?.documents ?? []
    : [],
);
const taggedFileCount = computed(() => candidateReviewDocuments.value.filter(doc =>
  documentTopicText(doc.document_id).trim()).length);
const hasTopics = computed(() => !!publishReadiness.value?.document_topic_review_enabled
  && candidateReviewDocuments.value.length > 0);
const canPreviewTopics = computed(() => publishReadiness.value?.document_topic_confirmation_enabled
  && publishReadiness.value.document_topic_suggestion_enabled
  && auth.hasCapability("network.egress_grant.manage") && auth.hasCapability("network.external_model.use"));
const visibleTopicFiles = computed(() => {
  const filter = topicSearch.value.trim().toLowerCase();
  return candidateReviewDocuments.value.filter(doc => doc.display_name.toLowerCase().includes(filter));
});
const previewFile = computed(() => candidateReviewDocuments.value.find(doc =>
  doc.document_id === topicDisclosure.value?.document_id && doc.revision_id === topicDisclosure.value.revision_id));
const profileName = ref("");
const profileDescription = ref("");
const profileRoutingTerms = ref<string[]>([]);
const profileBusinessDomains = ref<string[]>([]);
const profileEntityTypes = ref<string[]>([]);
const profileConfirmed = ref(false);
const profileSuggestion = ref<KnowledgeBaseProfileSuggestion | null>(null);
const profileSuggestionLoading = ref(false);
const profileSuggestionError = ref<string | null>(null);
const UPLOAD_CONCURRENCY = 3;
const KNOWLEDGE_SPACE_STATUS_CONCURRENCY = 4;
const knowledgeSpaceSummaries = ref<Record<string, KnowledgeSpaceSummary>>({});
let uploadSequence = 0;
let knowledgeSpaceSummaryGeneration = 0;
let profileSuggestionGeneration = 0;

const selectedKb = computed(() => store.kbs.find((kb) => kb.kb_id === store.selectedKbId) ?? null);
const profileSuggestionMethodLabel = computed(() => {
  if (!profileSuggestion.value) return "";
  return profileSuggestion.value.generation_method === "model" ? "AI 已生成草稿" : "基础草稿";
});
const profileSuggestionConfidenceLabel = computed(() => {
  const confidence = profileSuggestion.value?.confidence;
  return confidence ? { high: "高置信度", medium: "需重点核查", low: "低置信度" }[confidence] : "";
});
const selectedFile = computed(() => store.selectedFile);
const qualityRows = computed(() => Object.entries(store.fileChunks?.quality_stats ?? {}));
const chunkDialogQualityRows = computed(() =>
  Object.entries(chunkDialogChunks.value?.quality_stats ?? {}),
);
const displayError = computed(() => formatAdminError(store.error));
const releaseManagementEnabled = computed(
  () => publishReadiness.value !== null && documentCatalog.value !== null,
);
const uploadQueue = computed(() => itemsForKnowledgeBase(uploadItems.value, store.selectedKbId));
const retryableUploadItems = computed(() =>
  uploadQueue.value.filter(
    (item) => item.status === "failed" && validateUploadFile(item.file) === null,
  ),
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
  return store.kbs.map((kb) => {
    const summary = knowledgeSpaceSummaries.value[kb.kb_id] ?? {
      documentCount: kb.file_count,
      retrievalStatus: "loading" as const,
    };
    const profile = publishedKnowledgeProfiles.value[kb.kb_id];
    return {
      ...kb,
      description: profile?.description.trim() || "",
      visibility: "个人",
      createdAt: formatAdminKbCreatedTime(kb),
      documentCount: summary.documentCount,
      retrievalStatus: summary.retrievalStatus,
      retrievalStatusLabel: retrievalStatusLabel(summary.retrievalStatus),
    };
  });
});

const displayedFiles = computed<AdminFile[]>(() => {
  const catalog = documentCatalog.value;
  if (
    !catalog ||
    (!catalog.content_version_id && catalog.document_count === 0 && publishReadiness.value?.status === "no_content")
  ) {
    return store.files;
  }
  return catalog.documents.map((item) => ({
    file_id: item.document_id,
    kb_id: catalog.kb_id,
    filename: item.display_name,
    content_type: item.media_type,
    size_bytes: item.byte_size,
    status: item.status === "active" ? "ready" : "pending_activation",
    enabled: item.enabled,
    error: null,
    chunk_count: item.chunk_count,
    stage: item.status === "active" ? "current_release" : "pending_activation",
    progress: 100,
    uploaded_at: item.created_at,
    created_at: item.created_at,
    updated_at: item.created_at,
    source: "release",
    content_hash: item.content_hash,
    revision_id: item.revision_id,
  }));
});
const readyFiles = computed(
  () => displayedFiles.value.filter((file) => displayStatus(file) === "ready").length,
);
const displayedChunkCount = computed(
  () =>
    documentCatalog.value?.chunk_count ??
    displayedFiles.value.reduce((sum, file) => sum + (file.chunk_count ?? 0), 0),
);
const duplicateContentNames = computed(() => {
  const catalog = documentCatalog.value;
  if (!catalog) return [];
  const names = new Map(catalog.documents.map(item => [item.document_id, item.display_name]));
  return (catalog.duplicate_content_groups ?? []).map(group => group.map(id => names.get(id) ?? id));
});
const taskRows = computed<TaskRow[]>(() => {
  const liveRows = jobsForKnowledgeBase(activeJobs.value, store.selectedKbId).map((job) => ({
    id: job.job_id,
    fileId: job.file_id,
    fileName: job.file_name,
    stage: displayStage(job),
    status: displayStatus(job),
    progress: progressFromJob(job),
    error: job.error,
  }));
  const liveJobIds = new Set(liveRows.map((row) => row.id));
  const liveFileIds = new Set(liveRows.map((row) => row.fileId));
  const releaseFilesById = new Map(displayedFiles.value.map((file) => [file.file_id, file]));
  const historyRows = persistedChangeJobs.value
    .filter((job) => job.kb_id === store.selectedKbId && !liveJobIds.has(job.change_job_id))
    .filter(
      (job) =>
        job.status !== "succeeded" &&
        !liveFileIds.has(job.target_document_id) &&
        releaseFilesById.has(job.target_document_id),
    )
    .map((job) => ({
      id: `history-${job.change_job_id}`,
      fileId: job.target_document_id,
      fileName: releaseFilesById.get(job.target_document_id)!.filename,
      stage: changeJobStage(job.change_type),
      status: changeJobDisplayStatus(job.status),
      progress: changeJobProgress(job.status),
      error: changeJobError(job),
    }));
  const releaseRows = displayedFiles.value
    .filter((file) => !liveFileIds.has(file.file_id))
    .map((file) => ({
      id: `release-${file.file_id}`,
      fileId: file.file_id,
      fileName: file.filename,
      stage: displayStage(file),
      status: displayStatus(file),
      progress: progressValue(file),
      error: file.error,
    }));
  return [...liveRows, ...historyRows, ...releaseRows];
});
const canOpenPublish = computed(
  () =>
    !publishLoading.value &&
    (publishReadiness.value?.status === "ready" ||
      publishReadiness.value?.status === "profile_required"),
);
const canImportLegacy = computed(
  () =>
    !legacyImportLoading.value &&
    publishReadiness.value?.status === "no_content" &&
    legacyImportPreview.value?.status === "ready" &&
    Boolean(legacyImportPreview.value.plan_hash),
);
const processingCount = computed(() => taskRows.value.filter(row => !isTerminalStatus(row.status)).length);
const upToDate = computed(() => publishReadiness.value?.status === "up_to_date" && !publishError.value && !publishLoading.value);
const publishStatusTitle = computed(() => {
  if (publishLoading.value) return "正在发布知识库";
  if (publishResult.value) return `版本 ${publishResult.value.release.release_number} 已发布`;
  if (
    publishReadiness.value?.status === "no_content" &&
    legacyImportPreview.value?.status === "ready"
  ) {
    return "检测到可复用的历史文件";
  }
  if (!publishReadiness.value) return "发布状态";
  return {
    no_content: "等待文件就绪",
    profile_required: "可以首次发布",
    ready: "有更新待发布",
    up_to_date: "当前版本已发布",
  }[publishReadiness.value.status];
});
const publishStatusDetail = computed(() => {
  const readiness = publishReadiness.value;
  if (publishLoading.value) return "正在构建并验证索引，完成后切换到新版本。";
  if (!readiness) return "正在读取发布状态。";
  if (readiness.status === "no_content" && legacyImportPreview.value?.status === "ready") {
    return `已通过旧任务、原文件和 SHA-256 校验，可导入 ${legacyImportPreview.value.document_count} 个历史文件；导入后不会自动发布或激活。`;
  }
  if (readiness.status === "no_content" && legacyImportPreview.value?.status === "blocked") {
    return "检测到历史数据，但完整性校验未通过，当前不会导入或修改知识库。";
  }
  if (readiness.status === "profile_required") {
    return `${readiness.candidate_document_count} 个文件已就绪，请确认知识库画像。`;
  }
  if (readiness.status === "ready") {
    return `${readiness.candidate_document_count} 个候选文件将替换当前 ${readiness.active_document_count} 个生效文件。`;
  }
  return processingCount.value ? "文件正在处理，完成后可发布。" : "请先上传文件。";
});
const filePageCount = computed(() => pageCount(displayedFiles.value.length));
const taskPageCount = computed(() => pageCount(taskRows.value.length));
const pagedFiles = computed(() => pageItems(displayedFiles.value, filePage.value));
const pagedTaskRows = computed(() => pageItems(taskRows.value, taskPage.value));

watch(
  () => store.selectedKbId,
  () => {
    detailPanel.value = "files";
    filePage.value = 1;
    taskPage.value = 1;
    publishReadiness.value = null;
    documentCatalog.value = null;
    legacyImportPreview.value = null;
    publishResult.value = null;
    publishError.value = null;
    persistedChangeJobs.value = [];
    taskHistoryError.value = null;
  },
);
watch(
  () => displayedFiles.value.length,
  (total) => {
    filePage.value = clampPage(filePage.value, total);
  },
);
watch([
  showPublishDialog, () => store.selectedKbId,
  () => publishReadiness.value?.candidate_content_version_id,
  () => publishReadiness.value?.candidate_content_manifest_hash,
  publishEmbeddingNetworkMode, topicSuggestionRetry, () => publishEmbeddingSelection.value?.model_access_snapshot_id,
], (_, previous, onCleanup) => {
  const controller = new AbortController();
  onCleanup(() => controller.abort());
  onCleanup(() => topicReviewController?.abort());
  topicDisclosure.value = null;
  topicReviewNotice.value = "";
  previewTrigger = null;
  reviewingDocument.value = "";
  suggestedTopics.value = {};
  unapprovedTopicDocuments.value.clear();
  topicSuggestionLoading.value = false;
  topicSuggestionError.value = false;
  if (previous && (previous[2] !== publishReadiness.value?.candidate_content_version_id
    || previous[3] !== publishReadiness.value?.candidate_content_manifest_hash)) {
    publishDocumentTopics.value = {};
  }
  if (showPublishDialog.value) void loadTopicSuggestions(controller.signal);
});
watch(
  () => taskRows.value.length,
  (total) => {
    taskPage.value = clampPage(taskPage.value, total);
  },
);

onMounted(() => {
  if (canManageKnowledge.value) {
    void refreshAll();
  } else if (readOnlyMode.value) {
    void loadReadableKnowledgeBases();
  }
});

async function loadReadableKnowledgeBases(): Promise<void> {
  readableKnowledgeLoading.value = true;
  readableKnowledgeError.value = "";
  try {
    const catalog = await listAccessibleKnowledgeBases();
    readableKnowledgeBases.value = catalog.knowledge_bases;
    readableKnowledgeUnavailableCount.value = catalog.unavailable_count;
  } catch (caught) {
    readableKnowledgeBases.value = [];
    readableKnowledgeUnavailableCount.value = 0;
    readableKnowledgeError.value =
      caught instanceof Error ? caught.message : "可访问知识库暂时无法加载，请稍后重试。";
  } finally {
    readableKnowledgeLoading.value = false;
    const requestedKb = route.query.kb;
    if (typeof requestedKb === "string" && readableKnowledgeBases.value.some((kb) => kb.kb_id === requestedKb)) {
      await nextTick();
      const card = document.getElementById(`knowledge-${requestedKb}`);
      card?.focus({ preventScroll: true });
      card?.scrollIntoView({ block: "nearest" });
    }
  }
}

async function loadManagedKnowledgeProfiles(): Promise<void> {
  if (!canReadKnowledge.value) {
    publishedKnowledgeProfiles.value = {};
    return;
  }

  try {
    const catalog = await listAccessibleKnowledgeBases();
    publishedKnowledgeProfiles.value = Object.fromEntries(
      catalog.knowledge_bases.map((knowledgeBase) => [knowledgeBase.kb_id, knowledgeBase]),
    );
  } catch {
    // The management list remains usable when the optional, grant-backed profile catalog is unavailable.
    publishedKnowledgeProfiles.value = {};
  }
}

function readableGrantLabel(kb: ReadableKnowledgeBase): string {
  if (kb.grant_sources.includes("organization")) return "全员授权";
  if (kb.grant_sources.includes("direct_user")) return "管理员直接授权";
  if (kb.grant_sources.includes("department")) return "部门授权";
  return "资源授权";
}

function readableReleaseTime(value: string): string {
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return "已发布";
  return new Intl.DateTimeFormat("zh-CN", {
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
  }).format(date);
}

function openReadableDialogue(): void {
  void router.push("/dialogue");
}

async function refreshAll(): Promise<void> {
  await Promise.all([store.loadKbs(), loadManagedKnowledgeProfiles()]);
  const targetKb = typeof route.query.kb === "string" ? route.query.kb : store.selectedKbId;
  if (targetKb && store.kbs.some((kb) => kb.kb_id === targetKb)) {
    await openKb(targetKb);
    return;
  }
  store.selectedKbId = null;
  await loadKnowledgeSpaceSummaries();
}

async function loadKnowledgeSpaceSummaries(): Promise<void> {
  const knowledgeBases = [...store.kbs];
  const generation = (knowledgeSpaceSummaryGeneration += 1);
  knowledgeSpaceSummaries.value = Object.fromEntries(
    knowledgeBases.map((kb) => [
      kb.kb_id,
      {
        documentCount: knowledgeSpaceSummaries.value[kb.kb_id]?.documentCount ?? kb.file_count,
        retrievalStatus: "loading" as const,
      },
    ]),
  );

  const results = await mapWithConcurrency(
    knowledgeBases,
    KNOWLEDGE_SPACE_STATUS_CONCURRENCY,
    readKnowledgeSpaceSummary,
  );
  if (generation !== knowledgeSpaceSummaryGeneration) return;

  knowledgeSpaceSummaries.value = Object.fromEntries(
    knowledgeBases.map((kb, index) => {
      const result = results[index];
      return [
        kb.kb_id,
        result?.status === "fulfilled"
          ? result.value
          : { documentCount: kb.file_count, retrievalStatus: "unknown" as const },
      ];
    }),
  );
}

async function readKnowledgeSpaceSummary(kb: AdminKb): Promise<KnowledgeSpaceSummary> {
  const [readinessResult, catalogResult] = await Promise.allSettled([
    knowledgeBasePublishingApi.readiness(store.apiKey, kb.kb_id),
    knowledgeBasePublishingApi.documents(store.apiKey, kb.kb_id),
  ]);
  if (readinessResult.status !== "fulfilled" || catalogResult.status !== "fulfilled") {
    return { documentCount: kb.file_count, retrievalStatus: "unknown" };
  }

  const readiness = readinessResult.value;
  const catalog = catalogResult.value;
  const documentCount = !catalog.content_version_id && readiness.status === "no_content" ? kb.file_count : catalog.document_count;
  return { documentCount, retrievalStatus: knowledgePublicationState(readiness, catalog) };
}

function retrievalStatusLabel(status: KnowledgeSpaceRetrievalStatus): string {
  return {
    loading: "读取中",
    active: "已发布",
    active_pending: "已发布 · 待更新",
    pending: "待发布",
    unpublished: "未发布",
    unknown: "状态未知",
  }[status];
}

async function openCreateDialog() {
  const created = await ask({
    title: "新建知识库", confirmLabel: "创建知识库",
    fields: [{ label: "知识库 ID", maxLength: 64 }, { label: "名称（选填）", optional: true, maxLength: 256 }],
    async submit([kbId, name]) {
      if (!canManageKnowledge.value) return "当前账号没有管理权限。";
      try {
        await adminApi.createKb(store.apiKey, { kb_id: kbId, name: name || kbId });
      } catch (caught) {
        if (caught instanceof Error && caught.message.startsWith("409 ")) {
          return "此 ID 已被占用，归档或彻底删除后也不能复用。";
        }
        return "创建未完成，请检查知识库 ID 和管理权限。";
      }
    },
  });
  if (!created) return;
  await refreshAll();
  await openKb(created[0]);
}

async function openKb(kbId: string): Promise<void> {
  await store.selectKb(kbId);
  await Promise.all([loadPublishReadiness(kbId), loadTaskHistory(kbId)]);
}

async function loadTaskHistory(kbId = store.selectedKbId): Promise<void> {
  if (!kbId) return;
  taskHistoryError.value = null;
  try {
    const jobs = await knowledgeBasePublishingApi.changeJobs(store.apiKey, kbId, 100);
    if (store.selectedKbId === kbId) persistedChangeJobs.value = jobs;
  } catch {
    if (store.selectedKbId === kbId) {
      taskHistoryError.value = "历史处理记录读取失败，请稍后刷新。";
    }
  }
}

async function loadPublishReadiness(kbId = store.selectedKbId): Promise<void> {
  if (!kbId) return;
  publishError.value = null;
  try {
    const [readiness, catalog] = await Promise.all([
      knowledgeBasePublishingApi.readiness(store.apiKey, kbId),
      knowledgeBasePublishingApi.documents(store.apiKey, kbId),
    ]);
    let importPreview: KnowledgeBaseLegacyImportPreview | null = null;
    if (!catalog.content_version_id && readiness.status === "no_content" && catalog.document_count === 0) {
      try {
        importPreview = await knowledgeBasePublishingApi.legacyImportPreview(store.apiKey, kbId);
      } catch {
        importPreview = null;
      }
    }
    if (store.selectedKbId === kbId) {
      if (readiness.status !== "up_to_date" || publishResult.value?.release.release_id !== readiness.expected_active_release_id) {
        publishResult.value = null;
      }
      publishReadiness.value = readiness;
      documentCatalog.value = catalog;
      legacyImportPreview.value = importPreview;
    }
  } catch (caught) {
    if (store.selectedKbId === kbId) {
      publishReadiness.value = null;
      documentCatalog.value = null;
      legacyImportPreview.value = null;
      publishError.value = publishErrorMessage(caught);
    }
  }
}

async function importLegacyFiles(): Promise<void> {
  const kbId = store.selectedKbId;
  const preview = legacyImportPreview.value;
  if (!kbId || !preview?.plan_hash || !canImportLegacy.value) return;
  const confirmed = await ask({
    title: `导入 ${preview.document_count} 个历史文件？`,
    message: "导入前会重新校验文件和任务，导入后不会自动发布。",
    confirmLabel: "导入",
  });
  if (!confirmed || store.selectedKbId !== kbId || !canImportLegacy.value) return;

  legacyImportLoading.value = true;
  publishError.value = null;
  try {
    await knowledgeBasePublishingApi.importLegacyFiles(store.apiKey, kbId, preview.plan_hash);
    legacyImportPreview.value = null;
    await store.selectKb(kbId);
    await loadPublishReadiness(kbId);
  } catch (caught) {
    const message = caught instanceof Error ? caught.message : String(caught);
    publishError.value = message.includes("KNOWLEDGE_BASE_LEGACY_IMPORT_CONFLICT")
      ? "历史文件或任务状态已经变化，请刷新后重新预检。"
      : "历史文件导入失败，未修改当前生效版本。";
  } finally {
    legacyImportLoading.value = false;
  }
}

function selectDisplayedFile(file: AdminFile): void {
  void store.selectFile(file.file_id);
}

async function openPublishFlow(): Promise<void> {
  const kbId = store.selectedKbId;
  if (!kbId || publishLoading.value) return;
  await Promise.all([loadPublishReadiness(kbId), loadActiveEmbeddingOptions()]);
  const readiness = publishReadiness.value;
  if (!readiness || !["ready", "profile_required"].includes(readiness.status)) return;
  publishResult.value = null;
  publishBusinessDates.value = [];
  publishDocumentTopics.value = {};
  publishError.value = publishEmbeddingLoadError.value;
  if (readiness.profile_required) {
    profileName.value = selectedKb.value?.name || kbId;
    profileDescription.value = "";
    profileRoutingTerms.value = [];
    profileBusinessDomains.value = [];
    profileEntityTypes.value = [];
    profileConfirmed.value = false;
    profileSuggestion.value = null;
    profileSuggestionError.value = null;
  }
  showTopics.value = false;
  topicSearch.value = "";
  showPublishDialog.value = true;
  if (readiness.profile_required) void loadProfileSuggestion(kbId);
}

async function loadActiveEmbeddingOptions(): Promise<void> {
  publishEmbeddingOptions.value = [];
  publishEmbeddingNetworkMode.value = "";
  publishEmbeddingLoadError.value = null;
  publishEmbeddingLoading.value = true;
  try {
    const state = await modelAccessApi.state();
    const activeReleaseId = state.active_release_id;
    if (!activeReleaseId) {
      publishEmbeddingLoadError.value = ACTIVE_EMBEDDING_REQUIRED_MESSAGE;
      return;
    }
    const release = await modelAccessApi.release(activeReleaseId);
    publishEmbeddingOptions.value = release.purpose_bindings
      .filter((binding) => binding.purpose_id === "embedding")
      .map(binding => {
        const model = release.models.find(item => item.model_entry_id === binding.model_entry_id);
        return { model_access_snapshot_id: activeReleaseId, network_mode: binding.network_mode,
          modelLabel: model?.display_name || model?.model_id || binding.model_entry_id };
      });
    if (publishEmbeddingOptions.value.length === 1) {
      publishEmbeddingNetworkMode.value = publishEmbeddingOptions.value[0].network_mode;
    } else if (publishEmbeddingOptions.value.length === 0) {
      publishEmbeddingLoadError.value = ACTIVE_EMBEDDING_REQUIRED_MESSAGE;
    }
  } catch {
    publishEmbeddingLoadError.value =
      "当前活动模型配置读取失败。请刷新后重试，或前往模型配置检查发布状态。";
  } finally {
    publishEmbeddingLoading.value = false;
  }
}

function backToTopics() {
  topicDisclosure.value = null;
  nextTick(() => previewTrigger?.focus({ preventScroll: true }));
}

function closePublishDialog(): void {
  if (topicDisclosure.value) return backToTopics();
  if (!publishLoading.value) {
    profileSuggestionGeneration += 1;
    profileSuggestionLoading.value = false;
    showPublishDialog.value = false;
  }
}

function documentTopicText(documentId: string): string {
  return publishDocumentTopics.value[documentId] ?? suggestedTopics.value[documentId] ?? "";
}

function topicRequest() {
  const readiness = publishReadiness.value;
  const embedding = publishEmbeddingSelection.value;
  if (!embedding || !readiness?.document_topic_suggestion_enabled
    || !readiness.candidate_content_version_id || !readiness.candidate_content_manifest_hash) return;
  return {
    model_access_snapshot_id: embedding.model_access_snapshot_id,
    network_mode: embedding.network_mode,
    content_version_id: readiness.candidate_content_version_id,
    expected_content_manifest_hash: readiness.candidate_content_manifest_hash,
    expected_active_release_id: readiness.expected_active_release_id,
    expected_row_version: readiness.expected_row_version,
  };
}

async function reviewDocumentTopics(documentId: string, revisionId: string, confirmationId?: string) {
  const request = topicRequest();
  const kbId = store.selectedKbId;
  if (!request || !kbId || topicReviewBusy.value || publishLoading.value) return;
  const controller = new AbortController();
  topicReviewController = controller;
  reviewingDocument.value = documentId;
  if (!confirmationId && document.activeElement instanceof HTMLElement) previewTrigger = document.activeElement;
  const previousEdit = publishDocumentTopics.value[documentId];
  topicReviewNotice.value = "";
  try {
    const result = await knowledgeBasePublishingApi.topicSuggestions(store.apiKey, kbId, {
      ...request, review: { content_scope: "parsed_full_text", document_id: documentId, revision_id: revisionId, confirmation_id: confirmationId },
    }, 0, controller.signal);
    if (controller.signal.aborted) return;
    if (result.content_version_id !== request.content_version_id
      || result.content_manifest_hash !== request.expected_content_manifest_hash) throw new Error();
    if (!confirmationId && result.disclosure?.document_id === documentId && result.disclosure.revision_id === revisionId) {
      topicDisclosure.value = result.disclosure;
      await nextTick();
      previewHeading.value?.focus();
      return;
    }
    const item = result.document_topics.find(doc => doc.document_id === documentId && doc.revision_id === revisionId);
    if (confirmationId && item?.topics.length) {
      suggestedTopics.value[documentId] = item.topics.join("，");
      if (publishDocumentTopics.value[documentId] === previousEdit) delete publishDocumentTopics.value[documentId];
      unapprovedTopicDocuments.value.delete(documentId);
      topicReviewNotice.value = "已生成建议标签。";
    } else {
      topicReviewNotice.value = confirmationId ? "模型未返回主题标签。" : "此修订暂无可用正文。";
    }
  } catch (error) {
    if (!controller.signal.aborted) topicReviewNotice.value = publishDocumentError(String(error))
      ?? "生成标签失败，请重新预览全文后再试。";
  } finally {
    if (!controller.signal.aborted) {
      reviewingDocument.value = "";
      if (confirmationId) backToTopics();
    }
  }
}

async function loadTopicSuggestions(signal: AbortSignal): Promise<void> {
  const request = topicRequest();
  const kbId = store.selectedKbId;
  if (!request || !kbId) return;
  topicSuggestionLoading.value = true;
  try {
    let offset: number | null = 0;
    while (offset !== null && !signal.aborted) {
      const page = await knowledgeBasePublishingApi.topicSuggestions(store.apiKey, kbId, request, offset, signal);
      if (signal.aborted) return;
      if (page.content_version_id !== request.content_version_id
        || page.content_manifest_hash !== request.expected_content_manifest_hash
        || (page.next_offset !== null && page.next_offset <= offset)) {
        throw new Error("Topic suggestions do not match the candidate");
      }
      for (const item of page.document_topics) {
        if (candidateReviewDocuments.value.some(doc => doc.document_id === item.document_id
          && doc.revision_id === item.revision_id && doc.content_hash === item.content_hash)) {
          suggestedTopics.value[item.document_id] = item.topics.join("，");
        }
      }
      for (const documentId of page.unapproved_document_ids ?? []) {
        unapprovedTopicDocuments.value.add(documentId);
      }
      offset = page.next_offset;
    }
  } catch {
    if (!signal.aborted) topicSuggestionError.value = true;
  } finally {
    if (!signal.aborted) topicSuggestionLoading.value = false;
  }
}

async function loadProfileSuggestion(kbId: string): Promise<void> {
  if (profileSuggestionLoading.value || publishLoading.value) return;
  const generation = ++profileSuggestionGeneration;
  profileSuggestionLoading.value = true;
  profileSuggestionError.value = null;
  profileConfirmed.value = false;
  try {
    const suggestion = await knowledgeBasePublishingApi.profileSuggestion(store.apiKey, kbId);
    if (
      generation !== profileSuggestionGeneration ||
      store.selectedKbId !== kbId ||
      !showPublishDialog.value
    ) {
      return;
    }
    const readiness = publishReadiness.value;
    if (
      !readiness ||
      suggestion.content_version_id !== readiness.candidate_content_version_id ||
      suggestion.content_manifest_hash !== readiness.candidate_content_manifest_hash
    ) {
      profileSuggestion.value = null;
      profileSuggestionError.value = "候选文件已发生变化，请刷新后重新生成画像。";
      profileConfirmed.value = false;
      return;
    }
    profileSuggestion.value = suggestion;
    profileName.value = suggestion.name;
    profileDescription.value = suggestion.description;
    profileRoutingTerms.value = [...suggestion.routing_terms];
    profileBusinessDomains.value = [...suggestion.business_domains];
    profileEntityTypes.value = [...suggestion.entity_types];
  } catch (caught) {
    if (
      generation !== profileSuggestionGeneration ||
      store.selectedKbId !== kbId ||
      !showPublishDialog.value
    ) {
      return;
    }
    profileSuggestion.value = null;
    profileSuggestionError.value = profileSuggestionErrorMessage(caught);
  } finally {
    if (generation === profileSuggestionGeneration) profileSuggestionLoading.value = false;
  }
}

function profileSuggestionErrorMessage(caught: unknown): string {
  const value = caught instanceof Error ? caught.message : String(caught);
  if (value.includes("KNOWLEDGE_BASE_NOTHING_TO_PUBLISH")) {
    return "候选文件已经变化，请关闭窗口并刷新发布状态。";
  }
  return "自动画像草稿暂时不可用，你仍可手动填写并发布。";
}

function retryProfileSuggestion(): void {
  const kbId = store.selectedKbId;
  if (kbId) void loadProfileSuggestion(kbId);
}

async function publishKnowledgeBase(): Promise<void> {
  const kbId = store.selectedKbId;
  const readiness = publishReadiness.value;
  if (!kbId || !readiness || publishLoading.value || profileSuggestionLoading.value || topicSuggestionLoading.value || topicReviewBusy.value) return;
  const embeddingSelection = publishEmbeddingSelection.value;
  if (!embeddingSelection) {
    publishError.value =
      publishEmbeddingLoadError.value ?? "请选择本次知识库发布使用的 Embedding 网络模式。";
    return;
  }
  if (!readiness.candidate_content_version_id || !readiness.candidate_content_manifest_hash) {
    publishError.value = "候选文件版本无效，请刷新发布状态后重试。";
    return;
  }
  if (readiness.profile_required) {
    if (!profileConfirmed.value || !profileName.value.trim() || !profileDescription.value.trim()) showTopics.value = false;
    if (!profileName.value.trim() || !profileDescription.value.trim()) {
      publishError.value = "首次发布需要填写画像名称和画像说明。";
      return;
    }
    if (!profileConfirmed.value) {
      publishError.value = "请确认画像内容后再发布。";
      return;
    }
  }

  const request: PublishKnowledgeBaseRequest = {
    expected_active_release_id: readiness.expected_active_release_id,
    expected_row_version: readiness.expected_row_version,
    expected_content_version_id: readiness.candidate_content_version_id,
    expected_content_manifest_hash: readiness.candidate_content_manifest_hash,
    model_access_snapshot_id: embeddingSelection.model_access_snapshot_id,
    network_mode: embeddingSelection.network_mode,
    reason: "知识库页面一键构建并激活",
  };
  if (readiness.business_date_review_enabled && publishBusinessDates.value.length) {
    if (candidateReviewDocuments.value.length !== readiness.candidate_document_count) {
      publishError.value = "候选文件版本已经变化，请刷新发布状态后重试。";
      return;
    }
    request.business_dates = publishBusinessDates.value;
  }
  if (readiness.document_topic_review_enabled && taggedFileCount.value) {
    if (candidateReviewDocuments.value.length !== readiness.candidate_document_count) {
      publishError.value = "候选文件版本已经变化，请刷新发布状态后重试。";
      return;
    }
    request.document_topics = candidateReviewDocuments.value
      .map((item) => ({
        document_id: item.document_id,
        revision_id: item.revision_id,
        content_hash: item.content_hash,
        topics: [...new Set(documentTopicText(item.document_id)
          .split(/[，,]/).map((topic) => topic.trim()).filter(Boolean))].sort(),
      }))
      .filter((item) => item.topics.length > 0)
      .sort((a, b) => a.document_id < b.document_id ? -1 : 1);
    if (request.document_topics.some(item => item.topics.length > 32
      || item.topics.some(topic => [...topic].length > 128))) {
      showTopics.value = true;
      publishError.value = "每个文件最多填写 32 个标签，每个标签最多 128 个字符。";
      return;
    }
  }
  if (readiness.profile_required) {
    request.first_release_profile = {
      name: profileName.value.trim(),
      description: profileDescription.value.trim(),
      routing_terms: normalizedProfileTerms(profileRoutingTerms.value),
      business_domains: normalizedProfileTerms(profileBusinessDomains.value),
      entity_types: normalizedProfileTerms(profileEntityTypes.value),
      human_confirmed: true,
    };
  }

  publishLoading.value = true;
  publishError.value = null;
  publishResult.value = null;
  try {
    const result = await knowledgeBasePublishingApi.publish(store.apiKey, kbId, request);
    publishResult.value = result;
    activeJobs.value = activeJobs.value.filter((job) => job.kb_id !== kbId);
    showPublishDialog.value = false;
    await store.selectKb(kbId);
    await Promise.all([loadPublishReadiness(kbId), loadTaskHistory(kbId)]);
  } catch (caught) {
    const message = publishErrorMessage(caught);
    await Promise.all([loadPublishReadiness(kbId), loadTaskHistory(kbId)]);
    publishError.value = message;
  } finally {
    publishLoading.value = false;
  }
}

const XLSX_BOUNDARY_REVIEW_CODE = "KNOWLEDGE_BASE_XLSX_TABLE_BOUNDARY_REVIEW_REQUIRED";

function publishErrorMessage(caught: unknown): string {
  const fallback = caught instanceof Error ? caught.message : String(caught);
  const documentError = publishDocumentError(fallback);
  if (documentError) return documentError;
  if (fallback.includes("KNOWLEDGE_BASE_PROFILE_REQUIRED")) return "首次发布需要确认知识库画像。";
  if (fallback.includes("KNOWLEDGE_BASE_NOTHING_TO_PUBLISH"))
    return "当前没有新的文件版本需要发布。";
  if (fallback.includes("KNOWLEDGE_BASE_TEXT_DECODE_FAILED") || fallback.includes(XLSX_BOUNDARY_REVIEW_CODE))
    return formatAdminError(fallback) ?? "发布失败，请刷新状态后重试。";
  if (fallback.includes("KNOWLEDGE_BASE_WORKFLOW_CONFLICT"))
    return "知识库版本已经变化，请刷新后重试。";
  if (fallback.includes("KNOWLEDGE_BASE_OPERATION_FORBIDDEN"))
    return "当前账号没有发布该知识库的权限。";
  if (fallback.includes("KNOWLEDGE_BASE_RELEASE_VALIDATION_FAILED"))
    return "候选版本验证未通过，当前生效版本未改变。";
  return "发布失败，请刷新状态后重试。";
}

async function openSpace(kb: KnowledgeSpace): Promise<void> {
  await openKb(kb.kb_id);
}

function backToOverview(): void {
  void router.replace({ query: { ...route.query, kb: undefined } });
  store.selectedKbId = null;
  store.selectedFileId = null;
  store.files = [];
  documentCatalog.value = null;
  legacyImportPreview.value = null;
  store.fileChunks = null;
  void loadKnowledgeSpaceSummaries();
}

const showingArchive = ref(false);
const archived = ref<ArchivedKb[]>([]);
const loadingArchive = ref(false);
const archiveError = ref("");

watch(() => auth.identityRevision, () => {
  showingArchive.value = false;
  archived.value = [];
  loadingArchive.value = false;
});

async function loadArchive() {
  if (!canManageKnowledge.value || loadingArchive.value) return;
  const revision = auth.identityRevision;
  showingArchive.value = true;
  loadingArchive.value = true;
  archiveError.value = "";
  try {
    const items = await adminApi.archivedKbs(store.apiKey);
    if (revision === auth.identityRevision) archived.value = items;
  } catch {
    if (revision === auth.identityRevision) archiveError.value = "无法加载归档记录，请检查服务版本后刷新。";
  } finally {
    if (revision === auth.identityRevision) loadingArchive.value = false;
  }
}

async function changeArchive(...[kb, action]: [AdminKb, "archive"] | [ArchivedKb, "restore" | "purge"]) {
  const title = { archive: "归档知识库", restore: "恢复知识库", purge: "彻底删除知识库" }[action];
  const message = {
    archive: `“${kb.name}”将移至已归档并停止检索。文件、版本和权限都会保留。`,
    restore: `“${kb.name}”将返回知识库列表，原有发布状态和访问权限将重新生效。`,
    purge: `将永久清除“${kb.name}”的所有文件和历史版本，仅保留审计记录和 ID。此操作无法撤销。`,
  }[action];
  const purge = action === "purge";
  const done = await ask({
    title, message, danger: purge,
    confirmLabel: { archive: "归档", restore: "恢复", purge: "彻底删除" }[action],
    fields: purge ? [{ label: `输入知识库 ID 确认（${kb.kb_id}）` }] : undefined,
    async submit([confirmation]) {
      if (!canManageKnowledge.value) return "当前账号没有管理权限。";
      if (purge && confirmation !== kb.kb_id) return "输入的知识库 ID 不匹配。";
      try {
        const result = action === "archive" ? await adminApi.archiveKb(store.apiKey, kb.kb_id)
          : action === "purge" ? await adminApi.purgeKb(store.apiKey, kb, confirmation)
          : await adminApi.restoreKb(store.apiKey, kb);
        if (!result.ok || result.fields?.kb_id !== kb.kb_id) return "未确认操作结果，请刷新列表。";
      } catch (caught) {
        const reason = caught instanceof Error ? caught.message : "";
        if (/^(401|403)\b/.test(reason)) return "请重新登录并确认管理权限。";
        if (/^(404|405)\b/.test(reason)) return "知识库不存在或服务版本过旧，请刷新列表并检查服务版本。";
        if (/^409\b/.test(reason)) {
          const detail = parseAdminErrorDetail(reason.replace(/^409\s*/, ""));
          if (typeof detail === "string") return detail;
        }
        if (purge) void loadArchive();
        return "操作未完成，请检查服务后重试。";
      }
    },
  });
  if (!done) return;
  if (action === "archive") store.kbs = store.kbs.filter(item => item.kb_id !== kb.kb_id);
  else archived.value = archived.value.filter(item => item.kb_id !== kb.kb_id);
  if (!purge) await refreshAll();
}

function bindSelectedKbToDialogue(): void {
  if (!selectedKb.value) return;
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
  const kbId = store.selectedKbId;
  const items = files.map<UploadQueueItem>((file) => {
    const error = validateUploadFile(file);
    return {
      id: `upload-${Date.now()}-${(uploadSequence += 1)}`,
      kbId,
      file,
      status: error ? "failed" : "queued",
      jobId: null,
      error,
    };
  });
  uploadItems.value = [...uploadItems.value.filter((item) => item.kbId !== kbId), ...items];
  await submitUploadItems(items.filter((item) => item.status === "queued"));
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
      const job = await adminApi.uploadDocument(store.apiKey, kbId, item.file);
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
    batchMessages.unshift(
      `批量上传完成：${items.length - failed} 个文件已提交处理，${failed} 个文件失败。失败原因已保留在上传队列中。`,
    );
  }
  store.error = batchMessages.length ? batchMessages.join(" ") : null;
}

async function retryFailedUploads(): Promise<void> {
  if (uploading.value) return;
  const failedItems = [...retryableUploadItems.value];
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
  const normalized =
    formatAdminError(caught instanceof Error ? caught.message : String(caught)) ?? "上传失败";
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
      if (store.selectedKbId === job.kb_id) {
        await store.selectKb(job.kb_id);
        await Promise.all([loadPublishReadiness(job.kb_id), loadTaskHistory(job.kb_id)]);
      }
      if (store.selectedFileId === job.file_id) await store.loadFileDetail(job.file_id);
      return;
    }
  }
}

async function lifecycle(action?: () => Promise<unknown>): Promise<void> {
  try {
    await action?.();
    const selected = store.selectedFileId;
    if (store.selectedKbId) {
      await store.selectKb(store.selectedKbId);
      syncTaskJobsFromFiles();
      await Promise.all([
        loadPublishReadiness(store.selectedKbId),
        loadTaskHistory(store.selectedKbId),
      ]);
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
  void lifecycle(() => adminApi.setEnabled(store.apiKey, file.file_id, !file.enabled, file.kb_id));
}

async function openChunkDialog(file: AdminFile): Promise<void> {
  const request = ++chunkDialogRequest;
  chunkDialogFile.value = file;
  showChunkDialog.value = true;
  chunkDialogChunks.value = null;
  chunkDialogError.value = null;
  chunkDialogLoading.value = true;
  try {
    const revision = file.status === "pending_activation" ? file.revision_id ?? undefined : undefined;
    const chunks = await adminApi.fileChunks(store.apiKey, file.file_id, file.kb_id, revision);
    if (request === chunkDialogRequest) {
      chunkDialogChunks.value = chunks;
    }
  } catch (caught) {
    if (request === chunkDialogRequest) {
      chunkDialogError.value = formatAdminError(
        caught instanceof Error ? caught.message : String(caught),
      );
    }
  } finally {
    if (request === chunkDialogRequest) {
      chunkDialogLoading.value = false;
    }
  }
}

function closeChunkDialog(): void {
  chunkDialogRequest++;
  showChunkDialog.value = false;
  chunkDialogFile.value = null;
  chunkDialogChunks.value = null;
  chunkDialogError.value = null;
  chunkDialogLoading.value = false;
}

function reprocess(file: AdminFile): void {
  void lifecycle(() => adminApi.reprocessFile(store.apiKey, file.file_id, file.kb_id));
}

const archivedFiles = ref<ArchivedFile[]>([]);
const archiveOffset = ref(0);
const archiveHasNext = ref(false);
const loadingFiles = ref(false);
const fileArchiveError = ref("");
let archiveRequest = 0;

watch([() => store.selectedKbId, () => auth.identityRevision, canManageKnowledge], () => {
  if (detailPanel.value === "archive") detailPanel.value = "files";
  archiveOffset.value = 0;
  archivedFiles.value = [];
  fileArchiveError.value = "";
});

watch(detailPanel, (panel) => {
  if (panel === "archive") void loadArchivedFiles(archiveOffset.value);
  else {
    archiveRequest++;
    loadingFiles.value = false;
  }
});

async function loadArchivedFiles(offset = 0): Promise<void> {
  const kb = store.selectedKbId;
  if (!kb || !canManageKnowledge.value || detailPanel.value !== "archive") return;
  const request = ++archiveRequest;
  loadingFiles.value = true;
  fileArchiveError.value = "";
  archiveOffset.value = offset;
  try {
    // One extra row tells us whether another page exists, even on an exact multiple.
    const rows = await adminApi.archivedFiles(store.apiKey, kb, offset, KNOWLEDGE_TABLE_PAGE_SIZE + 1);
    if (request !== archiveRequest) return;
    if (offset && !rows.length) {
      await loadArchivedFiles(offset - KNOWLEDGE_TABLE_PAGE_SIZE);
      return;
    }
    archiveHasNext.value = rows.length > KNOWLEDGE_TABLE_PAGE_SIZE;
    archivedFiles.value = rows.slice(0, KNOWLEDGE_TABLE_PAGE_SIZE);
  } catch {
    if (request === archiveRequest) fileArchiveError.value = "无法读取文件归档，请检查权限后重试。";
  } finally {
    if (request === archiveRequest) loadingFiles.value = false;
  }
}

async function changeArchivedFile(file: ArchivedFile, purge: boolean) {
  const kb = store.selectedKbId;
  const revision = auth.identityRevision;
  if (!kb || !canManageKnowledge.value) return;
  const title = purge ? "彻底删除文件" : "恢复文件";
  const done = await ask({
    title, danger: purge, confirmLabel: title,
    message: purge
      ? `确认永久清理“${file.display_name}”的原件与索引？此操作不可撤销。保留期内、仍被引用或共享的文件无法清理。`
      : `恢复“${file.display_name}”到文件列表。若当前发布已包含该版本且已启用，将立即恢复检索，否则需重新发布。`,
    fields: purge ? [{ label: "输入完整文件名确认" }] : undefined,
    async submit([name]) {
      if (!canManageKnowledge.value || revision !== auth.identityRevision || store.selectedKbId !== kb)
        return "当前账号或知识库已切换，请重新打开文件归档。";
      try {
        if (purge) {
          if (name !== file.display_name) return "输入的文件名不匹配。";
          const ack = await adminApi.purgeFile(store.apiKey, kb, file, name);
          if (!ack.ok || ack.fields?.file_id !== file.document_id || ack.fields.kb_id !== kb)
            return "未确认清理结果，请刷新列表。";
        } else {
          const job = await adminApi.restoreFile(store.apiKey, kb, file);
          if (job.status !== "succeeded" || job.kb_id !== kb || job.target_document_id !== file.document_id)
            return "未确认恢复结果，请刷新列表。";
        }
      } catch (error) {
        const message = error instanceof Error ? error.message : "";
        if (purge && kb === store.selectedKbId && revision === auth.identityRevision) {
          void loadArchivedFiles(archiveOffset.value);
        }
        const detail = parseAdminErrorDetail(message.replace(/^409\s*/, ""));
        if (!purge && typeof detail === "object" && detail?.code === "KNOWLEDGE_BASE_DUPLICATE_CONTENT")
          return "文件列表中已有内容完全相同的文件，无需重复恢复。请检查该文件是否已启用并发布。";
        return /^409\b/.test(message) && typeof detail === "string"
          ? detail : "操作未完成，请核对权限与归档状态后重试。";
      }
    },
  });
  if (!done || kb !== store.selectedKbId || revision !== auth.identityRevision) return;
  await loadArchivedFiles(archiveOffset.value);
  if (!purge) await lifecycle();
}

async function remove(file: AdminFile): Promise<void> {
  const archive = file.source === "release";
  const title = archive ? "归档文件" : "删除旧版文件";
  const revision = auth.identityRevision;
  const confirmed = await ask({
    title, confirmLabel: title, danger: !archive,
    message: archive ? `将“${file.filename}”移入文件归档？该文件停止检索，其他文件不受影响。可在文件归档中恢复。`
      : `确定永久删除旧版文件“${file.filename}”？此操作无法撤销。`,
  });
  if (!confirmed || !canManageKnowledge.value || store.selectedKbId !== file.kb_id || revision !== auth.identityRevision) return;
  await lifecycle(() => archive ? adminApi.archiveFile(store.apiKey, file.kb_id, file.file_id)
    : adminApi.deleteFile(store.apiKey, file.file_id, file.kb_id));
  if (archive && detailPanel.value === "archive") await loadArchivedFiles(archiveOffset.value);
}

async function download(file: AdminFile): Promise<void> {
  try {
    const blob = await adminApi.downloadFile(store.apiKey, file.file_id, file.kb_id);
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

function changeJobStage(changeType: KnowledgeBaseChangeJob["change_type"]): string {
  return {
    add_document: "新增文件",
    replace_document: "替换文件",
    rename_document: "重命名文件",
    set_document_enabled: "调整文件状态",
    delete_document: "归档文件",
    restore_document: "恢复文件",
  }[changeType];
}

function changeJobDisplayStatus(status: KnowledgeBaseChangeJob["status"]): string {
  return {
    queued: "queued",
    running: "processing",
    succeeded: "succeeded",
    failed: "failed",
    cancelled: "cancelled",
  }[status];
}

function changeJobProgress(status: KnowledgeBaseChangeJob["status"]): number {
  return { queued: 10, running: 55, succeeded: 100, failed: 100, cancelled: 100 }[status];
}

function changeJobError(job: KnowledgeBaseChangeJob): string | null {
  if (!job.error) return null;
  return job.error.retryable ? `${job.error.code}（可重试）` : job.error.code;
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
  const normalized = value.replace(/^\d+\s*/, "");
  const detail = parseAdminErrorDetail(normalized);
  if (typeof detail === "string") return value;
  if (
    (detail?.code === "KNOWLEDGE_BASE_TEXT_DECODE_FAILED" || detail?.code === XLSX_BOUNDARY_REVIEW_CODE ||
      detail?.code === "KNOWLEDGE_BASE_CHUNK_PREVIEW_REQUIRES_OCR" ||
      detail?.code === "KNOWLEDGE_BASE_CHUNK_PREVIEW_FAILED") &&
    typeof detail.message === "string"
  ) {
    return detail.message;
  }
  const code = detail?.code;
  if (code === "KNOWLEDGE_BASE_BASELINE_REQUIRED") {
    return "该知识库尚未完成历史数据导入，请先重新处理失败文件；全部解析成功后再导入并发布。";
  }
  if (code === "reprocess_failed") {
    return "文件重新处理失败，原有数据未改变；请在文件处理记录查看失败原因。";
  }
  if (code === "KNOWLEDGE_BASE_DOCUMENT_NOT_FOUND") {
    return "当前文件不在可操作的知识库版本中，请刷新文件状态后重试。";
  }
  if (code === "KNOWLEDGE_BASE_RELEASE_PIPELINE_UNSUPPORTED_OPERATION") {
    return "当前 API 尚未加载版本化启停能力，请重启服务后刷新页面重试。";
  }
  if (normalized.trimStart().startsWith("{")) {
    return "知识库操作未完成，请刷新状态后重试。";
  }
  return normalized;
}

function parseAdminErrorDetail(value: string): string | { code?: unknown; message?: unknown } | null {
  if (!value.trimStart().startsWith("{")) return null;
  try {
    const payload = JSON.parse(value) as { detail?: string | { code?: unknown; message?: unknown } };
    return payload?.detail ?? null;
  } catch {
    return null;
  }
}

function sleep(ms: number): Promise<void> {
  return new Promise((resolve) => setTimeout(resolve, ms));
}
</script>

<template>
  <section class="knowledge-page">
    <p v-if="!canManageKnowledge && !canReadKnowledge" class="notice">
      当前账号没有知识库读取能力，请联系管理员核查角色配置。
    </p>
    <p v-else-if="canManageKnowledge && displayError" class="notice danger">{{ displayError }}</p>

    <template v-if="readOnlyMode">
      <header class="kb-hero readable-hero">
        <div>
          <h1>可访问知识库</h1>
        </div>
        <div class="hero-actions">
          <ConsoleRefreshButton :disabled="readableKnowledgeLoading" :loading="readableKnowledgeLoading" @refresh="loadReadableKnowledgeBases" />
          <button class="primary-btn" type="button" @click="openReadableDialogue">
            <MessageCircle :size="16" />
            <span>进入智能对话</span>
          </button>
        </div>
      </header>

      <p v-if="readableKnowledgeError" class="notice danger" aria-live="polite">
        {{ readableKnowledgeError }}
      </p>
      <p v-else-if="readableKnowledgeUnavailableCount > 0" class="notice" aria-live="polite">
        另有 {{ readableKnowledgeUnavailableCount }} 个已授权知识库尚未发布或暂不可用，因此未显示。
      </p>

      <main class="space-grid readable-space-grid">
        <article
          v-for="kb in readableKnowledgeBases"
          :id="`knowledge-${kb.kb_id}`"
          :key="kb.kb_id"
          class="space-card readable-space-card"
          :class="{ 'is-linked': route.query.kb === kb.kb_id }"
          tabindex="-1"
        >
          <div class="space-card-top">
            <span class="space-icon"><BookOpen :size="22" /></span>
            <span class="space-badge public">已授权可查询</span>
          </div>
          <div>
            <small class="readable-grant">{{ readableGrantLabel(kb) }}</small>
            <h2>{{ kb.name }}</h2>
          </div>
          <p v-if="kb.description" class="space-description" :title="kb.description">{{ kb.description }}</p>
          <div v-if="kb.business_domains.length" class="readable-tags">
            <span v-for="domain in kb.business_domains" :key="domain">{{ domain }}</span>
          </div>
          <div class="space-metrics">
            <span>
              <small>已发布文件</small>
              <strong>{{ kb.published_document_count }}</strong>
            </span>
            <span>
              <small>当前版本</small>
              <strong>{{ readableReleaseTime(kb.release_ready_at) }}</strong>
            </span>
          </div>
          <footer>
            <button class="readable-chat-link" type="button" @click="openReadableDialogue">
              去提问 <ChevronRight :size="15" />
            </button>
          </footer>
        </article>

        <section
          v-if="readableKnowledgeLoading && !readableKnowledgeBases.length"
          class="empty-overview"
          aria-live="polite"
        >
          <span class="empty-icon"><RefreshCw :size="24" aria-hidden="true" /></span>
          <strong>正在读取授权范围</strong>
        </section>

        <section
          v-else-if="!readableKnowledgeBases.length"
          class="empty-overview readable-empty"
          aria-live="polite"
        >
          <span class="empty-icon"><BookOpen :size="24" aria-hidden="true" /></span>
          <strong>{{
            readableKnowledgeError ? "授权知识库加载失败" : "当前没有可访问的知识库"
          }}</strong>
        </section>
      </main>
    </template>

    <template v-else-if="canManageKnowledge && !selectedKb && showingArchive">
      <header class="detail-hero">
        <button class="back-btn" type="button" @click="showingArchive = false">
          <ArrowLeft :size="17" />知识库列表
        </button>
        <div class="detail-title"><h1>已归档</h1></div>
        <ConsoleRefreshButton :loading="loadingArchive" :disabled="loadingArchive" @refresh="loadArchive" />
      </header>
      <p v-if="archiveError" class="notice danger" role="alert">{{ archiveError }}</p>
      <p v-else-if="loadingArchive" role="status">正在读取归档记录…</p>
      <p v-else-if="!archived.length" class="empty-overview">暂无已归档的知识库</p>
      <ul v-else class="archive-list">
        <li v-for="kb in archived" :key="kb.kb_id">
          <Archive :size="19" />
          <div><strong>{{ kb.name }}</strong><span>ID · {{ kb.kb_id }}</span></div>
          <span>{{ kb.purging ? "清理未完成" : kb.archived_at ? new Date(kb.archived_at).toLocaleDateString("zh-CN") + " 归档" : "已归档" }}</span>
          <button v-if="!kb.purging" type="button" class="ghost-btn" @click="changeArchive(kb, 'restore')">恢复</button>
          <button type="button" class="ghost-btn purge" @click="changeArchive(kb, 'purge')">
            <Trash2 :size="15" />{{ kb.purging ? "继续清理" : "彻底删除" }}
          </button>
        </li>
      </ul>
    </template>

    <template v-else-if="canManageKnowledge && !selectedKb">
      <header class="kb-hero">
        <div>
          <h1>知识空间</h1>
        </div>
        <div class="hero-actions">
          <ConsoleRefreshButton :disabled="store.loading" :loading="store.loading" @refresh="refreshAll" />
          <button class="ghost-btn" type="button" @click="loadArchive"><Archive :size="16" />已归档</button>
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
          @keydown.enter.self.prevent="openSpace(kb)"
          @keydown.space.self.prevent="openSpace(kb)"
        >
          <div class="space-card-top">
            <span class="space-icon"><BookOpen :size="22" /></span>
            <span class="space-badge" :class="{ public: kb.visibility === '公共' }">{{
              kb.visibility
            }}</span>
            <AppActionMenu
              :items="[{ id: 'archive', label: '归档知识库' }]"
              :label="`更多操作：${kb.name || kb.kb_id}`"
              icon-only
              @click.stop
              @keydown.stop
              @select="changeArchive(kb, 'archive')"
            />
          </div>
          <h2>{{ kb.name || kb.kb_id }}</h2>
          <p v-if="kb.description" class="space-description" :title="kb.description">{{ kb.description }}</p>
          <div class="space-metrics">
            <span>
              <small>文档</small>
              <strong>{{ kb.documentCount }}</strong>
            </span>
            <span>
              <small>发布状态</small>
              <strong class="retrieval-status" :class="kb.retrievalStatus">
                {{ kb.retrievalStatusLabel }}
              </strong>
            </span>
          </div>
          <footer>
            <span>创建于 {{ kb.createdAt }}</span>
            <b>打开 <ChevronRight :size="15" /></b>
          </footer>
        </article>

        <section
          v-if="store.loading && !knowledgeSpaces.length"
          class="empty-overview"
          aria-live="polite"
        >
          <span class="empty-icon"><RefreshCw :size="24" aria-hidden="true" /></span>
          <strong>正在读取知识库</strong>
        </section>

        <section v-else-if="!knowledgeSpaces.length" class="empty-overview" aria-live="polite">
          <span class="empty-icon"><BookOpen :size="24" aria-hidden="true" /></span>
          <strong>{{ displayError ? "知识库列表加载失败" : "当前还没有知识库" }}</strong>
        </section>

        <button
          v-if="!store.loading"
          class="create-space-card"
          type="button"
          @click="openCreateDialog()"
        >
          <span class="create-plus"><Plus :size="42" /></span>
          <h2>创建新的知识空间</h2>
        </button>
      </main>
    </template>

    <template v-else-if="canManageKnowledge && selectedKb">
      <header class="detail-hero">
        <button class="back-btn" type="button" @click="backToOverview">
          <ArrowLeft :size="17" />
          <span>知识库列表</span>
        </button>
        <div class="detail-title">
          <h1 :title="selectedKb.kb_id">{{ selectedKb.name || selectedKb.kb_id }}</h1>
        </div>
        <div class="detail-actions">
          <ConsoleRefreshButton
            v-if="detailPanel !== 'access'"
            :disabled="store.loading || loadingFiles"
            :loading="store.loading || loadingFiles"
            @refresh="detailPanel === 'archive' ? loadArchivedFiles(archiveOffset) : refreshAll()"
          />
          <KnowledgeRetrievalPreview
            v-if="auth.isAuthenticated && auth.hasCapability('knowledge.kb.manage')"
            :key="selectedKb.kb_id"
            :kb-id="selectedKb.kb_id"
            :kb-name="selectedKb.name || selectedKb.kb_id"
          />
          <button class="primary-btn" type="button" @click="bindSelectedKbToDialogue">
            <MessageCircle :size="15" />
            进入智能对话
          </button>
        </div>
      </header>

      <nav class="detail-nav" aria-label="知识库管理">
        <button type="button" :aria-pressed="detailPanel === 'files'" @click="detailPanel = 'files'">文件管理</button>
        <button
          v-if="auth.hasCapability('authorization.grant.read')"
          type="button"
          :aria-pressed="detailPanel === 'access'"
          @click="detailPanel = 'access'"
        >
          访问控制
        </button>
        <button type="button" :aria-pressed="detailPanel === 'history'" @click="detailPanel = 'history'">
          处理记录{{ taskHistoryError ? "（加载失败）" : "" }}
        </button>
        <button type="button" :aria-pressed="detailPanel === 'archive'" @click="detailPanel = 'archive'">
          文件归档
        </button>
      </nav>

      <section v-show="detailPanel === 'files'" class="kb-summary" aria-label="文件统计">
        <span>文件 <strong>{{ displayedFiles.length }}</strong></span>
        <span>已解析 <strong>{{ readyFiles }}</strong></span>
        <span>切片 <strong>{{ displayedChunkCount }}</strong></span>
        <span v-if="processingCount">处理中 <strong>{{ processingCount }}</strong></span>
        <strong v-if="upToDate" class="release-status" role="status">
          {{ publishStatusTitle }} · {{ publishReadiness?.active_document_count }} 个文件
        </strong>
      </section>

      <section
        v-show="detailPanel === 'files'"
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
          :accept="UPLOAD_FILE_ACCEPT"
          :disabled="!store.selectedKbId || uploading"
          @change="onFileSelected"
        >
        <button
          class="upload-area"
          type="button"
          :aria-label="uploading ? '正在上传文件' : '选择文件'"
          aria-describedby="knowledge-upload-formats"
          :aria-busy="uploading"
          :disabled="!store.selectedKbId || uploading"
          @click="openUploadPicker"
        >
          <span class="upload-icon" aria-hidden="true"><Upload :size="22" /></span>
          <span class="upload-copy">
            <strong>{{ dragging && !uploading ? "松开以上传文件" : "拖拽文件到这里" }}</strong>
            <small id="knowledge-upload-formats">TXT、MD、PDF、DOCX、XLSX、PNG、JPG、JPEG</small>
          </span>
          <span class="upload-action">{{ uploading ? "正在上传…" : "选择文件" }}</span>
        </button>

        <section v-if="uploading || uploadStats.failed" class="upload-queue" aria-live="polite">
          <header>
            <div>
              <strong>本次上传</strong>
              <span>{{ uploadSummary }}</span>
            </div>
            <div class="queue-actions">
              <button
                v-if="retryableUploadItems.length && !uploading"
                type="button"
                @click="retryFailedUploads"
              >
                重试失败项
              </button>
              <button type="button" :disabled="uploading" @click="clearUploadQueue">
                清空记录
              </button>
            </div>
          </header>
          <ul>
            <li v-for="item in uploadQueue" :key="item.id">
              <FileText :size="17" aria-hidden="true" />
              <span class="queue-file">
                <strong :title="item.file.name">{{ item.file.name }}</strong>
                <small>{{ fileBytes(item.file.size) }}</small>
              </span>
              <span class="queue-status" :class="item.status">{{
                uploadStatusLabel(item.status)
              }}</span>
              <small v-if="item.error" class="queue-error" :title="item.error">{{
                item.error
              }}</small>
            </li>
          </ul>
        </section>
      </section>

      <section
        v-show="detailPanel === 'files' && !upToDate"
        class="publish-banner"
        aria-label="知识库发布"
        :class="{
          ready: publishReadiness?.status === 'ready' || publishReadiness?.status === 'profile_required',
          danger: publishError,
        }"
      >
        <span class="publish-icon" aria-hidden="true"><Rocket :size="19" /></span>
        <div aria-live="polite">
          <strong>{{ publishStatusTitle }}</strong>
          <p>{{ publishError || publishStatusDetail }}</p>
        </div>
        <button
          v-if="canImportLegacy || legacyImportLoading"
          class="ghost-btn legacy-import-btn"
          type="button"
          :disabled="legacyImportLoading"
          @click="importLegacyFiles"
        >
          <RotateCw v-if="legacyImportLoading" class="spin" :size="15" />
          <Download v-else :size="15" />
          {{ legacyImportLoading ? "正在校验并导入…" : `导入 ${legacyImportPreview?.document_count ?? 0} 个历史文件` }}
        </button>
        <button v-if="canOpenPublish" class="primary-btn publish-btn" type="button" @click="openPublishFlow">
          <Rocket :size="15" />
          {{ publishReadiness?.profile_required ? "首次发布" : "发布更新" }}
        </button>
        <span v-else-if="publishLoading" class="publish-working">
          <RotateCw :size="15" />请勿关闭页面
        </span>
      </section>

      <section v-show="detailPanel === 'files'" class="workbench-grid">
        <article class="file-card">
          <div class="section-head">
            <h2>文件列表</h2>
          </div>
          <div v-if="duplicateContentNames.length" class="notice" role="status">
            <strong>发现 {{ duplicateContentNames.length }} 组相同内容</strong>
            <ul><li v-for="(names, index) in duplicateContentNames" :key="index">{{ names.join('、') }}</li></ul>
          </div>
          <div class="table-wrap">
            <table class="file-table">
              <colgroup>
                <col />
                <col class="size-col" />
                <col class="status-col" />
                <col class="method-col" />
                <col class="chunks-col" />
                <col class="upload-time-col" />
                <col class="enable-col" />
                <col class="action-col" />
              </colgroup>
              <thead>
                <tr>
                  <th class="file-name-col">文件名</th>
                  <th class="file-cell-center">大小</th>
                  <th class="file-cell-center">状态</th>
                  <th>解析方式</th>
                  <th class="file-chunks-cell">{{ documentCatalog ? "已发布切片" : "切片" }}</th>
                  <th>上传时间</th>
                  <th class="control-heading">检索</th>
                  <th class="control-heading">操作</th>
                </tr>
              </thead>
              <tbody>
                <tr
                  v-for="file in pagedFiles"
                  :key="file.file_id"
                  :class="{
                    active: file.file_id === store.selectedFileId,
                    disabled: !file.enabled,
                  }"
                  @click="selectDisplayedFile(file)"
                >
                  <td class="file-name-cell">
                    <div class="file-label">
                      <FileText :size="17" />
                      <span>
                        <strong :title="`${file.filename} · ${file.file_id}`">{{ file.filename }}</strong>
                      </span>
                    </div>
                  </td>
                  <td class="file-cell-center">{{ fileSize(file) }}</td>
                  <td class="file-cell-center">
                    <span
                      class="status"
                      :class="file.enabled ? statusClass(displayStatus(file)) : 'neutral'"
                    >
                      {{ releaseDocumentState(file) ?? statusLabel(displayStatus(file), file.enabled) }}
                    </span>
                  </td>
                  <td>
                    <template v-if="file.source === 'release' && file.status === 'pending_activation'">
                      <span class="parse-method">原文件已保存</span>
                      <small>{{ file.enabled ? "发布时构建索引" : "候选已停用" }}</small>
                    </template>
                    <template v-else>
                      <span class="parse-method">{{ parseMethod(file) }}</span>
                      <small v-if="file.source !== 'release'">{{ stageLabel(displayStage(file)) }}</small>
                    </template>
                  </td>
                  <td class="file-chunks-cell">
                    {{ file.chunk_count ?? (file.source === "release" && file.status === "pending_activation" ? "待发布" : "-") }}
                  </td>
                  <td>{{ uploadTime(file) }}</td>
                  <td class="enable-cell" @click.stop>
                    <template v-if="releaseManagementEnabled">
                      <button
                        v-if="file.source === 'release'"
                        class="enable-switch"
                        :class="{ active: file.enabled }"
                        type="button"
                        role="switch"
                        :aria-checked="file.enabled"
                        :aria-label="
                          file.enabled
                            ? '停用此文件，提交成功后立即停止检索'
                            : '启用检索，未发布的文件需先发布'
                        "
                        :title="
                          file.enabled
                            ? '停用此文件，提交成功后立即停止检索'
                            : '启用检索，未发布的文件需先发布'
                        "
                        @click="toggleEnabled(file)"
                      >
                        <span class="switch-knob" aria-hidden="true" />
                      </button>
                      <span
                        v-else
                        class="release-file-note pending"
                        title="当前采用版本发布管理，不能直接启停单个文件；请先导入并发布新版本"
                      >
                        待导入
                      </span>
                    </template>
                    <button
                      v-else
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
                    <div class="file-actions">
                      <button
                        class="icon-action"
                        type="button"
                        :title="
                          file.source === 'release' && file.status !== 'ready'
                            ? '预览待发布切片'
                            : '查看切片'
                        "
                        @click="openChunkDialog(file)"
                      >
                        <Eye :size="16" />
                      </button>
                      <button
                        class="icon-action"
                        type="button"
                        title="下载原文件"
                        @click="download(file)"
                      >
                        <Download :size="16" />
                      </button>
                      <button
                        class="icon-action"
                        type="button"
                        title="重新处理"
                        @click="reprocess(file)"
                      >
                        <RotateCw :size="16" />
                      </button>
                      <button
                        class="icon-action danger"
                        type="button"
                        :title="file.source === 'release' ? '归档文件' : '删除旧版文件'"
                        @click="remove(file)"
                      >
                        <Trash2 :size="16" />
                      </button>
                    </div>
                  </td>
                </tr>
                <tr v-if="!displayedFiles.length">
                  <td class="empty-row" colspan="8">当前知识库暂无文件。</td>
                </tr>
              </tbody>
            </table>
          </div>
          <nav
            v-if="displayedFiles.length > KNOWLEDGE_TABLE_PAGE_SIZE"
            class="table-pagination"
            aria-label="文件信息分页"
          >
            <span>共 {{ displayedFiles.length }} 条，每页 {{ KNOWLEDGE_TABLE_PAGE_SIZE }} 条</span>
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
              <strong>{{
                store.fileChunks?.chunks.length ?? selectedFile.chunk_count ?? 0
              }}</strong>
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

      <KnowledgeBaseAccessControl
        v-show="detailPanel === 'access'"
        v-if="auth.hasCapability('authorization.grant.read')"
        :key="selectedKb.kb_id"
        :kb-id="selectedKb.kb_id"
      />

      <section v-if="detailPanel === 'archive'" class="file-card file-archive" aria-label="文件归档"
        :aria-busy="loadingFiles">
        <div class="section-head">
          <h2>已归档文件</h2>
          <p>归档文件不参与检索，恢复后可在文件管理中查看。</p>
        </div>
        <p v-if="loadingFiles" class="archive-state" role="status">正在读取归档文件…</p>
        <div v-else-if="fileArchiveError" class="archive-state" role="alert">
          {{ fileArchiveError }}
          <button type="button" class="ghost-btn" @click="loadArchivedFiles(archiveOffset)">重试</button>
        </div>
        <div v-else-if="!archivedFiles.length" class="archive-state" role="status">
          <Archive :size="24" aria-hidden="true" />
          此知识库暂无归档文件
        </div>
        <template v-else>
          <div class="table-wrap">
            <table class="archive-table" aria-label="已归档文件">
              <thead>
                <tr>
                  <th scope="col" class="file-name-col">文件名</th>
                  <th scope="col" class="archive-date">归档时间</th>
                  <th scope="col" class="archive-controls">操作</th>
                </tr>
              </thead>
              <tbody>
                <tr v-for="file in archivedFiles" :key="file.document_id">
                  <td>
                    <div class="archive-name">
                      <FileText :size="17" aria-hidden="true" />
                      <span>{{ file.display_name }}</span>
                      <small v-if="file.purging">清理未完成，无法恢复</small>
                    </div>
                  </td>
                  <td><time :datetime="file.deleted_at">{{ new Date(file.deleted_at).toLocaleString("zh-CN") }}</time></td>
                  <td>
                    <div class="archive-actions">
                      <button v-if="!file.purging" type="button" class="ghost-btn" :aria-label="'恢复 ' + file.display_name"
                        @click="changeArchivedFile(file, false)">恢复</button>
                      <button type="button" class="ghost-btn purge"
                        :aria-label="(file.purging ? '继续清理 ' : '彻底删除 ') + file.display_name"
                        @click="changeArchivedFile(file, true)">
                        {{ file.purging ? "继续清理" : "彻底删除" }}
                      </button>
                    </div>
                  </td>
                </tr>
              </tbody>
            </table>
          </div>
          <nav v-if="archiveOffset || archiveHasNext" class="table-pagination" aria-label="文件归档分页">
            <div>
              <button type="button" :disabled="!archiveOffset" @click="loadArchivedFiles(archiveOffset - KNOWLEDGE_TABLE_PAGE_SIZE)">
                <ChevronLeft :size="15" />上一页
              </button>
              <b aria-live="polite">第 {{ archiveOffset / KNOWLEDGE_TABLE_PAGE_SIZE + 1 }} 页</b>
              <button type="button" :disabled="!archiveHasNext" @click="loadArchivedFiles(archiveOffset + KNOWLEDGE_TABLE_PAGE_SIZE)">
                下一页<ChevronRight :size="15" />
              </button>
            </div>
          </nav>
        </template>
      </section>

      <section v-show="detailPanel === 'history'" class="task-card">
        <div class="section-head">
          <h2>文件处理记录</h2>
          <span v-if="!taskHistoryError" title="仅显示可关联到具体文件的处理记录">共 {{ taskRows.length }} 条</span>
        </div>
        <p v-if="taskHistoryError" class="task-history-error" role="alert">
          {{ taskHistoryError }}
        </p>
        <div class="table-wrap task-table">
          <table>
            <thead>
              <tr>
                <th>文件</th>
                <th>文件ID</th>
                <th>阶段</th>
                <th>状态</th>
                <th>进度</th>
                <th>失败原因</th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="task in pagedTaskRows" :key="task.id">
                <td>
                  <span class="task-identity">
                    <strong :title="task.fileName">{{ task.fileName || shortId(task.id) }}</strong>
                    <small :title="task.id">{{ shortId(task.id) }}</small>
                  </span>
                </td>
                <td>{{ shortId(task.fileId) }}</td>
                <td>{{ stageLabel(task.stage) }}</td>
                <td>
                  <span class="status" :class="statusClass(task.status)">{{
                    statusLabel(task.status)
                  }}</span>
                </td>
                <td class="progress-cell">
                  <span class="progress-track"><i :style="{ width: `${task.progress}%` }" /></span>
                  <b>{{ task.progress }}%</b>
                </td>
                <td>{{ task.error || "-" }}</td>
              </tr>
              <tr v-if="!taskRows.length">
                <td class="empty-row" colspan="6">暂无文件处理或发布记录。</td>
              </tr>
            </tbody>
          </table>
        </div>
        <nav
          v-if="taskRows.length > KNOWLEDGE_TABLE_PAGE_SIZE"
          class="table-pagination"
          aria-label="文件处理记录分页"
        >
          <span>共 {{ taskRows.length }} 条，每页 {{ KNOWLEDGE_TABLE_PAGE_SIZE }} 条</span>
          <div>
            <button
              type="button"
              :disabled="taskPage <= 1"
              aria-label="文件处理记录上一页"
              @click="taskPage -= 1"
            >
              <ChevronLeft :size="15" />
              上一页
            </button>
            <b>第 {{ taskPage }} / {{ taskPageCount }} 页</b>
            <button
              type="button"
              :disabled="taskPage >= taskPageCount"
              aria-label="文件处理记录下一页"
              @click="taskPage += 1"
            >
              下一页
              <ChevronRight :size="15" />
            </button>
          </div>
        </nav>
      </section>
    </template>

    <ConsoleDialog
      v-if="showPublishDialog" class="publish-dialog" size="wide"
      :title="topicDisclosure ? '预览全文' : publishReadiness?.profile_required ? '首次发布' : '发布更新'"
      :close-label="topicDisclosure ? '返回主题标签' : '关闭'"
      :busy="publishLoading || (!!topicDisclosure && topicReviewBusy)"
      @close="closePublishDialog"
    >
      <div v-show="!topicDisclosure" class="publish-workspace">
        <nav v-if="hasTopics" class="publish-nav" aria-label="发布选项">
          <button type="button" :disabled="topicReviewBusy" :aria-pressed="!showTopics" @click="showTopics = false">
            <SlidersHorizontal :size="16" />发布设置
          </button>
          <button type="button" :aria-pressed="showTopics" @click="showTopics = true">
            <Tags :size="16" />主题标签 <span>{{ taggedFileCount }}/{{ candidateReviewDocuments.length }}</span>
          </button>
          <label v-if="showTopics" class="field-shell topic-search">
            <Search :size="15" />
            <input v-model="topicSearch" :disabled="topicReviewBusy" type="search" placeholder="搜索文件" aria-label="搜索文件">
          </label>
        </nav>
        <section v-show="!showTopics || !hasTopics" class="publish-settings" aria-label="发布设置">
          <KnowledgePublicationDates v-if="publishReadiness?.business_date_review_enabled && candidateReviewDocuments.length"
            :key="publishReadiness.candidate_content_version_id ?? ''" :documents="candidateReviewDocuments"
            @change="publishBusinessDates = $event" />

          <div v-if="publishEmbeddingOptions.length" class="embedding-setting">
            <strong>索引模型</strong>
            <span v-if="publishEmbeddingSelection">
              {{ publishEmbeddingSelection.modelLabel }}<template v-if="publishEmbeddingOptions.length === 1"> · {{ publishEmbeddingSelection.network_mode === "intranet" ? "内网" : "联网" }}</template>
            </span>
            <AppSelect v-if="publishEmbeddingOptions.length > 1"
              :model-value="publishEmbeddingNetworkMode"
              :options="publishEmbeddingOptions.map((option) => ({ value: option.network_mode, label: option.network_mode === 'intranet' ? '内网' : '联网' }))"
              aria-label="Embedding 网络模式" placeholder="选择网络模式"
              @update:model-value="selectPublishEmbeddingNetworkMode"
            />
          </div>

          <div v-if="publishReadiness?.profile_required" class="profile-form">
            <div v-if="profileSuggestionLoading" class="profile-suggestion-state" role="status">
              <RotateCw class="spin" :size="18" aria-hidden="true" />
              <div>
                <strong>正在阅读候选文件并生成草稿</strong>
              </div>
            </div>
            <template v-else>
              <section
                v-if="profileSuggestion"
                class="profile-suggestion-state ready"
                aria-label="自动画像草稿信息"
              >
                <Sparkles :size="18" aria-hidden="true" />
                <div>
                  <div class="profile-suggestion-title">
                    <strong>{{ profileSuggestionMethodLabel }}</strong>
                    <span :class="`confidence-${profileSuggestion.confidence}`">
                      {{ profileSuggestionConfidenceLabel }}
                    </span>
                  </div>
                  <p>
                    已分析 {{ profileSuggestion.analyzed_document_count }} /
                    {{ profileSuggestion.document_count }} 个文件。
                  </p>
                </div>
                <button
                  class="ghost-btn profile-regenerate-btn"
                  type="button"
                  :disabled="publishLoading"
                  @click="retryProfileSuggestion"
                >
                  重新生成
                </button>
              </section>
              <section
                v-else-if="profileSuggestionError"
                class="profile-suggestion-state warning"
                role="alert"
              >
                <AlertTriangle :size="18" aria-hidden="true" />
                <div>
                  <strong>已保留手动填写</strong>
                  <p>{{ profileSuggestionError }}</p>
                </div>
                <button
                  class="ghost-btn profile-regenerate-btn"
                  type="button"
                  :disabled="publishLoading"
                  @click="retryProfileSuggestion"
                >
                  重试
                </button>
              </section>

              <div
                v-if="
                  profileSuggestion?.warnings.length || profileSuggestion?.outlier_documents.length
                "
                class="profile-review-notes"
              >
                <strong><AlertTriangle :size="15" aria-hidden="true" /> 发布前请核查</strong>
                <ul>
                  <li v-for="warning in profileSuggestion?.warnings" :key="warning">
                    {{ warning }}
                  </li>
                  <li v-if="profileSuggestion?.outlier_documents.length">
                    疑似偏离主主题：{{ profileSuggestion.outlier_documents.join("、") }}
                  </li>
                </ul>
              </div>

              <label>
                <span>画像名称</span>
                <input v-model="profileName" maxlength="256" placeholder="例如：企业制度与员工规范">
              </label>
              <label>
                <span>画像说明</span>
                <textarea
                  v-model="profileDescription"
                  maxlength="4000"
                  rows="4"
                  placeholder="说明知识库包含的资料、适用场景和不适用范围"
                />
              </label>
              <div class="profile-classification-fields">
                <ProfileTagEditor
                  v-model="profileRoutingTerms"
                  label="路由关键词"
                  placeholder="输入关键词，按 Enter 或逗号添加"
                  :max-items="64"
                />
                <ProfileTagEditor
                  v-model="profileBusinessDomains"
                  label="业务领域"
                  placeholder="例如：考勤与工时管理"
                  :max-items="32"
                />
                <ProfileTagEditor
                  v-model="profileEntityTypes"
                  label="实体类型"
                  placeholder="例如：员工、请假申请、费用标准"
                  :max-items="32"
                />
              </div>
              <label class="profile-confirmation">
                <input v-model="profileConfirmed" type="checkbox">
                <span>我已检查并确认以上画像，可用于知识库自动选择。</span>
              </label>
            </template>
          </div>
        </section>
        <section v-if="hasTopics" v-show="showTopics" class="topic-panel" aria-label="主题标签">
          <div v-if="topicSuggestionError" class="topic-feedback" role="status">
            自动识别未完成，已生成的标签仍可使用。
            <button type="button" @click="topicSuggestionRetry += 1">重新识别</button>
          </div>
          <div v-if="unapprovedTopicDocuments.size" class="topic-feedback" role="status">
            {{ unapprovedTopicDocuments.size }} 个文件未授权自动发送摘录，可手动填写。
          </div>
          <div v-if="topicReviewNotice" class="topic-feedback review-notice" role="status">{{ topicReviewNotice }}</div>
          <div class="topic-list">
            <div class="topic-row topic-columns" :class="{ 'with-preview': canPreviewTopics }">
              <span>文件名</span><span class="revision">修订</span><span>主题标签</span><span v-if="canPreviewTopics">生成标签</span>
            </div>
            <div v-for="item in visibleTopicFiles" :key="item.revision_id" class="topic-row"
              :class="{ 'with-preview': canPreviewTopics }">
              <div class="topic-name">
                <FileText :size="16" aria-hidden="true" />
                <span :title="item.display_name">{{ item.display_name }}</span>
              </div>
              <span class="revision">{{ item.revision_number }}</span>
              <input :value="documentTopicText(item.document_id)" type="text" maxlength="1024"
                :aria-label="item.display_name + ' 主题标签'" title="多个标签用逗号分隔" :disabled="publishLoading"
                :placeholder="unapprovedTopicDocuments.has(item.document_id) ? '手动填写'
                  : topicSuggestionLoading ? '正在读取…' : '添加标签'"
                @input="publishDocumentTopics[item.document_id] = ($event.target as HTMLInputElement).value">
              <button v-if="canPreviewTopics" type="button" :aria-label="'预览全文 ' + item.display_name"
                :disabled="!publishEmbeddingSelection || topicSuggestionLoading || topicReviewBusy || publishLoading"
                @click="reviewDocumentTopics(item.document_id, item.revision_id)">
                <RotateCw v-if="reviewingDocument === item.document_id" class="spin" :size="15" />
                <Eye v-else :size="15" />预览全文
              </button>
            </div>
            <p v-if="!visibleTopicFiles.length" class="topic-empty">没有匹配的文件</p>
          </div>
        </section>
      </div>
      <section v-if="topicDisclosure && previewFile" class="topic-preview" aria-label="制标签外发确认">
        <h3 ref="previewHeading" tabindex="-1">{{ previewFile.display_name }} · 修订 {{ previewFile.revision_number }}</h3>
        <p>确认后将完整解析正文和文件 ID 发送给 {{ topicDisclosure.recipient }} 的 {{ topicDisclosure.model }}，仅用于生成标签。确认在 5 分钟内有效。</p>
        <pre class="topic-full-text" tabindex="0" aria-label="本次发送的完整正文">{{ topicDisclosure.full_text }}</pre>
      </section>
      <p v-if="publishError && !topicDisclosure" class="publish-dialog-error" role="alert">{{ publishError }}</p>
      <template #footer>
        <template v-if="topicDisclosure && previewFile">
          <button type="button" :disabled="topicReviewBusy" @click="backToTopics"><ArrowLeft :size="15" />返回列表</button>
          <button class="primary" type="button" :disabled="topicReviewBusy || publishLoading"
            @click="reviewDocumentTopics(previewFile.document_id, previewFile.revision_id, topicDisclosure.confirmation_id)">
            {{ topicReviewBusy ? "正在生成…" : "确认发送全文并生成标签" }}
          </button>
        </template>
        <template v-else>
          <span class="publish-summary" role="status">
            <template v-if="topicSuggestionLoading">{{ publishReadiness?.document_topic_confirmation_enabled
              ? '正在读取已审核标签…' : '正在识别文件主题…' }}</template>
            <template v-else-if="!publishEmbeddingSelection && publishEmbeddingOptions.length > 1">请在发布设置中选择网络模式</template>
            <template v-else>{{ publishReadiness?.candidate_document_count ?? 0 }} 个文件</template>
          </span>
          <button type="button" :disabled="publishLoading" @click="closePublishDialog">取消</button>
          <button
            class="primary"
            type="button"
            :disabled="publishLoading || profileSuggestionLoading || topicSuggestionLoading || topicReviewBusy || publishEmbeddingLoading || !publishEmbeddingSelection"
            @click="publishKnowledgeBase"
          >
            <RotateCw v-if="publishLoading" class="spin" :size="15" />
            <Rocket v-else :size="15" />
            {{ publishLoading ? "正在构建并激活…" : "确认并发布" }}
          </button>
        </template>
      </template>
    </ConsoleDialog>

    <div v-if="showChunkDialog" class="chunk-dialog-backdrop" @click.self="closeChunkDialog">
      <section
        class="chunk-dialog"
        role="dialog"
        aria-modal="true"
        aria-labelledby="chunk-dialog-title"
      >
        <header>
          <div>
            <span>{{ chunkDialogFile?.status === "pending_activation" ? "待发布切片预览" : "切片详情" }}</span>
            <h2 id="chunk-dialog-title">{{ chunkDialogFile?.filename || "切片详情" }}</h2>
            <p>{{ chunkDialogFile?.file_id || "-" }}</p>
          </div>
          <button class="dialog-close" type="button" aria-label="关闭" @click="closeChunkDialog">
            ×
          </button>
        </header>

        <div class="chunk-dialog-meta">
          <span>
            <small>切片数</small>
            <strong>{{
              chunkDialogChunks?.chunks.length ?? chunkDialogFile?.chunk_count ?? "—"
            }}</strong>
          </span>
          <span>
            <small>状态</small>
            <strong>{{
              chunkDialogFile
                ? releaseDocumentState(chunkDialogFile) ?? statusLabel(displayStatus(chunkDialogFile), chunkDialogFile.enabled)
                : "-"
            }}</strong>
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
              <strong>{{ chunk.chunk_type || "文本" }} · {{ chunk.source_span || (chunk.page ? `第 ${chunk.page} 页` : "—") }}</strong>
              <p>{{ chunk.text_preview }}</p>
            </li>
          </ol>
          <p v-else class="empty-text">暂无切片详情。</p>
        </div>
      </section>
    </div>

  </section>
</template>

<style scoped>
.knowledge-page {
  --kb-bg: var(--c-bg);
  --kb-surface: var(--c-surface-soft);
  --kb-surface-soft: var(--c-surface-2);
  --kb-border: var(--c-border);
  --kb-border-strong: var(--c-border-strong);
  --kb-text: var(--c-text);
  --kb-sub: var(--c-text-sub);
  --kb-muted: var(--c-text-sub);
  --kb-green: var(--c-brand);
  --kb-green-soft: var(--c-brand-soft);
  --kb-blue-soft: var(--c-info-soft);
  --kb-amber: var(--c-warning);
  --kb-amber-soft: var(--c-warning-soft);
  --kb-red: var(--c-danger);
  --kb-red-soft: var(--c-danger-soft);
  --kb-shadow: var(--panel-shadow);

  min-height: 100%;
  background: transparent;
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
  min-height: 104px;
  border-bottom: 1px solid var(--kb-border-strong);
  padding: 4px 0 20px;
}



.kb-hero h1,
.detail-title h1 {
  margin: 8px 0;
  color: var(--kb-text);
  font-family: var(--font-display, var(--font-sans));
  font-size: clamp(26px, 2.2vw, 32px);
  line-height: 1.12;
  letter-spacing: 0;
  text-wrap: balance;
}

.kb-hero p {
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

.kb-summary {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 8px 24px;
  color: var(--kb-sub);
  font-size: var(--text-body);
  margin-bottom: 16px;
}

.kb-summary strong {
  color: var(--kb-text);
  font-variant-numeric: tabular-nums;
}

.kb-summary .release-status {
  margin-left: auto;
  color: var(--c-success);
}

.archive-list { margin: 0; padding: 0 20px; border: 1px solid var(--c-border); border-radius: 14px; background: var(--c-surface); }
.archive-list li { display: flex; align-items: center; gap: 16px; padding: 16px 0; }
.archive-list li + li { border-top: 1px solid var(--c-border); }
.archive-list li div { display: grid; gap: 4px; flex: 1; min-width: 0; overflow-wrap: anywhere; }
.archive-list span { font-size: var(--text-label); color: var(--c-text-sub); }
.archive-list .purge { color: var(--c-danger); }
.space-grid {
  display: grid;
  grid-template-columns: repeat(5, minmax(0, 1fr));
  justify-content: start;
  gap: 16px;
  margin-top: 24px;
}

.space-card,
.create-space-card,
.file-card,
.chunk-card,
.task-card {
  border: 1px solid var(--kb-border);
  border-radius: 14px;
  background: var(--kb-surface);
  box-shadow: var(--panel-shadow-soft);
}

.space-card {
  position: relative;
  display: grid;
  gap: 10px;
  min-height: 246px;
  padding: 16px;
  cursor: pointer;
  overflow: hidden;
  transition:
    transform 0.22s ease,
    border-color 0.22s ease,
    box-shadow 0.22s ease,
    background 0.22s ease;
}

.readable-space-card.is-linked {
  border-color: var(--c-brand);
  box-shadow: 0 0 0 2px var(--c-brand-soft);
}

.space-card:not(.readable-space-card) {
  grid-template-rows: auto auto 1fr auto auto;
}

.space-card:hover,
.space-card:focus-visible {
  transform: translateY(-3px);
  border-color: var(--kb-border-strong);
  background: var(--c-interactive-hover);
  box-shadow: var(--kb-shadow);
  outline: var(--focus-outline);
  outline-offset: 3px;
}

.readable-space-grid {
  grid-template-columns: repeat(5, minmax(0, 1fr));
}

.readable-space-card {
  min-height: 278px;
  cursor: default;
}

.readable-space-card:hover {
  transform: none;
}

.readable-grant {
  display: block;
  margin-bottom: 6px;
  color: var(--c-brand-link);
  font-size: var(--text-caption);
  font-weight: var(--weight-semibold);
}

.readable-tags {
  display: flex;
  flex-wrap: wrap;
  gap: 7px;
}

.readable-tags span {
  border: 1px solid rgba(var(--c-brand-rgb, 47, 109, 85), 0.16);
  border-radius: 999px;
  background: var(--kb-green-soft);
  color: var(--c-brand-link);
  padding: 5px 9px;
  font-size: var(--text-caption);
}

.readable-chat-link {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  border: 0;
  background: transparent;
  color: var(--c-brand-link);
  padding: 5px 0;
  font-size: var(--text-label);
  font-weight: var(--weight-semibold);
}

.readable-chat-link:hover {
  text-decoration: underline;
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
  width: 42px;
  height: 42px;
  border-radius: 10px;
  background: var(--kb-green-soft);
  color: var(--c-brand-link);
  transition:
    transform 0.22s ease,
    box-shadow 0.22s ease;
}

.space-card:hover .space-icon,
.space-card:focus-visible .space-icon {
  transform: scale(1.06);
  box-shadow: 0 10px 24px rgba(var(--c-brand-rgb, 47, 109, 85), 0.13);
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
  background: var(--kb-surface-soft);
  color: var(--kb-sub);
  padding: 0 10px;
  font-size: var(--text-caption);
  font-weight: var(--weight-semibold);
}

.space-badge.public {
  border-color: rgba(var(--c-brand-rgb, 47, 109, 85), 0.18);
  background: var(--kb-green-soft);
  color: var(--c-brand-link);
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
  color: var(--c-brand-link);
}

.space-card h2,
.create-space-card h2,
.section-head h2 {
  margin: 0;
  color: var(--kb-text);
  font-family: var(--font-display, var(--font-sans));
  font-size: var(--text-section);
  line-height: 1.35;
}

.space-card h2,
.create-space-card h2 {
  overflow-wrap: anywhere;
}

.space-card p,
.create-space-card p,
.section-head p {
  margin: 0;
  color: var(--kb-sub);
  font-size: var(--text-label);
  line-height: 1.5;
}

.space-description {
  display: -webkit-box;
  overflow: hidden;
  min-height: 39px;
  -webkit-box-orient: vertical;
  -webkit-line-clamp: 2;
}

.description-unavailable {
  color: var(--kb-muted);
}

.space-metrics {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 10px;
}

.space-metrics span {
  border: 1px solid var(--kb-border);
  border-radius: 8px;
  background: var(--kb-surface-soft);
  padding: 8px 10px;
}

.space-metrics small,
.space-card footer span {
  display: block;
  color: var(--kb-muted);
  font-size: var(--text-caption);
}

.space-metrics strong {
  display: block;
  margin-top: 4px;
  color: var(--kb-text);
  font-size: var(--text-section);
}

.space-metrics .retrieval-status {
  font-size: 17px;
}

.retrieval-status.active {
  color: var(--c-success);
}

.retrieval-status.pending {
  color: var(--kb-amber);
}

.retrieval-status.loading,
.retrieval-status.unpublished,
.retrieval-status.unknown {
  color: var(--kb-sub);
}

.space-card footer {
  display: flex;
  align-items: center;
  justify-content: space-between;
  margin-top: auto;
  border-top: 1px solid var(--kb-border);
  padding-top: 10px;
}

.space-card footer b {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  color: var(--c-brand-link);
  font-size: var(--text-label);
}

.create-space-card {
  position: relative;
  display: grid;
  align-content: center;
  justify-items: center;
  gap: 12px;
  min-height: 246px;
  border-style: dashed;
  border-width: 1px;
  border-color: var(--kb-border-strong);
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
  transform: translateY(-3px);
  border-color: var(--kb-green);
  background: var(--kb-surface);
  box-shadow: var(--kb-shadow);
  outline: none;
}

.create-space-card .create-plus {
  width: 64px;
  height: 64px;
  border-radius: 50%;
  background: var(--kb-green-soft);
  color: var(--c-brand-link);
}



.knowledge-page button:focus-visible,
.knowledge-page [role="button"]:focus-visible {
  outline: var(--focus-outline);
  outline-offset: 3px;
}

.chunk-dialog-backdrop {
  position: fixed;
  inset: 0;
  z-index: 80;
  display: grid;
  place-items: center;
  background: rgba(31, 35, 31, 0.32);
  padding: 24px;
}

.chunk-dialog {
  display: grid;
  gap: 16px;
  width: min(520px, 100%);
  border: 1px solid rgba(255, 255, 255, 0.72);
  border-radius: 12px;
  background: var(--kb-surface);
  box-shadow: 0 28px 72px rgba(31, 35, 31, 0.24);
  padding: 22px;
}

.chunk-dialog {
  width: min(860px, calc(100vw - 40px));
  max-height: min(760px, calc(100vh - 48px));
  grid-template-rows: auto auto minmax(0, 1fr);
}

.publish-dialog {
  --console-card-bg: var(--c-surface);
  --console-text-primary: var(--kb-text);
  --console-border: var(--kb-border);
  --console-neutral-soft: var(--c-surface-2);
  --console-primary: var(--c-brand);
  font-size: var(--text-body);
}
.publish-dialog :deep(.dialog-body), .publish-workspace, .topic-panel, .topic-preview {
  display: flex;
  flex-direction: column;
  min-height: 0;
}
.publish-dialog :deep(.dialog-body) { padding: 0; overflow: hidden; }
.publish-dialog :deep(footer button), .publish-nav button, .topic-row button, .topic-search {
  display: inline-flex;
  align-items: center;
  gap: 7px;
}
.publish-nav {
  display: flex;
  align-items: center;
  gap: 24px;
  padding: 0 24px;
  border-bottom: 1px solid var(--kb-border);
}
.publish-nav button, .topic-row button, .topic-feedback button {
  background: transparent;
  border: 0;
  padding: 0;
  font: inherit;
  color: var(--c-brand-link);
  cursor: pointer;
}
.publish-nav button {
  min-height: 56px;
  color: var(--kb-sub);
  border-block: 2px solid transparent;
}
.publish-nav button[aria-pressed="true"] {
  color: var(--c-brand-link);
  font-weight: var(--weight-semibold);
  border-bottom-color: var(--c-brand);
}
.publish-nav span, .publish-summary, .revision, .topic-columns {
  color: var(--kb-sub);
  font-size: var(--text-label);
  font-weight: var(--weight-regular);
  font-variant-numeric: tabular-nums;
}
.topic-search { margin-left: auto; width: 200px; padding-inline: 12px; color: var(--kb-sub); }
.topic-search input { width: 100%; min-width: 0; }
.publish-summary { margin-right: auto; }
.publish-settings, .topic-list, .topic-full-text {
  overflow: auto;
  overscroll-behavior: contain;
  scrollbar-width: thin;
  scrollbar-color: var(--kb-border-strong) transparent;
}
.publish-settings { display: grid; gap: 20px; padding: 24px; }
.embedding-setting {
  display: flex;
  align-items: center;
  gap: 16px;
  flex-wrap: wrap;
}
.embedding-setting span { color: var(--kb-sub); }
.embedding-setting > :last-child { margin-left: auto; }
.topic-panel { height: min(480px, 58vh); }
.topic-preview { max-height: 64vh; }
.topic-list { scroll-padding-top: 40px; }
.topic-row {
  display: grid;
  grid-template-columns: minmax(0, 2fr) 42px minmax(0, 3fr);
  align-items: center;
  gap: 20px;
  padding: 9px 24px;
  border-bottom: 1px solid var(--kb-border);
}
.topic-row.with-preview { grid-template-columns: minmax(0, 2fr) 42px minmax(0, 3fr) 88px; }
.topic-row.with-preview > :last-child { justify-self: end; }
.topic-row input { width: 100%; min-width: 0; }
.topic-row input::placeholder, .topic-search input::placeholder { color: var(--c-text-muted); opacity: 1; }
.topic-columns {
  position: sticky;
  top: 0;
  z-index: 1;
  background: var(--c-surface-2);
}
.topic-name { display: flex; align-items: center; gap: 9px; }
.topic-name span { overflow: hidden; white-space: nowrap; text-overflow: ellipsis; }
.topic-name svg { flex: none; color: var(--kb-sub); }
.revision { text-align: center; }
.topic-row button { min-height: 36px; font-size: var(--text-label); }
.topic-row button:disabled { opacity: .55; cursor: not-allowed; }
.topic-row:focus-within { background: var(--kb-surface); }
@media (hover: hover) {
  .topic-row:not(.topic-columns):hover { background: var(--kb-surface); }
  .topic-row button:enabled:hover, .topic-feedback button:hover { text-decoration: underline; text-underline-offset: 4px; }
  .publish-nav button:hover { color: var(--c-brand-link); }
}
.topic-feedback, .publish-dialog-error {
  padding: 10px 24px;
  color: var(--kb-amber);
  background: var(--kb-amber-soft);
  font-size: var(--text-label);
}
.review-notice { color: var(--kb-text); background: var(--kb-surface-soft); }
.topic-feedback button { margin-left: 12px; }
.topic-empty { padding: 28px; text-align: center; color: var(--kb-sub); }
.topic-preview { gap: 12px; padding: 20px 24px; }
.topic-preview h3, .topic-preview p { margin: 0; line-height: 1.6; }
.topic-preview p { color: var(--kb-sub); }
.topic-full-text {
  margin: 0;
  padding: 16px;
  border-radius: var(--r-md);
  background: var(--kb-surface);
  white-space: pre-wrap;
  overflow-wrap: anywhere;
  font: inherit;
  line-height: 1.8;
}
@media (max-width: 760px) {
  .publish-nav { flex-wrap: wrap; gap: 0 16px; }
  .topic-search { width: 100%; margin-bottom: 10px; }
  .topic-row, .topic-row.with-preview { grid-template-columns: minmax(0, 1fr) auto; gap: 6px; }
  .topic-row .revision::before { content: "修订 "; }
  .topic-columns { display: none; }
}

.chunk-dialog header {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 14px;
}


.chunk-dialog header span {
  color: var(--c-brand-link);
  font-size: var(--text-caption);
  font-weight: var(--weight-semibold);
  letter-spacing: 0.12em;
  text-transform: uppercase;
}

.chunk-dialog h2 {
  margin: 0;
}

.chunk-dialog h2 {
  margin-top: 6px;
  color: var(--kb-text);
  font-size: var(--text-title);
  line-height: 1.22;
}

.chunk-dialog p {
  margin: 6px 0 0;
  color: var(--kb-sub);
  font-size: var(--text-label);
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
  background: var(--kb-surface-soft);
  padding: 12px;
}

.chunk-dialog-meta small {
  display: block;
  color: var(--kb-muted);
  font-size: var(--text-caption);
}

.chunk-dialog-meta strong {
  display: block;
  margin-top: 4px;
  color: var(--kb-text);
  font-size: var(--text-section);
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
  background: var(--kb-surface-soft);
  padding: 12px;
}

.chunk-dialog-list strong {
  color: var(--kb-text);
  font-size: var(--text-caption);
}

.chunk-dialog-list p {
  white-space: pre-wrap;
  overflow-wrap: anywhere;
  margin-top: 7px;
  color: var(--kb-sub);
  font-size: var(--text-label);
  line-height: 1.65;
}


.dialog-close {
  flex: none;
  width: 34px;
  height: 34px;
  border: 1px solid var(--kb-border);
  border-radius: 8px;
  background: var(--c-surface);
  color: var(--kb-sub);
  font-size: 22px;
  line-height: 1;
}

.dialog-close:hover {
  border-color: var(--kb-border-strong);
  background: var(--kb-green-soft);
  color: var(--c-brand-link);
}

.create-space-card input {
  height: 38px;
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
  font-size: var(--text-label);
  font-weight: var(--weight-semibold);
}

.create-space-card button,
.primary-btn {
  border: 1px solid var(--kb-green);
  background: var(--kb-green);
  color: var(--c-on-brand, #fff);
  box-shadow: 0 10px 20px rgba(var(--c-brand-rgb, 47, 109, 85), 0.14);
}

.create-space-card button:disabled,
.primary-btn:disabled {
  border-color: var(--kb-border-strong);
  background: var(--kb-surface-soft);
  color: var(--kb-muted);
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
  color: var(--c-brand-link);
}

.detail-hero {
  min-height: 0;
  border: 0;
  padding-bottom: 10px;
}

.detail-nav {
  display: flex;
  gap: 24px;
  margin-bottom: 16px;
  border-bottom: 1px solid var(--kb-border);
}

.detail-nav button {
  padding: 10px 2px;
  border: 0;
  border-bottom: 2px solid transparent;
  background: transparent;
  color: var(--kb-sub);
  font-size: var(--text-body);
  font-weight: var(--weight-semibold);
}

.detail-nav button:hover,
.detail-nav button[aria-pressed="true"] {
  color: var(--c-brand-link);
  border-bottom-color: currentColor;
}

.archive-table { min-width: 660px; }
.archive-table th { height: 40px; }
.archive-table td { height: 48px; }
.archive-table tr:last-child td { border-bottom: 0; }
.archive-table .archive-date { width: 200px; }
.archive-table time { font-variant-numeric: tabular-nums; }
.archive-table .archive-controls { width: 184px; text-align: center; }

.archive-name {
  display: flex;
  align-items: center;
  gap: 10px;
  padding-block: 8px;
  color: var(--kb-text);
  overflow-wrap: anywhere;
}
.archive-name svg { flex: none; color: var(--kb-sub); }
.archive-name small { flex: none; color: var(--kb-amber); }

.archive-state {
  display: grid;
  justify-items: center;
  gap: 12px;
  padding: 48px 0;
  color: var(--kb-sub);
  font-size: var(--text-label);
}

.archive-actions {
  display: flex;
  align-items: center;
  justify-content: center;
  gap: 8px;
}

.archive-actions .ghost-btn {
  height: 36px;
  padding-inline: 12px;
}

.archive-actions .purge {
  border-color: transparent;
  background: transparent;
  color: var(--kb-red);
}

.archive-actions .purge:hover { background: var(--kb-red-soft); }
.file-archive .table-pagination { justify-content: flex-end; }

.detail-title {
  flex: 1;
  min-width: 0;
}

.upload-panel {
  display: grid;
  grid-template-columns: minmax(0, 1fr);
  gap: 10px;
  margin-bottom: 16px;
}

.file-input {
  display: none;
}

.upload-area {
  display: grid;
  grid-template-columns: 44px minmax(0, 1fr) auto;
  gap: 12px;
  align-items: center;
  min-height: 80px;
  border: 1px dashed rgba(var(--c-brand-rgb, 47, 109, 85), 0.34);
  border-radius: 8px;
  background: var(--kb-surface);
  color: var(--kb-text);
  padding: 16px;
  text-align: left;
}

.upload-icon {
  display: grid;
  place-items: center;
  width: 44px;
  height: 44px;
  border-radius: 8px;
  background: var(--kb-green-soft);
  color: var(--c-brand-link);
}

.upload-copy {
  display: grid;
  gap: 4px;
}

.upload-copy small {
  color: var(--kb-muted);
}

.upload-action {
  justify-self: start;
  border: 1px solid var(--kb-border-strong);
  border-radius: 8px;
  background: var(--c-surface);
  color: var(--kb-text);
  padding: 8px 12px;
  font-size: var(--text-label);
  font-weight: var(--weight-semibold);
}

.upload-panel.dragging .upload-area,
.upload-area:hover:not(:disabled) {
  border-color: var(--kb-green);
  background: var(--kb-green-soft);
}

.upload-area:focus-visible {
  outline: var(--focus-outline);
  outline-offset: 3px;
}

.upload-panel.disabled .upload-area {
  opacity: 0.68;
}

.upload-queue {
  min-width: 0;
  border: 1px solid var(--kb-border);
  border-radius: 10px;
  background: var(--kb-surface);
  padding: 12px;
}

.upload-queue > header {
  display: flex;
  flex-wrap: wrap;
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
  font-size: var(--text-label);
}

.upload-queue > header span {
  color: var(--kb-muted);
  font-size: var(--text-caption);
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
  background: var(--c-surface);
  color: var(--kb-sub);
  padding: 0 10px;
  font-size: var(--text-caption);
  font-weight: var(--weight-semibold);
}

.queue-actions button:hover:not(:disabled) {
  border-color: var(--kb-border-strong);
  background: var(--kb-green-soft);
  color: var(--c-brand-link);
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
  background: var(--kb-surface-soft);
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
  font-size: var(--text-caption);
  line-height: 1.4;
}

.queue-file small {
  color: var(--kb-muted);
  font-size: var(--text-caption);
}

.queue-status {
  border-radius: 999px;
  background: var(--kb-surface-soft);
  color: var(--kb-sub);
  padding: 4px 8px;
  font-size: var(--text-caption);
  font-weight: var(--weight-semibold);
  white-space: nowrap;
}

.queue-status.uploading {
  background: var(--kb-amber-soft);
  color: var(--kb-amber);
}

.queue-status.submitted {
  background: var(--kb-green-soft);
  color: var(--c-brand-link);
}

.queue-status.failed {
  background: var(--kb-red-soft);
  color: var(--kb-red);
}

.queue-error {
  grid-column: 2 / -1;
  color: var(--kb-red);
  font-size: var(--text-caption);
  line-height: 1.45;
}

.workbench-grid {
  display: grid;
  grid-template-columns: minmax(0, 1fr);
  gap: 16px;
  margin-bottom: 16px;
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
  font-size: var(--text-caption);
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
  font-size: var(--text-caption);
  font-weight: var(--weight-semibold);
}

.table-pagination button:hover:not(:disabled) {
  border-color: var(--kb-border-strong);
  background: var(--kb-green-soft);
  color: var(--c-brand-link);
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
  font-size: var(--text-label);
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
  font-weight: var(--weight-semibold);
}

tbody tr:hover,
tbody tr.active {
  background: var(--kb-green-soft);
}

tbody tr.disabled {
  opacity: 0.68;
}

.file-table { min-width: 1020px; }
.file-table .size-col { width: 96px; }
.file-table .status-col { width: 132px; }
.file-table .method-col { width: 138px; }
.file-table .chunks-col { width: calc(5em + 32px); }
.file-table .upload-time-col { width: 170px; }
.file-table .enable-col { width: 76px; }
.file-table .action-col { width: 164px; }
.file-name-col { padding-inline-start: calc(12px + 17px + 10px); }
.file-cell-center,
.control-heading,
.enable-cell {
  text-align: center;
}

.file-chunks-cell {
  text-align: center;
  white-space: nowrap;
  font-variant-numeric: tabular-nums;
}

.release-file-note {
  display: inline-flex;
  align-items: center;
  min-height: 26px;
  border-radius: 999px;
  padding: 0 10px;
  background: var(--kb-green-soft);
  color: var(--c-brand-link);
  font-size: var(--text-caption);
  font-weight: var(--weight-semibold);
  white-space: nowrap;
}

.release-file-note.pending {
  background: var(--kb-amber-soft);
  color: var(--kb-amber);
}

.file-label {
  display: flex;
  align-items: center;
  gap: 10px;
  color: var(--kb-text);
}
.file-label > svg { flex: none; }

.file-name-cell span,
.file-name-cell strong {
  display: block;
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.file-name-cell span {
  flex: 1;
}

td small {
  margin-top: 3px;
  color: var(--kb-muted);
  font-size: var(--text-caption);
}

.parse-method {
  display: block;
  color: var(--kb-text);
  font-weight: var(--weight-semibold);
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
  font-size: var(--text-caption);
  font-weight: var(--weight-semibold);
}

.status.success {
  background: var(--kb-green-soft);
  color: var(--c-brand-link);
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

.file-actions {
  display: flex;
  align-items: center;
  justify-content: center;
  gap: 6px;
  white-space: nowrap;
}

.enable-switch {
  position: relative;
  display: inline-flex;
  width: 38px;
  height: 22px;
  border: 0;
  border-radius: 999px;
  background: var(--kb-border-strong);
  padding: 0;
  vertical-align: middle;
  box-shadow: inset 0 0 0 1px rgba(31, 35, 31, 0.08);
  transition:
    background 0.16s ease,
    box-shadow 0.16s ease;
}

.enable-switch.active {
  background: var(--kb-green);
  box-shadow: inset 0 0 0 1px rgba(12, 129, 109, 0.12);
}

.enable-switch:focus-visible {
  outline: var(--focus-outline);
  outline-offset: 3px;
}

.switch-knob {
  position: absolute;
  top: 3px;
  left: 3px;
  width: 16px;
  height: 16px;
  border-radius: 999px;
  background: var(--kb-surface);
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
  font-size: var(--text-label);
}

.chunk-summary strong {
  color: var(--c-brand-link);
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
  background: var(--kb-surface-soft);
  padding: 10px;
}

.quality-grid span {
  color: var(--kb-muted);
  font-size: var(--text-caption);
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
  font-size: var(--text-caption);
}

.chunk-list p,
.empty-text {
  margin: 6px 0 0;
  color: var(--kb-sub);
  font-size: var(--text-caption);
  line-height: 1.55;
}

.danger-text {
  color: var(--kb-red);
}

.publish-banner {
  display: grid;
  grid-template-columns: 42px minmax(0, 1fr) auto;
  align-items: center;
  gap: 12px;
  margin-bottom: 16px;
  border: 1px solid var(--kb-border);
  border-radius: 10px;
  background: var(--kb-surface-soft);
  padding: 13px 14px;
}

.publish-banner.ready {
  border-color: rgba(155, 107, 36, 0.22);
  background: var(--kb-amber-soft);
}

.publish-banner.danger {
  border-color: rgba(159, 63, 50, 0.2);
  background: var(--kb-red-soft);
}

.task-history-error {
  margin: -4px 0 12px;
  border: 1px solid rgba(159, 63, 50, 0.18);
  border-radius: 8px;
  background: var(--kb-red-soft);
  color: var(--kb-red);
  padding: 9px 11px;
  font-size: var(--text-caption);
}

.publish-icon {
  display: grid;
  place-items: center;
  width: 42px;
  height: 42px;
  border-radius: 10px;
  background: var(--kb-surface);
  color: var(--c-brand-link);
}

.publish-banner strong {
  color: var(--kb-text);
  font-size: var(--text-body);
}

.publish-banner p {
  margin: 3px 0 0;
  color: var(--kb-sub);
  font-size: var(--text-caption);
  line-height: 1.5;
}

.publish-btn {
  min-width: 142px;
}

.legacy-import-btn {
  min-width: 190px;
}

.publish-working {
  display: inline-flex;
  align-items: center;
  gap: 7px;
  color: var(--c-brand-link);
  font-size: var(--text-caption);
  font-weight: var(--weight-semibold);
}

.publish-working svg,
.legacy-import-btn .spin,
.publish-dialog .spin {
  animation: publish-spin 1s linear infinite;
}

@keyframes publish-spin {
  to {
    transform: rotate(360deg);
  }
}

.profile-form {
  display: grid;
  gap: 14px;
}

.profile-suggestion-state {
  display: grid;
  grid-template-columns: 20px minmax(0, 1fr) auto;
  gap: 10px;
  align-items: start;
  min-height: 66px;
  border: 1px solid var(--kb-border);
  border-radius: 9px;
  background: var(--kb-surface-soft);
  color: var(--c-brand-link);
  padding: 12px 14px;
}

.profile-suggestion-state.ready {
  border-color: rgba(var(--c-brand-rgb, 47, 109, 85), 0.2);
  background: var(--kb-green-soft);
}

.profile-suggestion-state.warning {
  border-color: rgba(184, 112, 34, 0.22);
  background: var(--kb-amber-soft);
  color: var(--kb-amber);
}

.profile-suggestion-state strong {
  color: var(--kb-text);
  font-size: var(--text-label);
}

.profile-suggestion-state p {
  margin: 4px 0 0;
  color: var(--kb-sub);
  font-size: var(--text-caption);
  line-height: 1.55;
}

.profile-suggestion-title {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  align-items: center;
}

.profile-suggestion-title span {
  border-radius: 999px;
  padding: 2px 8px;
  font-size: var(--text-caption);
  font-weight: var(--weight-semibold);
}

.confidence-high {
  background: rgba(var(--c-brand-rgb, 47, 109, 85), 0.12);
  color: var(--c-brand-link);
}

.confidence-medium {
  background: var(--kb-amber-soft);
  color: var(--kb-amber);
}

.confidence-low {
  background: var(--kb-red-soft);
  color: var(--kb-red);
}

.profile-regenerate-btn {
  min-width: 82px;
  height: 32px;
  padding: 0 10px;
  font-size: var(--text-caption);
}

.profile-review-notes {
  border: 1px solid rgba(184, 112, 34, 0.2);
  border-radius: 9px;
  background: var(--kb-amber-soft);
  color: var(--kb-sub);
  padding: 11px 13px;
  font-size: var(--text-caption);
}

.profile-review-notes strong {
  display: flex;
  align-items: center;
  gap: 6px;
  color: var(--kb-amber);
}

.profile-review-notes ul {
  margin: 7px 0 0 20px;
  padding: 0;
  line-height: 1.6;
}

.profile-form label {
  display: grid;
  gap: 7px;
  color: var(--kb-sub);
  font-size: var(--text-caption);
  font-weight: var(--weight-semibold);
}

.profile-form input:not([type="checkbox"]),
.profile-form textarea {
  width: 100%;
}

.profile-form select {
  width: 100%;
  border: 1px solid var(--kb-border);
  border-radius: 8px;
  outline: none;
  background: var(--c-surface);
  color: var(--kb-text);
  padding: 10px 12px;
  font: inherit;
  font-weight: var(--weight-regular);
}

.profile-form textarea {
  min-height: 108px;
  resize: vertical;
}

.profile-form select:focus {
  border-color: var(--kb-border-strong);
  box-shadow: 0 0 0 3px rgba(var(--c-brand-rgb, 47, 109, 85), 0.08);
}

.profile-classification-fields {
  display: grid;
  gap: 13px;
}

.profile-confirmation {
  display: flex !important;
  grid-template-columns: none;
  align-items: flex-start;
  gap: 9px !important;
  border-radius: 8px;
  background: var(--kb-green-soft);
  padding: 11px 12px;
}

.profile-confirmation input {
  width: 16px;
  height: 16px;
  margin: 1px 0 0;
  accent-color: var(--kb-green);
}

.publish-dialog-error {
  margin: 0;
  background: var(--kb-red-soft);
  color: var(--kb-red);
}

.task-table table {
  min-width: 900px;
}

.task-table th:not(:first-child),
.task-table td:not(:first-child) {
  text-align: center;
}

.task-table .progress-cell {
  justify-content: center;
}

.task-table th:not(:first-child),
.task-table td:not(:first-child) {
  text-align: center;
}

.task-table .progress-cell {
  justify-content: center;
}

.task-identity {
  display: grid;
  min-width: 0;
  gap: 3px;
}

.task-identity strong,
.task-identity small {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.task-identity strong {
  color: var(--kb-text);
  font-size: var(--text-caption);
}

.task-identity small {
  color: var(--kb-muted);
  font-size: var(--text-caption);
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
  background: var(--kb-green);
  transition: width 0.28s ease;
}

.progress-cell b {
  color: var(--kb-sub);
  font-size: var(--text-caption);
}

.empty-overview {
  display: grid;
  grid-column: 1 / -1;
  place-items: center;
  gap: 9px;
  min-height: 190px;
  border: 1px solid var(--kb-border);
  border-radius: 14px;
  background: var(--kb-surface);
  color: var(--kb-muted);
  padding: 28px;
  text-align: center;
}

.empty-overview strong {
  color: var(--kb-text);
  font-size: var(--text-chat);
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
  color: var(--c-brand-link);
}

@media (max-width: 1680px) {
  .space-grid,
  .readable-space-grid {
    grid-template-columns: repeat(4, minmax(0, 1fr));
  }
}

@media (max-width: 1320px) {
  .space-grid,
  .readable-space-grid {
    grid-template-columns: repeat(3, minmax(0, 1fr));
  }

  .workbench-grid:has(.chunk-card) {
    grid-template-columns: 1fr;
  }

}

@media (max-width: 560px) {
  .upload-area {
    grid-template-columns: 44px minmax(0, 1fr);
    padding: 12px;
  }

  .upload-action {
    grid-column: 2;
  }
}

</style>
