<script setup lang="ts">
import { saveAttachmentBlob } from "@/utils/attachmentPresentation";
import ConsoleRefreshButton from "@/modules/console/components/ConsoleRefreshButton.vue";
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from "vue";
import { useRoute, useRouter } from "vue-router";
import { CircleAlert, History, MessageCirclePlus, PanelLeftClose, PanelLeftOpen, Paperclip, X } from "@lucide/vue";
import "@/styles/floatingDrawer.css";
import "@/styles/agentConversation.css";

import ChatContainer from "@/components/ChatContainer.vue";
import ExecutionTaskProgress from "@/components/ExecutionTaskProgress.vue";
import { activityAuditScope, activityRequestId } from "@/components/dialogue/dialogueActivity";
import SessionRail from "@/components/SessionRail.vue";
import brandSeal from "@/assets/dhe-brand-seal-sidebar.png";
import ChatEvidencePanel from "@/components/chat-home/ChatEvidencePanel.vue";
import DialogueComposer from "@/components/dialogue/DialogueComposer.vue";
import PendingTaskNotice from "@/components/dialogue/PendingTaskNotice.vue";
import SessionAttachmentDrawer from "@/components/dialogue/SessionAttachmentDrawer.vue";
import { networkGrantsApi } from "@/api/networkGrants";
import { isAttachmentPurposePreauthorized } from "@/api/networkPolicy";
import {
  cancelChatAttachmentJob,
  createChatAttachmentJob,
  deleteChatAttachment,
  fetchChatAttachment,
  getChatAttachmentCapability,
  getChatAttachmentJob,
  listChatAttachments,
  uploadChatAttachment,
  uploadChatAttachmentOriginal,
  processChatAttachmentOriginal,
} from "@/api/chatAttachments";
import { useResizableRail } from "@/composables/useResizableRail";
import { useDialogueStore } from "@/stores/dialogue";
import { useAuthStore } from "@/stores/auth";
import { useAppDialog } from "@/composables/useAppDialog";
import type { ChatMessage, TraceState } from "@/stores/chat";
import { useSessionsStore } from "@/stores/sessions";
import type {
  ChatAttachmentDraft,
  ChatAttachmentItem,
  ChatAttachmentJobV1,
  DialogueSubmitPayload,
} from "@/types/chatAttachments";
import type { SourceCitation as CitationItem } from "@/utils/citationSources";
import type { RequestedAnalysisOutputRefV2 } from "@shared/chat";
import type { AnswerMethod } from "@shared/networkPolicy";
import { buildDialoguePersonalization } from "@/utils/dialoguePersonalization";
import { dialogueTitle } from "@/utils/dialogueTitle";
import { chatAttachmentJobError } from "@/utils/chatAttachmentJobPresentation";
import { validateUploadFile } from "@/utils/uploadFileValidation";

const showcaseScenarios: { id: string; label: string; question: string }[] =
  import.meta.env.VITE_SHOWCASE_SCENARIOS ? JSON.parse(import.meta.env.VITE_SHOWCASE_SCENARIOS) : [];

const dialogue = useDialogueStore();
const auth = useAuthStore();
const ask = useAppDialog();
const sessions = useSessionsStore();
const route = useRoute();
const router = useRouter();
const draft = computed({
  get: () => dialogue.draft,
  set: (value: string) => { dialogue.draft = value; },
});
const composerRef = ref<InstanceType<typeof DialogueComposer> | null>(null);
const welcomeTitle = ref<HTMLHeadingElement | null>(null);
const clarificationError = ref("");
const composerClarification = computed(() => {
  const pending = dialogue.pendingClarification;
  if (!pending) return null;
  return {
    ...pending,
    question: dialogue.subjectChoice?.question
      || dialogue.messages.find(message => message.id === pending.messageId)?.content.trim()
      || dialogue.pendingTask?.question
      || "请补充当前问题所需的信息。",
  };
});
const clarificationKey = computed(() => dialogue.pendingClarification
  ? `${dialogue.sessionId}:${dialogue.pendingClarification.messageId}` : null);
watch(clarificationKey, () => { clarificationError.value = ""; });
async function submitClarification({ messageId, answer }: { messageId: string; answer: string }): Promise<void> {
  if (messageId !== dialogue.pendingClarification?.messageId || !dialogue.pendingTaskReady || dialogue.inputLocked) return;
  const key = clarificationKey.value;
  clarificationError.value = "";
  const accepted = await dialogue.sendMessage(answer);
  if (clarificationKey.value === key) clarificationError.value = accepted
    ? "这次补充尚未确认，请查看处理结果后重试。"
    : dialogue.submissionError || "补充未发送，请稍后重试。";
}
const composerRegion = ref<HTMLElement | null>(null);
const evidenceDrawerOpen = ref(false);
const evidenceDrawerRef = ref<HTMLElement | null>(null);
let evidenceReturnFocus: HTMLElement | null = null;
watch(evidenceDrawerOpen, async (open) => {
  if (open) {
    evidenceReturnFocus = document.activeElement instanceof HTMLElement ? document.activeElement : null;
    await nextTick();
    evidenceDrawerRef.value?.focus();
  } else if (evidenceReturnFocus?.isConnected) evidenceReturnFocus.focus();
});
function onEvidenceDrawerKeydown(event: KeyboardEvent): void {
  if (event.key === "Escape") { evidenceDrawerOpen.value = false; event.stopPropagation(); }
  if (event.key !== "Tab") return;
  const controls = [...(evidenceDrawerRef.value?.querySelectorAll<HTMLElement>('button, summary, a[href], [tabindex="0"]') ?? [])].filter(item => item.getClientRects().length);
  const first = controls[0], last = controls.at(-1);
  if (event.shiftKey && (document.activeElement === first || document.activeElement === evidenceDrawerRef.value)) {
    event.preventDefault(); last?.focus();
  } else if (!event.shiftKey && document.activeElement === last) { event.preventDefault(); first?.focus(); }
}
const selectedCitationId = ref<string | null>(null);
const previewCitationId = ref<string | null>(null);
const selectedEvidenceMessageId = ref<string | null>(null);
const composerAttachments = ref<ChatAttachmentDraft[]>([]);
const attachmentDrawerOpen = ref(false);
const sessionAttachments = ref<ChatAttachmentItem[]>([]);
const attachmentListLoading = ref(false);
const attachmentListError = ref("");
const attachmentGrantError = ref("");
const deletingAttachmentRef = ref<string | null>(null);
const attachmentPreparationBusy = ref(false);
const selectedHistoricalAnalysisRef = ref<RequestedAnalysisOutputRefV2 | null>(null);
const attachmentControllers = new Map<string, AbortController>();
let attachmentListRequest = 0;
let viewActive = true;
let initialNetworkRecoveryPending = true;
const workspaceRail = useResizableRail({
  storageKey: "app_workspace_sidebar_width",
  cssVar: "--workspace-sidebar-w",
  defaultWidth: 272,
  minWidth: 244,
  maxWidth: 320,
  collapsedWidth: 0,
});
const historyMedia = typeof window === "undefined" ? undefined : window.matchMedia("(max-width: 600px)");
const compactHistory = ref(historyMedia?.matches ?? false);
const compactHistoryOpen = ref(false);
const historyExpanded = computed(() =>
  compactHistory.value ? compactHistoryOpen.value : !workspaceRail.collapsed.value,
);
function updateHistoryViewport(event: MediaQueryListEvent): void {
  compactHistory.value = event.matches;
  compactHistoryOpen.value = false;
}
historyMedia?.addEventListener("change", updateHistoryViewport);
onBeforeUnmount(() => historyMedia?.removeEventListener("change", updateHistoryViewport));

