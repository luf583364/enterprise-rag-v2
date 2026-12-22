import type { ReasoningEffort } from "@shared/modelAccess";
import { defineStore } from "pinia";
import { applyDeliveryChunk } from "@/utils/deliveryStream";
import { appendVerifiedSection } from "@/utils/verifiedSections";
import { computed, ref, shallowRef, watch } from "vue";
import { runBusinessTurn } from "@/api/business";
import { AGENT_SCOPE_CHANGED } from "@/api/chat";
import { SessionsApiError, sessionsApi } from "@/api/sessions";
import { fetchNetworkAvailability, networkReason } from "@/api/networkPolicy";
import type { AnswerMethod, NetworkAvailabilityV1 } from "@shared/networkPolicy";
import { useAuthStore } from "@/stores/auth";
import { useSessionsStore, type ChatSession } from "@/stores/sessions";
import { revokedChatDelivery, type ChatMessage, type TraceState } from "@/stores/chat";
import type { ChatEvent, WireCitation } from "@/types/events";
import type {
  MessageDTO,
  MessageStructuredResultDTO,
  SessionMemoryCapabilityDTO,
} from "@/types/sessions";
import {
  answerViewFromStructuredResult,
  agentFilesFromStructuredResult,
  executionProgressFromStructuredResult,
  attachmentRefsFromStructuredResult,
  structuredResultFromMessage,
  supervisorProjectionsFromStructuredResult,
  tableFromStructuredResult,
} from "@/utils/messageStructuredResult";
import { chatMessageStatus, completedChatHistory, restoredChatTransportError } from "@/utils/chatHistory";
import { activeClarificationResume, isRetryableClarificationFailure, type PendingClarification } from "@/utils/clarificationResume";
import type { BusinessExecutionStatus, BusinessMessagePayload } from "@shared/business";
import type { RequestedAnalysisOutputRefV2 } from "@shared/chat";
import type { PendingTaskViewV1 } from "@shared/pending-task";
import { CLIENT_STREAM_STOPPED } from "@/utils/messageRecovery";
import { recoverCompletedReport, recoverReportByRequest, listReportInteractionTasks, reportInteractionState, cancelReportInteraction, reportPollDelay, ReportExportApiError } from "@/api/reportExport";

const DEFAULT_DIALOGUE_SESSION_ID = "dialogue-default";
// Keep this in sync with WorkspaceRouteRequest.history (max_length=20).
// Older turns remain stored and visible; only the bounded context window is
// sent to the routing and engine APIs.
const MAX_ROUTING_HISTORY_TURNS = 20;
const RETRIEVAL_PROGRESS_PREFIX = "正在检索知识库并整理回答";

type DialogueRun = {
  sessionId: string;
  controller: AbortController;
  phase: "preparing" | "streaming";
  assistantId: string | null;
  answerStarted: boolean;
  clientMessageWritesAllowed: boolean;
  reportRequested?: boolean;
  agentRunId?: string;
};

export type QueuedDialogueMessage = {
  id: string;
  content: string;
  editing: boolean;
  error: string | null;
  bindingRevision: number | null;
};

