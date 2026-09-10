<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, watch } from "vue";
import { useRoute, useRouter } from "vue-router";
import { Paperclip } from "@lucide/vue";

import ChatContainer from "@/components/ChatContainer.vue";
import SessionRail from "@/components/SessionRail.vue";
import ChatEvidencePanel from "@/components/chat-home/ChatEvidencePanel.vue";
import DialogueComposer from "@/components/dialogue/DialogueComposer.vue";
import SessionAttachmentDrawer from "@/components/dialogue/SessionAttachmentDrawer.vue";
import DialogueWorkspaceSettings from "@/components/dialogue/DialogueWorkspaceSettings.vue";
import { requestAnalyticsCapabilities } from "@/api/business";
import {
  cancelChatAttachmentJob,
  createChatAttachmentJob,
  deleteChatAttachment,
  fetchChatAttachment,
  getChatAttachmentCapability,
  getChatAttachmentJob,
  listChatAttachments,
  uploadChatAttachment,
} from "@/api/chatAttachments";
import { useResizableRail } from "@/composables/useResizableRail";
import { useDialogueStore } from "@/stores/dialogue";
import { useAuthStore } from "@/stores/auth";
import type { ChatMessage, TraceState } from "@/stores/chat";
import { useSessionsStore } from "@/stores/sessions";
import type {
  ChatAttachmentDraft,
  ChatAttachmentItem,
  ChatAttachmentJobV1,
  DialogueSubmitPayload,
} from "@/types/chatAttachments";
import type { CitationItem } from "@/types/events";
import type { RequestedAnalysisOutputRefV2 } from "@shared/chat";
import { buildDialoguePersonalization } from "@/utils/dialoguePersonalization";
import { chatAttachmentJobError } from "@/utils/chatAttachmentJobPresentation";
import { validateUploadFile } from "@/utils/uploadFileValidation";

const dialogue = useDialogueStore();
const auth = useAuthStore();
const sessions = useSessionsStore();
const route = useRoute();
const router = useRouter();
const draft = ref("");
const evidenceDrawerOpen = ref(false);
const selectedCitationId = ref<string | null>(null);
const previewCitationId = ref<string | null>(null);
const selectedEvidenceMessageId = ref<string | null>(null);
const composerAttachments = ref<ChatAttachmentDraft[]>([]);
const attachmentDrawerOpen = ref(false);
const sessionAttachments = ref<ChatAttachmentItem[]>([]);
const attachmentListLoading = ref(false);
const attachmentListError = ref("");
const deletingAttachmentRef = ref<string | null>(null);
const attachmentPreparationBusy = ref(false);
const examples = ref<string[]>([]);
const selectedHistoricalAnalysisRef = ref<RequestedAnalysisOutputRefV2 | null>(null);
const attachmentControllers = new Map<string, AbortController>();
let attachmentListRequest = 0;
let viewActive = true;
const workspaceRail = useResizableRail({
  storageKey: "app_workspace_sidebar_width",
  cssVar: "--workspace-sidebar-w",
  defaultWidth: 196,
  minWidth: 176,
  maxWidth: 260,
});

const dialogueSessions = computed(() => sessions.sessionsByType("dialogue"));
const hasMessages = computed(() => dialogue.messages.length > 0);
const attachmentUploadBusy = computed(
  () =>
    attachmentPreparationBusy.value ||
    composerAttachments.value.some((attachment) =>
      ["uploading", "processing"].includes(attachment.status),
    ),
);
const historySyncBlocked = computed(
  () => sessions.isHydrating || Boolean(sessions.hydrationError || dialogue.historyLoadError),
);
const historySyncMessage = computed(
  () => sessions.hydrationError || dialogue.historyLoadError,
);
const submissionError = computed(() => dialogue.submissionError);
const workspaceLocked = computed(
  () => dialogue.inputLocked || attachmentUploadBusy.value || historySyncBlocked.value,
);
const canUseAnalytics = computed(() => auth.hasCapability("business.analytics.execute"));
const canUseKnowledge = computed(() => auth.hasCapability("knowledge.query.execute"));
const dialogueGuide = computed(() =>
  buildDialoguePersonalization({
    departmentName: auth.user?.primary_department?.display_name,
    canUseKnowledge: canUseKnowledge.value,
    canUseAnalytics: canUseAnalytics.value,
  }),
);
const latestAssistant = computed<ChatMessage | null>(
  () => [...dialogue.messages].reverse().find((message) => message.role === "assistant") ?? null,
);
const evidenceAssistant = computed<ChatMessage | null>(() => {
  if (!selectedEvidenceMessageId.value) return latestAssistant.value;
  return (
    dialogue.messages.find(
      (message) => message.id === selectedEvidenceMessageId.value && message.role === "assistant",
    ) ?? latestAssistant.value
  );
});
const evidenceTrace = computed<TraceState>(() => {
  if (!selectedEvidenceMessageId.value) {
    return evidenceAssistant.value?.traceSnapshot ?? dialogue.trace;
  }
  return evidenceAssistant.value?.traceSnapshot ?? frozenMessageTrace(evidenceAssistant.value);
});
const selectedKnowledgeName = "已授权企业知识";
const evidenceIsStreaming = computed(
  () => dialogue.isStreaming && evidenceAssistant.value?.status === "streaming",
);
const composerHint = computed(() => {
  if (dialogue.routingPreference === "analytics") {
    return "已提交经营数据偏好；后端理解大脑会结合授权和能力决定实际处理路径。";
  }
  if (dialogue.routingPreference === "knowledge") {
    return "已提交企业知识偏好；系统会在当前账号获授权且已发布的知识中自动检索。";
  }
  return "问题会直接提交给后端理解大脑统一路由；需要知识时才会在授权资源内检索。";
});

