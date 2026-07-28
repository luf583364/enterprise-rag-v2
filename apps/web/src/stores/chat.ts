import { defineStore } from "pinia";
import { computed, ref } from "vue";
import { streamChat } from "@/api/chat";
import { SessionsApiError, sessionsApi } from "@/api/sessions";
import { useAuthStore } from "@/stores/auth";
import { useSettingsStore } from "@/stores/settings";
import type {
  ChatEvent,
  ChatTurn,
  ClarificationResume,
  CitationItem,
  ContextEvent,
  RetrievalEvent,
  RouteEvent,
  TableEvent,
  WarningEvent,
} from "@/types/events";
import type {
  MessageDTO,
  MessageStructuredResultDTO,
  MessageStructuredResultV1DTO,
  SessionMemoryCapabilityDTO,
} from "@/types/sessions";
import { createTypewriter, type TypewriterHandle } from "@/utils/typewriter";
import type { BusinessMessagePayload } from "@shared/business";
import type { AnswerViewModelV1 } from "@shared/answer-view-model";

export type MessageRole = "user" | "assistant";
export type MessageStatus = "streaming" | "complete" | "error";
export type MessageActivity = "retrieving";

export interface ChatMessage {
  id: string;
  role: MessageRole;
  content: string;
  requestId?: string;
  status?: MessageStatus;
  activity?: MessageActivity;
  traceSnapshot?: TraceState | null;
  citations: CitationItem[];
  table?: TableEvent | null;
  business?: BusinessMessagePayload | null;
  answerView?: AnswerViewModelV1 | null;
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

const DEFAULT_SESSION_ID = "default";
const RETRIEVAL_PROGRESS_PREFIX = "正在检索知识库并整理回答";

export const useChatStore = defineStore("chat", () => {
  const auth = useAuthStore();
  const settings = useSettingsStore();
  const sessionId = ref(DEFAULT_SESSION_ID);
  const kbId = ref("kb1");
  const messagesBySession = ref<Record<string, ChatMessage[]>>({ [DEFAULT_SESSION_ID]: [] });
  const messages = computed(() => currentMessages());
  const trace = ref<TraceState>(emptyTrace(DEFAULT_SESSION_ID));
  const isStreaming = ref(false);
  const inputLocked = computed(() => isStreaming.value);
  const pendingClarificationsBySession = ref<Record<string, ClarificationResume | undefined>>({});

  let activeAssistantId: string | null = null;
  let activeStreamSessionId: string | null = null;
  let abortController: AbortController | null = null;
  let typewriter: TypewriterHandle | null = null;
  let activeClientMessageWritesAllowed = true;
  const hydratedSessions = new Set<string>();

  function selectSession(targetSessionId: string): boolean {
    ensureSession(targetSessionId);
    if (isStreaming.value && targetSessionId !== activeStreamSessionId) {
      return false;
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
    if (hydratedSessions.has(targetSessionId)) {
      return;
    }
    hydratedSessions.add(targetSessionId);
    if ((messagesBySession.value[targetSessionId]?.length ?? 0) > 0) {
      return;
    }
    try {
      const remote = await sessionsApi.listMessages(targetSessionId, auth.normalizedApiKey);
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
      citations?: CitationItem[];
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
    typewriter = settings.streamingOutputEnabled
      ? createTypewriter((text) => appendAssistantContent(text))
      : null;

    currentMessages().push({
      id: options.userMessageId ?? newMessageId("user"),
      role: "user",
      content,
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
    if (!message || isStreaming.value) {
      return;
    }

    abortController = new AbortController();
    const targetSessionId = sessionId.value;
    const priorHistory = toHistory(currentMessages());
    const capability = await resolveMemoryCapability(targetSessionId);
    const correlationId = `turn-${crypto.randomUUID()}`;
    const assistantMessageId = beginTurn(targetSessionId, message, {
      persist: capability.client_message_writes_allowed,
      userMessageId: `user-${correlationId}`,
    });

    try {
      await streamChat(
        {
          message,
          session_id: targetSessionId,
          kb_id: kbId.value.trim() || null,
          history: capability.client_history_required ? priorHistory : undefined,
          stream: true,
          client_correlation_id: capability.mode === "primary" ? correlationId : undefined,
          expected_session_revision:
            capability.mode === "primary" ? capability.session_revision : undefined,
          clarification_resume: pendingClarificationsBySession.value[targetSessionId],
        },
        {
          apiKey: auth.normalizedApiKey,
          signal: abortController.signal,
          onEvent: applyEvent,
        },
      );
      if (capability.client_message_writes_allowed) {
        await persistCompletedAssistant(targetSessionId, assistantMessageId);
      }
    } catch (error) {
      applyClientError(error);
    } finally {
      abortController = null;
    }
  }

  function abortStream(): void {
    abortController?.abort();
    typewriter?.finish();
    typewriter = null;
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
      case "start":
        trace.value.requestId = event.request_id;
        trace.value.sessionId = event.session_id;
        trace.value.startedAt = trace.value.startedAt ?? Date.now();
        patchAssistant({ requestId: event.request_id });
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
          };
        } else {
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
        if (isRetrievalProgressDelta(event.content)) {
          patchAssistant({ activity: "retrieving" });
          break;
        }
        patchAssistant({ activity: undefined });
        if (typewriter) {
          typewriter.push(event.content);
        } else {
          appendAssistantContent(event.content);
        }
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
      case "warning":
        trace.value.warnings.push(event);
        syncAssistantTrace();
        break;
      case "error":
        typewriter?.finish();
        typewriter = null;
        trace.value.error = `${event.code}: ${event.message}`;
        syncAssistantTrace();
        sealAssistant("error");
        break;
      case "done":
        typewriter?.finish();
        typewriter = null;
        trace.value.requestId = event.request_id;
        trace.value.latencyMs = event.latency_ms;
        syncAssistantTrace();
        if (isStreaming.value) {
          sealAssistant("complete");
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
      citations: [],
      table: null,
      answerView: null,
      status,
      traceSnapshot: null,
    });
  }

  function deleteSessionData(targetSessionId: string, nextSessionId: string): void {
    delete messagesBySession.value[targetSessionId];
    delete pendingClarificationsBySession.value[targetSessionId];
    sessionId.value = nextSessionId;
    ensureSession(nextSessionId);
    trace.value = emptyTrace(nextSessionId);
    activeAssistantId = null;
    activeStreamSessionId = null;
  }

  function applyClientError(error: unknown): void {
    typewriter?.finish();
    typewriter = null;
    trace.value.error = error instanceof Error ? error.message : String(error);
    const assistant = activeAssistant();
    if (assistant && !assistant.content) {
      assistant.content = "请求失败，请稍后重试。";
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
  ): Promise<SessionMemoryCapabilityDTO> {
    try {
      return await sessionsApi.memoryCapability(targetSessionId, auth.normalizedApiKey);
    } catch (error) {
      if (error instanceof SessionsApiError && error.status === 404) {
        try {
          await sessionsApi.create(
            { session_id: targetSessionId, session_type: "qa", title: "Default" },
            auth.normalizedApiKey,
          );
        } catch (createError) {
          if (!(createError instanceof SessionsApiError) || createError.status !== 409) {
            return disabledMemoryCapability(targetSessionId);
          }
        }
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
    kbId,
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

function toHistory(messages: ChatMessage[]): ChatTurn[] {
  return messages
    .filter((message) => message.content)
    .map((message) => ({ role: message.role, content: message.content }));
}

function newMessageId(prefix: MessageRole): string {
  return `${prefix}-${crypto.randomUUID()}`;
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

function structuredResultFromMessage(message: ChatMessage): MessageStructuredResultDTO | null {
  if (message.answerView) {
    return {
      version: "message-structured-result.v2",
      answer_view_model: message.answerView,
    };
  }
  const blocks: MessageStructuredResultV1DTO["blocks"] = [];
  if (message.table) {
    blocks.push({ kind: "table", payload: message.table });
  }
  return blocks.length
    ? {
        version: "message-structured-result.v1",
        blocks,
      }
    : null;
}

function answerViewFromStructuredResult(
  result: MessageStructuredResultDTO | null | undefined,
): AnswerViewModelV1 | null {
  return result?.version === "message-structured-result.v2"
    ? result.answer_view_model
    : null;
}

function tableFromStructuredResult(
  result: MessageStructuredResultDTO | null | undefined,
): TableEvent | null {
  if (!result || result.version !== "message-structured-result.v1") {
    return null;
  }
  const tableBlock = result.blocks.find((block) => block.kind === "table");
  return tableEventFromPayload(tableBlock?.payload);
}

function tableEventFromPayload(payload: unknown): TableEvent | null {
  if (!payload || typeof payload !== "object") {
    return null;
  }
  const record = payload as Record<string, unknown>;
  if (
    record.type !== "table" ||
    !Array.isArray(record.columns) ||
    !record.columns.every((column) => typeof column === "string") ||
    !Array.isArray(record.rows) ||
    !record.rows.every(Array.isArray)
  ) {
    return null;
  }
  const tableName =
    typeof record.table_name === "string" || record.table_name === null
      ? record.table_name
      : undefined;
  return {
    type: "table",
    columns: record.columns,
    rows: record.rows,
    table_name: tableName,
    presentation: tablePresentationFromPayload(record.presentation),
  };
}

function tablePresentationFromPayload(payload: unknown): TableEvent["presentation"] {
  if (!payload || typeof payload !== "object") {
    return undefined;
  }
  const record = payload as Record<string, unknown>;
  if (
    record.version !== "table-presentation.v1" ||
    typeof record.progressive_reveal !== "boolean" ||
    !Number.isInteger(record.row_batch_size)
  ) {
    return undefined;
  }
  return {
    version: "table-presentation.v1",
    progressive_reveal: record.progressive_reveal,
    row_batch_size: record.row_batch_size as number,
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