const headerReady = ref(false);
const historyButton = ref<HTMLButtonElement | null>(null);
async function toggleHistory(): Promise<void> {
  if (compactHistory.value) compactHistoryOpen.value = !compactHistoryOpen.value;
  else workspaceRail.toggleCollapsed();
  await nextTick();
  if (!historyExpanded.value) historyButton.value?.focus();
  else document.querySelector<HTMLElement>('#dialogue-history :is(button, input):enabled')?.focus();
}

const dialogueSessions = computed(() => sessions.sessionsByType("dialogue").map(session => {
  if (session.title) return session;
  const first = dialogue.messagesBySession[session.id]?.find(message => message.role === "user");
  return { ...session, title: dialogueTitle(session.title, session.displayTitle, first?.content) };
}));
const hasMessages = computed(() => dialogue.messages.length > 0);
const conversationTitle = computed(() => hasMessages.value
  ? dialogueSessions.value.find(session => session.id === sessions.activeDialogueSessionId)?.title || "当前对话"
  : "新对话");
watch([hasMessages, () => sessions.activeDialogueSessionId], async ([has, session], [had, previousSession], onCleanup) => {
  if (!has || had || session !== previousSession || !dialogue.inputLocked ||
      window.matchMedia("(prefers-reduced-motion: reduce)").matches) return;
  const card = composerRegion.value?.querySelector<HTMLElement>(".composer-card");
  if (!card) return;
  const before = card.getBoundingClientRect();
  let cancelled = false;
  onCleanup(() => { cancelled = true; });
  await nextTick();
  if (cancelled || !card.isConnected) return;
  const after = card.getBoundingClientRect();
  // Keep the same input alive and animate only its displacement, never the text scale.
  const motion = card.animate([
    { transform: `translateY(${before.top - after.top}px)`, width: `${before.width}px` },
    { transform: "translateY(0)", width: `${after.width}px` },
  ], { duration: 320, easing: "cubic-bezier(0.22, 1, 0.36, 1)" });
  onCleanup(() => motion.cancel());
});
const attachmentUploadBusy = computed(
  () =>
    attachmentPreparationBusy.value ||
    composerAttachments.value.some((attachment) =>
      ["uploading", "processing"].includes(attachment.status),
    ),
);
const sessionActionsLocked = computed(() => attachmentUploadBusy.value || sessions.isHydrating || dialogue.networkChanging);
const historySyncBlocked = computed(
  () => sessions.isHydrating || Boolean(sessions.hydrationError || dialogue.historyLoadError),
);
const historySyncMessage = computed(
  () => sessions.hydrationError || dialogue.historyLoadError,
);
const submissionError = computed(() => dialogue.submissionError);
const workspaceLocked = computed(
  () => dialogue.inputLocked || attachmentUploadBusy.value || historySyncBlocked.value || dialogue.networkBlocked,
);
const networkVisible = computed(() => Boolean(dialogue.networkBinding || dialogue.networkAvailability) ||
  ["loading", "ready", "error"].includes(dialogue.networkState));
const answerModelOptions = computed(() =>
  dialogue.networkAvailability?.methods.find(
    item => item.answer_method === dialogue.networkBinding?.answer_method,
  )?.answer_model_options ?? [],
);
const attachmentPreauthorized = (purpose: ManagedAttachmentPurpose) =>
  dialogue.networkState === "ready" && dialogue.networkBinding?.session_id === sessions.activeDialogueSessionId &&
  isAttachmentPurposePreauthorized(dialogue.networkAvailability, dialogue.networkBinding, purpose);
const attachmentPolicyNotice = computed(() => attachmentPreauthorized("attachment_analysis")
  ? "企业已允许附件用于当前云端分析服务；实际处理仍会核对文件权限。" : "");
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
const recordRequest = computed(() => evidenceAssistant.value && activityRequestId(evidenceAssistant.value));
const recordAuditScope = computed(() => activityAuditScope(auth));
const evidenceIsStreaming = computed(
  () => dialogue.isStreaming && evidenceAssistant.value?.status === "streaming",
);
const composerHint = "按 Enter 发送，Shift + Enter 换行；输入 / 查看可用技能。";
const composerNetworkError = computed(() => attachmentGrantError.value || dialogue.networkError);
const allowCsv = ref(false);
watch([() => sessions.activeDialogueSessionId, () => auth.identityRevision, () => dialogue.networkBinding?.revision],
  async ([sessionId], _previous, onCleanup) => {
    allowCsv.value = false;
    if (!sessionId) return;
    const controller = new AbortController();
    onCleanup(() => controller.abort());
    try {
      const capability = await getChatAttachmentCapability(String(sessionId), { signal: controller.signal, apiKey: auth.normalizedApiKey });
      if (!controller.signal.aborted) allowCsv.value = capability.allow_csv === true;
    } catch { /* Capability failures keep optional file formats closed. */ }
  }, { immediate: true });

watch(
  () => sessions.activeDialogueSessionId,
  (sessionId, previousSessionId) => {
    clearComposerAttachments();
    if (previousSessionId && previousSessionId !== sessionId) {
      selectedHistoricalAnalysisRef.value = null;
      sessionStorage.removeItem("report-analysis-selection-v1");
    }
    dialogue.selectSession(sessionId);
    if (previousSessionId && previousSessionId !== sessionId) {
      void dialogue.loadNetworkAvailability();
    }
    evidenceDrawerOpen.value = false;
    selectedCitationId.value = null;
    previewCitationId.value = null;
    selectedEvidenceMessageId.value = null;
    attachmentDrawerOpen.value = false;
    void loadSessionAttachments(sessionId);
  },
  { immediate: true },
);