watch(
  () => sessions.activeDialogueSessionId,
  (sessionId) => {
    clearComposerAttachments();
    dialogue.selectSession(sessionId);
    evidenceDrawerOpen.value = false;
    selectedCitationId.value = null;
    previewCitationId.value = null;
    selectedEvidenceMessageId.value = null;
    attachmentDrawerOpen.value = false;
    void loadSessionAttachments(sessionId);
  },
  { immediate: true },
);

watch(() => auth.identityRevision, () => {
  draft.value = "";
  clearComposerAttachments();
  attachmentListRequest += 1;
  sessionAttachments.value = [];
  attachmentListLoading.value = false;
  attachmentListError.value = "";
  attachmentPreparationBusy.value = false;
  deletingAttachmentRef.value = null;
  examples.value = [];
  selectedHistoricalAnalysisRef.value = null;
  evidenceDrawerOpen.value = false;
  attachmentDrawerOpen.value = false;
}, { flush: "sync" });

onBeforeUnmount(() => {
  viewActive = false;
  attachmentListRequest += 1;
  clearComposerAttachments();
});

function captureWorkspaceRequest(sessionId = sessions.activeDialogueSessionId): () => boolean {
  const revision = auth.identityRevision;
  return () => viewActive && revision === auth.identityRevision && sessionId === sessions.activeDialogueSessionId;
}

function createNewSession(): void {
  if (historySyncBlocked.value) return;
  const session = sessions.createSession("dialogue");
  dialogue.selectSession(session.id);
  draft.value = "";
  selectedHistoricalAnalysisRef.value = null;
}

function selectSession(sessionId: string): void {
  if (sessions.selectSession(sessionId, attachmentUploadBusy.value)) {
    dialogue.selectSession(sessionId);
    draft.value = "";
  }
}

function deleteSession(sessionId: string): void {
  const result = sessions.deleteSession(sessionId, dialogue.inputLocked);
  if (!result.deleted || !result.nextSessionId) {
    return;
  }
  dialogue.deleteSessionData(result.sessionId, result.nextSessionId);
  if (result.deletedWasActive) {
    draft.value = "";
    sessionAttachments.value = [];
  }
}

function renameSession(sessionId: string, title: string): void {
  sessions.renameSession(sessionId, title);
}

function useExample(prompt: string): void {
  draft.value = prompt;
}

function consumeHomeQuestion(): void {
  const query = typeof route.query.q === "string" ? route.query.q.trim() : "";
  if (!query || dialogue.isStreaming) return;
  draft.value = query;
  if (route.query.analysis === "selected") {
    selectedHistoricalAnalysisRef.value = readHistoricalAnalysisSelection();
  }
  const remainingQuery = { ...route.query };
  delete remainingQuery.q;
  delete remainingQuery.analysis;
  void router.replace({ query: remainingQuery });
}

async function reanalyzeAttachment(message: ChatMessage): Promise<void> {
  if (dialogue.inputLocked) return;
  const view = message.answerView;
  if (view?.schema_version !== "answer-view-model.v1") return;
  if (message.attachmentAnalysisRequest) {
    await dialogue.sendMessage(message.attachmentAnalysisRequest.message,
      message.attachmentAnalysisRequest.attachment_refs, undefined, true);
    return;
  }
  const index = dialogue.messages.findIndex((item) => item.id === message.id);
  const question = dialogue.messages.slice(0, index).reverse().find((item) => item.role === "user");
  const refs = [...new Set(view.citations
    .filter((item) => item.source_type === "temporary_attachment")
    .map((item) => item.file_id).filter((id): id is string => Boolean(id)))];
  if (question && refs.length) await dialogue.sendMessage(question.content, refs, undefined, true);
}

async function submit(message: string): Promise<void> {
  if (historySyncBlocked.value) return;
  const isCurrent = captureWorkspaceRequest();
  const active = sessions.activeSessionFor("dialogue");
  requestGeneratedTitle(active.id, active.title, message);
  evidenceDrawerOpen.value = false;
  selectedCitationId.value = null;
  previewCitationId.value = null;
  selectedEvidenceMessageId.value = null;
  const analysisRef = selectedHistoricalAnalysisRef.value ?? undefined;
  if (!(await dialogue.sendMessage(message, [], analysisRef)) && isCurrent()) {
    draft.value = message;
  } else if (isCurrent()) {
    selectedHistoricalAnalysisRef.value = null;
    sessionStorage.removeItem("report-analysis-selection-v1");
  }
}

