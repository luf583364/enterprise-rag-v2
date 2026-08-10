import { defineStore } from "pinia";
import { computed, ref } from "vue";
import { runBusinessTurn } from "@/api/business";
import { sessionsApi } from "@/api/sessions";
import { useAuthStore } from "@/stores/auth";
import type { ChatMessage, TraceState } from "@/stores/chat";
import { useSettingsStore } from "@/stores/settings";
import type { ChatEvent, ChatTurn, CitationItem } from "@/types/events";
import type { MessageDTO, MessageStructuredResultDTO } from "@/types/sessions";
import {
  answerViewFromStructuredResult,
  structuredResultFromMessage,
  tableFromStructuredResult,
} from "@/utils/messageStructuredResult";
import { createTypewriter, type TypewriterHandle } from "@/utils/typewriter";
import type { BusinessExecutionStatus, BusinessMessagePayload } from "@shared/business";
import type { ResourceScopeMode } from "@shared/chat";
import type { RoutingPreference, WorkspaceRouteResponse } from "@shared/workspace-routing";

const DEFAULT_DIALOGUE_SESSION_ID = "dialogue-default";
// Keep this in sync with WorkspaceRouteRequest.history (max_length=20).
// Older turns remain stored and visible; only the bounded context window is
// sent to the routing and engine APIs.
const MAX_ROUTING_HISTORY_TURNS = 20;
const RETRIEVAL_PROGRESS_PREFIX = "正在检索知识库并整理回答";

