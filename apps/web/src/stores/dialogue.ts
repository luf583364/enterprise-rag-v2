import { defineStore } from "pinia";
import { computed, ref, watch } from "vue";
import { runBusinessTurn } from "@/api/business";
import { SessionsApiError, sessionsApi } from "@/api/sessions";
import { fetchNetworkAvailability, networkReason } from "@/api/networkPolicy";
import type { AnswerMethod, NetworkAvailabilityV1 } from "@shared/networkPolicy";
import { useAuthStore } from "@/stores/auth";
import { useSessionsStore } from "@/stores/sessions";
import type { ChatMessage, TraceState } from "@/stores/chat";
import type { ChatEvent, CitationItem } from "@/types/events";
import type {
  MessageDTO,
  MessageStructuredResultDTO,
  SessionMemoryCapabilityDTO,
} from "@/types/sessions";
import {
  answerViewFromStructuredResult,
  structuredResultFromMessage,
  tableFromStructuredResult,
} from "@/utils/messageStructuredResult";
import { chatMessageStatus, completedChatHistory } from "@/utils/chatHistory";
import { activeClarificationResume, type PendingClarification } from "@/utils/clarificationResume";
import type { BusinessExecutionStatus, BusinessMessagePayload } from "@shared/business";
import type { RequestedAnalysisOutputRefV2 } from "@shared/chat";

const DEFAULT_DIALOGUE_SESSION_ID = "dialogue-default";
// Keep this in sync with WorkspaceRouteRequest.history (max_length=20).
// Older turns remain stored and visible; only the bounded context window is
// sent to the routing and engine APIs.
const MAX_ROUTING_HISTORY_TURNS = 20;
const RETRIEVAL_PROGRESS_PREFIX = "正在检索知识库并整理回答";