async function submitWithAttachments(payload: DialogueSubmitPayload): Promise<void> {
  if (historySyncBlocked.value) return;
  const isCurrent = captureWorkspaceRequest();
  const attachmentRefs = [...payload.attachmentRefs];
  const submittedAttachments = [...composerAttachments.value];
  clearComposerAttachments();
  const active = sessions.activeSessionFor("dialogue");
  requestGeneratedTitle(active.id, active.title, payload.message);
  evidenceDrawerOpen.value = false;
  selectedCitationId.value = null;
  previewCitationId.value = null;
  selectedEvidenceMessageId.value = null;
  const analysisRef = selectedHistoricalAnalysisRef.value ?? undefined;
  if (!(await dialogue.sendMessage(payload.message, attachmentRefs, analysisRef)) && isCurrent()) {
    draft.value = payload.message;
    // The server rejected the turn before it accepted any attachment reference.
    // Keep the already uploaded drafts available for a deliberate retry.
    composerAttachments.value = submittedAttachments;
  } else if (isCurrent()) {
    selectedHistoricalAnalysisRef.value = null;
    sessionStorage.removeItem("report-analysis-selection-v1");
  }
}

function readHistoricalAnalysisSelection(): RequestedAnalysisOutputRefV2 | null {
  const raw = sessionStorage.getItem("report-analysis-selection-v1");
  if (!raw) return null;
  try {
    const value = JSON.parse(raw) as Partial<RequestedAnalysisOutputRefV2>;
    if (
      typeof value.artifact_id !== "string" ||
      value.artifact_schema_version !== "analysis-output-envelope.v2" ||
      !Number.isInteger(value.revision) ||
      Number(value.revision) < 1 ||
      typeof value.artifact_hash !== "string" ||
      !/^[0-9a-f]{64}$/.test(value.artifact_hash)
    ) {
      return null;
    }
    return value as RequestedAnalysisOutputRefV2;
  } catch {
    return null;
  }
}

async function retryHistorySync(): Promise<void> {
  const revision = auth.identityRevision;
  const hydrated = await sessions.ensureHydrated();
  if (!viewActive || revision !== auth.identityRevision) return;
  if (hydrated) {
    dialogue.selectSession(sessions.activeDialogueSessionId);
    await dialogue.retryHistoryLoad();
    return;
  }
  await dialogue.retryHistoryLoad();
}

function requestGeneratedTitle(sessionId: string, currentTitle: string, firstMessage: string): void {
  if (
    hasMessages.value ||
    !(currentTitle === "普通对话" || currentTitle.startsWith("智能对话 "))
  ) {
    return;
  }
  void sessions.generateTitleFromFirstMessage(sessionId, firstMessage, currentTitle);
}

async function handleFilesSelected(files: File[]): Promise<void> {
  // 没有选择文件、工作区不可操作或已有准备任务时，不再启动新的上传流程。
  if (!files.length || workspaceLocked.value || attachmentPreparationBusy.value) return;
  const validFiles: File[] = [];
  // 先逐个校验：不合规的文件立即显示错误，合规文件留待后续上传。
  for (const file of files) {
    const error = validateUploadFile(file);
    if (error) {
      composerAttachments.value.push(createAttachmentDraft(file, "error", error));
    } else {
      validFiles.push(file);
    }
  }
  if (!validFiles.length) return;

  // 接下来需要异步创建或确认会话，先锁定附件准备操作，避免重复发起。
  attachmentPreparationBusy.value = true;
  // 记录当前身份与工作区；await 期间用户可能切换账号、会话或离开页面。
  const revision = auth.identityRevision;
  const isOriginalWorkspaceCurrent = captureWorkspaceRequest();
  // 等待获得一个可持久化、可接收附件的会话 ID。
  const targetSessionId = await ensureAttachmentSession();
  // 身份或页面已变化时停止，避免把后续结果写入不再有效的界面。
  if (!viewActive || revision !== auth.identityRevision) return;
  // 会话准备结束，解除“正在准备附件”的界面状态。
  attachmentPreparationBusy.value = false;
  // 若会话已切换，不把文件上传到用户当前正在查看的另一个会话。
  if (targetSessionId && targetSessionId !== sessions.activeDialogueSessionId) return;
  // 新会话未创建成功且原工作区已变化时，也不能在旧上下文展示错误。
  if (!targetSessionId && !isOriginalWorkspaceCurrent()) return;
  if (!targetSessionId) {
    // 无法获得上传目标时，将每个原本合规的文件标记为失败，供用户重试。
    for (const file of validFiles) {
      composerAttachments.value.push(
        createAttachmentDraft(file, "error", "无法创建可上传的会话，请稍后重试"),
      );
    }
    return;
  }

  // 每个文件独立生成“上传中”草稿，并立即开始上传，多个文件可并发进行。
  const uploads = validFiles.map((file) => {
    const draft = createAttachmentDraft(file, "uploading");
    composerAttachments.value.push(draft);
    return uploadAttachment(targetSessionId, file, draft);
  });
  // 上传结束后再次确认目标会话仍是当前会话，防止过期结果覆盖新会话界面。
  const isCurrent = captureWorkspaceRequest(targetSessionId);
  // 等待全部上传结束；单个文件失败不会阻止其他文件完成。
  await Promise.allSettled(uploads);
  // 从服务端刷新附件列表，使界面状态与实际持久化结果一致。
  if (isCurrent()) await loadSessionAttachments(targetSessionId);
}