export const useDialogueStore = defineStore("dialogue", () => {
  const auth = useAuthStore();
  const sessions = useSessionsStore();
  const sessionId = ref(DEFAULT_DIALOGUE_SESSION_ID);
  const reasoningEffort = ref<ReasoningEffort | null>(null);
  const networkAvailability = ref<NetworkAvailabilityV1 | null>(null);
  const networkState = ref<"unknown" | "loading" | "ready" | "off" | "error">("unknown");
  const networkError = ref("");
  const networkChanging = ref(false);
  const pendingAnswerMethod = ref<AnswerMethod | null>(null);
  const defaultModelSyncSession = ref<string | null>(null);
  const networkBinding = computed(() => sessions.sessions.find(item => item.id === sessionId.value)?.networkBinding ?? null);
  watch(() => [sessionId.value, auth.identityRevision, networkBinding.value?.answer_model_entry_id, networkBinding.value?.answer_method], () => { reasoningEffort.value = null; });
  const networkBlocked = computed(() => networkChanging.value ||
    ["loading", "error"].includes(networkState.value) ||
    (networkState.value === "ready" && (!networkBinding.value ||
      !networkAvailability.value?.methods.some(item =>
        item.answer_method === networkBinding.value?.answer_method && item.available))) ||
    (Boolean(networkBinding.value) && networkState.value === "off"));
  let availabilityRequest = 0;
  let preparedAvailabilityKey: string | null = null;
  let availabilityLoading: { key: string; promise: Promise<void> } | null = null;
  const messagesBySession = ref<Record<string, ChatMessage[]>>({
    [DEFAULT_DIALOGUE_SESSION_ID]: [],
  });
  const historyLoadErrorsBySession = ref<Record<string, string | undefined>>({});
  const submissionErrorsBySession = ref<Record<string, string | undefined>>({});
  const activeRuns = shallowRef<Record<string, DialogueRun>>({});
  const isStreaming = computed(() => activeRuns.value[sessionId.value]?.phase === "streaming");
  const runningSessionIds = computed(() => Object.keys(activeRuns.value));
  const draftsBySession = ref<Record<string, string>>({});
  const queuedBySession = ref<Record<string, QueuedDialogueMessage[]>>({});
  const queuedMessages = computed(() => queuedBySession.value[sessionId.value] ?? []);
  const draft = computed({
    get: () => draftsBySession.value[sessionId.value] ?? "",
    set: (value: string) => { draftsBySession.value[sessionId.value] = value; },
  });
  const pendingClarificationsBySession = ref<Record<string, PendingClarification | undefined>>({});
  const pendingTasksBySession = ref<Record<string, PendingTaskViewV1 | undefined>>({});
  const pendingTaskErrors = ref<Record<string, string | undefined>>({});
  const recoveringPendingTasks = ref<Record<string, boolean | undefined>>({});
  const pendingTaskRequests: Record<string, number> = {};
  const pendingTask = computed(() => pendingTasksBySession.value[sessionId.value]?.task ?? null);
  const pendingTaskError = computed(() => pendingTaskErrors.value[sessionId.value] ?? "");
  const pendingTaskBusy = computed(() => Boolean(recoveringPendingTasks.value[sessionId.value]));
  const pendingTaskReady = computed(() => Boolean(activeClarificationResume(pendingClarificationsBySession.value, sessionId.value)));
  const pendingClarification = computed(() => {
    const pending = pendingClarificationsBySession.value[sessionId.value];
    return pending?.messageId ? { messageId: pending.messageId, expiresAt: pending.expires_at } : null;
  });
  const subjectChoice = computed(() => {
    const pending = pendingClarificationsBySession.value[sessionId.value];
    return pending?.subject_choice && pending.messageId ? {
      ...pending.subject_choice, pendingId: pending.pending_route_state_id,
      messageId: pending.messageId, expiresAt: pending.expires_at,
    } : null;
  });

  async function chooseSubject(pendingId: string, optionId: string): Promise<boolean> {
    const pending = pendingClarificationsBySession.value[sessionId.value];
    if (!pending || pending.pending_route_state_id !== pendingId ||
      !activeClarificationResume(pendingClarificationsBySession.value, sessionId.value)) {
      submissionErrorsBySession.value[sessionId.value] = "该选择已过期或已处理，请重新提出原问题。";
      return false;
    }
    const choice = pending.subject_choice;
    const label = choice?.options.find(o => o.option_id === optionId)?.label
      ?? (optionId === choice?.all_option_id ? "都看一下" : undefined);
    if (!label) return false;
    return sendMessageForSession(sessionId.value, label, [], undefined, false, undefined, optionId);
  }
  const tracesBySession = ref<Record<string, TraceState>>({
    [DEFAULT_DIALOGUE_SESSION_ID]: emptyTrace(DEFAULT_DIALOGUE_SESSION_ID),
  });
  const unreadSessionIds = ref<string[]>([]);
  const trace = computed(() => traceForSession(sessionId.value));
  const inputLocked = computed(() => Boolean(activeRuns.value[sessionId.value] || recoveringPendingTasks.value[sessionId.value]));
  watch([inputLocked, sessionId], ([locked, target]) => {
    if (locked || defaultModelSyncSession.value !== target) return;
    defaultModelSyncSession.value = null;
    void syncDefaultAnswerModel();
  });
  const messages = computed(() => currentMessages());
  const historyLoadError = computed(() => historyLoadErrorsBySession.value[sessionId.value] ?? null);
  const submissionError = computed(() => submissionErrorsBySession.value[sessionId.value] ?? null);
  const latestBusinessPayload = computed<BusinessMessagePayload | null>(() => {
    const assistant = [...messages.value]
      .reverse()
      .find((message) => message.role === "assistant" && message.business);
    return assistant?.business ?? null;
  });
  const hydratedSessions = new Set<string>();

  watch(() => auth.identityRevision, () => {
    runningSessionIds.value.forEach(target => abortStream(target, false));
    sessionId.value = DEFAULT_DIALOGUE_SESSION_ID;
    networkAvailability.value = null;
    networkState.value = "unknown";
    networkError.value = "";
    networkChanging.value = false;
    pendingAnswerMethod.value = null;
    defaultModelSyncSession.value = null;
    availabilityRequest += 1;
    preparedAvailabilityKey = null;
    availabilityLoading = null;
    messagesBySession.value = { [DEFAULT_DIALOGUE_SESSION_ID]: [] };
    tracesBySession.value = { [DEFAULT_DIALOGUE_SESSION_ID]: emptyTrace(DEFAULT_DIALOGUE_SESSION_ID) };
    historyLoadErrorsBySession.value = {};
    submissionErrorsBySession.value = {};
    pendingClarificationsBySession.value = {};
    pendingTasksBySession.value = {};
    pendingTaskErrors.value = {};
    recoveringPendingTasks.value = {};
    unreadSessionIds.value = [];
    draftsBySession.value = {};
    queuedBySession.value = {};
    hydratedSessions.clear();
  }, { flush: "sync" });

  function selectSession(targetSessionId: string): boolean {
    ensureSession(targetSessionId);
    sessionId.value = targetSessionId;
    traceForSession(targetSessionId);
    markSessionRead(targetSessionId);
    void hydrateMessages(targetSessionId).then(async () => {
      await loadPendingTask(targetSessionId);
      await restoreAgentTask(targetSessionId);
      void restoreReportTask(targetSessionId);
    });
    return true;
  }

  function availabilityKey(): string {
    return JSON.stringify([auth.identityRevision, sessionId.value, networkBinding.value?.revision ?? null]);
  }

  function prepareNetworkAvailability(): Promise<void> {
    if (preparedAvailabilityKey === availabilityKey() && ["ready", "off"].includes(networkState.value)) {
      return Promise.resolve();
    }
    return loadNetworkAvailability();
  }

  function loadNetworkAvailability(background = false): Promise<void> {
    if (!auth.isAuthenticated) { networkState.value = "off"; return Promise.resolve(); }
    const key = availabilityKey();
    if (availabilityLoading?.key === key) return availabilityLoading.promise;
    const promise = fetchAvailability(key, background).finally(() => {
      if (availabilityLoading?.promise === promise) availabilityLoading = null;
    });
    availabilityLoading = { key, promise };
    return promise;
  }

  async function fetchAvailability(key: string, background: boolean): Promise<void> {
    const request = ++availabilityRequest;
    const identity = auth.identityRevision;
    const targetSessionId = sessionId.value;
    if (!background || networkState.value !== "ready") networkState.value = "loading";
    networkError.value = "";
    try {
      const activeSessionId = sessions.isPersistedSession(targetSessionId)
        ? targetSessionId
        : undefined;
      const result = await fetchNetworkAvailability(activeSessionId);
      if (request !== availabilityRequest || identity !== auth.identityRevision || key !== availabilityKey()) return;
      networkAvailability.value = result;
      preparedAvailabilityKey = key;
      networkState.value = !result || result.methods.every(item =>
        !item.available && item.reason_code === "network_modes_unavailable") ? "off" : "ready";
      if (networkState.value === "off" && networkBinding.value) networkError.value = "此会话的回答方式已停用，请联系管理员。";
    } catch {
      if (request !== availabilityRequest || identity !== auth.identityRevision || key !== availabilityKey()) return;
      preparedAvailabilityKey = null;
      networkAvailability.value = null;
      networkState.value = "error";
      networkError.value = "回答方式暂时无法确认，请刷新后重试。";
    }
  }

  async function changeAnswerMethod(method: AnswerMethod): Promise<boolean> {
    if (networkBinding.value?.answer_method === method) return false;
    return applyAnswerMethod(method, false);
  }

  async function changeAnswerModel(modelEntryId: string): Promise<boolean> {
    const method = networkBinding.value?.answer_method;
    if (!method || networkBinding.value?.answer_model_entry_id === modelEntryId) return false;
    return applyAnswerMethod(method, false, modelEntryId);
  }

  async function syncDefaultAnswerModel(): Promise<boolean> {
    if (!networkBinding.value) return true;
    if (inputLocked.value) {
      defaultModelSyncSession.value = sessionId.value;
      return true;
    }
    const identity = auth.identityRevision, target = sessionId.value;
    await loadNetworkAvailability();
    if (identity !== auth.identityRevision || target !== sessionId.value) return false;
    const binding = networkBinding.value;
    if (!binding || networkState.value !== "ready") return false;
    const model = networkAvailability.value?.methods.find(item =>
      item.answer_method === binding.answer_method && item.available,
    )?.answer_model_options?.find(item => item.is_default);
    if (!model) return false;
    if (binding.answer_model_entry_id === model.model_entry_id) return true;
    return changeAnswerModel(model.model_entry_id);
  }

  async function createConversation(method: AnswerMethod): Promise<boolean> {
    return applyAnswerMethod(method, true);
  }

  async function applyAnswerMethod(
    method: AnswerMethod,
    createNew: boolean,
    requestedModelEntryId?: string,
  ): Promise<boolean> {
    const availability = networkAvailability.value;
    if (!createNew && inputLocked.value) return false;
    if (networkChanging.value || networkState.value !== "ready" || !availability) return false;
    const availableMethod = availability.methods.find(item =>
      item.answer_method === method && item.available
    );
    if (!availableMethod) return false;
    const modelOptions = availableMethod.answer_model_options ?? [];
    const selectedModelEntryId = requestedModelEntryId ??
      modelOptions.find(item => item.is_default)?.model_entry_id ??
      modelOptions[0]?.model_entry_id;
    if (requestedModelEntryId && !modelOptions.some(
      item => item.model_entry_id === requestedModelEntryId
    )) return false;
    const identity = auth.identityRevision;
    const originalSessionId = sessionId.value;
    const binding = networkBinding.value;
    networkChanging.value = true;
    if (!createNew && binding && method !== binding.answer_method) pendingAnswerMethod.value = method;
    networkError.value = "";
    try {
      const preference = {
        contract_version: "network-policy.v1" as const,
        answer_method: method,
        ...(selectedModelEntryId ? { answer_model_entry_id: selectedModelEntryId } : {}),
        expected_availability_revision: availability.availability_revision,
      };
      const creating = createNew || (!binding && !sessions.isPersistedSession(originalSessionId));
      const target: ChatSession & { availability?: NetworkAvailabilityV1 } = creating
        ? await sessions.createNetworkSession(preference)
        : await sessions.updateNetworkSession(originalSessionId, preference, binding?.revision ?? 0);
      if (identity !== auth.identityRevision || sessionId.value !== originalSessionId) return false;
      if (!creating && target.availability &&
          target.networkBinding?.revision === networkBinding.value?.revision) {
        availabilityRequest++;
        networkAvailability.value = target.availability;
        preparedAvailabilityKey = availabilityKey();
        networkState.value = "ready";
        networkError.value = "";
      }
      if (target.id !== originalSessionId) {
        if (!createNew) {
          draftsBySession.value[target.id] = draftsBySession.value[originalSessionId] ?? "";
          delete draftsBySession.value[originalSessionId];
        }
        sessions.selectSession(target.id, false);
        selectSession(target.id);
      }
      return true;
    } catch (error) {
      if (identity !== auth.identityRevision || sessionId.value !== originalSessionId) return false;
      await loadNetworkAvailability();
      if (identity !== auth.identityRevision || sessionId.value !== originalSessionId) return false;
      networkError.value = error instanceof SessionsApiError && error.status === 409
        ? "可用方式已更新，草稿已保留，请重新选择。"
        : "回答方式未能更新，草稿已保留，请重试。";
      return false;
    } finally {
      if (identity === auth.identityRevision) {
        networkChanging.value = false;
        pendingAnswerMethod.value = null;
      }
    }
  }

  /** Best-effort load of server-persisted history (P1-2) — only fills in when
   * this session has no local messages yet, never clobbers in-flight state. */
  async function hydrateMessages(targetSessionId: string): Promise<void> {
    const revision = auth.identityRevision;
    if (hydratedSessions.has(targetSessionId)) {
      return;
    }
    hydratedSessions.add(targetSessionId);
    if ((messagesBySession.value[targetSessionId]?.length ?? 0) > 0) {
      return;
    }
    try {
      if (!(await sessions.ensurePersistedSession(targetSessionId))) {
        if (revision !== auth.identityRevision) return;
        hydratedSessions.delete(targetSessionId);
        historyLoadErrorsBySession.value[targetSessionId] = "会话未能同步到服务端，请恢复服务后重试。";
        return;
      }
      if (revision !== auth.identityRevision) return;
      const remote = await sessionsApi.listMessages(targetSessionId, auth.normalizedApiKey);
      if (revision !== auth.identityRevision) return;
      if (!messagesBySession.value[targetSessionId]) return;
      if (remote.length > 0 && (messagesBySession.value[targetSessionId]?.length ?? 0) === 0) {
        messagesBySession.value[targetSessionId] = remote.map(toChatMessage);
      }
      delete historyLoadErrorsBySession.value[targetSessionId];
    } catch {
      if (revision !== auth.identityRevision) return;
      hydratedSessions.delete(targetSessionId);
      historyLoadErrorsBySession.value[targetSessionId] =
        "该会话历史暂时无法加载，请检查服务后重试。";
      // backend 501 / offline / unknown session — stay on local-only history
    }
  }

  async function retryHistoryLoad(): Promise<void> {
    const targetSessionId = sessionId.value;
    hydratedSessions.delete(targetSessionId);
    delete historyLoadErrorsBySession.value[targetSessionId];
    await hydrateMessages(targetSessionId);
    await loadPendingTask(targetSessionId);
  }

  async function loadPendingTask(target = sessionId.value): Promise<void> {
    if (!auth.isAuthenticated || !sessions.isPersistedSession(target) || activeRuns.value[target] || recoveringPendingTasks.value[target]) return;
    const identity = auth.identityRevision;
    const generation = pendingTaskRequests[target] = (pendingTaskRequests[target] ?? 0) + 1;
    try {
      const result = await sessionsApi.pendingTask(target);
      if (identity !== auth.identityRevision || generation !== pendingTaskRequests[target] || activeRuns.value[target]) return;
      if (!result.enabled) {
        delete pendingTasksBySession.value[target];
        delete pendingTaskErrors.value[target];
        return;
      }
      pendingTasksBySession.value[target] = result;
      if (result.status === "unavailable") {
        delete pendingClarificationsBySession.value[target];
        pendingTaskErrors.value[target] = "原待办已不能继续，请重新提出完整问题。";
      } else {
        delete pendingTaskErrors.value[target];
        if (result.status === "none") delete pendingClarificationsBySession.value[target];
      }
    } catch (error) {
      if (identity !== auth.identityRevision || generation !== pendingTaskRequests[target] || activeRuns.value[target]) return;
      // Older APIs have no recovery endpoint; retain their existing live clarification behavior.
      if (error instanceof SessionsApiError && [404, 501].includes(error.status)) return;
      pendingTaskErrors.value[target] = "待办状态暂时无法读取，请重试。";
    }
  }

  async function recoverPendingTask(): Promise<boolean> {
    const target = sessionId.value;
    const task = pendingTasksBySession.value[target]?.task;
    if (!task || activeRuns.value[target] || recoveringPendingTasks.value[target]) return false;
    const identity = auth.identityRevision;
    const generation = pendingTaskRequests[target] = (pendingTaskRequests[target] ?? 0) + 1;
    recoveringPendingTasks.value[target] = true;
    try {
      const result = await sessionsApi.recoverPendingTask(target, {
        pending_route_state_id: task.pending_route_state_id, expected_revision: task.revision,
      });
      if (identity !== auth.identityRevision || generation !== pendingTaskRequests[target] || target !== sessionId.value || activeRuns.value[target]) return false;
      const expiry = Date.parse(result.expires_at);
      if (result.pending_route_state_id !== task.pending_route_state_id || !Number.isFinite(expiry) || expiry <= Date.now()) {
        throw new Error("pending task changed");
      }
      pendingClarificationsBySession.value[target] = { ...result,
        messageId: [...(messagesBySession.value[target] ?? [])].reverse().find(m => m.role === "assistant")?.id };
      delete pendingTaskErrors.value[target];
      return true;
    } catch {
      if (identity !== auth.identityRevision || generation !== pendingTaskRequests[target] || target !== sessionId.value) return false;
      delete pendingClarificationsBySession.value[target];
      pendingTaskErrors.value[target] = "待办已变化或暂不可恢复，请刷新状态后再继续。";
      return false;
    } finally {
      if (identity === auth.identityRevision) delete recoveringPendingTasks.value[target];
    }
  }

  async function cancelPendingTask(): Promise<boolean> {
    if (inputLocked.value) return false;
    const target = sessionId.value;
    const identity = auth.identityRevision;
    if (!activeClarificationResume(pendingClarificationsBySession.value, target)
      && !await recoverPendingTask()) return false;
    if (target !== sessionId.value || identity !== auth.identityRevision) return false;
    // Cancellation is a user turn; the server owns the pending state and decision.
    return sendMessageForSession(target, "取消当前任务", []);
  }

  async function persistMessage(
    targetSessionId: string,
    message: {
      role: "user" | "assistant";
      content: string;
      citations?: WireCitation[];
      structuredResult?: MessageStructuredResultDTO | null;
      requestId?: string;
    },
  ): Promise<void> {
    const revision = auth.identityRevision;
    try {
      if (!(await sessions.ensurePersistedSession(targetSessionId))) return;
      if (revision !== auth.identityRevision) return;
      await sessionsApi.appendMessage(targetSessionId, {
        role: message.role,
        content: message.content,
        citations: message.citations,
        structured_result: message.structuredResult,
        request_id: message.requestId,
      }, auth.normalizedApiKey);
    } catch {
      // best-effort durability — chat must never block or error on this
    }
  }

  async function sendMessage(
    content: string,
    attachmentRefs: string[] = [],
    requestedAnalysisOutputRef?: RequestedAnalysisOutputRefV2,
    attachmentAnalysisRefresh = false,
  ): Promise<boolean> {
    if (queuedMessages.value.length && !activeClarificationResume(pendingClarificationsBySession.value, sessionId.value)) return false;
    return sendMessageForSession(sessionId.value, content, attachmentRefs,
      requestedAnalysisOutputRef, attachmentAnalysisRefresh);
  }

  async function sendMessageForSession(
    targetSessionId: string,
    content: string,
    attachmentRefs: string[] = [],
    requestedAnalysisOutputRef?: RequestedAnalysisOutputRefV2,
    attachmentAnalysisRefresh = false,
    queued?: QueuedDialogueMessage,
    selectedOptionId?: string,
  ): Promise<boolean> {
    const message = content.trim();
    if (!message || activeRuns.value[targetSessionId] || recoveringPendingTasks.value[targetSessionId] ||
        (!queued && targetSessionId === sessionId.value && networkBlocked.value)) return false;

    const revision = auth.identityRevision;
    const controller = new AbortController();
    pendingTaskRequests[targetSessionId] = (pendingTaskRequests[targetSessionId] ?? 0) + 1;
    delete pendingTasksBySession.value[targetSessionId];
    delete pendingTaskErrors.value[targetSessionId];
    const run: DialogueRun = {
      sessionId: targetSessionId, controller, phase: "preparing", assistantId: null,
      answerStarted: false, clientMessageWritesAllowed: true,
    };
    activeRuns.value = { ...activeRuns.value, [targetSessionId]: run };
    const isCurrent = () => revision === auth.identityRevision && activeRuns.value[targetSessionId] === run;
    const boundNetwork = sessions.sessions.find(item => item.id === targetSessionId)?.networkBinding ?? undefined;
    delete submissionErrorsBySession.value[targetSessionId];
    if (queued) {
      if (queued.bindingRevision !== (boundNetwork?.revision ?? null)) {
        rejectSubmission(run, networkReason("network_context_changed"));
        return false;
      }
      if (auth.isAuthenticated) {
        try {
          const available = await fetchNetworkAvailability(targetSessionId);
          if (!isCurrent()) return false;
          const off = !available || available.methods.every(item =>
            !item.available && item.reason_code === "network_modes_unavailable");
          if ((off && boundNetwork) || (!off && (!boundNetwork ||
              !available?.methods.some(item => item.answer_method === boundNetwork.answer_method && item.available)))) {
            rejectSubmission(run, "暂存提问的回答方式已不可用，未发送。");
            return false;
          }
        } catch {
          if (!isCurrent()) return false;
          rejectSubmission(run, "暂存提问的回答方式暂时无法确认，未发送。");
          return false;
        }
      }
    }
    let capability: SessionMemoryCapabilityDTO;
    try {
      capability = auth.isAuthenticated
        ? await resolveMemoryCapability(targetSessionId)
        : disabledMemoryCapability(targetSessionId);
    } catch {
      if (!isCurrent()) return false;
      rejectSubmission(run, memoryPreparationErrorText());
      return false;
    }
    if (!isCurrent()) return false;

    if (boundNetwork && capability.mode !== "primary") {
      rejectSubmission(run, "此回答方式需要服务端会话支持，暂时无法发送。");
      return false;
    }

    delete submissionErrorsBySession.value[targetSessionId];
    const correlationId = `turn-${crypto.randomUUID()}`;
    ensureSession(targetSessionId);
    const current = messagesBySession.value[targetSessionId];
    tracesBySession.value[targetSessionId] = emptyTrace(targetSessionId);
    traceForSession(targetSessionId).startedAt = Date.now();
    markSessionRead(targetSessionId);
    run.phase = "streaming";
    run.assistantId = newMessageId("assistant");
    run.clientMessageWritesAllowed = capability.client_message_writes_allowed;
    activeRuns.value = { ...activeRuns.value };
    const turnStartedAt = new Date().toISOString();
    const userMessageId = newMessageId("user");
    current.push({
      id: userMessageId,
      role: "user",
      content: message,
      attachmentRefs: [...attachmentRefs],
      createdAt: turnStartedAt,
      citations: [],
      status: "complete",
    });
    hydratedSessions.add(targetSessionId);
    if (run.clientMessageWritesAllowed) {
      void persistMessage(targetSessionId, { role: "user", content: message,
        structuredResult: structuredResultFromMessage({ attachmentRefs }),
      });
    }
    current.push({
      id: run.assistantId,
      role: "assistant",
      content: "",
      attachmentAnalysisRequest: attachmentRefs.length ? { message, attachment_refs: [...attachmentRefs] } : null,
      createdAt: turnStartedAt,
      citations: [],
      table: null,
      status: "streaming",
      business: pendingPayload("submitting"),
      traceSnapshot: cloneTrace(activeTrace(run)),
    });

    const submittedClarification = activeClarificationResume(pendingClarificationsBySession.value, targetSessionId);
    const execute = () => runBusinessTurn(
      {
        message,
        sessionId: targetSessionId,
        history: capability.client_history_required
          ? completedChatHistory(current.slice(0, -2), MAX_ROUTING_HISTORY_TURNS) : [],
        clientCorrelationId: capability.mode === "primary" ? correlationId : undefined,
        expectedSessionRevision: capability.mode === "primary" ? capability.session_revision : undefined,
        attachmentRefs: [...new Set(attachmentRefs.filter(Boolean))],
        attachmentAnalysisRefresh,
        clarificationResume: submittedClarification && selectedOptionId
          ? { ...submittedClarification, selected_option_id: selectedOptionId } : submittedClarification,
        requestedAnalysisOutputRef,
        networkBinding: boundNetwork,
        reasoningEffort: reasoningEffort.value,
      },
      {
        apiKey: auth.normalizedApiKey,
        signal: controller.signal,
        onRun: (runId) => { if (isCurrent()) run.agentRunId = runId; },
        onStatus: (status) => { if (isCurrent()) updatePendingStatus(status, run); },
        onAnswerDelta: (content) => { if (isCurrent()) receiveAnswerDelta(content, run); },
        onChatEvent: (event) => { if (isCurrent()) applyChatEvent(event, run); },
      },
    );
    let continueQueue = false;
    try {
      let result = await execute();
      if (!isCurrent()) return false;

      const refreshedCapability = boundNetwork ? null : await refreshedPrimaryCapabilityForRetry(
        result,
        capability,
        targetSessionId,
      );
      if (!isCurrent()) return false;
      if (refreshedCapability) {
        capability = refreshedCapability;
        result = await execute();
        if (!isCurrent()) return false;
      }

      if ((boundNetwork || /^(network_|egress_)/.test(result.diagnostics.error_code ?? "")) && result.diagnostics.http_status !== null &&
          result.diagnostics.http_status >= 400) {
        discardProvisionalTurn(targetSessionId, userMessageId, run.assistantId);
        rejectSubmission(run, networkReason(result.diagnostics.error_code));
        if (sessionId.value === targetSessionId) void loadNetworkAvailability();
        return false;
      }

      if (isRejectedPrimaryIngress(result, capability)) {
        discardProvisionalTurn(targetSessionId, userMessageId, run.assistantId);
        await refreshPrimaryTranscript(targetSessionId, isCurrent);
        if (!isCurrent()) return false;
        rejectSubmission(run, primaryIngressErrorText(
          result.diagnostics.error_code,
        ));
        return false;
      }

      // Pre-routing failures have not consumed the server's pending intent.
      // Route events clear consumed choices, including later execution failures.
      if (result.status !== "failed" && result.status !== "permission_denied" && submittedClarification && pendingClarificationsBySession.value[targetSessionId]?.pending_route_state_id ===
          submittedClarification.pending_route_state_id) {
        delete pendingClarificationsBySession.value[targetSessionId];
      }
      finalizeTrace(result, run);
      if (run.reportRequested && result.diagnostics.error_code === "stream_incomplete" && result.diagnostics.request_id) {
        const recovered = await recoverCompletedReport(result.diagnostics.request_id, auth.normalizedApiKey, controller.signal);
        if (!isCurrent()) return false;
        if (recovered) {
          patchAssistant({ content: `报表已在后台完成。[打开报表](${recovered.secure_report_path})`, answerView: undefined, business: undefined, requestId: recovered.request_id }, run);
          sealAssistant("complete", run);
          return true;
        }
      }
      patchAssistant({
        content: result.text,
        requestId: result.diagnostics.request_id || undefined,
        business: result,
        citations: result.citations ?? [],
        traceSnapshot: cloneTrace(activeTrace(run)),
      }, run);
      sealAssistant(result.status === "failed" || result.status === "permission_denied" ? "error" : "complete", run);
      if (result.diagnostics.error_code === "attachment_analysis_reused" && capability.mode === "primary") {
        await refreshPrimaryTranscript(targetSessionId, isCurrent);
      }
      continueQueue = result.status !== "failed" && result.status !== "permission_denied"
        && activeTrace(run).route?.route !== "clarify";
      return true;
    } catch (error) {
      if (!isCurrent()) return false;
      applyClientError(error, run);
      return true;
    } finally {
      const owned = isCurrent();
      releaseRejectedSubmission(run);
      if (owned) {
        // Live credentials already continue the task; recovery does not support legacy pending states.
        if (!activeClarificationResume(pendingClarificationsBySession.value, targetSessionId)) void loadPendingTask(targetSessionId);
        if (run.reportRequested && !continueQueue) {
          setTimeout(() => { if (revision === auth.identityRevision) void restoreReportTask(targetSessionId); }, 0);
        }
        if (continueQueue) {
          // Finish this turn's UI callbacks before the next turn replaces the latest message.
          setTimeout(() => {
            if (revision === auth.identityRevision) void dispatchQueuedMessage(targetSessionId);
          }, 0);
        }
        else pauseQueuedMessages(targetSessionId, pendingClarificationsBySession.value[targetSessionId]
          ? "待发送提问已保留，确认后可继续发送。"
          : "上一条未完成，暂存提问已保留，点击发送继续。");
      }
    }
  }

  function queueMessage(content: string): boolean {
    const message = content.trim();
    if (!message || networkBlocked.value) return false;
    const target = sessionId.value;
    (queuedBySession.value[target] ??= []).push({
      id: crypto.randomUUID(), content: message, editing: false, error: null,
      bindingRevision: networkBinding.value?.revision ?? null,
    });
    void dispatchQueuedMessage(target);
    return true;
  }

  function editQueuedMessage(id: string): void {
    const item = queuedMessages.value.find(item => item.id === id);
    if (item) item.editing = true;
  }

  function updateQueuedMessage(id: string, content: string): void {
    const item = queuedMessages.value.find(item => item.id === id && item.editing);
    if (item) item.content = content;
  }

  function saveQueuedMessage(id: string): void {
    const item = queuedMessages.value.find(item => item.id === id);
    if (!item?.content.trim()) return;
    item.content = item.content.trim();
    item.editing = false;
    // Saving changes the text; a failed/changed binding still needs explicit retry.
    void dispatchQueuedMessage(sessionId.value);
  }

  function deleteQueuedMessage(id: string): void {
    queuedBySession.value[sessionId.value] = queuedMessages.value.filter(item => item.id !== id);
    void dispatchQueuedMessage(sessionId.value);
  }

  function resumeQueuedMessages(): void {
    if (activeClarificationResume(pendingClarificationsBySession.value, sessionId.value)) return;
    const item = queuedMessages.value[0];
    if (!item) return;
    queuedMessages.value.forEach(queued => { queued.error = null; });
    item.bindingRevision = networkBinding.value?.revision ?? null;
    void dispatchQueuedMessage(sessionId.value);
  }

  function pauseQueuedMessages(target: string, reason: string): void {
    const item = queuedBySession.value[target]?.[0];
    if (item) item.error = reason;
  }

  async function dispatchQueuedMessage(target: string): Promise<void> {
    if (activeRuns.value[target]) return;
    if (activeClarificationResume(pendingClarificationsBySession.value, target)) {
      pauseQueuedMessages(target, "待发送提问已保留，确认后可继续发送。");
      return;
    }
    const item = queuedBySession.value[target]?.[0];
    if (!item || item.editing || item.error) return;
    const identity = auth.identityRevision;
    queuedBySession.value[target].shift();
    const accepted = await sendMessageForSession(target, item.content, [], undefined, false, item);
    if (!accepted && identity === auth.identityRevision && submissionErrorsBySession.value[target]) {
      item.error = submissionErrorsBySession.value[target]!;
      (queuedBySession.value[target] ??= []).unshift(item);
    }
  }

  async function refreshedPrimaryCapabilityForRetry(
    result: BusinessMessagePayload,
    previous: SessionMemoryCapabilityDTO,
    targetSessionId: string,
  ): Promise<SessionMemoryCapabilityDTO | null> {
    if (
      previous.mode !== "primary" ||
      result.status !== "failed" ||
      result.diagnostics.error_code !== "session_revision_conflict"
    ) {
      return null;
    }
    try {
      const refreshed = await sessionsApi.memoryCapability(targetSessionId, auth.normalizedApiKey);
      return (
        refreshed.mode === "primary" &&
        refreshed.turn_state === "ready" &&
        refreshed.session_revision !== previous.session_revision
      )
        ? refreshed
        : null;
    } catch {
      return null;
    }
  }

  function isRejectedPrimaryIngress(
    result: BusinessMessagePayload,
    capability: SessionMemoryCapabilityDTO,
  ): boolean {
    return (
      capability.mode === "primary" &&
      result.status === "failed" &&
      [
        "session_revision_conflict",
        "session_turn_in_progress",
        "session_turn_conflict",
        "server_memory_request_invalid",
      ].includes(result.diagnostics.error_code ?? "")
    );
  }

  function discardProvisionalTurn(
    targetSessionId: string,
    userMessageId: string,
    assistantMessageId: string | null,
  ): void {
    messagesBySession.value[targetSessionId] = (
      messagesBySession.value[targetSessionId] ?? []
    ).filter((item) => item.id !== userMessageId && item.id !== assistantMessageId);
  }

  async function refreshPrimaryTranscript(targetSessionId: string, isCurrent: () => boolean): Promise<void> {
    try {
      const remote = await sessionsApi.listMessages(targetSessionId, auth.normalizedApiKey);
      if (!isCurrent()) return;
      messagesBySession.value[targetSessionId] = remote.map(toChatMessage);
      hydratedSessions.add(targetSessionId);
      delete historyLoadErrorsBySession.value[targetSessionId];
    } catch {
      // The rejection itself remains actionable even when the history refresh
      // cannot complete. Never recreate the rejected optimistic user message.
    }
  }

  function releaseRejectedSubmission(run: DialogueRun): void {
    if (activeRuns.value[run.sessionId] !== run) return;
    const next = { ...activeRuns.value };
    delete next[run.sessionId];
    activeRuns.value = next;
  }

  function rejectSubmission(run: DialogueRun, reason: string): void {
    submissionErrorsBySession.value[run.sessionId] = reason;
    releaseRejectedSubmission(run);
    pauseQueuedMessages(run.sessionId, reason);
  }

  function abortStream(targetSessionId = sessionId.value, cancelReport = true): void {
    const run = activeRuns.value[targetSessionId];
    if (!run) return;
    const requestId = activeAssistant(run)?.requestId;
    const revision = auth.identityRevision;
    if (cancelReport && run.agentRunId) {
      void fetch(`/api/chat/agent-runs/${encodeURIComponent(run.agentRunId)}/cancel`, { method: "POST" })
        .then(response => { if (!response.ok) throw new Error("cancel_unconfirmed"); })
        .catch(() => { if (revision === auth.identityRevision && activeAssistant(run)) activeAssistant(run)!.content += "\n后台取消尚未确认，请刷新查看任务状态。"; });
    }
    if (cancelReport && requestId && run.reportRequested) {
      void cancelReportInteraction(requestId, { headers: auth.normalizedApiKey ? { "X-API-Key": auth.normalizedApiKey } : undefined }).catch(() => {
        if (revision === auth.identityRevision && activeAssistant(run)) activeAssistant(run)!.content += "\n任务取消尚未确认，可在报告中心检查状态。";
      });
    }
    releaseRejectedSubmission(run);
    run.controller.abort();
    pauseQueuedMessages(targetSessionId, "上一条已停止，暂存提问已保留，点击发送继续。");
    if (run.phase === "streaming") {
      activeTrace(run).error = "已停止本次回答。";
      const assistant = activeAssistant(run);
      if (assistant) {
        assistant.content = [assistant.content, "已停止接收回答，当前内容可能不完整。"].filter(Boolean).join("\n\n");
        assistant.business = failedPayload(assistant.content);
        assistant.business.diagnostics.request_id = assistant.requestId ?? "";
        assistant.business.diagnostics.error_code = CLIENT_STREAM_STOPPED;
        assistant.business.citations = assistant.citations;
      }
      sealAssistant("error", run);
    }
  }

  async function restoreAgentTask(target: string): Promise<void> {
    if (!auth.isAuthenticated || activeRuns.value[target] || !sessions.isPersistedSession(target)) return;
    const revision = auth.identityRevision;
    let restoring = false;
    try {
      const response = await fetch(`/api/chat/agent-runs?session_id=${encodeURIComponent(target)}`);
      if (!response.ok) return;
      const tasks: {run_id:string; request_id:string|null; status:string; created_at:number}[] = await response.json();
      if (revision !== auth.identityRevision || activeRuns.value[target]) return;
      const task = tasks.at(-1);
      if (!task || !["accepted", "running", "recovering", "completed"].includes(task.status)) return;
      const current = messagesBySession.value[target];
      let assistant = current.find(m => m.role === "assistant" && m.requestId === task.request_id);
      if (assistant?.status === "complete" && task.status === "completed") return;
      restoring = true;
      const provisional = !assistant;
      if (!assistant) {
        assistant = {id:newMessageId("assistant"),role:"assistant",content:"",citations:[],
          createdAt:new Date(task.created_at * 1000).toISOString(),status:"streaming"};
        current.push(assistant);
      }
      assistant.content = "";
      assistant.status = "streaming";
      assistant.executionProgress = undefined;
      tracesBySession.value[target] = emptyTrace(target);
      const run: DialogueRun = {sessionId:target,controller:new AbortController(),phase:"streaming",
        assistantId:assistant.id,answerStarted:false,clientMessageWritesAllowed:false,agentRunId:task.run_id};
      activeRuns.value = {...activeRuns.value,[target]:run};
      const currentRun = () => revision === auth.identityRevision && activeRuns.value[target] === run && !run.controller.signal.aborted;
      const discardDuplicate = (requestId: string): boolean => {
        if (!provisional || task.status !== "completed" || !requestId) return false;
        const messages = messagesBySession.value[target] ?? [];
        if (!messages.some(message => message.id !== run.assistantId && message.role === "assistant"
          && message.requestId === requestId && message.status === "complete")) return false;
        messagesBySession.value[target] = messages.filter(message => message.id !== run.assistantId);
        restoring = false;
        return true;
      };
      let duplicate = false;
      try {
        const result = await runBusinessTurn({message:"",sessionId:target,history:[]}, {
          observeRunId:task.run_id,signal:run.controller.signal,
          onAnswerDelta: content => { if (currentRun() && !duplicate) receiveAnswerDelta(content, run); },
          onChatEvent: event => {
            if (!currentRun() || duplicate) return;
            if (event.type === "start" && discardDuplicate(event.request_id)) duplicate = true;
            else applyChatEvent(event, run);
          },
        });
        if (!currentRun() || duplicate || discardDuplicate(result.diagnostics.request_id)) return;
        finalizeTrace(result,run);
        patchAssistant({content:result.text,requestId:result.diagnostics.request_id,business:result,citations:result.citations??[]},run);
        sealAssistant(result.status === "failed" || result.status === "permission_denied" ? "error" : "complete",run);
      } catch (error) {
        if (currentRun()) applyClientError(error, run);
      } finally {releaseRejectedSubmission(run);}
    } catch {
      if (restoring && revision === auth.identityRevision) submissionErrorsBySession.value[target] = "任务状态暂时无法恢复，请刷新重试。";
    }
  }

  async function restoreReportTask(target: string): Promise<void> {
    if (!auth.isAuthenticated || activeRuns.value[target] || !sessions.isPersistedSession(target)) return;
    const revision = auth.identityRevision;
    const headers = auth.normalizedApiKey ? { "X-API-Key": auth.normalizedApiKey } : undefined;
    try {
      const tasks = await listReportInteractionTasks(target, { headers });
      if (revision !== auth.identityRevision || activeRuns.value[target] || !messagesBySession.value[target]) return;
      const task = tasks.find(item => {
        if (["running", "rendering"].includes(item.state)) return true;
        return ["ready", "failed", "interrupted"].includes(item.state) && !messagesBySession.value[target].some(message =>
          message.role === "assistant" && message.requestId === item.request_id &&
          (message.status === "complete" || message.answerView?.artifacts.some(artifact => artifact.status === "ready")));
      });
      if (!task) return;
      const controller = new AbortController();
      let assistant = messagesBySession.value[target].find(item => item.role === "assistant" && item.requestId === task.request_id);
      if (!assistant) {
        assistant = { id: newMessageId("assistant"), role: "assistant", content: "报表仍在生成中，正在恢复任务状态。", citations: [], createdAt: task.updated_at, status: "streaming", requestId: task.request_id };
        messagesBySession.value[target].push(assistant);
      }
      assistant.status = "streaming";
      const run: DialogueRun = { sessionId: target, controller, phase: "streaming", assistantId: assistant.id, answerStarted: true, clientMessageWritesAllowed: false, reportRequested: true };
      activeRuns.value = { ...activeRuns.value, [target]: run };
      try {
        for (let attempt = 0; attempt < 120; attempt++) {
          if (controller.signal.aborted || revision !== auth.identityRevision || activeRuns.value[target] !== run) return;
          const state = await reportInteractionState(task.request_id, { headers, signal: controller.signal });
          if (controller.signal.aborted || revision !== auth.identityRevision || activeRuns.value[target] !== run) return;
          if (state.summary_view && state.summary_view.request_id === task.request_id) {
            patchAssistant({ answerView: state.summary_view, content: "" }, run);
          }
          if (state.state === "ready") {
            const report = await recoverReportByRequest(task.request_id, { headers, signal: controller.signal });
            if (revision !== auth.identityRevision || controller.signal.aborted) return;
            patchAssistant({ content: `报表已完成。[打开报表](${report.secure_report_path})`, answerView: undefined, business: undefined }, run);
            sealAssistant("complete", run);
            return;
          }
          if (["failed", "cancelled", "interrupted"].includes(state.state)) {
            patchAssistant({ content: state.summary_view ? "" : state.state === "cancelled" ? "本次报表任务已停止。" : state.state === "interrupted" ? "服务重启中断了报表任务，请重新发起。" : "报告文件未生成，请重新发起。" }, run);
            sealAssistant("error", run);
            return;
          }
          await reportPollDelay(1500, controller.signal);
        }
        patchAssistant({ content: "报表任务仍在后台处理，可在报告中心查看。" }, run);
        sealAssistant("complete", run);
      } catch (error) {
        if (!controller.signal.aborted && revision === auth.identityRevision && activeRuns.value[target] === run) {
          patchAssistant({ content: error instanceof ReportExportApiError && [401,403].includes(error.status) ? "当前权限无法恢复这份报表。" : "报表状态暂时无法恢复，可稍后在报告中心查看。", answerView: undefined }, run);
          sealAssistant("error", run);
        }
      } finally { releaseRejectedSubmission(run); }
    } catch (error) {
      if (revision !== auth.identityRevision || error instanceof ReportExportApiError && [401, 403, 404].includes(error.status)) return;
    }
  }

  function primaryIngressErrorText(errorCode: string | null): string {
    switch (errorCode) {
      case "session_revision_conflict":
        return "会话内容已更新，请查看同步后的记录后重新发送。";
      case "session_turn_in_progress":
        return "当前会话仍在处理上一条请求，请稍候再试。";
      case "session_turn_conflict":
        return "当前会话状态已变化，请同步会话后重新发送。";
      case "server_memory_request_invalid":
        return "会话服务已更新，请刷新页面后重新发送。";
      default:
        return "会话提交未被服务端接收，请重新发送。";
    }
  }

  function memoryPreparationErrorText(): string {
    return "暂时无法确认会话状态，未发送本次消息。请恢复服务连接后重试。";
  }

  function ensureSession(targetSessionId: string): void {
    if (!messagesBySession.value[targetSessionId]) {
      messagesBySession.value[targetSessionId] = [];
    }
  }

  function deleteSessionData(targetSessionId: string, nextSessionId: string): void {
    abortStream(targetSessionId);
    delete pendingClarificationsBySession.value[targetSessionId];
    hydratedSessions.delete(targetSessionId);
    pendingTaskRequests[targetSessionId] = (pendingTaskRequests[targetSessionId] ?? 0) + 1;
    delete pendingTasksBySession.value[targetSessionId];
    delete pendingTaskErrors.value[targetSessionId];
    delete messagesBySession.value[targetSessionId];
    delete tracesBySession.value[targetSessionId];
    delete historyLoadErrorsBySession.value[targetSessionId];
    delete submissionErrorsBySession.value[targetSessionId];
    delete draftsBySession.value[targetSessionId];
    delete queuedBySession.value[targetSessionId];
    markSessionRead(targetSessionId);
    sessionId.value = nextSessionId;
    ensureSession(nextSessionId);
    traceForSession(nextSessionId);
  }

  function currentMessages(): ChatMessage[] {
    ensureSession(sessionId.value);
    return messagesBySession.value[sessionId.value];
  }

  function traceForSession(targetSessionId: string): TraceState {
    if (!tracesBySession.value[targetSessionId]) {
      tracesBySession.value[targetSessionId] = emptyTrace(targetSessionId);
    }
    return tracesBySession.value[targetSessionId];
  }

  function activeTrace(run: DialogueRun): TraceState {
    return traceForSession(run.sessionId);
  }

  function markSessionRead(targetSessionId: string): void {
    unreadSessionIds.value = unreadSessionIds.value.filter((id) => id !== targetSessionId);
  }

  function markSessionUnread(targetSessionId: string): void {
    if (!unreadSessionIds.value.includes(targetSessionId)) {
      unreadSessionIds.value = [...unreadSessionIds.value, targetSessionId];
    }
  }

  function activeAssistant(run: DialogueRun): ChatMessage | null {
    if (!run.assistantId) {
      return null;
    }
    return (
      messagesBySession.value[run.sessionId]?.find(
        (message) => message.id === run.assistantId,
      ) ?? null
    );
  }

  function patchAssistant(patch: Partial<ChatMessage>, run: DialogueRun): void {
    const assistant = activeAssistant(run);
    if (!assistant) {
      return;
    }
    Object.assign(assistant, patch);
  }

  function sealAssistant(status: "complete" | "error", run: DialogueRun): void {
    const assistant = activeAssistant(run);
    const targetSessionId = run.sessionId;
    const runTrace = activeTrace(run);
    if (assistant) {
      assistant.status = status;
      assistant.verifiedSections = undefined;
      assistant.activity = undefined;
      assistant.traceSnapshot = cloneTrace(runTrace);
      if (!assistant.content && status === "complete" && !assistant.officeSkillRun) {
        assistant.content = emptyCompletionText(runTrace);
      }
      if (status === "complete" && run.clientMessageWritesAllowed) {
        void persistMessage(targetSessionId, {
          role: "assistant",
          content: assistant.content,
          citations: [...assistant.citations],
          structuredResult: structuredResultFromMessage(assistant),
          requestId: assistant.requestId,
        });
      }
    }
    if (sessionId.value !== targetSessionId) {
      markSessionUnread(targetSessionId);
    }
  }

  async function resolveMemoryCapability(
    targetSessionId: string,
  ): Promise<SessionMemoryCapabilityDTO> {
    const revision = auth.identityRevision;
    if (!(await sessions.ensurePersistedSession(targetSessionId))) {
      throw new Error("session_persistence_unavailable");
    }
    if (revision !== auth.identityRevision) throw new DOMException("身份已变化。", "AbortError");
    try {
      return await sessionsApi.memoryCapability(targetSessionId, auth.normalizedApiKey);
    } catch (error) {
      if (error instanceof SessionsApiError && error.status === 404) {
        throw new Error("session_memory_capability_missing");
      }
      throw error;
    }
  }

  function clearSubmissionError(): void {
    delete submissionErrorsBySession.value[sessionId.value];
  }

  function applyClientError(error: unknown, run: DialogueRun): void {
    const assistant = activeAssistant(run);
    activeTrace(run).error = error instanceof Error ? error.message : String(error);
    if (assistant) {
      assistant.business = failedPayload(assistant.content);
    }
    sealAssistant("error", run);
  }

  function updatePendingStatus(status: BusinessExecutionStatus, run: DialogueRun): void {
    const assistant = activeAssistant(run);
    if (!assistant?.business || run.answerStarted) return;
    assistant.business.status = status;
    assistant.business.text = pendingText(status);
  }

  function receiveAnswerDelta(content: string, run: DialogueRun): void {
    if (isRetrievalProgressDelta(content)) {
      return;
    }
    patchAssistant({ activity: undefined }, run);
    appendBusinessAnswer(content, run);
  }

  function appendBusinessAnswer(content: string, run: DialogueRun): void {
    const assistant = activeAssistant(run);
    if (!assistant?.business || assistant.status !== "streaming") return;
    if (!run.answerStarted) {
      assistant.business.text = "";
      assistant.content = "";
      run.answerStarted = true;
    }
    assistant.business.text += content;
    assistant.content = assistant.business.text;
  }

  /**
   * The knowledge engine already emits a frozen, auditable SSE trace.  Keep
   * that event sequence intact and only project it into the dialogue message
   * so the drawer never invents a progress step.
   */
  function applyChatEvent(event: ChatEvent, run: DialogueRun): void {
    const runTrace = activeTrace(run);
    switch (event.type) {
      case "agent_files":
        if (event.session_id !== run.sessionId || event.run_id !== run.agentRunId) {
          throw new Error("Agent download run binding mismatch");
        }
        patchAssistant({ agentFiles: event }, run);
        break;
      case "office_skill_run":
        if (event.session_id === run.sessionId && event.request_id === activeAssistant(run)?.requestId) {
          patchAssistant({ officeSkillRun: event, activity: undefined }, run);
        }
        break;
      case "start":
        runTrace.requestId = event.request_id;
        runTrace.sessionId = event.session_id;
        runTrace.startedAt = runTrace.startedAt ?? Date.now();
        patchAssistant({ requestId: event.request_id, createdAt: event.timestamp }, run);
        break;
      case "context":
        runTrace.context = event;
        break;
      case "route":
        if (event.flags.report_task === true) run.reportRequested = true;
        runTrace.route = event;
        if (event.clarification) {
          pendingClarificationsBySession.value[run.sessionId] = {
            pending_route_state_id: event.clarification.pending_route_state_id,
            resume_token: event.clarification.resume_token,
            metric_choice_ref: event.clarification.metric_choice_ref,
            proposal_ref: event.clarification.proposal_ref,
            expires_at: event.clarification.expires_at,
            subject_choice: event.clarification.subject_choice,
            messageId: run.assistantId ?? undefined,
          };
        } else if (!isRetryableClarificationFailure(event)) {
          delete pendingClarificationsBySession.value[run.sessionId];
        }
        break;
      case "retrieval":
        runTrace.retrieval = event;
        break;
      case "answer_delta":
        if (runTrace.route?.reason === "mixed_shipment_result") patchAssistant({ shipmentFollowup: event.content }, run);
        if (isRetrievalProgressDelta(event.content)) {
          patchAssistant({ activity: "retrieving" }, run);
        }
        break;
      case "table":
        patchAssistant({ table: event, activity: undefined }, run);
        break;
      case "answer_view":
      case "report_summary":
        if (event.type === "report_summary" && event.view_model.request_id !== activeAssistant(run)?.requestId) break;
        if (event.type === "report_summary") run.reportRequested = true;
        patchAssistant({ answerView: event.view_model, verifiedSections: undefined, activity: undefined }, run);
        if (event.type === "answer_view" && ["failed", "refused"].includes(event.view_model.status)) {
          sealAssistant("error", run);
        }
        break;
      case "verified_section": {
        const assistant = activeAssistant(run);
        if (run.phase !== "streaming" || assistant?.status !== "streaming" || event.request_id !== assistant.requestId) break;
        patchAssistant({ verifiedSections: appendVerifiedSection(assistant.verifiedSections ?? [], event, assistant.requestId), activity: undefined }, run);
        break;
      }
      case "delivery_chunk": {
        const assistant = activeAssistant(run);
        if (run.phase !== "streaming" || assistant?.status !== "streaming" || event.request_id !== assistant.requestId) break;
        const deliveryDraft = applyDeliveryChunk(assistant.deliveryDraft ?? null, event, assistant.requestId);
        const pending = assistant.answerView;
        if (event.payload.operation === "begin" && event.payload.view_schema_version === "answer-view-model.v2"
          && pending?.schema_version === "answer-view-model.v2" && pending.request_id === event.request_id
          && pending.trace_id === event.trace_id && pending.report_summary
          && pending.artifacts.some(artifact => artifact.status === "pending"
            && artifact.artifact_id === pending.report_summary?.snapshot_ref.artifact_id)) {
          deliveryDraft.pendingReportSummary = pending.report_summary;
        }
        patchAssistant({ deliveryDraft, answerView: null, activity: undefined }, run);
        break;
      }
      case "task_progress": {
        const assistant = activeAssistant(run);
        const next = event.progress;
        const previous = assistant?.executionProgress;
        if (run.phase !== "streaming" || assistant?.status !== "streaming" ||
            runTrace.sessionId !== run.sessionId ||
            next.request_id !== assistant.requestId ||
            (previous && (previous.status !== "running" ||
              next.sequence <= previous.sequence || next.plan_revision < previous.plan_revision ||
              (previous.agent_run_id !== null && previous.agent_run_id !== next.agent_run_id)))) break;
        patchAssistant({
          executionProgress: next,
          supervisorPlan: next.supervisor_plan ?? undefined,
          supervisorState: next.supervisor_state ?? undefined,
        }, run);
        break;
      }
      case "citations":
        patchAssistant({ citations: event.items }, run);
        break;
      case "warning":
        if (["MIXED_TASK_ORDER_REQUIRED", "MIXED_TASK_SHIPMENT_UNDELIVERED"].includes(event.code)) {
          patchAssistant({ shipmentFollowup: event.message }, run);
        }
        runTrace.warnings.push(event);
        break;
      case "error":
        if (event.code === AGENT_SCOPE_CHANGED) {
          patchAssistant(revokedChatDelivery(event.message), run);
          Object.assign(runTrace, emptyTrace(run.sessionId), { requestId: runTrace.requestId });
        } else if (!activeAssistant(run)?.content.trim()) patchAssistant({ content: event.message }, run);
        patchAssistant({ errorCode: event.code }, run);
        runTrace.error = `${event.code}: ${event.message}`;
        sealAssistant("error", run);
        break;
      case "done":
        if (event.message_id) patchAssistant({ persistedMessageId: event.message_id }, run);
        runTrace.requestId = event.request_id;
        runTrace.latencyMs = event.latency_ms;
        break;
    }
    syncAssistantTrace(run);
  }

  function finalizeTrace(result: BusinessMessagePayload, run: DialogueRun): void {
    const runTrace = activeTrace(run);
    if (result.diagnostics.request_id) {
      runTrace.requestId = result.diagnostics.request_id;
    }
    if (runTrace.latencyMs === null) {
      runTrace.latencyMs = result.diagnostics.latency_ms;
    }
    if (result.status === "failed" && !runTrace.error) {
      runTrace.error = result.diagnostics.error_code ?? result.text;
    }
    syncAssistantTrace(run);
  }

  function syncAssistantTrace(run: DialogueRun): void {
    patchAssistant({ traceSnapshot: cloneTrace(activeTrace(run)) }, run);
  }

  return {
    sessionId,
    subjectChoice,
    chooseSubject,
    messages,
    messagesBySession,
    historyLoadError,
    submissionError,
    latestBusinessPayload,
    trace,
    unreadSessionIds,
    runningSessionIds,
    draft,
    draftsBySession,
    queuedMessages,
    pendingClarification,
    pendingTask,
    pendingTaskError,
    pendingTaskBusy,
    pendingTaskReady,
    loadPendingTask,
    recoverPendingTask,
    cancelPendingTask,
    queueMessage,
    editQueuedMessage,
    updateQueuedMessage,
    saveQueuedMessage,
    deleteQueuedMessage,
    resumeQueuedMessages,
    isStreaming,
    inputLocked,
    selectSession,
    retryHistoryLoad,
    clearSubmissionError,
    reasoningEffort,
    sendMessage,
    networkAvailability,
    networkBinding,
    networkState,
    networkError,
    networkChanging,
    pendingAnswerMethod,
    networkBlocked,
    loadNetworkAvailability,
    prepareNetworkAvailability,
    changeAnswerMethod,
    changeAnswerModel,
    syncDefaultAnswerModel,
    defaultModelSyncSession,
    createConversation,
    abortStream,
    deleteSessionData,
  };
});

