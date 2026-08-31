import { defineStore } from "pinia";
import { computed, ref } from "vue";
import { runBusinessTurn } from "@/api/business";
import { sessionsApi } from "@/api/sessions";
import { useAuthStore } from "@/stores/auth";
import { useSessionsStore } from "@/stores/sessions";
import type { ChatMessage, TraceState } from "@/stores/chat";
import type { ChatEvent, ChatTurn, CitationItem } from "@/types/events";
import type { MessageDTO, MessageStructuredResultDTO } from "@/types/sessions";
import {
  answerViewFromStructuredResult,
  structuredResultFromMessage,
  tableFromStructuredResult,
} from "@/utils/messageStructuredResult";
import type { BusinessExecutionStatus, BusinessMessagePayload } from "@shared/business";
import type { RoutingPreference } from "@shared/workspace-routing";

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
  const routingPreference = ref<RoutingPreference>("auto");
  const messagesBySession = ref<Record<string, ChatMessage[]>>({
    [DEFAULT_DIALOGUE_SESSION_ID]: [],
  });
  const isStreaming = ref(false);
  const tracesBySession = ref<Record<string, TraceState>>({
    [DEFAULT_DIALOGUE_SESSION_ID]: emptyTrace(DEFAULT_DIALOGUE_SESSION_ID),
  });
  const unreadSessionIds = ref<string[]>([]);
  const trace = computed(() => traceForSession(sessionId.value));
  const inputLocked = computed(() => isStreaming.value);
  const messages = computed(() => currentMessages());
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
  const hydratedSessions = new Set<string>();

  function selectSession(targetSessionId: string): boolean {
    ensureSession(targetSessionId);
    sessionId.value = targetSessionId;
    traceForSession(targetSessionId);
    markSessionRead(targetSessionId);
    void hydrateMessages(targetSessionId);
    return true;
  }

  /** Best-effort load of server-persisted history (P1-2) — only fills in when
   * this session has no local messages yet, never clobbers in-flight state. */
  async function hydrateMessages(targetSessionId: string): Promise<void> {
    if (hydratedSessions.has(targetSessionId)) {
      return;
    }
    hydratedSessions.add(targetSessionId);
    if ((messagesBySession.value[targetSessionId]?.length ?? 0) > 0) {
      return;
    }
    try {
      if (!(await sessions.ensurePersistedSession(targetSessionId))) {
        hydratedSessions.delete(targetSessionId);
        return;
      }
      const remote = await sessionsApi.listMessages(targetSessionId, auth.normalizedApiKey);
      if (remote.length > 0 && (messagesBySession.value[targetSessionId]?.length ?? 0) === 0) {
        messagesBySession.value[targetSessionId] = remote.map(toChatMessage);
      }
    } catch {
      hydratedSessions.delete(targetSessionId);
      // backend 501 / offline / unknown session — stay on local-only history
    }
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
    try {
      if (!(await sessions.ensurePersistedSession(targetSessionId))) return;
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

  async function sendMessage(content: string, attachmentRefs: string[] = []): Promise<void> {
    const message = content.trim();
    if (!message || isStreaming.value) return;

    abortController = new AbortController();
    const current = currentMessages();
    const targetSessionId = sessionId.value;
    tracesBySession.value[targetSessionId] = emptyTrace(targetSessionId);
    traceForSession(targetSessionId).startedAt = Date.now();
    markSessionRead(targetSessionId);
    isStreaming.value = true;
    activeAssistantId = newMessageId("assistant");
    activeStreamSessionId = targetSessionId;
    answerStarted = false;
    current.push({
      id: newMessageId("user"),
      role: "user",
      content: message,
      citations: [],
      status: "complete",
    });
    hydratedSessions.add(targetSessionId);
    void persistMessage(targetSessionId, { role: "user", content: message });
    current.push({
      id: activeAssistantId,
      role: "assistant",
      content: "",
      citations: [],
      table: null,
      status: "streaming",
      business: pendingPayload("submitting"),
      traceSnapshot: cloneTrace(activeTrace()),
    });

    try {
      const result = await runBusinessTurn(
        {
          message,
          sessionId: targetSessionId,
          history: toHistory(current.slice(0, -2)),
          routingPreference: routingPreference.value,
          attachmentRefs: [...new Set(attachmentRefs.filter(Boolean))],
        },
        {
          apiKey: auth.normalizedApiKey,
          signal: abortController.signal,
          onStatus: updatePendingStatus,
          onAnswerDelta: receiveAnswerDelta,
          onChatEvent: applyChatEvent,
        },
      );
      finalizeTrace(result);
      patchAssistant({
        content: result.text,
        requestId: result.diagnostics.request_id || undefined,
        business: result,
        citations: result.citations ?? [],
        traceSnapshot: cloneTrace(trace.value),
      });
      sealAssistant(result.status === "failed" ? "error" : "complete");
    } catch (error) {
      applyClientError(error);
    } finally {
      abortController = null;
    }
  }

  function ensureSession(targetSessionId: string): void {
    if (!messagesBySession.value[targetSessionId]) {
      messagesBySession.value[targetSessionId] = [];
    }
  }

  function deleteSessionData(targetSessionId: string, nextSessionId: string): void {
    delete messagesBySession.value[targetSessionId];
    delete tracesBySession.value[targetSessionId];
    markSessionRead(targetSessionId);
    sessionId.value = nextSessionId;
    ensureSession(nextSessionId);
    traceForSession(nextSessionId);
    activeAssistantId = null;
    activeStreamSessionId = null;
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
      if (status === "complete") {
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
        patchAssistant({ requestId: event.request_id });
        break;
      case "context":
        runTrace.context = event;
        break;
      case "route":
        runTrace.route = event;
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

  function setRoutingPreference(preference: RoutingPreference): void {
    routingPreference.value = preference;
  }

  return {
    sessionId,
    routingPreference,
    messages,
    messagesBySession,
    latestBusinessPayload,
    trace,
    unreadSessionIds,
    isStreaming,
    inputLocked,
    selectSession,
    sendMessage,
    setRoutingPreference,
    deleteSessionData,
  };
});

function toHistory(messages: ChatMessage[]): ChatTurn[] {
  return messages
    .filter((message) => message.content)
    .map((message) => ({ role: message.role, content: message.content }))
    .slice(-MAX_ROUTING_HISTORY_TURNS);
}

function newMessageId(role: "user" | "assistant"): string {
  return `${role}-${crypto.randomUUID()}`;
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
    requestId: dto.request_id ?? undefined,
    status: "complete",
    citations: dto.citations ?? [],
    answerView: answerViewFromStructuredResult(dto.structured_result),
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