async function loadSessionAttachments(
  sessionId = sessions.activeDialogueSessionId,
): Promise<void> {
  const isCurrent = captureWorkspaceRequest(sessionId);
  if (!isCurrent()) return;
  const requestId = ++attachmentListRequest;
  if (!sessions.isPersistedSession(sessionId)) {
    sessionAttachments.value = [];
    attachmentListError.value = "";
    attachmentListLoading.value = false;
    return;
  }
  attachmentListLoading.value = true;
  attachmentListError.value = "";
  try {
    const items = await listChatAttachments(sessionId, auth.normalizedApiKey);
    if (requestId !== attachmentListRequest || !isCurrent()) {
      return;
    }
    sessionAttachments.value = items;
  } catch (error) {
    if (requestId !== attachmentListRequest || !isCurrent()) {
      return;
    }
    sessionAttachments.value = [];
    attachmentListError.value =
      error instanceof Error ? error.message : "会话附件暂时无法加载";
  } finally {
    if (requestId === attachmentListRequest && isCurrent()) {
      attachmentListLoading.value = false;
    }
  }
}

function openAttachmentDrawer(): void {
  evidenceDrawerOpen.value = false;
  attachmentDrawerOpen.value = true;
  void loadSessionAttachments();
}

async function previewAttachment(item: ChatAttachmentItem): Promise<void> {
  const isCurrent = captureWorkspaceRequest();
  const previewWindow = window.open("about:blank", "_blank");
  if (previewWindow) previewWindow.opener = null;
  try {
    const blob = await fetchChatAttachment(
      sessions.activeDialogueSessionId,
      item.attachment_ref,
      auth.normalizedApiKey,
    );
    if (!isCurrent()) {
      previewWindow?.close();
      return;
    }
    const url = URL.createObjectURL(blob);
    if (previewWindow) {
      previewWindow.location.replace(url);
    } else {
      const anchor = document.createElement("a");
      anchor.href = url;
      anchor.target = "_blank";
      anchor.rel = "noopener noreferrer";
      anchor.click();
    }
    window.setTimeout(() => URL.revokeObjectURL(url), 60_000);
  } catch (error) {
    previewWindow?.close();
    if (!isCurrent()) return;
    window.alert(error instanceof Error ? error.message : "附件暂时无法打开");
  }
}

async function downloadAttachment(item: ChatAttachmentItem): Promise<void> {
  const isCurrent = captureWorkspaceRequest();
  try {
    const blob = await fetchChatAttachment(
      sessions.activeDialogueSessionId,
      item.attachment_ref,
      auth.normalizedApiKey,
    );
    if (!isCurrent()) return;
    const url = URL.createObjectURL(blob);
    const anchor = document.createElement("a");
    anchor.href = url;
    anchor.download = item.file_name;
    anchor.click();
    URL.revokeObjectURL(url);
  } catch (error) {
    if (!isCurrent()) return;
    window.alert(error instanceof Error ? error.message : "附件暂时无法下载");
  }
}

async function removeSessionAttachment(item: ChatAttachmentItem): Promise<void> {
  const isCurrent = captureWorkspaceRequest();
  deletingAttachmentRef.value = item.attachment_ref;
  try {
    await deleteChatAttachment(
      sessions.activeDialogueSessionId,
      item.attachment_ref,
      auth.normalizedApiKey,
    );
    if (!isCurrent()) return;
    sessionAttachments.value = sessionAttachments.value.filter(
      (attachment) => attachment.attachment_ref !== item.attachment_ref,
    );
    composerAttachments.value = composerAttachments.value.filter(
      (attachment) => attachment.attachmentRef !== item.attachment_ref,
    );
  } catch (error) {
    if (!isCurrent()) return;
    window.alert(error instanceof Error ? error.message : "附件暂时无法删除");
  } finally {
    if (isCurrent()) deletingAttachmentRef.value = null;
  }
}

async function ensureAttachmentSession(): Promise<string | null> {
  const isCurrent = captureWorkspaceRequest();
  let active = sessions.activeSessionFor("dialogue");
  const persisted = await sessions.ensurePersistedSession(active.id);
  if (!isCurrent()) return null;
  if (persisted) return active.id;
  if (active.id !== "dialogue-default") return null;

  active = sessions.createSession("dialogue");
  dialogue.selectSession(active.id);
  const isCreatedSessionCurrent = captureWorkspaceRequest(active.id);
  return (await sessions.ensurePersistedSession(active.id)) && isCreatedSessionCurrent() ? active.id : null;
}