function newMessageId(role: "user" | "assistant"): string {
  return `${role}-${crypto.randomUUID()}`;
}

function disabledMemoryCapability(sessionId: string): SessionMemoryCapabilityDTO {
  return {
    session_id: sessionId,
    enabled: false,
    mode: "disabled",
    session_revision: 0,
    turn_state: "ready",
    client_history_required: true,
    client_message_writes_allowed: true,
    expected_revision_required: false,
  };
}

function emptyTrace(sessionId: string): TraceState {
  return {
    requestId: "",
    workspaceTraceId: "",
    sessionId,
    startedAt: null,
    context: null,
    route: null,
    retrieval: null,
    warnings: [],
    error: "",
    latencyMs: null,
  };
}

function cloneTrace(source: TraceState): TraceState {
  return {
    ...source,
    context: source.context ? { ...source.context } : null,
    route: source.route ? { ...source.route, flags: { ...source.route.flags } } : null,
    retrieval: source.retrieval ? { ...source.retrieval } : null,
    warnings: source.warnings.map((warning) => ({ ...warning })),
  };
}

function isRetrievalProgressDelta(content: string): boolean {
  return content.trim().startsWith(RETRIEVAL_PROGRESS_PREFIX);
}

function emptyCompletionText(trace: TraceState): string {
  const retrieval = trace.retrieval;
  if (retrieval?.resource_selection?.outcome === "no_candidate") {
    return "当前账号暂无可查询的已发布知识资源，请联系管理员。";
  }
  if (
    retrieval &&
    retrieval.table_fact_hits === 0 &&
    retrieval.vector_hits === 0 &&
    retrieval.rerank_hits === 0
  ) {
    return "未在知识库中找到相关信息。";
  }
  const requestHint = trace.requestId ? `（请求 ID：${trace.requestId}）` : "";
  return `请求已完成，但后端未返回答案内容${requestHint}。请联系管理员排查生成链路。`;
}