export const useDialogueStore = defineStore("dialogue", () => {
  const auth = useAuthStore();
  const settings = useSettingsStore();
  const sessionId = ref(DEFAULT_DIALOGUE_SESSION_ID);
  const routingPreference = ref<RoutingPreference>("auto");
  const resourceScopeMode = ref<ResourceScopeMode>("auto");
  const resourceIds = ref<string[]>([]);
  // Compatibility projection for older callers such as the knowledge
  // management page. New dialogue requests use resourceScopeMode/resourceIds.
  const kbId = ref("");
  const knowledgeBaseSelectionInitialized = ref(false);
  const messagesBySession = ref<Record<string, ChatMessage[]>>({
    [DEFAULT_DIALOGUE_SESSION_ID]: [],
  });
  const isStreaming = ref(false);
  const trace = ref<TraceState>(emptyTrace(DEFAULT_DIALOGUE_SESSION_ID));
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
  let typewriter: TypewriterHandle | null = null;
  let answerStarted = false;
  const hydratedSessions = new Set<string>();

  function selectSession(targetSessionId: string): boolean {
    ensureSession(targetSessionId);
    if (isStreaming.value) return false;
    sessionId.value = targetSessionId;
    trace.value = emptyTrace(targetSessionId);
    activeAssistantId = null;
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
      const remote = await listRemoteMessages(targetSessionId);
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
      await appendRemoteMessage(targetSessionId, {
        role: message.role,
        content: message.content,
        citations: message.citations,
        structured_result: message.structuredResult,
        request_id: message.requestId,
      });
    } catch {
      // best-effort durability — chat must never block or error on this
    }
  }

  async function listRemoteMessages(targetSessionId: string): Promise<MessageDTO[]> {
    try {
      return await sessionsApi.listMessages(targetSessionId, auth.normalizedApiKey);
    } catch (error) {
      if (!hasHttpStatus(error, 404)) throw error;
      await ensureRemoteSession(targetSessionId);
      return await sessionsApi.listMessages(targetSessionId, auth.normalizedApiKey);
    }
  }

  async function appendRemoteMessage(
    targetSessionId: string,
    request: Parameters<typeof sessionsApi.appendMessage>[1],
  ): Promise<MessageDTO> {
    try {
      return await sessionsApi.appendMessage(
        targetSessionId,
        request,
        auth.normalizedApiKey,
      );
    } catch (error) {
      if (!hasHttpStatus(error, 404)) throw error;
      await ensureRemoteSession(targetSessionId);
      return await sessionsApi.appendMessage(
        targetSessionId,
        request,
        auth.normalizedApiKey,
      );
    }
  }

  async function ensureRemoteSession(targetSessionId: string): Promise<void> {
    try {
      await sessionsApi.create(
        {
          session_id: targetSessionId,
          session_type: "dialogue",
          title: targetSessionId === DEFAULT_DIALOGUE_SESSION_ID ? "普通对话" : "智能对话",
        },
        auth.normalizedApiKey,
      );
    } catch (error) {
      if (!hasHttpStatus(error, 409)) throw error;
    }
  }

  async function sendMessage(content: string): Promise<void> {
    const message = content.trim();
    if (!message || isStreaming.value) return;

    abortController = new AbortController();
    const current = currentMessages();
    const targetSessionId = sessionId.value;
    trace.value = emptyTrace(targetSessionId);
    trace.value.startedAt = Date.now();
    isStreaming.value = true;
    activeAssistantId = newMessageId("assistant");
    activeStreamSessionId = targetSessionId;
    answerStarted = false;
    typewriter?.cancel();
    typewriter = settings.streamingOutputEnabled
      ? createTypewriter((text) => appendBusinessAnswer(text))
      : null;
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
      traceSnapshot: cloneTrace(trace.value),
    });

    try {
      const requestedResourceIds = resourceIds.value.length
        ? [...resourceIds.value]
        : kbId.value.trim()
          ? [kbId.value.trim()]
          : [];
      const requestedResourceMode =
        requestedResourceIds.length && resourceScopeMode.value !== "scoped"
          ? "scoped"
          : resourceScopeMode.value;
      const result = await runBusinessTurn(
        {
          message,
          sessionId: targetSessionId,
          history: toHistory(current.slice(0, -2)),
          routingPreference: routingPreference.value,
          resourceScopeMode: requestedResourceMode,
          resourceIds: requestedResourceIds,
          kbId: requestedResourceIds.length === 1 ? requestedResourceIds[0] : null,
        },
        {
          apiKey: auth.normalizedApiKey,
          signal: abortController.signal,
          onStatus: updatePendingStatus,
          onAnswerDelta: receiveAnswerDelta,
          onChatEvent: applyChatEvent,
          onWorkspaceRoute: applyWorkspaceRoute,
        },
      );
      // The server may finish its SSE response before the client-side
      // typewriter has revealed its buffered answer.  Drain it at the selected
      // pace so a complete response does not visually jump in all at once.
      await typewriter?.drain();
      typewriter = null;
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
    sessionId.value = nextSessionId;
    ensureSession(nextSessionId);
    trace.value = emptyTrace(nextSessionId);
    activeAssistantId = null;
    activeStreamSessionId = null;
  }

  function currentMessages(): ChatMessage[] {
    ensureSession(sessionId.value);
    return messagesBySession.value[sessionId.value];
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
    if (assistant) {
      assistant.status = status;
      assistant.activity = undefined;
      assistant.traceSnapshot = cloneTrace(trace.value);
      if (!assistant.content && status === "complete") {
        assistant.content = emptyCompletionText(trace.value);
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
    isStreaming.value = false;
    typewriter?.cancel();
    typewriter = null;
    answerStarted = false;
    activeAssistantId = null;
    activeStreamSessionId = null;
  }

  function applyClientError(error: unknown): void {
    typewriter?.cancel();
    typewriter = null;
    const assistant = activeAssistant();
    trace.value.error = error instanceof Error ? error.message : String(error);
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
    if (!settings.streamingOutputEnabled) return;
    typewriter?.push(content);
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
    switch (event.type) {
      case "start":
        trace.value.requestId = event.request_id;
        trace.value.sessionId = event.session_id;
        trace.value.startedAt = trace.value.startedAt ?? Date.now();
        patchAssistant({ requestId: event.request_id });
        break;
      case "context":
        trace.value.context = event;
        break;
      case "route":
        trace.value.route = event;
        break;
      case "retrieval":
        trace.value.retrieval = event;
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
        trace.value.warnings.push(event);
        break;
      case "error":
        trace.value.error = `${event.code}: ${event.message}`;
        break;
      case "done":
        trace.value.requestId = event.request_id;
        trace.value.latencyMs = event.latency_ms;
        break;
    }
    syncAssistantTrace();
  }

  function applyWorkspaceRoute(routing: WorkspaceRouteResponse): void {
    // `/api/workspace/route` is a preflight decision with its own trace ID.
    // It must not masquerade as the `/api/chat` request or its canonical
    // `route` SSE event in the retrieval timeline.
    trace.value.workspaceTraceId = routing.trace_id;
    syncAssistantTrace();
  }

  function finalizeTrace(result: BusinessMessagePayload): void {
    if (result.diagnostics.request_id) {
      trace.value.requestId = result.diagnostics.request_id;
    }
    if (trace.value.latencyMs === null) {
      trace.value.latencyMs = result.diagnostics.latency_ms;
    }
    if (result.status === "failed" && !trace.value.error) {
      trace.value.error = result.diagnostics.error_code ?? result.text;
    }
    syncAssistantTrace();
  }

  function syncAssistantTrace(): void {
    patchAssistant({ traceSnapshot: cloneTrace(trace.value) });
  }

  function setRoutingPreference(preference: RoutingPreference): void {
    routingPreference.value = preference;
  }

  function setKnowledgeBase(value: string): void {
    kbId.value = value.trim();
    resourceIds.value = kbId.value ? [kbId.value] : [];
    resourceScopeMode.value = kbId.value ? "scoped" : "auto";
    knowledgeBaseSelectionInitialized.value = true;
  }

  function initializeKnowledgeBase(value: string): void {
    if (knowledgeBaseSelectionInitialized.value) return;
    kbId.value = value.trim();
    resourceIds.value = kbId.value ? [kbId.value] : [];
    resourceScopeMode.value = kbId.value ? "scoped" : "auto";
    knowledgeBaseSelectionInitialized.value = true;
  }

  function setResourceScopeMode(mode: ResourceScopeMode): void {
    resourceScopeMode.value = mode;
    if (mode !== "scoped") {
      resourceIds.value = [];
      kbId.value = "";
    }
  }

  function setSelectedResourceIds(values: string[]): void {
    resourceIds.value = [
      ...new Set(values.map((value) => value.trim()).filter(Boolean)),
    ].slice(0, 10);
    kbId.value = resourceIds.value.length === 1 ? resourceIds.value[0] : "";
    resourceScopeMode.value = "scoped";
    knowledgeBaseSelectionInitialized.value = true;
  }

  return {
    sessionId,
    routingPreference,
    resourceScopeMode,
    resourceIds,
    kbId,
    messages,
    messagesBySession,
    latestBusinessPayload,
    trace,
    isStreaming,
    inputLocked,
    selectSession,
    sendMessage,
    setRoutingPreference,
    setResourceScopeMode,
    setSelectedResourceIds,
    setKnowledgeBase,
    initializeKnowledgeBase,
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

function hasHttpStatus(error: unknown, expected: number): boolean {
  return (
    typeof error === "object" &&
    error !== null &&
    "status" in error &&
    (error as { status?: unknown }).status === expected
  );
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