async function uploadAttachment(
  targetSessionId: string,
  file: File,
  draft: ChatAttachmentDraft,
): Promise<void> {
  const isCurrent = captureWorkspaceRequest(targetSessionId);
  const controller = new AbortController();
  attachmentControllers.set(draft.id, controller);
  draft.sessionId = targetSessionId;
  try {
    const options = {
      apiKey: auth.normalizedApiKey,
      signal: controller.signal,
      onProgress: (progress: number) => {
        if (!isCurrent() || controller.signal.aborted) return;
        const current = composerAttachments.value.find((item) => item.id === draft.id);
        if (current) current.progress = progress;
      },
    };
    const capability = await getChatAttachmentCapability(targetSessionId, options);
    if (capability.mode === "async_job_v1") {
      const job = await createChatAttachmentJob(
        targetSessionId,
        file,
        draft.id,
        options,
      );
      if (!isCurrent() || controller.signal.aborted) return;
      const current = composerAttachments.value.find((item) => item.id === draft.id);
      if (!current) return;
      current.jobId = job.job_id;
      current.jobStage = job.stage;
      current.status = "processing";
      await pollAttachmentJob(targetSessionId, draft.id, job, controller, isCurrent);
      return;
    }
    const result = await uploadChatAttachment(targetSessionId, file, options);
    if (!isCurrent() || controller.signal.aborted) return;
    const current = composerAttachments.value.find((item) => item.id === draft.id);
    if (!current) return;
    current.name = result.file_name || current.name;
    current.size = result.size_bytes || current.size;
    current.contentType = result.content_type || current.contentType;
    current.attachmentRef = result.attachment_ref;
    current.progress = 100;
    current.status = "ready";
  } catch (error) {
    if (!isCurrent() || controller.signal.aborted) return;
    const current = composerAttachments.value.find((item) => item.id === draft.id);
    if (!current || (error instanceof DOMException && error.name === "AbortError")) return;
    current.status = "error";
    current.error = error instanceof Error ? error.message : "附件上传失败";
  } finally {
    if (attachmentControllers.get(draft.id) === controller) attachmentControllers.delete(draft.id);
  }
}

function removeComposerAttachment(attachmentId: string): void {
  const attachment = composerAttachments.value.find((item) => item.id === attachmentId);
  attachmentControllers.get(attachmentId)?.abort();
  attachmentControllers.delete(attachmentId);
  if (attachment?.jobId && attachment.sessionId && !attachment.attachmentRef) {
    void cancelChatAttachmentJob(
      attachment.sessionId,
      attachment.jobId,
      auth.normalizedApiKey,
    ).catch(() => undefined);
  }
  composerAttachments.value = composerAttachments.value.filter(
    (attachment) => attachment.id !== attachmentId,
  );
}

async function pollAttachmentJob(
  sessionId: string,
  attachmentId: string,
  initial: ChatAttachmentJobV1,
  controller: AbortController,
  isCurrent: () => boolean,
): Promise<void> {
  let job = initial;
  let networkFailures = 0;
  while (isCurrent() && !controller.signal.aborted) {
    const current = composerAttachments.value.find((item) => item.id === attachmentId);
    if (!current) return;
    if (job.status === "ready") {
      if (!job.attachment_ref) throw new Error("附件处理完成但未返回可用引用");
      current.attachmentRef = job.attachment_ref;
      current.progress = 100;
      current.status = "ready";
      current.canRefreshJob = false;
      return;
    }
    if (job.status === "failed") {
      current.status = "error";
      current.error = chatAttachmentJobError(job.error_code);
      current.canRefreshJob = false;
      return;
    }
    current.status = "processing";
    current.jobStage = job.stage;
    await waitForAttachmentPoll(controller.signal);
    try {
      job = await getChatAttachmentJob(sessionId, job.job_id, {
        apiKey: auth.normalizedApiKey,
        signal: controller.signal,
      });
      networkFailures = 0;
    } catch {
      if (controller.signal.aborted) return;
      networkFailures += 1;
      if (networkFailures >= 3) {
        current.status = "error";
        current.error = "无法获取处理状态，请刷新重试";
        current.canRefreshJob = true;
        return;
      }
    }
  }
}

async function retryComposerAttachment(attachmentId: string): Promise<void> {
  const current = composerAttachments.value.find((item) => item.id === attachmentId);
  if (!current?.jobId || !current.sessionId || current.attachmentRef) return;
  const controller = new AbortController();
  attachmentControllers.get(attachmentId)?.abort();
  attachmentControllers.set(attachmentId, controller);
  const isCurrent = captureWorkspaceRequest(current.sessionId);
  current.status = "processing";
  current.error = undefined;
  current.canRefreshJob = false;
  try {
    const job = await getChatAttachmentJob(current.sessionId, current.jobId, {
      apiKey: auth.normalizedApiKey,
      signal: controller.signal,
    });
    if (!isCurrent() || controller.signal.aborted) return;
    await pollAttachmentJob(current.sessionId, attachmentId, job, controller, isCurrent);
  } catch (error) {
    if (!isCurrent() || controller.signal.aborted) return;
    current.status = "error";
    current.error = error instanceof Error ? error.message : "无法获取处理状态，请刷新重试";
    current.canRefreshJob = true;
  } finally {
    if (attachmentControllers.get(attachmentId) === controller) {
      attachmentControllers.delete(attachmentId);
    }
  }
}

