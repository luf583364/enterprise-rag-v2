import { defineStore } from "pinia";
import { computed, ref, watch } from "vue";
import { AGENT_SCOPE_CHANGED, streamChat } from "@/api/chat";
import { SseContractError } from "@/utils/sseParser";
import {
  recoverCompletedReport,
} from "@/api/reportExport";
import { SessionsApiError, sessionsApi } from "@/api/sessions";
import { useAuthStore } from "@/stores/auth";
import type {
  ChatEvent,
  WireCitation,
  ContextEvent,
  RetrievalEvent,
  RouteEvent,
  TableEvent,
  WarningEvent,
} from "@/types/events";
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
import { chatMessageStatus, completedChatHistory, isRouteFailure, restoredChatTransportError } from "@/utils/chatHistory";
import { activeClarificationResume, isRetryableClarificationFailure, type PendingClarification } from "@/utils/clarificationResume";
import type { BusinessMessagePayload } from "@shared/business";
import type { AnswerViewModel } from "@shared/answer-view-model";
import type { ExecutionTaskProgressV2, VerifiedSectionEvent } from "@shared/events";
import type { SupervisorTaskPlanProjectionV1, SupervisorTaskStateProjectionV1 } from "@shared/events";
import type { DeliveryDraft } from "@/utils/deliveryStream";
import type { AgentFilesEvent, OfficeSkillRunEventV1 } from "@shared/chat";

export type MessageRole = "user" | "assistant";
export type MessageStatus = "streaming" | "complete" | "error";
export type MessageActivity = "retrieving";

export interface ChatMessage {
  persistedMessageId?: string;
  attachmentRefs?: string[];
  attachmentAnalysisRequest?: { message: string; attachment_refs: string[] } | null;
  id: string;
  role: MessageRole;
  content: string;
  createdAt?: string;
  requestId?: string;
  status?: MessageStatus;
  activity?: MessageActivity;
  traceSnapshot?: TraceState | null;
  errorCode?: string;
  transportError?: "stream_timeout" | "stream_incomplete";
  citations: WireCitation[];
  table?: TableEvent | null;
  business?: BusinessMessagePayload | null;
  answerView?: AnswerViewModel | null;
  shipmentFollowup?: string | null;
  deliveryDraft?: DeliveryDraft | null;
  verifiedSections?: VerifiedSectionEvent[];
  executionProgress?: ExecutionTaskProgressV2;
  supervisorPlan?: SupervisorTaskPlanProjectionV1;
  supervisorState?: SupervisorTaskStateProjectionV1;
  officeSkillRun?: OfficeSkillRunEventV1;
  agentFiles?: AgentFilesEvent;
}

export interface TraceState {
    requestId: string;
    workspaceTraceId: string;
    sessionId: string;
  startedAt: number | null;
  context: ContextEvent | null;
  route: RouteEvent | null;
  retrieval: RetrievalEvent | null;
  warnings: WarningEvent[];
  error: string;
  latencyMs: number | null;
}

export function revokedChatDelivery(message: string): Partial<ChatMessage> {
  return {
    content: message, citations: [], table: null, business: null, answerView: null,
    shipmentFollowup: null, deliveryDraft: null, verifiedSections: undefined,
    executionProgress: undefined, supervisorPlan: undefined, supervisorState: undefined,
    officeSkillRun: undefined, agentFiles: undefined,
    activity: undefined, transportError: undefined,
  };
}

const DEFAULT_SESSION_ID = "default";
const RETRIEVAL_PROGRESS_PREFIX = "正在检索知识库并整理回答";