watch(
  () => [dialogue.networkState, dialogue.networkBinding, sessions.isHydrating] as const,
  ([state, binding, hydrating]) => {
    if (!initialNetworkRecoveryPending || !viewActive || hydrating || ["unknown", "loading"].includes(state)) return;
    initialNetworkRecoveryPending = false;
    if (state === "ready" && !binding) void ensureDefaultAnswerMethod();
  },
  { immediate: true },
);
// Wait for the binding response and its matching catalog to reach the store together.
watch([() => dialogue.networkBinding?.revision, () => dialogue.networkChanging], ([, changing]) => {
  if (viewActive && !changing && dialogue.networkBinding && dialogue.networkState !== "error") {
    void dialogue.prepareNetworkAvailability();
  }
});
watch(() => auth.identityRevision, () => {
  draft.value = "";
  clearComposerAttachments();
  attachmentListRequest += 1;
  sessionAttachments.value = [];
  attachmentListLoading.value = false;
  attachmentListError.value = "";
  attachmentGrantError.value = "";
  attachmentPreparationBusy.value = false;
  deletingAttachmentRef.value = null;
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

async function createNewSession(): Promise<void> {
  if (sessionActionsLocked.value) return;
  if (dialogue.networkState === "ready") {
    const method = dialogue.networkBinding?.answer_method ?? dialogue.networkAvailability?.default_answer_method;
    if (!method || !(await dialogue.createConversation(method))) return;
  } else {
    if (dialogue.networkState === "error" || dialogue.networkBinding) return;
    const session = sessions.createSession("dialogue");
    dialogue.selectSession(session.id);
    selectedHistoricalAnalysisRef.value = null;
  }
  compactHistoryOpen.value = false;
  await nextTick();
  welcomeTitle.value?.focus();
}

async function ensureDefaultAnswerMethod(): Promise<void> {
  if (
    dialogue.networkState !== "ready" ||
    dialogue.networkBinding
  ) return;
  const method = dialogue.networkAvailability?.default_answer_method;
  if (method) await dialogue.changeAnswerMethod(method);
}

async function changeAnswerMethod(method: AnswerMethod): Promise<void> {
  if (attachmentPreparationBusy.value) return;
  if (await dialogue.changeAnswerMethod(method)) {
    clearComposerAttachments();
    selectedHistoricalAnalysisRef.value = null;
    sessionStorage.removeItem("report-analysis-selection-v1");
  }
}

async function changeAnswerModel(modelEntryId: string): Promise<void> {
  if (attachmentPreparationBusy.value) return;
  if (await dialogue.changeAnswerModel(modelEntryId)) clearComposerAttachments();
}

function selectSession(sessionId: string): void {
  if (sessions.selectSession(sessionId, attachmentUploadBusy.value)) {
    dialogue.selectSession(sessionId);
  }
}

function deleteSession(sessionId: string): void {
  const result = sessions.deleteSession(sessionId, dialogue.runningSessionIds.includes(sessionId));
  if (!result.deleted || !result.nextSessionId) {
    return;
  }
  dialogue.deleteSessionData(result.sessionId, result.nextSessionId);
  if (result.deletedWasActive) {
    sessionAttachments.value = [];
  }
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
  if (message.attachmentAnalysisRequest) {
    await dialogue.sendMessage(message.attachmentAnalysisRequest.message,
      message.attachmentAnalysisRequest.attachment_refs, undefined, true);
    return;
  }
  const view = message.answerView;
  if (view?.schema_version !== "answer-view-model.v1") return;
  const index = dialogue.messages.findIndex((item) => item.id === message.id);
  const question = dialogue.messages.slice(0, index).reverse().find((item) => item.role === "user");
  const refs = [...new Set(view.citations
    .filter((item) => item.source_type === "temporary_attachment")
    .map((item) => item.file_id).filter((id): id is string => Boolean(id)))];
  if (question && refs.length) await dialogue.sendMessage(question.content, refs, undefined, true);
}

async function submitWithAttachments(payload: DialogueSubmitPayload): Promise<void> {
  if (!payload.message.trim()) {
    attachmentGrantError.value = "请先说明希望如何处理文件。";
    composerRef.value?.focus();
    return;
  }
  if (historySyncBlocked.value || composerAttachments.value.some((item) => item.originalRef && item.status !== "ready")) return;
  const isCurrent = captureWorkspaceRequest();
  const attachmentRefs = [...payload.attachmentRefs];
  const submittedAttachments = [...composerAttachments.value];
  attachmentGrantError.value = "";
  try {
    const controller = new AbortController();
    for (const originalRef of new Set(
      submittedAttachments
        .filter((item) => item.attachmentRef && attachmentRefs.includes(item.attachmentRef))
        .map((item) => item.originalRef)
        .filter((value): value is string => Boolean(value)),
    )) {
      await ensureOriginalAttachmentGrants(
        originalRef,
        ["attachment_analysis"],
        controller.signal,
      );
      if (!isCurrent()) return;
    }
  } catch (error) {
    if (!isCurrent()) return;
    if (!draft.value) draft.value = payload.message;
    attachmentGrantError.value = error instanceof Error
      ? `附件分析授权未完成：${error.message}`
      : "附件分析授权未完成，请重试";
    return;
  }
  composerAttachments.value = [];
  const active = sessions.activeSessionFor("dialogue");
  const bound = Boolean(dialogue.networkBinding);
  const firstTurn = !hasMessages.value;
  if (!bound) requestGeneratedTitle(active.id, active.title, payload.message);
  evidenceDrawerOpen.value = false;
  selectedCitationId.value = null;
  previewCitationId.value = null;
  selectedEvidenceMessageId.value = null;
  const accepted = await dialogue.sendMessage(
    payload.message, attachmentRefs, selectedHistoricalAnalysisRef.value ?? undefined,
  );
  if (bound && accepted && dialogue.messagesBySession[active.id]?.at(-1)?.status === "complete") {
    requestGeneratedTitle(active.id, active.title, payload.message, firstTurn);
  }
  if (!accepted && isCurrent()) {
    if (!draft.value) draft.value = payload.message;
    // The server rejected the turn before it accepted any attachment reference.
    // Keep the already uploaded drafts available for a deliberate retry.
    composerAttachments.value = submittedAttachments;
  } else if (isCurrent()) {
    selectedHistoricalAnalysisRef.value = null;
    sessionStorage.removeItem("report-analysis-selection-v1");
  }
  if (accepted || !isCurrent()) submittedAttachments.forEach(item => { if (item.previewUrl) URL.revokeObjectURL(item.previewUrl); });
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

function requestGeneratedTitle(
  sessionId: string, currentTitle: string, firstMessage: string, firstTurn = !hasMessages.value,
): void {
  if (
    !firstTurn ||
    !(currentTitle === "" || currentTitle === "普通对话" || currentTitle.startsWith("智能对话 "))
  ) {
    return;
  }
  void sessions.generateTitleFromFirstMessage(sessionId, firstMessage, currentTitle);
}

async function handleFilesSelected(files: File[]): Promise<void> {
  // 没有选择文件、工作区不可操作或已有准备任务时，不再启动新的上传流程。
  if (!files.length || workspaceLocked.value || attachmentPreparationBusy.value) return;
  attachmentGrantError.value = "";
  const validFiles: File[] = [];
  // 先逐个校验：不合规的文件立即显示错误，合规文件留待后续上传。
  for (const file of files) {
    const error = validateUploadFile(file, { allowCsv: allowCsv.value });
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
  const uploadWorkspaceCurrent = captureWorkspaceRequest(targetSessionId);
  const uploads = validFiles.map(async (file) => {
    const draft = createAttachmentDraft(file, "uploading");
    composerAttachments.value.push(draft);
    if (!uploadWorkspaceCurrent()) return;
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
    void ask({ title: "附件打开失败", message: error instanceof Error ? error.message : "请稍后重试。", notice: true, confirmLabel: "知道了" });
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
    saveAttachmentBlob(blob, item.file_name);
  } catch (error) {
    if (!isCurrent()) return;
    void ask({ title: "附件下载失败", message: error instanceof Error ? error.message : "请稍后重试。", notice: true, confirmLabel: "知道了" });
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
    composerAttachments.value.filter(attachment => attachment.attachmentRef === item.attachment_ref)
      .forEach(attachment => { if (attachment.previewUrl) URL.revokeObjectURL(attachment.previewUrl); });
    composerAttachments.value = composerAttachments.value.filter(
      (attachment) => attachment.attachmentRef !== item.attachment_ref,
    );
  } catch (error) {
    if (!isCurrent()) return;
    void ask({ title: "附件删除失败", message: error instanceof Error ? error.message : "请稍后重试。", notice: true, confirmLabel: "知道了" });
  } finally {
    if (isCurrent()) deletingAttachmentRef.value = null;
  }
}

async function ensureAttachmentSession(): Promise<string | null> {
  if (dialogue.networkBlocked) return null;
  const isCurrent = captureWorkspaceRequest();
  let active = sessions.activeSessionFor("dialogue");
  const binding = dialogue.networkBinding;
  if (binding) return binding.session_id === active.id ? active.id : null;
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
  const binding = dialogue.networkBinding;
  draft.networkBindingRevision = binding?.session_id === targetSessionId ? binding.revision : undefined;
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
    if (!isCurrent() || controller.signal.aborted) return;
    if (/\.csv$/i.test(file.name) && capability.allow_csv !== true) throw new Error("当前环境尚未开放 CSV 附件");
    if (capability.mode === "original_job_v1") {
      if (draft.networkBindingRevision === undefined) throw new Error("请重新打开当前回答方式后上传文件");
      const original = await uploadChatAttachmentOriginal(targetSessionId, file, options);
      if (!isCurrent() || controller.signal.aborted) return;
      const current = composerAttachments.value.find((item) => item.id === draft.id);
      if (!current) return;
      current.originalRef = original.attachment_ref;
      current.networkBindingRevision = draft.networkBindingRevision;
      await processOriginalAttachment(current, controller, isCurrent);
      return;
    }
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
  if (attachment?.previewUrl) URL.revokeObjectURL(attachment.previewUrl);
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
): Promise<ChatAttachmentJobV1 | undefined> {
  let job = initial;
  let networkFailures = 0;
  while (isCurrent() && !controller.signal.aborted) {
    const current = composerAttachments.value.find((item) => item.id === attachmentId);
    if (!current) return;
    if (job.status === "ready") {
      if (!job.attachment_ref) throw new Error("附件处理完成但未返回可用引用");
      if (current.originalRef) {
        try {
          await ensureOriginalAttachmentGrants(
            current.originalRef,
            ["attachment_analysis"],
            controller.signal,
          );
        } catch (error) {
          if (!isCurrent() || controller.signal.aborted) return;
          current.status = "error";
          current.error = `文件已解析，${error instanceof Error ? error.message : "分析授权未完成"}`;
          current.canRefreshJob = true;
          current.canReprocess = false;
          return;
        }
      }
      current.attachmentRef = job.attachment_ref;
      current.progress = 100;
      current.status = "ready";
      current.canRefreshJob = false;
      current.canReprocess = false;
      return job;
    }
    if (job.status === "failed") {
      current.status = "error";
      current.error = current.originalRef
        ? `原件已保存，${chatAttachmentJobError(job.error_code)}`
        : chatAttachmentJobError(job.error_code);
      current.canRefreshJob = false;
      current.canReprocess = Boolean(current.originalRef);
      return job;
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
  if (!current?.sessionId || current.attachmentRef || (!current.canRefreshJob && !current.canReprocess)) return;
  const isCurrent = captureWorkspaceRequest(current.sessionId);
  if (!isCurrent()) return;
  const controller = new AbortController();
  attachmentControllers.get(attachmentId)?.abort();
  attachmentControllers.set(attachmentId, controller);
  if (current.canReprocess) {
    try {
      await processOriginalAttachment(current, controller, isCurrent);
    } finally {
      if (attachmentControllers.get(attachmentId) === controller) attachmentControllers.delete(attachmentId);
    }
    return;
  }
  if (!current.jobId) return;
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

async function processOriginalAttachment(
  current: ChatAttachmentDraft,
  controller: AbortController,
  isCurrent: () => boolean,
): Promise<void> {
  if (!current.originalRef || !current.sessionId || current.networkBindingRevision === undefined || !isCurrent()) return;
  current.canRefreshJob = false;
  try {
    for (let attempt = 0; attempt < 2; attempt += 1) {
      if (!isCurrent() || controller.signal.aborted) return;
      current.status = "processing";
      current.canReprocess = false;
      current.error = undefined;
      const job = await processChatAttachmentOriginal(current.originalRef, {
        schema_version: "chat-attachment-process.v1",
        session_id: current.sessionId,
        client_correlation_id: `attachment-process-${crypto.randomUUID()}`,
        expected_network_binding_revision: current.networkBindingRevision,
      }, { apiKey: auth.normalizedApiKey, signal: controller.signal });
      if (!isCurrent() || controller.signal.aborted) return;
      current.jobId = job.job_id;
      current.jobStage = job.stage;
      const terminal = await pollAttachmentJob(current.sessionId, current.id, job, controller, isCurrent);
      if (!isCurrent() || controller.signal.aborted || attempt !== 0 || terminal?.status !== "failed"
        || terminal.error_code !== "ATTACHMENT_SOURCE_AUTHORIZATION_REQUIRED"
        || !auth.hasCapability("network.egress_grant.manage")) return;
      // The backend parser, not the extension or UI, establishes that OCR was
      // actually attempted. Keep the existing exact-version/purpose grant checks.
      current.status = "processing";
      current.canReprocess = false;
      current.error = undefined;
      await ensureOriginalAttachmentGrants(current.originalRef, ["ocr"], controller.signal);
    }
  } catch (error) {
    if (!isCurrent() || controller.signal.aborted) return;
    current.status = "error";
    current.error = `原件已保存，${error instanceof Error ? error.message : "处理未完成，请稍后重试"}`;
    current.canReprocess = true;
  }
}

type ManagedAttachmentPurpose = "ocr" | "attachment_analysis";

async function ensureOriginalAttachmentGrants(
  originalRef: string,
  purposes: readonly ManagedAttachmentPurpose[],
  signal: AbortSignal,
): Promise<void> {
  if (!auth.hasCapability("network.egress_grant.manage")) return;
  const pendingPurposes = purposes.filter(purpose => !attachmentPreauthorized(purpose));
  if (!pendingPurposes.length) return;
  const sourceId = `original:${originalRef}`;
  const [resolved, recipients, grants] = await Promise.all([
    networkGrantsApi.source("attachment", sourceId, signal),
    networkGrantsApi.recipients(signal),
    networkGrantsApi.list("attachment", sourceId, undefined, signal),
  ]);
  const now = Date.now();
  for (const purpose of pendingPurposes) {
    const matches = recipients.items.filter((item) => item.purposes.includes(purpose));
    if (matches.length !== 1) {
      throw new Error(`当前${purpose === "ocr" ? " OCR" : "附件分析"}接收服务不唯一，请检查模型配置`);
    }
    const recipient = matches[0];
    const authorized = grants.items.some((grant) =>
      grant.status === "ACTIVE" &&
      grant.source_version === resolved.source.version &&
      grant.content_hash === resolved.source.content_hash &&
      grant.destination_id === recipient.destination_id &&
      grant.destination_revision === recipient.destination_revision &&
      grant.purpose === purpose &&
      (!grant.expires_at || Date.parse(grant.expires_at) > now),
    );
    if (authorized) continue;
    await networkGrantsApi.create({
      source_kind: "attachment",
      source_id: resolved.source.source_id,
      source_version: resolved.source.version,
      content_hash: resolved.source.content_hash,
      destination_id: recipient.destination_id,
      destination_revision: recipient.destination_revision,
      purpose,
      reason: purpose === "ocr"
        ? "用户在对话中上传并确认用于文字识别"
        : "用户在对话中上传并确认用于附件分析",
      expires_at: new Date(now + 15 * 60_000).toISOString(),
    }, signal);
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
  composerAttachments.value.forEach(item => { if (item.previewUrl) URL.revokeObjectURL(item.previewUrl); });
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
    previewUrl: ["image/png", "image/jpeg"].includes(file.type) && status !== "error" ? URL.createObjectURL(file) : undefined,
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
  headerReady.value = Boolean(document.getElementById('dialogue-header-start'));
  await dialogue.prepareNetworkAvailability();
  if (!viewActive) return;
  consumeHomeQuestion();
});
async function resumePendingTask(): Promise<void> {
  if (await dialogue.recoverPendingTask()) composerRef.value?.focus();
}
const notificationNavigationError = ref("");
const notificationFocusMessage = computed(() =>
  route.query.notification_session === sessions.activeDialogueSessionId && typeof route.query.notification_message === "string"
    ? route.query.notification_message : undefined);
watch(() => [route.query.notification_session, route.query.notification_message, route.query.notification_attachment, auth.identityRevision],
  async ([target], _previous, onCleanup) => {
    notificationNavigationError.value = "";
    if (typeof target !== "string") return;
    let current = true;
    onCleanup(() => { current = false; });
    if (attachmentUploadBusy.value || dialogue.networkChanging) {
      notificationNavigationError.value = "请等待当前附件处理或连接切换完成，再打开通知。";
      return;
    }
    try {
      await sessions.ensureHydrated();
      if (!current) return;
      if (!sessions.selectSession(target, attachmentUploadBusy.value)) {
        notificationNavigationError.value = "原会话已不可访问，或当前操作尚未完成。";
        return;
      }
      dialogue.selectSession(target);
      await nextTick();
      if (current && typeof route.query.notification_attachment === "string") openAttachmentDrawer();
    } catch {
      if (current) notificationNavigationError.value = "原会话加载失败，请刷新后重试。";
    }
  }, { immediate: true });
</script>

<template>
  <section class="dialogue-page agent-report" :style="workspaceRail.style.value">
  <Teleport v-if="headerReady" to="#dialogue-header-start">
    <button ref="historyButton" class="dialogue-header-button history-button" type="button"
      aria-label="历史记录" :title="historyExpanded ? '收起历史记录' : '展开历史记录'"
      :aria-expanded="historyExpanded" aria-controls="dialogue-history" @click="toggleHistory">
      <PanelLeftOpen v-if="!historyExpanded" :size="18" aria-hidden="true" />
      <PanelLeftClose v-else :size="18" aria-hidden="true" />
    </button>
    <button v-if="!historyExpanded" class="dialogue-header-button new-dialogue" type="button"
      :disabled="sessionActionsLocked" @click="createNewSession">
      <MessageCirclePlus :size="18" aria-hidden="true" />新建对话
    </button>
  </Teleport>
    <div v-if="historyExpanded" id="dialogue-history" class="history-panel" @keydown.esc.stop.prevent="toggleHistory">
    <SessionRail
      group-by-date
      title="对话记录"
      description=""
      :sessions="dialogueSessions"
      :active-session-id="sessions.activeDialogueSessionId"
      :actions-locked="sessionActionsLocked"
      :navigation-locked="attachmentUploadBusy"
      :unread-session-ids="dialogue.unreadSessionIds"
      :running-session-ids="dialogue.runningSessionIds"
      :rename-session="sessions.renameSession"
      @create="createNewSession"
      @select="selectSession"
      @remove="deleteSession"
    />
    </div>
    <div
      v-if="historyExpanded && !compactHistory"
      class="workspace-rail-resizer"
      role="separator"
      aria-orientation="vertical"
      aria-label="调整对话历史栏宽度"
      :aria-valuenow="workspaceRail.visibleWidth.value"
      :aria-valuemin="64"
      :aria-valuemax="320"
      tabindex="0"
      title="拖拽调整宽度，向左拖到底可收起；也可使用左右方向键"
      @pointerdown="workspaceRail.startResize"
      @keydown.left.prevent="workspaceRail.resizeBy(-16)"
      @keydown.right.prevent="workspaceRail.resizeBy(16)"
    />

    <main class="dialogue-main" :class="{ 'is-welcome': !hasMessages }">
      <p v-if="notificationNavigationError" class="history-sync-notice" role="alert">{{ notificationNavigationError }}</p>
      <div v-if="historySyncBlocked" class="history-sync-notice" role="status">
        <span class="history-sync-notice__icon" aria-hidden="true"><History :size="18" /></span>
        <div class="history-sync-notice__copy">
          <strong>{{ sessions.isHydrating ? "正在恢复历史会话" : "历史会话未加载" }}</strong>
          <p>{{ sessions.isHydrating ? "正在从服务端恢复当前账号的历史记录。" : historySyncMessage }}</p>
        </div>
        <ConsoleRefreshButton v-if="!sessions.isHydrating" :loading="sessions.isHydrating" label="重试加载" @refresh="retryHistorySync" />
      </div>
      <div
        v-else-if="submissionError"
        class="history-sync-notice"
        role="alert"
        aria-live="assertive"
      >
        <span class="history-sync-notice__icon" aria-hidden="true"><CircleAlert :size="18" /></span>
        <div class="history-sync-notice__copy">
          <strong>本次消息未发送</strong>
          <p>{{ submissionError }}</p>
        </div>
        <div class="history-sync-notice__actions">
          <button class="notice-action notice-action--quiet" type="button" @click="dialogue.clearSubmissionError"><X :size="14" aria-hidden="true" />知道了</button>
        </div>
      </div>
      <PendingTaskNotice :task="dialogue.pendingTaskReady ? null : dialogue.pendingTask" :error="dialogue.pendingTaskError"
        :busy="dialogue.pendingTaskBusy" :ready="dialogue.pendingTaskReady" :disabled="dialogue.inputLocked"
        @resume="resumePendingTask" @refresh="dialogue.loadPendingTask()" @focus="composerRef?.focus()" />
        <Transition name="session-workspace" mode="out-in">
          <ChatContainer
            v-if="hasMessages"
            :key="sessions.activeDialogueSessionId"
            :messages="dialogue.messages"
            :session-id="sessions.activeDialogueSessionId"
            :focus-message-id="notificationFocusMessage"
            :attachments="sessionAttachments"
            :submitting="dialogue.runningSessionIds.includes(dialogue.sessionId)"
            report-mode
            :reading-paused="evidenceDrawerOpen || attachmentDrawerOpen"
            show-conversation-navigator
            @business-prompt="draft = $event; composerRef?.focus()"
            @reanalyze-attachment="reanalyzeAttachment"
            @open-citation-source="openCitationSource"
            @preview-citation-source="previewCitationSource"
            @open-processing="openProcessing"
          >
            <template #toolbar>
              <strong class="conversation-title" :title="conversationTitle">{{ conversationTitle }}</strong>
              <button type="button" class="session-attachment-trigger" :class="{ active: attachmentDrawerOpen }"
                :disabled="historySyncBlocked" aria-label="查看本会话附件" :aria-expanded="attachmentDrawerOpen" @click="openAttachmentDrawer">
                <Paperclip :size="16" aria-hidden="true" />本次附件
              </button>
            </template>
          </ChatContainer>
        </Transition>
      <section ref="composerRegion" class="composer-region" :class="{ 'agentos-empty': !hasMessages }">
        <div v-if="!hasMessages" class="empty-card">
          <div class="welcome-heading"><img :src="brandSeal" class="welcome-emblem" alt="" /><h1 ref="welcomeTitle" class="welcome-title" tabindex="-1">今天有什么需要一起完成？</h1></div>
          <p v-if="!canUseKnowledge && !canUseAnalytics" class="welcome-access-note" role="status">{{ dialogueGuide.subtitle }}</p>
        </div>
        <DialogueComposer
          :session-id="sessions.activeDialogueSessionId"
          :identity-revision="auth.identityRevision"
          ref="composerRef"
          :class="{ 'empty-dialogue-composer': !hasMessages }"
          :can-configure-models="auth.hasCapability('model_access.read')"
          v-model="draft"
          :disabled="attachmentPreparationBusy || dialogue.networkBlocked || historySyncBlocked"
          :network-visible="networkVisible"
          :answer-method="dialogue.networkBinding?.answer_method"
          :pending-answer-method="!attachmentPreparationBusy && !historySyncBlocked ? dialogue.pendingAnswerMethod : null"
          :answer-methods="dialogue.networkAvailability?.methods ?? []"
          :answer-model-id="dialogue.networkBinding?.answer_model_entry_id"
          :answer-models="answerModelOptions"
          :reasoning-effort="dialogue.reasoningEffort" @reasoning-effort="dialogue.reasoningEffort = $event"
          :network-busy="dialogue.inputLocked || dialogue.networkChanging || dialogue.networkState === 'loading' || attachmentPreparationBusy"
          :network-error="composerNetworkError"
          :busy="dialogue.inputLocked"
          :can-stop="dialogue.runningSessionIds.includes(dialogue.sessionId)"
          :continuing-task="dialogue.pendingTaskReady"
          :clarification="composerClarification"
          :clarification-error="clarificationError"
          :subject-choice="dialogue.subjectChoice"
          @subject-choice="dialogue.chooseSubject($event.pendingId, $event.optionId)"
          @clarification-answer="submitClarification"
          @stop="dialogue.abortStream()"
          @cancel-task="dialogue.cancelPendingTask()"
          queue-enabled
          :queued-messages="dialogue.queuedMessages"
          @queue-message="dialogue.queueMessage"
          @edit-queued-message="dialogue.editQueuedMessage"
          @update-queued-message="dialogue.updateQueuedMessage"
          @save-queued-message="dialogue.saveQueuedMessage"
          @delete-queued-message="dialogue.deleteQueuedMessage"
          @resume-queued-messages="dialogue.resumeQueuedMessages"
          :attachments="composerAttachments"
          :placeholder="hasMessages ? dialogueGuide.placeholder : '输入问题，或拖入文件…'"
          :hint="composerHint"
          :allow-csv="allowCsv"
          @answer-method="changeAnswerMethod"
          @answer-model="changeAnswerModel"
          @refresh-network="dialogue.loadNetworkAvailability"
          @refresh-models="dialogue.loadNetworkAvailability(true)"
          @files-selected="handleFilesSelected"
          @remove-attachment="removeComposerAttachment"
          @retry-attachment="retryComposerAttachment"
          @send-message="submitWithAttachments"
        />
        <section v-if="!hasMessages && showcaseScenarios.length" class="showcase-examples" aria-label="合成演示场景">
          <div class="showcase-examples__heading">
            <strong>合成演示</strong>
            <RouterLink to="/admin/model-config">查看模型配置</RouterLink>
          </div>
          <div class="showcase-examples__actions">
            <button v-for="scene in showcaseScenarios" :key="scene.id" type="button"
              @click="draft = scene.question; composerRef?.focus()">{{ scene.label }}</button>
          </div>
        </section>
        <p v-if="attachmentPolicyNotice && composerAttachments.length" class="welcome-note attachment-policy-notice" role="status">{{ attachmentPolicyNotice }}</p>
        <div v-if="!hasMessages && sessionAttachments.length" class="welcome-start">
          <button v-if="sessionAttachments.length" type="button" class="session-attachment-trigger welcome-attachments"
            :disabled="historySyncBlocked" aria-label="查看本会话附件" :aria-expanded="attachmentDrawerOpen" @click="openAttachmentDrawer">
            <Paperclip :size="16" aria-hidden="true" />本次附件 · {{ sessionAttachments.length }}
          </button>
        </div>
      </section>
    </main>

    <Teleport to="body">
    <div
      class="evidence-backdrop workspace-drawer-backdrop"
      :class="{ open: evidenceDrawerOpen }"
      @click="evidenceDrawerOpen = false"
    />
    <aside ref="evidenceDrawerRef" class="evidence-column workspace-drawer" :class="{ 'drawer-open': evidenceDrawerOpen }" role="dialog" aria-modal="true" aria-labelledby="evidence-drawer-title" tabindex="-1" @keydown="onEvidenceDrawerKeydown">
      <header class="evidence-drawer-header workspace-drawer-header">
        <div><h2 id="evidence-drawer-title">{{ selectedCitationId ? "引用详情" : "处理过程" }}</h2><p>查看本次回答的来源与依据</p></div>
      <button
        class="drawer-close workspace-drawer-close"
        type="button"
        title="关闭引用来源"
        aria-label="关闭引用来源"
        @click="evidenceDrawerOpen = false"
      >
        ×
      </button>
      </header>
      <div class="evidence-drawer-body">
      <ChatEvidencePanel
        compact
        :bound="true"
        :knowledge-name="selectedKnowledgeName"
        :trace="evidenceTrace"
        :latest-assistant="evidenceAssistant"
        :is-streaming="evidenceIsStreaming"
        :selected-citation-id="selectedCitationId"
        :highlight-citation-id="previewCitationId"
      >
        <template
          v-if="evidenceDrawerOpen && evidenceAssistant && (evidenceAssistant.executionProgress ||
            evidenceAssistant.supervisorState || evidenceAssistant.supervisorPlan || evidenceAssistant.traceSnapshot?.retrieval)"
          #execution="{ elapsedMs, changeTab }"
        >
          <ExecutionTaskProgress
            :key="evidenceAssistant.id"
            record-only
            @record-tab="changeTab"
            :progress="evidenceAssistant.executionProgress"
            :supervisor-plan="evidenceAssistant.supervisorPlan"
            :supervisor-state="evidenceAssistant.supervisorState"
            :answer-view="evidenceAssistant.answerView"
            :result-status="evidenceAssistant.answerView?.status"
            :result-reasons="evidenceAssistant.answerView?.reason_codes"
            :session-id="dialogue.sessionId"
            :request-id="recordRequest || undefined"
            :audit-scope="recordAuditScope"
            :retrieval="recordRequest ? evidenceAssistant.traceSnapshot?.retrieval : null"
            :streaming="evidenceIsStreaming"
            :fallback-elapsed-ms="recordRequest && recordRequest === evidenceTrace.requestId ? elapsedMs : null"
            :interrupted="!evidenceIsStreaming && evidenceAssistant.executionProgress?.status === 'running'"
          />
        </template>
      </ChatEvidencePanel>
      </div>
    </aside>
    </Teleport>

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
.dialogue-header-button { display: inline-flex; align-items: center; gap: 8px; padding: 8px; border: 0; border-radius: 8px; background: transparent; color: var(--c-text); font: inherit; white-space: nowrap; cursor: pointer; }
.history-panel { min-height: 0; overflow: hidden; }
.history-panel :deep(.session-rail) { height: 100%; box-sizing: border-box; }
.dialogue-header-button:hover { background: var(--c-surface-2); }
.dialogue-header-button:focus-visible { outline: var(--focus-outline); outline-offset: 2px; }
.dialogue-header-button:disabled { opacity: .5; cursor: default; }
.history-button { justify-content: center; width: 36px; height: 36px; color: var(--c-text-sub); }
.history-button[aria-expanded="true"] { background: var(--c-brand-soft); color: var(--c-brand-link); }
.new-dialogue { font-weight: 600; }
.new-dialogue:is(:hover, :focus-visible):not(:disabled) { background: var(--c-brand-soft); color: var(--c-brand-link); }
.welcome-heading { display: flex; align-items: center; justify-content: center; gap: 12px; }
.welcome-heading .welcome-emblem { width: 40px; height: 40px; flex: none; }
.dialogue-main { grid-column: 2; }
@media (max-width: 600px) {
  .dialogue-page .agentos-empty { padding: 32px 16px 80px; }
  .welcome-heading { gap: 8px; }
  .welcome-heading .welcome-title { font-size: 20px; }
  .welcome-heading .welcome-emblem { width: 30px; height: 30px; }
  .dialogue-page :deep(#dialogue-history) { position: absolute; inset: 0 auto 0 0; width: min(300px, 100%); z-index: 10; background: var(--c-surface); }
  .dialogue-page.agent-report { grid-template-columns: 0 minmax(0, 1fr); }
  .workspace-rail-resizer { display: none; }
}
.dialogue-page {
  --chat-content-width: 760px;
  --chat-start-width: var(--chat-content-width);
  position: relative;
  display: grid;
  grid-template-columns: var(--workspace-sidebar-w, 300px) minmax(0, 1fr);
  height: 100%;
  min-height: 0;
  background: transparent;
  overflow: hidden;
  transition: grid-template-columns 0.18s ease;
}

.workspace-rail-resizer {
  position: absolute;
  inset-block: 0;
  left: calc(var(--workspace-sidebar-w, 300px) - 4px);
  z-index: 3;
  width: 8px;
  cursor: col-resize;
  transition: left 0.18s ease;
}
:global(body.is-resizing-rail) .dialogue-page,
:global(body.is-resizing-rail) .workspace-rail-resizer { transition: none; }

.workspace-rail-resizer:focus-visible {
  outline: var(--focus-outline);
  outline-offset: -2px;
}

.session-attachment-trigger {
  position: relative;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  gap: 6px;
  flex: none;
  height: 36px;
  padding: 5px 12px;
  border: var(--border-width) solid var(--c-border);
  border-radius: 8px;
  background: var(--c-surface-soft);
  color: var(--c-brand-link);
  font: inherit;
  font-size: var(--text-caption);
}
.session-attachment-trigger:focus-visible { outline: var(--focus-outline); outline-offset: 2px; }
.welcome-attachments { justify-self: center; }
.conversation-title { flex: 1; min-width: 0; margin-right: auto; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; color: var(--c-text); font-size: var(--text-label); font-weight: var(--weight-semibold); }
.welcome-emblem { width: 48px; height: 48px; object-fit: contain; }

.session-attachment-trigger:hover:not(:disabled),
.session-attachment-trigger.active {
  border-color: rgba(var(--c-brand-rgb), 0.24);
  background: var(--c-brand-soft);
}

.dialogue-main {
  min-width: 0;
  min-height: 0;
  display: flex;
  flex-direction: column;
  background: transparent;
}

.dialogue-page :deep(.rail-head strong) { white-space: nowrap; font-size: var(--text-body); }

.history-sync-notice {
  display: grid;
  grid-template-columns: 34px minmax(0, 1fr) auto;
  align-items: center;
  gap: 12px;
  margin: 14px var(--workspace-pad-x) 0;
  border: 1px solid color-mix(in srgb, var(--c-warning) 22%, var(--c-border));
  border-radius: 10px;
  background: color-mix(in srgb, var(--c-warning-soft) 60%, var(--c-surface-soft));
  color: var(--c-text);
  padding: 14px 16px;
}

.history-sync-notice__icon { display: grid; place-items: center; width: 34px; height: 34px; border-radius: 10px; background: var(--c-warning-soft); color: var(--c-warning); }
.history-sync-notice__copy { min-width: 0; overflow-wrap: anywhere; }
.history-sync-notice__actions { display: flex; flex-wrap: wrap; align-items: center; justify-content: flex-end; gap: 8px; }
.notice-action { display: inline-flex; align-items: center; justify-content: center; gap: 7px; min-height: 36px; padding: 0 13px; border: 1px solid transparent; border-radius: 8px; font: inherit; font-size: var(--text-label); font-weight: var(--weight-semibold); line-height: 1.4; white-space: nowrap; cursor: pointer; }
.notice-action svg { flex: none; }
.notice-action--quiet { background: transparent; color: var(--c-text-sub); }
.notice-action--quiet:hover { background: var(--c-surface); border-color: var(--c-border); color: var(--c-text); }
.notice-action:focus-visible { outline: var(--focus-outline); outline-offset: 3px; }
@media (max-width: 760px) {
  .history-sync-notice { grid-template-columns: 34px minmax(0, 1fr); margin-inline: 16px; }
  .history-sync-notice__actions, .history-sync-notice > .console-refresh-button { grid-column: 1 / -1; justify-self: end; }
}

.history-sync-notice strong,
.history-sync-notice p {
  display: block;
  margin: 0;
}

.history-sync-notice strong {
  font-size: var(--text-label);
  font-weight: var(--weight-bold);
}

.history-sync-notice p {
  margin-top: 3px;
  color: var(--c-text-sub);
  font-size: var(--text-caption);
  line-height: 1.6;
}

.session-workspace-enter-active,
.session-workspace-leave-active {
  transition: opacity 160ms ease;
}

.session-workspace-enter-from,
.session-workspace-leave-to {
  opacity: 0;
}

.composer-region {
  flex: none;
  min-width: 0;
}

.agentos-empty {
  flex: 1;
  display: grid;
  align-content: safe center;
  justify-items: stretch;
  gap: 22px;
  overflow: auto;
  padding: 48px 40px 140px;
}

.empty-card {
  width: min(100%, var(--chat-start-width, 1180px));
  display: grid;
  justify-items: center;
  gap: 12px;
  margin: 0 auto 4px;
  text-align: center;
}

h1 {
  margin: 0;
  color: var(--c-text);
  font-family: inherit;
  display: flex;
  align-items: center;
  min-width: 0;
  font-size: 28px;
  font-weight: var(--weight-semibold);
  letter-spacing: -.025em;
  line-height: 1.4;
}


.welcome-access-note { margin: 0; max-width: 48ch; font-size: var(--text-caption); line-height: 1.7; color: var(--c-text-sub); }
.welcome-start { display: grid; gap: 14px; width: min(100%, var(--chat-start-width, 1180px)); margin: 0 auto; text-align: center; }
.welcome-note { min-height: 20px; margin: 0; color: var(--c-text-sub); font-size: 13px; line-height: 1.7; }
.attachment-policy-notice { width: min(100%, var(--chat-start-width, var(--chat-content-width))); margin: 0 auto; padding-inline: 18px; box-sizing: border-box; }
.agentos-empty > .empty-card, .agentos-empty > .empty-dialogue-composer, .agentos-empty > .welcome-start {
  animation: welcome-arrive 320ms cubic-bezier(.22, 1, .36, 1) both;
}
@keyframes welcome-arrive { from { opacity: .6; transform: translateY(8px); } to { opacity: 1; transform: translateY(0); } }

@media (max-width: 1300px) {
  .agentos-empty { padding-inline: 28px; }
  h1 { font-size: 26px; }
}

.empty-dialogue-composer {
  width: min(100%, var(--chat-start-width, 1180px));
  margin: 0 auto;
  padding: 0;
}

.empty-dialogue-composer :deep(.composer-card) {
  padding: 16px 18px 12px;
}
.empty-dialogue-composer :deep(.composer-input) { min-height: 52px; }
.showcase-examples {
  display: grid;
  gap: 10px;
  width: min(100%, 800px);
  padding: 14px;
  border: 1px solid var(--c-border);
  border-radius: var(--r-md);
  background: var(--c-surface-soft);
  font-size: var(--text-label);
}
.showcase-examples__heading, .showcase-examples__actions { display: flex; flex-wrap: wrap; gap: 8px; }
.showcase-examples__heading { justify-content: space-between; }
.showcase-examples button {
  min-height: 35px;
  padding: 4px 10px;
  color: var(--c-text);
  background: var(--c-surface);
  border: 1px solid var(--c-border);
  border-radius: var(--r-sm);
  font: inherit;
  cursor: pointer;
}
.showcase-examples button:hover { background: var(--c-brand-soft); border-color: var(--c-brand); }
.showcase-examples a { color: var(--c-brand-link); }
.showcase-examples p { margin: 0; color: var(--c-text-sub); }
.empty-dialogue-composer :deep(.answer-method-picker summary) {
  border-color: transparent;
  color: var(--c-text-sub);
  padding-inline: 6px;
}

.evidence-column {
  opacity: 0;
  pointer-events: none;
  transform: translateX(16px);
  transition:
    opacity 0.2s ease,
    transform 0.2s ease,
    visibility 0s linear 0.2s;
  visibility: hidden;
}

.evidence-drawer-header h2 { margin: 0; font-size: 17px; color: var(--c-text); }
.evidence-drawer-header p { margin: 4px 0 0; font-size: var(--text-caption); color: var(--c-text-muted); }
.evidence-drawer-body { flex: 1; min-height: 0; padding: var(--drawer-content-padding); overflow: hidden; }
.evidence-drawer-body :deep(.evidence-panel) { overscroll-behavior: contain; scrollbar-gutter: stable; }

.evidence-column.drawer-open {
  opacity: 1;
  pointer-events: auto;
  transform: translateX(0);
  transition-delay: 0s;
  visibility: visible;
}

.evidence-backdrop {
  opacity: 0;
  pointer-events: none;
  transition: opacity 0.2s ease;
}

.evidence-backdrop.open {
  opacity: 1;
  pointer-events: auto;
}

@media (prefers-reduced-motion: reduce) {
  .dialogue-page, .workspace-rail-resizer { transition: none; }
  .agentos-empty > .empty-card, .agentos-empty > .empty-dialogue-composer, .agentos-empty > .welcome-start { animation: none; }
  .evidence-column,
  .evidence-backdrop,
  .session-workspace-enter-active,
  .session-workspace-leave-active {
    transition: none;
  }
}

.empty-dialogue-composer :deep(.composer-card),
.empty-dialogue-composer :deep(.queued-messages) {
  width: 100%;
}

</style>