function waitForAttachmentPoll(signal: AbortSignal): Promise<void> {
  return new Promise((resolve, reject) => {
    const timeout = globalThis.setTimeout(() => {
      signal.removeEventListener("abort", onAbort);
      resolve();
    }, 750);
    const onAbort = () => {
      globalThis.clearTimeout(timeout);
      reject(new DOMException("附件处理已取消", "AbortError"));
    };
    signal.addEventListener("abort", onAbort, { once: true });
  });
}

function clearComposerAttachments(): void {
  attachmentControllers.forEach((controller) => controller.abort());
  attachmentControllers.clear();
  composerAttachments.value = [];
}

function createAttachmentDraft(
  file: File,
  status: ChatAttachmentDraft["status"],
  error?: string,
): ChatAttachmentDraft {
  return {
    id: `attachment-${crypto.randomUUID()}`,
    name: file.name,
    size: file.size,
    contentType: file.type || "application/octet-stream",
    status,
    progress: status === "uploading" ? 0 : 100,
    error,
  };
}

function openCitationSource(payload: { citation: CitationItem; message: ChatMessage }): void {
  selectedCitationId.value = payload.citation.citation_id;
  previewCitationId.value = null;
  selectedEvidenceMessageId.value = payload.message.id;
  evidenceDrawerOpen.value = true;
}

function previewCitationSource(payload: {
  citation: CitationItem | null;
  message: ChatMessage;
}): void {
  if (!evidenceDrawerOpen.value || evidenceAssistant.value?.id !== payload.message.id) {
    return;
  }
  previewCitationId.value = payload.citation?.citation_id ?? null;
}

function openProcessing(message: ChatMessage): void {
  selectedCitationId.value = null;
  previewCitationId.value = null;
  selectedEvidenceMessageId.value = message.id;
  evidenceDrawerOpen.value = true;
}

function frozenMessageTrace(message: ChatMessage | null): TraceState {
  return {
    requestId: message?.requestId ?? "",
    workspaceTraceId: "",
    sessionId: dialogue.sessionId,
    startedAt: null,
    context: null,
    route: null,
    retrieval: null,
    warnings: [],
    error: message?.status === "error" ? message.content : "",
    latencyMs: null,
  };
}

onMounted(async () => {
  consumeHomeQuestion();
  if (!canUseAnalytics.value) return;
  const revision = auth.identityRevision;
  try {
    const capabilities = await requestAnalyticsCapabilities({ apiKey: auth.normalizedApiKey });
    if (!viewActive || revision !== auth.identityRevision) return;
    examples.value = capabilities.recommended_questions;
  } catch {
    if (!viewActive || revision !== auth.identityRevision) return;
    examples.value = [];
  }
});
</script>