export const useDialogueStore = defineStore("dialogue", () => {
  const auth = useAuthStore();
  const sessions = useSessionsStore();
  const sessionId = ref(DEFAULT_DIALOGUE_SESSION_ID);
  const networkAvailability = ref<NetworkAvailabilityV1 | null>(null);
  const networkState = ref<"unknown" | "loading" | "ready" | "off" | "error">("unknown");
  const networkError = ref("");
  const networkChanging = ref(false);
  const networkBinding = computed(() => sessions.sessions.find(item => item.id === sessionId.value)?.networkBinding ?? null);
  const networkBlocked = computed(() => networkChanging.value ||
    ["loading", "error"].includes(networkState.value) ||
    (networkState.value === "ready" && (!networkBinding.value ||
      !networkAvailability.value?.methods.some(item =>
        item.answer_method === networkBinding.value?.answer_method && item.available))) ||
    (Boolean(networkBinding.value) && networkState.value === "off"));
  let availabilityRequest = 0;
  const messagesBySession = ref<Record<string, ChatMessage[]>>({
    [DEFAULT_DIALOGUE_SESSION_ID]: [],
  });
  const historyLoadErrorsBySession = ref<Record<string, string | undefined>>({});
  const submissionErrorsBySession = ref<Record<string, string | undefined>>({});
  const isStreaming = ref(false);
  const submissionPreparing = ref(false);
  const pendingClarificationsBySession = ref<Record<string, PendingClarification | undefined>>({});
  const tracesBySession = ref<Record<string, TraceState>>({
    [DEFAULT_DIALOGUE_SESSION_ID]: emptyTrace(DEFAULT_DIALOGUE_SESSION_ID),
  });
  const unreadSessionIds = ref<string[]>([]);
  const trace = computed(() => traceForSession(sessionId.value));
  const inputLocked = computed(() => isStreaming.value || submissionPreparing.value);
  const messages = computed(() => currentMessages());
  const historyLoadError = computed(() => historyLoadErrorsBySession.value[sessionId.value] ?? null);
  const submissionError = computed(() => submissionErrorsBySession.value[sessionId.value] ?? null);
  const latestBusinessPayload = computed<BusinessMessagePayload | null>(() => {
    const assistant = [...messages.value]
      .reverse()
      .find((message) => message.role === "assistant" && message.business);
    return assistant?.business ?? null;
  });
  let activeAssistantId: string | null = null;
  let activeStreamSessionId: string | null = null;
  let abortController: AbortController | null = null;
  let answerStarted = false;
  let activeClientMessageWritesAllowed = true;
  const hydratedSessions = new Set<string>();

  watch(() => auth.identityRevision, () => {
    abortStream();
    sessionId.value = DEFAULT_DIALOGUE_SESSION_ID;
    networkAvailability.value = null;
    networkState.value = "unknown";
    networkError.value = "";
    networkChanging.value = false;
    availabilityRequest += 1;
    messagesBySession.value = { [DEFAULT_DIALOGUE_SESSION_ID]: [] };
    tracesBySession.value = { [DEFAULT_DIALOGUE_SESSION_ID]: emptyTrace(DEFAULT_DIALOGUE_SESSION_ID) };
    historyLoadErrorsBySession.value = {};
    submissionErrorsBySession.value = {};
    pendingClarificationsBySession.value = {};
    unreadSessionIds.value = [];
    hydratedSessions.clear();
  }, { flush: "sync" });

  function selectSession(targetSessionId: string): boolean {
    ensureSession(targetSessionId);
    sessionId.value = targetSessionId;
    traceForSession(targetSessionId);
    markSessionRead(targetSessionId);
    void hydrateMessages(targetSessionId);
    return true;
  }

  async function loadNetworkAvailability(): Promise<void> {
    if (!auth.isAuthenticated) { networkState.value = "off"; return; }
    const request = ++availabilityRequest;
    const identity = auth.identityRevision;
    networkState.value = "loading";
    networkError.value = "";
    try {
      const activeSessionId = sessions.isPersistedSession(sessionId.value)
        ? sessionId.value
        : undefined;
      const result = await fetchNetworkAvailability(activeSessionId);
      if (request !== availabilityRequest || identity !== auth.identityRevision) return;
      networkAvailability.value = result;
      networkState.value = !result || result.methods.every(item =>
        !item.available && item.reason_code === "network_modes_unavailable") ? "off" : "ready";
      if (networkState.value === "off" && networkBinding.value) networkError.value = "此会话的回答方式已停用，请联系管理员。";
    } catch {
      if (request !== availabilityRequest || identity !== auth.identityRevision) return;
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

  async function createConversation(method: AnswerMethod): Promise<boolean> {
    return applyAnswerMethod(method, true);
  }

  async function applyAnswerMethod(
    method: AnswerMethod,
    createNew: boolean,
    requestedModelEntryId?: string,
  ): Promise<boolean> {
    const availability = networkAvailability.value;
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
    networkError.value = "";
    try {
      const preference = {
        contract_version: "network-policy.v1" as const,
        answer_method: method,
        ...(selectedModelEntryId ? { answer_model_entry_id: selectedModelEntryId } : {}),
        expected_availability_revision: availability.availability_revision,
      };
      const target = createNew || (!binding && !sessions.isPersistedSession(originalSessionId))
        ? await sessions.createNetworkSession(preference)
        : await sessions.updateNetworkSession(originalSessionId, preference, binding?.revision ?? 0);
      if (identity !== auth.identityRevision || sessionId.value !== originalSessionId) return false;
      if (target.id !== originalSessionId) {
        sessions.selectSession(target.id, false);
        selectSession(target.id);
      }
      return true;
    } catch (error) {
      if (identity !== auth.identityRevision) return false;
      await loadNetworkAvailability();
      if (identity !== auth.identityRevision) return false;
      networkError.value = error instanceof SessionsApiError && error.status === 409
        ? "可用方式已更新，草稿已保留，请重新选择。"
        : "回答方式未能更新，草稿已保留，请重试。";
      return false;
    } finally {
      if (identity === auth.identityRevision) networkChanging.value = false;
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
  }

  async function persistMessage(
    targetSessionId: string,
    message: {
      role: "user" | "assistant";
      content: string;
      citations?: CitationItem[];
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
    const message = content.trim();
    if (!message || inputLocked.value || networkBlocked.value) return false;

    submissionPreparing.value = true;
    const revision = auth.identityRevision;
    const controller = new AbortController();
    abortController = controller;
    const isCurrent = () => revision === auth.identityRevision && abortController === controller;
    const targetSessionId = sessionId.value;
    const boundNetwork = networkBinding.value ?? undefined;
    activeStreamSessionId = targetSessionId;
    let capability: SessionMemoryCapabilityDTO;
    try {
      capability = auth.isAuthenticated
        ? await resolveMemoryCapability(targetSessionId)
        : disabledMemoryCapability(targetSessionId);
    } catch {
      if (!isCurrent()) return false;
      submissionErrorsBySession.value[targetSessionId] = memoryPreparationErrorText();
      abortController = null;
      submissionPreparing.value = false;
      releaseRejectedSubmission();
      return false;
    }
    if (!isCurrent()) return false;

    if (boundNetwork && capability.mode !== "primary") {
      submissionErrorsBySession.value[targetSessionId] = "此回答方式需要服务端会话支持，暂时无法发送。";
      abortController = null;
      submissionPreparing.value = false;
      releaseRejectedSubmission();
      return false;
    }

    delete submissionErrorsBySession.value[targetSessionId];
    const correlationId = `turn-${crypto.randomUUID()}`;
    ensureSession(targetSessionId);
    const current = messagesBySession.value[targetSessionId];
    tracesBySession.value[targetSessionId] = emptyTrace(targetSessionId);
    traceForSession(targetSessionId).startedAt = Date.now();
    markSessionRead(targetSessionId);
    isStreaming.value = true;
    activeAssistantId = newMessageId("assistant");
    activeStreamSessionId = targetSessionId;
    answerStarted = false;
    activeClientMessageWritesAllowed = capability.client_message_writes_allowed;
    const turnStartedAt = new Date().toISOString();
    const userMessageId = newMessageId("user");
    current.push({
      id: userMessageId,
      role: "user",
      content: message,
      createdAt: turnStartedAt,
      citations: [],
      status: "complete",
    });
    hydratedSessions.add(targetSessionId);
    if (activeClientMessageWritesAllowed) {
      void persistMessage(targetSessionId, { role: "user", content: message });
    }
    current.push({
      id: activeAssistantId,
      role: "assistant",
      content: "",
      attachmentAnalysisRequest: attachmentRefs.length ? { message, attachment_refs: [...attachmentRefs] } : null,
      createdAt: turnStartedAt,
      citations: [],
      table: null,
      status: "streaming",
      business: pendingPayload("submitting"),
      traceSnapshot: cloneTrace(activeTrace()),
    });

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
        clarificationResume: activeClarificationResume(pendingClarificationsBySession.value, targetSessionId),
        requestedAnalysisOutputRef,
        networkBinding: boundNetwork,
      },
      {
        apiKey: auth.normalizedApiKey,
        signal: controller.signal,
        onStatus: (status) => { if (isCurrent()) updatePendingStatus(status); },
        onAnswerDelta: (content) => { if (isCurrent()) receiveAnswerDelta(content); },
        onChatEvent: (event) => { if (isCurrent()) applyChatEvent(event); },
      },
    );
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
        discardProvisionalTurn(targetSessionId, userMessageId, activeAssistantId);
        submissionErrorsBySession.value[targetSessionId] = networkReason(result.diagnostics.error_code);
        releaseRejectedSubmission();
        void loadNetworkAvailability();
        return false;
      }

      if (isRejectedPrimaryIngress(result, capability)) {
        discardProvisionalTurn(targetSessionId, userMessageId, activeAssistantId);
        await refreshPrimaryTranscript(targetSessionId, isCurrent);
        if (!isCurrent()) return false;
        submissionErrorsBySession.value[targetSessionId] = primaryIngressErrorText(
          result.diagnostics.error_code,
        );
        releaseRejectedSubmission();
        return false;
      }

      finalizeTrace(result);
      patchAssistant({
        content: result.text,
        requestId: result.diagnostics.request_id || undefined,
        business: result,
        citations: result.citations ?? [],
        traceSnapshot: cloneTrace(activeTrace()),
      });
      sealAssistant(result.status === "failed" || result.status === "permission_denied" ? "error" : "complete");
      if (result.diagnostics.error_code === "attachment_analysis_reused" && capability.mode === "primary") {
        await refreshPrimaryTranscript(targetSessionId, isCurrent);
      }
      return true;
    } catch (error) {
      if (!isCurrent()) return false;
      applyClientError(error);
      return true;
    } finally {
      if (isCurrent()) {
        abortController = null;
        submissionPreparing.value = false;
      }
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

  function releaseRejectedSubmission(): void {
    isStreaming.value = false;
    answerStarted = false;
    activeAssistantId = null;
    activeStreamSessionId = null;
    activeClientMessageWritesAllowed = true;
  }

  function abortStream(): void {
    const controller = abortController;
    abortController = null;
    controller?.abort();
    submissionPreparing.value = false;
    if (isStreaming.value) {
      activeTrace().error = "请求已中断。";
      const assistant = activeAssistant();
      if (assistant) {
        assistant.content = [assistant.content, "请求已中断，当前内容不完整。"].filter(Boolean).join("\n\n");
        assistant.business = failedPayload(assistant.content);
      }
      sealAssistant("error");
    } else {
      releaseRejectedSubmission();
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
    if (activeStreamSessionId === targetSessionId) abortStream();
    delete pendingClarificationsBySession.value[targetSessionId];
    hydratedSessions.delete(targetSessionId);
    delete messagesBySession.value[targetSessionId];
    delete tracesBySession.value[targetSessionId];
    delete historyLoadErrorsBySession.value[targetSessionId];
    delete submissionErrorsBySession.value[targetSessionId];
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

  function activeTrace(): TraceState {
    return traceForSession(activeStreamSessionId ?? sessionId.value);
  }

  function markSessionRead(targetSessionId: string): void {
    unreadSessionIds.value = unreadSessionIds.value.filter((id) => id !== targetSessionId);
  }

  function markSessionUnread(targetSessionId: string): void {
    if (!unreadSessionIds.value.includes(targetSessionId)) {
      unreadSessionIds.value = [...unreadSessionIds.value, targetSessionId];
    }
  }

  function activeAssistant(): ChatMessage | null {
    if (!activeAssistantId) {
      return null;
    }
    const targetSessionId = activeStreamSessionId ?? sessionId.value;
    return (
      messagesBySession.value[targetSessionId]?.find(
        (message) => message.id === activeAssistantId,
      ) ?? null
    );
  }

  function patchAssistant(patch: Partial<ChatMessage>): void {
    const assistant = activeAssistant();
    if (!assistant) {
      return;
    }
    Object.assign(assistant, patch);
  }

  function sealAssistant(status: "complete" | "error"): void {
    const assistant = activeAssistant();
    const targetSessionId = activeStreamSessionId ?? sessionId.value;
    const runTrace = activeTrace();
    if (assistant) {
      assistant.status = status;
      assistant.activity = undefined;
      assistant.traceSnapshot = cloneTrace(runTrace);
      if (!assistant.content && status === "complete") {
        assistant.content = emptyCompletionText(runTrace);
      }
      if (status === "complete" && activeClientMessageWritesAllowed) {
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
    isStreaming.value = false;
    answerStarted = false;
    activeAssistantId = null;
    activeStreamSessionId = null;
    activeClientMessageWritesAllowed = true;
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

  function applyClientError(error: unknown): void {
    const assistant = activeAssistant();
    activeTrace().error = error instanceof Error ? error.message : String(error);
    if (assistant) {
      assistant.content = error instanceof Error ? error.message : "请求失败，请稍后重试。";
      assistant.business = failedPayload(assistant.content);
    }
    sealAssistant("error");
  }

  function updatePendingStatus(status: BusinessExecutionStatus): void {
    const assistant = activeAssistant();
    if (!assistant?.business || answerStarted) return;
    assistant.business.status = status;
    assistant.business.text = pendingText(status);
  }

  function receiveAnswerDelta(content: string): void {
    if (isRetrievalProgressDelta(content)) {
      return;
    }
    patchAssistant({ activity: undefined });
    appendBusinessAnswer(content);
  }

  function appendBusinessAnswer(content: string): void {
    const assistant = activeAssistant();
    if (!assistant?.business || assistant.status !== "streaming") return;
    if (!answerStarted) {
      assistant.business.text = "";
      assistant.content = "";
      answerStarted = true;
    }
    assistant.business.text += content;
    assistant.content = assistant.business.text;
  }

  /**
   * The knowledge engine already emits a frozen, auditable SSE trace.  Keep
   * that event sequence intact and only project it into the dialogue message
   * so the drawer never invents a progress step.
   */
  function applyChatEvent(event: ChatEvent): void {
    const runTrace = activeTrace();
    switch (event.type) {
      case "start":
        runTrace.requestId = event.request_id;
        runTrace.sessionId = event.session_id;
        runTrace.startedAt = runTrace.startedAt ?? Date.now();
        patchAssistant({ requestId: event.request_id, createdAt: event.timestamp });
        break;
      case "context":
        runTrace.context = event;
        break;
      case "route":
        runTrace.route = event;
        if (event.clarification) {
          pendingClarificationsBySession.value[activeStreamSessionId ?? sessionId.value] = {
            pending_route_state_id: event.clarification.pending_route_state_id,
            resume_token: event.clarification.resume_token,
            expires_at: event.clarification.expires_at,
          };
        } else {
          delete pendingClarificationsBySession.value[activeStreamSessionId ?? sessionId.value];
        }
        break;
      case "retrieval":
        runTrace.retrieval = event;
        break;
      case "answer_delta":
        if (isRetrievalProgressDelta(event.content)) {
          patchAssistant({ activity: "retrieving" });
        }
        break;
      case "table":
        patchAssistant({ table: event, activity: undefined });
        break;
      case "answer_view":
        patchAssistant({ answerView: event.view_model, activity: undefined });
        break;
      case "task_progress": {
        const assistant = activeAssistant();
        const next = event.progress;
        const previous = assistant?.executionProgress;
        if (!isStreaming.value || assistant?.status !== "streaming" ||
            runTrace.sessionId !== activeStreamSessionId ||
            next.request_id !== assistant.requestId ||
            (previous && (previous.status !== "running" ||
              next.sequence <= previous.sequence || next.plan_revision < previous.plan_revision ||
              (previous.agent_run_id !== null && previous.agent_run_id !== next.agent_run_id)))) break;
        patchAssistant({ executionProgress: next });
        break;
      }
      case "citations":
        patchAssistant({ citations: event.items });
        break;
      case "warning":
        runTrace.warnings.push(event);
        break;
      case "error":
        runTrace.error = `${event.code}: ${event.message}`;
        break;
      case "done":
        runTrace.requestId = event.request_id;
        runTrace.latencyMs = event.latency_ms;
        break;
    }
    syncAssistantTrace();
  }

  function finalizeTrace(result: BusinessMessagePayload): void {
    const runTrace = activeTrace();
    if (result.diagnostics.request_id) {
      runTrace.requestId = result.diagnostics.request_id;
    }
    if (runTrace.latencyMs === null) {
      runTrace.latencyMs = result.diagnostics.latency_ms;
    }
    if (result.status === "failed" && !runTrace.error) {
      runTrace.error = result.diagnostics.error_code ?? result.text;
    }
    syncAssistantTrace();
  }

  function syncAssistantTrace(): void {
    patchAssistant({ traceSnapshot: cloneTrace(activeTrace()) });
  }

  return {
    sessionId,
    messages,
    messagesBySession,
    historyLoadError,
    submissionError,
    latestBusinessPayload,
    trace,
    unreadSessionIds,
    isStreaming,
    inputLocked,
    selectSession,
    retryHistoryLoad,
    clearSubmissionError,
    sendMessage,
    networkAvailability,
    networkBinding,
    networkState,
    networkError,
    networkChanging,
    networkBlocked,
    loadNetworkAvailability,
    changeAnswerMethod,
    changeAnswerModel,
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
  return {
    id: dto.message_id,
    role: dto.role,
    content: dto.content,
    createdAt: dto.created_at,
    requestId: dto.request_id ?? undefined,
    status: chatMessageStatus(dto.delivery_status),
    citations: dto.citations ?? [],
    answerView: answerViewFromStructuredResult(dto.structured_result),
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