function toChatMessage(dto: MessageDTO): ChatMessage {
  const answerView = answerViewFromStructuredResult(dto.structured_result);
  const supervisor = supervisorProjectionsFromStructuredResult(dto.structured_result, dto.request_id);
  const executionProgress = executionProgressFromStructuredResult(dto.structured_result, dto.request_id);
  const executionStatus = supervisor.supervisorState?.delivery_status ?? executionProgress?.status;
  const officeRun = dto.structured_result?.office_skill_run;
  return {
    id: dto.message_id,
    persistedMessageId: dto.message_id,
    role: dto.role,
    content: dto.content,
    createdAt: dto.created_at,
    requestId: dto.request_id ?? undefined,
    status: chatMessageStatus(dto.delivery_status, answerView?.status, executionStatus),
    errorCode: dto.delivery_status === "failed" ? dto.error_code ?? undefined : undefined,
    transportError: restoredChatTransportError(dto.delivery_status, dto.error_code),
    citations: dto.citations ?? [],
    answerView,
    shipmentFollowup: dto.structured_result?.version === "message-structured-result.v2" ? dto.structured_result.shipment_followup : null,
    executionProgress,
    supervisorPlan: supervisor.supervisorPlan,
    supervisorState: supervisor.supervisorState,
    agentFiles: dto.role === "assistant" ? agentFilesFromStructuredResult(dto.structured_result, dto.session_id) : undefined,
    officeSkillRun: dto.role === "assistant" && officeRun?.type === "office_skill_run" &&
      officeRun.contract_version === "office-skill-run.v1" && officeRun.session_id === dto.session_id &&
      officeRun.request_id === dto.request_id && typeof officeRun.run_id === "string" ? officeRun : undefined,
    attachmentRefs: dto.role === "user" ? attachmentRefsFromStructuredResult(dto.structured_result) : [],
    attachmentAnalysisRequest: dto.structured_result?.version === "message-structured-result.v2"
      ? dto.structured_result.attachment_analysis_request : null,
    table: tableFromStructuredResult(dto.structured_result),
  };
}

function pendingPayload(status: BusinessExecutionStatus): BusinessMessagePayload {
  return {
    kind: "text",
    capability: "general_chat",
    status,
    text: pendingText(status),
    decision: null,
    analytics: null,
    lookup: null,
    source: {
      source_profile: "unknown",
      freshness: "等待后端响应",
      data_as_of: null,
      limitations: ["生产销售分析数据源尚未启用。"],
      production_binding_enabled: false,
    },
    diagnostics: {
      request_id: "",
      endpoint: "/api/business/analytics",
      http_status: null,
      latency_ms: 0,
      error_code: null,
    },
    raw_response: null,
  };
}

function failedPayload(message: string): BusinessMessagePayload {
  const payload = pendingPayload("failed");
  payload.text = message;
  payload.diagnostics.error_code = "client_error";
  return payload;
}

function pendingText(status: BusinessExecutionStatus): string {
  if (status === "submitting") return "正在提交业务问题…";
  if (status === "planning") return "正在识别业务能力并生成分析计划…";
  if (status === "querying") return "正在执行受治理查询与确定性计算…";
  return "正在处理…";
}