<template>
  <section class="dialogue-page" :style="workspaceRail.style.value">
    <SessionRail
      title="智能对话"
      :description="dialogueGuide.railDescription"
      create-label="新建业务对话"
      :sessions="dialogueSessions"
      :active-session-id="sessions.activeDialogueSessionId"
      :actions-locked="workspaceLocked"
      :navigation-locked="attachmentUploadBusy"
      :unread-session-ids="dialogue.unreadSessionIds"
      @create="createNewSession"
      @select="selectSession"
      @rename="renameSession"
      @remove="deleteSession"
    >
      <template #actions>
        <button
          type="button"
          class="session-attachment-trigger"
          :class="{ active: attachmentDrawerOpen }"
          :disabled="historySyncBlocked"
          title="查看本会话附件"
          aria-label="查看本会话附件"
          :aria-expanded="attachmentDrawerOpen"
          @click="openAttachmentDrawer"
        >
          <Paperclip :size="16" :stroke-width="1.8" />
        </button>
      </template>
      <template #controls>
        <DialogueWorkspaceSettings
          :routing-preference="dialogue.routingPreference"
          :disabled="workspaceLocked"
          @update:routing-preference="dialogue.setRoutingPreference"
        />
      </template>
    </SessionRail>
    <div
      class="workspace-rail-resizer"
      role="separator"
      aria-orientation="vertical"
      title="拖拽调整会话侧边栏宽度"
      @pointerdown="workspaceRail.startResize"
    />

    <main class="dialogue-main">
      <div v-if="historySyncBlocked" class="history-sync-notice" role="status">
        <div>
          <strong>{{ sessions.isHydrating ? "正在恢复历史会话" : "历史会话未加载" }}</strong>
          <p>{{ sessions.isHydrating ? "正在从服务端恢复当前账号的历史记录。" : historySyncMessage }}</p>
        </div>
        <button v-if="!sessions.isHydrating" type="button" @click="retryHistorySync">重试加载</button>
      </div>
      <div
        v-else-if="submissionError"
        class="history-sync-notice"
        role="alert"
        aria-live="assertive"
      >
        <div>
          <strong>本次消息未发送</strong>
          <p>{{ submissionError }}</p>
        </div>
        <button type="button" @click="dialogue.clearSubmissionError">知道了</button>
      </div>
      <template v-if="hasMessages">
        <Transition name="session-workspace" mode="out-in">
          <ChatContainer
            :key="sessions.activeDialogueSessionId"
            :messages="dialogue.messages"
            show-conversation-navigator
            @business-prompt="submit"
            @reanalyze-attachment="reanalyzeAttachment"
            @open-citation-source="openCitationSource"
            @preview-citation-source="previewCitationSource"
            @open-processing="openProcessing"
          />
        </Transition>
        <DialogueComposer
          v-model="draft"
          :disabled="dialogue.inputLocked || attachmentPreparationBusy"
          :busy="dialogue.isStreaming"
          :attachments="composerAttachments"
          :placeholder="dialogueGuide.placeholder"
          :hint="composerHint"
          @files-selected="handleFilesSelected"
          @remove-attachment="removeComposerAttachment"
          @retry-attachment="retryComposerAttachment"
          @send-message="submitWithAttachments"
        />
      </template>
      <section v-else class="agentos-empty">
        <div class="empty-card">
          <p class="eyebrow">{{ dialogueGuide.eyebrow }}</p>
          <h1>{{ dialogueGuide.title }}</h1>
          <p class="subtitle">{{ dialogueGuide.subtitle }}</p>
          <div class="source-state" aria-label="当前账号可用范围">
            <div>
              <span>{{ dialogueGuide.scopeLabel }}</span>
              <strong>{{ dialogueGuide.scopeValue }}</strong>
            </div>
            <div>
              <span>{{ dialogueGuide.routeLabel }}</span>
              <strong>{{ dialogueGuide.routeValue }}</strong>
            </div>
            <p>{{ dialogueGuide.scopeNote }}</p>
          </div>
          <div v-if="examples.length" class="example-grid">
            <button v-for="item in examples" :key="item" type="button" @click="useExample(item)">
              {{ item }}
            </button>
          </div>
        </div>
        <DialogueComposer
          v-model="draft"
          class="empty-dialogue-composer"
          :disabled="dialogue.inputLocked || attachmentPreparationBusy"
          :busy="dialogue.isStreaming"
          :attachments="composerAttachments"
          :placeholder="dialogueGuide.placeholder"
          :hint="composerHint"
          @files-selected="handleFilesSelected"
          @remove-attachment="removeComposerAttachment"
          @retry-attachment="retryComposerAttachment"
          @send-message="submitWithAttachments"
        />
      </section>
    </main>

    <div
      class="evidence-backdrop"
      :class="{ open: evidenceDrawerOpen }"
      @click="evidenceDrawerOpen = false"
    />
    <aside class="evidence-column" :class="{ 'drawer-open': evidenceDrawerOpen }">
      <button
        class="drawer-close"
        type="button"
        title="关闭引用来源"
        @click="evidenceDrawerOpen = false"
      >
        ×
      </button>
      <ChatEvidencePanel
        compact
        :bound="true"
        :knowledge-name="selectedKnowledgeName"
        :trace="evidenceTrace"
        :latest-assistant="evidenceAssistant"
        :is-streaming="evidenceIsStreaming"
        :selected-citation-id="selectedCitationId"
        :highlight-citation-id="previewCitationId"
      />
    </aside>

    <SessionAttachmentDrawer
      :open="attachmentDrawerOpen"
      :items="sessionAttachments"
      :loading="attachmentListLoading"
      :error="attachmentListError"
      :deleting-ref="deletingAttachmentRef"
      @close="attachmentDrawerOpen = false"
      @retry="loadSessionAttachments()"
      @preview="previewAttachment"
      @download="downloadAttachment"
      @remove="removeSessionAttachment"
    />
  </section>
</template>

<style scoped>
.dialogue-page {
  position: relative;
  display: grid;
  grid-template-columns: var(--workspace-sidebar-w, 300px) 8px minmax(0, 1fr);
  height: 100%;
  min-height: 0;
  background: transparent;
  overflow: hidden;
}

.workspace-rail-resizer {
  position: relative;
  z-index: 3;
  width: 8px;
  cursor: col-resize;
}

.workspace-rail-resizer::after {
  content: "";
  position: absolute;
  top: 12px;
  bottom: 12px;
  left: 3px;
  width: 2px;
  border-radius: 999px;
  background: transparent;
}

.workspace-rail-resizer:hover::after {
  background: rgba(47, 109, 85, 0.34);
}

.session-attachment-trigger {
  position: relative;
  display: grid;
  place-items: center;
  flex: none;
  width: 30px;
  height: 30px;
  border: 1px solid rgba(31, 35, 32, 0.12);
  border-radius: 9px;
  background: var(--c-surface-soft);
  color: var(--c-brand);
}

.session-attachment-trigger:hover:not(:disabled),
.session-attachment-trigger.active {
  border-color: rgba(47, 123, 93, 0.24);
  background: var(--c-brand-soft);
}

.dialogue-main {
  min-width: 0;
  min-height: 0;
  display: flex;
  flex-direction: column;
}

.history-sync-notice {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 16px;
  margin: 14px var(--workspace-pad-x) 0;
  border: 1px solid rgba(166, 112, 38, 0.24);
  border-radius: 10px;
  background: rgba(255, 249, 234, 0.92);
  color: #684a1d;
  padding: 12px 14px;
}

.history-sync-notice strong,
.history-sync-notice p {
  display: block;
  margin: 0;
}