export const useChatStore = defineStore("chat", () => {
  const auth = useAuthStore();
  const sessionId = ref(DEFAULT_SESSION_ID);
  const messagesBySession = ref<Record<string, ChatMessage[]>>({ [DEFAULT_SESSION_ID]: [] });
  const messages = computed(() => currentMessages());
  const trace = ref<TraceState>(emptyTrace(DEFAULT_SESSION_ID));
  const isStreaming = ref(false);
  const submissionPreparing = ref(false);
  const inputLocked = computed(() => isStreaming.value || submissionPreparing.value);
  const pendingClarificationsBySession = ref<Record<string, PendingClarification | undefined>>({});

  let activeAssistantId: string | null = null;
  let activeStreamSessionId: string | null = null;
  let abortController: AbortController | null = null;
  let activeClientMessageWritesAllowed = true;
  const hydratedSessions = new Set<string>();

  watch(() => auth.identityRevision, () => {
    abortStream();
    sessionId.value = DEFAULT_SESSION_ID;
    messagesBySession.value = { [DEFAULT_SESSION_ID]: [] };
    trace.value = emptyTrace(DEFAULT_SESSION_ID);
    pendingClarificationsBySession.value = {};
    hydratedSessions.clear();
  }, { flush: "sync" });

  function selectSession(targetSessionId: string): boolean {
    ensureSession(targetSessionId);
    if (inputLocked.value) {
      return targetSessionId === (activeStreamSessionId ?? sessionId.value);
    }
    sessionId.value = targetSessionId;
    trace.value = emptyTrace(targetSessionId);
    activeAssistantId = null;
    void hydrateMessages(targetSessionId);
    return true;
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
      const remote = await sessionsApi.listMessages(targetSessionId, auth.normalizedApiKey);
      if (revision !== auth.identityRevision) return;
      if (!messagesBySession.value[targetSessionId]) return;
      if (remote.length > 0 && (messagesBySession.value[targetSessionId]?.length ?? 0) === 0) {
        messagesBySession.value[targetSessionId] = remote.map(toChatMessage);
      }
    } catch {
      // backend 501 / offline / unknown session — stay on local-only history
    }
  }

  async function persistMessage(
    targetSessionId: string,
    message: {
      role: MessageRole;
      content: string;
      citations?: WireCitation[];
      structuredResult?: MessageStructuredResultDTO | null;
      requestId?: string;
    },
  ): Promise<void> {
    try {
      await sessionsApi.appendMessage(
        targetSessionId,
        {
          role: message.role,
          content: message.content,
          citations: message.citations,
          structured_result: message.structuredResult,
          request_id: message.requestId,
        },
        auth.normalizedApiKey,
      );
    } catch {
      // best-effort durability — chat must never block or error on this
    }
  }

  async function persistCompletedAssistant(
    targetSessionId: string,
    assistantMessageId: string,
  ): Promise<void> {
    const assistant = messagesBySession.value[targetSessionId]?.find(
      (message) => message.id === assistantMessageId,
    );
    if (!assistant || assistant.role !== "assistant" || assistant.status !== "complete") {
      return;
    }
    await persistMessage(targetSessionId, {
      role: "assistant",
      content: assistant.content,
      citations: [...assistant.citations],
      structuredResult: structuredResultFromMessage(assistant),
      requestId: assistant.requestId,
    });
  }

  function beginTurn(
    targetSessionId: string,
    content: string,
    options: { persist?: boolean; userMessageId?: string } = {},
  ): string {
    ensureSession(targetSessionId);
    sessionId.value = targetSessionId;
    trace.value = emptyTrace(targetSessionId);
    trace.value.startedAt = Date.now();
    isStreaming.value = true;
    activeAssistantId = newMessageId("assistant");
    activeStreamSessionId = targetSessionId;
    activeClientMessageWritesAllowed = options.persist ?? true;
    const turnStartedAt = new Date().toISOString();

    currentMessages().push({
      id: options.userMessageId ?? newMessageId("user"),
      role: "user",
      content,
      createdAt: turnStartedAt,
      citations: [],
      status: "complete",
    });
    hydratedSessions.add(targetSessionId);
    if (activeClientMessageWritesAllowed) {
      void persistMessage(targetSessionId, { role: "user", content });
    }

    currentMessages().push({
      id: activeAssistantId,
      role: "assistant",
      content: "",
      createdAt: turnStartedAt,
      citations: [],
      table: null,
      answerView: null,
      status: "streaming",
      traceSnapshot: cloneTrace(trace.value),
    });
    return activeAssistantId;
  }

  async function sendMessage(content: string): Promise<void> {
    const message = content.trim();
    if (!message || inputLocked.value) {
      return;
    }

    submissionPreparing.value = true;
    const revision = auth.identityRevision;
    const controller = new AbortController();
    abortController = controller;
    const isCurrent = () => revision === auth.identityRevision && abortController === controller;
    const targetSessionId = sessionId.value;
    activeStreamSessionId = targetSessionId;
    const priorHistory = completedChatHistory(currentMessages());

    try {
      const capability = await resolveMemoryCapability(targetSessionId, isCurrent);
      if (!isCurrent()) return;
      const correlationId = `turn-${crypto.randomUUID()}`;
      const assistantMessageId = beginTurn(targetSessionId, message, {
        persist: capability.client_message_writes_allowed,
        userMessageId: `user-${correlationId}`,
      });
      await streamChat(
        {
          message,
          session_id: targetSessionId,
          history: capability.client_history_required ? priorHistory : undefined,
          stream: true,
          client_correlation_id: capability.mode === "primary" ? correlationId : undefined,
          execution_progress_version: "execution-task-progress.v2",
          expected_session_revision:
            capability.mode === "primary" ? capability.session_revision : undefined,
          clarification_resume: activeClarificationResume(pendingClarificationsBySession.value, targetSessionId),
        },
        {
          apiKey: auth.normalizedApiKey,
          signal: controller.signal,
          onEvent: (event) => { if (isCurrent()) applyEvent(event); },
        },
      );
      if (!isCurrent()) return;
      if (capability.client_message_writes_allowed) {
        await persistCompletedAssistant(targetSessionId, assistantMessageId);
      }
    } catch (error) {
      if (isCurrent()) {
        const assistant = activeAssistant();
        const recovered = trace.value.requestId
          ? await recoverCompletedReport(
              trace.value.requestId,
              auth.normalizedApiKey,
              controller.signal,
              assistant?.executionProgress ? 12 : 1,
            )
          : null;
        if (!isCurrent()) return;
        if (recovered) {
          patchAssistant({
            content: `报表已在后台完成。[打开报表](${recovered.secure_report_path})`,
          });
          sealAssistant("complete");
        } else {
          applyClientError(error);
        }
      }
    } finally {
      if (isCurrent()) {
        abortController = null;
        submissionPreparing.value = false;
      }
    }
  }

  function abortStream(): void {
    abortController?.abort();
    abortController = null;
    submissionPreparing.value = false;
    const assistant = activeAssistant();
    if (assistant && assistant.status === "streaming") {
      assistant.status = "error";
      if (!assistant.content) {
        assistant.content = "请求已中断。";
      }
    }
    isStreaming.value = false;
    activeAssistantId = null;
    activeStreamSessionId = null;
    activeClientMessageWritesAllowed = true;
  }

  function applyEvent(event: ChatEvent): void {
    switch (event.type) {
      case "agent_files":
        if (event.session_id === activeStreamSessionId) patchAssistant({ agentFiles: event });
        break;
      case "start":
        trace.value.requestId = event.request_id;
        trace.value.sessionId = event.session_id;
        trace.value.startedAt = trace.value.startedAt ?? Date.now();
        patchAssistant({ requestId: event.request_id, createdAt: event.timestamp });
        syncAssistantTrace();
        break;
      case "context":
        trace.value.context = event;
        syncAssistantTrace();
        break;
      case "route":
        trace.value.route = event;
        if (event.clarification) {
          const targetSessionId = activeStreamSessionId ?? sessionId.value;
          pendingClarificationsBySession.value[targetSessionId] = {
            pending_route_state_id: event.clarification.pending_route_state_id,
            resume_token: event.clarification.resume_token,
            ...(event.clarification.proposal_ref || event.clarification.metric_choice_ref ? {
              metric_choice_ref: event.clarification.metric_choice_ref,
              proposal_ref: event.clarification.proposal_ref,
              messageId: activeAssistantId ?? undefined,
            } : {}),
            expires_at: event.clarification.expires_at,
          };
        } else if (!isRetryableClarificationFailure(event)) {
          const targetSessionId = activeStreamSessionId ?? sessionId.value;
          delete pendingClarificationsBySession.value[targetSessionId];
        }
        syncAssistantTrace();
        break;
      case "retrieval":
        trace.value.retrieval = event;
        syncAssistantTrace();
        break;
      case "answer_delta":
        if (trace.value.route?.reason === "mixed_shipment_result") patchAssistant({ shipmentFollowup: event.content });
        if (isRetrievalProgressDelta(event.content)) {
          patchAssistant({ activity: "retrieving" });
          break;
        }
        patchAssistant({ activity: undefined });
        appendAssistantContent(event.content);
        break;
      case "table":
        patchAssistant({ table: event, activity: undefined });
        break;
      case "citations":
        patchAssistant({ citations: event.items });
        break;
      case "answer_view":
        patchAssistant({ answerView: event.view_model, activity: undefined });
        break;
      case "task_progress": {
        const assistant = activeAssistant();
        const next = event.progress;
        const previous = assistant?.executionProgress;
        if (!isStreaming.value || assistant?.status !== "streaming" ||
            trace.value.sessionId !== activeStreamSessionId ||
            next.request_id !== assistant.requestId ||
            (previous && (previous.status !== "running" ||
              next.sequence <= previous.sequence || next.plan_revision < previous.plan_revision ||
              (previous.agent_run_id !== null && previous.agent_run_id !== next.agent_run_id)))) break;
        patchAssistant({
          executionProgress: next,
          supervisorPlan: next.supervisor_plan ?? undefined,
          supervisorState: next.supervisor_state ?? undefined,
        });
        break;
      }
      case "warning":
        if (["MIXED_TASK_ORDER_REQUIRED", "MIXED_TASK_SHIPMENT_UNDELIVERED"].includes(event.code)) {
          patchAssistant({ shipmentFollowup: event.message });
        }
        trace.value.warnings.push(event);
        syncAssistantTrace();
        break;
      case "error":
        if (event.code === AGENT_SCOPE_CHANGED) {
          patchAssistant(revokedChatDelivery(event.message));
          trace.value = { ...emptyTrace(trace.value.sessionId), requestId: trace.value.requestId };
        } else if (!activeAssistant()?.content.trim()) {
          // ErrorEvent.message is the server's display-safe explanation;
          // diagnostic codes stay in the trace, and existing answers survive.
          patchAssistant({ content: event.message });
        }
        patchAssistant({ errorCode: event.code });
        trace.value.error = `${event.code}: ${event.message}`;
        syncAssistantTrace();
        sealAssistant("error");
        break;
      case "done":
        if (event.message_id) patchAssistant({ persistedMessageId: event.message_id });
        trace.value.requestId = event.request_id;
        trace.value.latencyMs = event.latency_ms;
        syncAssistantTrace();
        if (isStreaming.value) {
          const assistant = activeAssistant();
          const outcome = assistant?.answerView?.status;
          const executionStatus = assistant?.supervisorState?.delivery_status ?? assistant?.executionProgress?.status;
          sealAssistant(
            isRouteFailure(trace.value.route)
              ? "error"
              : chatMessageStatus("complete", outcome, executionStatus),
          );
        }
        break;
    }
  }

  function latestAssistant(): ChatMessage | null {
    return [...messages.value].reverse().find((message) => message.role === "assistant") ?? null;
  }

  function appendAssistantNotice(content: string, status: MessageStatus = "complete"): void {
    currentMessages().push({
      id: newMessageId("assistant"),
      role: "assistant",
      content,
      createdAt: new Date().toISOString(),
      citations: [],
      table: null,
      answerView: null,
      status,
      traceSnapshot: null,
    });
  }

  function deleteSessionData(targetSessionId: string, nextSessionId: string): void {
    if (activeStreamSessionId === targetSessionId) abortStream();
    hydratedSessions.delete(targetSessionId);
    delete messagesBySession.value[targetSessionId];
    delete pendingClarificationsBySession.value[targetSessionId];
    sessionId.value = nextSessionId;
    ensureSession(nextSessionId);
    if (!inputLocked.value) trace.value = emptyTrace(nextSessionId);
  }

  function applyClientError(error: unknown): void {
    trace.value.error = error instanceof Error ? error.message : String(error);
    const assistant = activeAssistant();
    if (assistant) {
      if (error instanceof SseContractError && ["stream_timeout", "stream_incomplete"].includes(error.code)) {
        assistant.transportError = error.code as ChatMessage["transportError"];
      } else if (error instanceof TypeError) assistant.transportError = "stream_incomplete";
    }
    sealAssistant("error");
  }

  function appendAssistantContent(content: string): void {
    const assistant = activeAssistant();
    if (!assistant || assistant.status !== "streaming") {
      return;
    }
    assistant.activity = undefined;
    assistant.content += content;
  }

  function patchAssistant(patch: Partial<ChatMessage>): void {
    const assistant = activeAssistant();
    if (!assistant) {
      return;
    }
    Object.assign(assistant, patch);
  }

  function syncAssistantTrace(): void {
    patchAssistant({ traceSnapshot: cloneTrace(trace.value) });
  }

  function sealAssistant(status: MessageStatus): void {
    const assistant = activeAssistant();
    if (assistant) {
      assistant.status = status;
      assistant.activity = undefined;
      assistant.traceSnapshot = cloneTrace(trace.value);
      const hasStructuredResult = Boolean(
        assistant.answerView || assistant.table || assistant.citations.length,
      );
      if (!assistant.content && status === "complete" && !hasStructuredResult) {
        assistant.content = "已完成，但没有生成可展示内容。";
      }
    }
    isStreaming.value = false;
    activeAssistantId = null;
    activeStreamSessionId = null;
    activeClientMessageWritesAllowed = true;
  }

  async function resolveMemoryCapability(
    targetSessionId: string,
    isCurrent: () => boolean,
  ): Promise<SessionMemoryCapabilityDTO> {
    try {
      return await sessionsApi.memoryCapability(targetSessionId, auth.normalizedApiKey);
    } catch (error) {
      if (!isCurrent()) throw error;
      if (error instanceof SessionsApiError && error.status === 404) {
        try {
          await sessionsApi.create(
            { session_id: targetSessionId, session_type: "qa", title: "Default" },
            auth.normalizedApiKey,
          );
        } catch (createError) {
          if (!isCurrent()) throw createError;
          if (!(createError instanceof SessionsApiError) || createError.status !== 409) {
            return disabledMemoryCapability(targetSessionId);
          }
        }
        if (!isCurrent()) throw new DOMException("身份已变化。", "AbortError");
        try {
          return await sessionsApi.memoryCapability(targetSessionId, auth.normalizedApiKey);
        } catch {
          return disabledMemoryCapability(targetSessionId);
        }
      }
      return disabledMemoryCapability(targetSessionId);
    }
  }

  function activeAssistant(): ChatMessage | null {
    if (!activeAssistantId) {
      return latestAssistant();
    }
    const targetSessionId = activeStreamSessionId ?? sessionId.value;
    return messagesBySession.value[targetSessionId]?.find((message) => message.id === activeAssistantId) ?? null;
  }

  function ensureSession(targetSessionId: string): void {
    if (!messagesBySession.value[targetSessionId]) {
      messagesBySession.value[targetSessionId] = [];
    }
  }

  function currentMessages(): ChatMessage[] {
    ensureSession(sessionId.value);
    return messagesBySession.value[sessionId.value];
  }

  return {
    sessionId,
    messages,
    messagesBySession,
    trace,
    isStreaming,
    inputLocked,
    pendingClarificationsBySession,
    selectSession,
    beginTurn,
    sendMessage,
    abortStream,
    applyEvent,
    latestAssistant,
    appendAssistantNotice,
    deleteSessionData,
  };
});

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
    route: source.route
      ? {
          ...source.route,
          flags: { ...source.route.flags },
          clarification: source.route.clarification
            ? { ...source.route.clarification }
            : source.route.clarification,
        }
      : null,
    retrieval: source.retrieval ? { ...source.retrieval } : null,
    warnings: source.warnings.map((warning) => ({ ...warning })),
  };
}

function isRetrievalProgressDelta(content: string): boolean {
  return content.trim().startsWith(RETRIEVAL_PROGRESS_PREFIX);
}

function newMessageId(prefix: MessageRole): string {
  return `${prefix}-${crypto.randomUUID()}`;
}

function toChatMessage(dto: MessageDTO): ChatMessage {
  const answerView = answerViewFromStructuredResult(dto.structured_result);
  const supervisor = supervisorProjectionsFromStructuredResult(dto.structured_result, dto.request_id);
  const executionProgress = executionProgressFromStructuredResult(dto.structured_result, dto.request_id);
  const executionStatus = supervisor.supervisorState?.delivery_status ?? executionProgress?.status;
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
    executionProgress,
    supervisorPlan: supervisor.supervisorPlan,
    supervisorState: supervisor.supervisorState,
    agentFiles: dto.role === "assistant" ? agentFilesFromStructuredResult(dto.structured_result, dto.session_id) : undefined,
    attachmentRefs: dto.role === "user" ? attachmentRefsFromStructuredResult(dto.structured_result) : [],
    table: tableFromStructuredResult(dto.structured_result),
  };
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