.history-sync-notice strong {
  font-size: 13px;
}

.history-sync-notice p {
  margin-top: 3px;
  color: #8a6a38;
  font-size: 12px;
}

.history-sync-notice button {
  flex: none;
  border: 1px solid rgba(133, 90, 32, 0.25);
  border-radius: 7px;
  background: #fffefa;
  color: #765021;
  padding: 7px 10px;
  font: inherit;
  font-size: 12px;
  font-weight: 700;
}

.history-sync-notice button:hover {
  background: #fff4d7;
}

.session-workspace-enter-active,
.session-workspace-leave-active {
  transition: opacity 160ms ease;
}

.session-workspace-enter-from,
.session-workspace-leave-to {
  opacity: 0;
}

.agentos-empty {
  flex: 1;
  display: grid;
  align-content: center;
  justify-items: stretch;
  gap: clamp(18px, 3vh, 30px);
  overflow: auto;
  padding: clamp(20px, 2.2vw, 38px) var(--workspace-pad-x) 40px;
}

.empty-card {
  width: min(100%, var(--chat-start-width, 1180px));
  display: grid;
  justify-items: start;
  gap: 18px;
  margin: 0 auto;
  text-align: left;
}

.eyebrow {
  margin: 0;
  color: #2f6d55;
  font-size: 13px;
  font-weight: 800;
}

h1 {
  margin: 0;
  color: #242621;
  font-size: 38px;
  font-weight: 800;
  line-height: 1.2;
}

.subtitle {
  max-width: 760px;
  margin: 0;
  color: #6f6f66;
  font-size: 15px;
  line-height: 1.7;
}

.example-grid {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 12px;
  width: 100%;
  margin-top: 8px;
}

.source-state {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 180px));
  gap: 10px;
  width: 100%;
  border: 1px solid var(--c-border);
  border-radius: 7px;
  background: rgba(255, 254, 250, 0.78);
  padding: 14px;
}

.source-state > div {
  display: grid;
  gap: 2px;
}

.source-state span {
  color: var(--c-text-muted);
  font: 10px/1.4 var(--font-mono);
}

.source-state strong {
  color: var(--c-text);
  font-size: 12px;
}

.source-state p {
  grid-column: 1 / -1;
  margin: 3px 0 0;
  border-top: 1px solid var(--c-border);
  color: var(--c-warning);
  padding-top: 9px;
  font-size: 12px;
}

.example-grid button {
  min-height: 58px;
  border: 1px solid rgba(31, 35, 32, 0.1);
  border-radius: 7px;
  background: #fffefa;
  color: #30322d;
  padding: 0 16px;
  font-size: 14px;
  font-weight: 700;
  text-align: left;
}

.example-grid button:hover {
  border-color: rgba(47, 123, 93, 0.22);
  background: #edf6f1;
}

.empty-dialogue-composer {
  width: min(100%, var(--chat-start-width, 1180px));
  margin: 0 auto;
  padding: 0;
}

@media (max-width: 1439px) {
  .example-grid {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
}

.evidence-column {
  position: fixed;
  top: 0;
  right: 0;
  bottom: 0;
  z-index: 40;
  width: min(430px, 92vw);
  min-height: 0;
  overflow-y: auto;
  background: #f7f5ef;
  box-shadow: -16px 0 42px rgba(36, 35, 31, 0.16);
  padding: 16px;
  opacity: 0;
  pointer-events: none;
  transform: translateX(16px);
  transition:
    opacity 0.2s ease,
    transform 0.2s ease,
    visibility 0s linear 0.2s;
  visibility: hidden;
}

.evidence-column.drawer-open {
  opacity: 1;
  pointer-events: auto;
  transform: translateX(0);
  transition-delay: 0s;
  visibility: visible;
}

.drawer-close {
  display: grid;
  place-items: center;
  width: 28px;
  height: 28px;
  margin-bottom: 8px;
  border: 1px solid rgba(31, 35, 32, 0.12);
  border-radius: 8px;
  background: #fffefa;
  color: #3f423b;
  font-size: 16px;
  line-height: 1;
}

.evidence-backdrop {
  position: fixed;
  inset: 0;
  z-index: 39;
  background: rgba(20, 20, 17, 0.28);
  opacity: 0;
  pointer-events: none;
  transition: opacity 0.2s ease;
}

.evidence-backdrop.open {
  opacity: 1;
  pointer-events: auto;
}

@media (prefers-reduced-motion: reduce) {
  .evidence-column,
  .evidence-backdrop,
  .session-workspace-enter-active,
  .session-workspace-leave-active {
    transition: none;
  }
}

.empty-dialogue-composer :deep(.composer-card) {
  width: 100%;
}

@media (max-width: 900px) {
  .dialogue-page {
    grid-template-columns: 1fr;
  }

  .workspace-rail-resizer {
    display: none;
  }

  .dialogue-page :deep(.session-rail) {
    display: none;
  }

  .example-grid {
    grid-template-columns: 1fr;
  }

  .source-state {
    grid-template-columns: 1fr;
  }

  .source-state p {
    grid-column: auto;
  }
}
</style>
