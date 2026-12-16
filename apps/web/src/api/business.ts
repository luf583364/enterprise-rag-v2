import { AnalyticsApiError, type AnalyticsRequestOptions } from "@/api/analytics";
import { AGENT_SCOPE_CHANGED, ChatApiError, streamChat } from "@/api/chat";
import { isRouteCancellation, isRouteFailure } from "@/utils/chatHistory";
import { isPermissionDenial, refusedGoalCodes } from "@/utils/messageRecovery";
import { SseContractError } from "@/utils/sseParser";
import type {
  ChatEvent,
  ChatTurn,
  ClarificationResume,
  WireCitation,
  ErrorEvent,
  ResourceSelectionTrace,
  TableEvent,
  WarningEvent,
} from "@/types/events";
import type {
  AnalysisDetailPage,
  AnalyticsCapabilitiesResponse,
} from "@shared/analytics";
import type { ReportSnapshotSummary } from "@/api/reportExport";
import type {
  BusinessCapability,
  BusinessExecutionStatus,
  BusinessMessagePayload,
  BusinessRequestDiagnostics,
  BusinessSourceMetadata,
} from "@shared/business";
import type { RequestedAnalysisOutputRefV2 } from "@shared/chat";
import type { AnswerViewModel } from "@shared/answer-view-model";
import type { SessionNetworkBindingV1 } from "@shared/networkPolicy";

const CHAT_ENDPOINT = "/api/chat" as const;
const SESSION_MEMORY_INGRESS_CODES = new Set([
  "session_revision_conflict",
  "session_turn_in_progress",
  "session_turn_conflict",
  "server_memory_request_invalid",
]);
const RETRIEVAL_PROGRESS_PREFIX = "正在检索知识库并整理回答";
const ORDER_ID_RE = /\b(?:SM\d{10,}|RD\d{8,16})\b/i;

export async function requestAnalysisDetails(
  detailId: string,
  options: AnalyticsRequestOptions & { offset?: number; limit?: number } = {},
): Promise<AnalysisDetailPage> {
  const params = new URLSearchParams({
    offset: String(options.offset ?? 0),
    limit: String(options.limit ?? 50),
  });
  const response = await fetch(
    `/api/business/analytics/${encodeURIComponent(detailId)}/details?${params}`,
    {
      headers: {
        Accept: "application/json",
        ...(options.apiKey ? { "X-API-Key": options.apiKey } : {}),
      },
      signal: options.signal,
    },
  );
  if (!response.ok) throw new AnalyticsApiError(await response.text(), response.status);
  return (await response.json()) as AnalysisDetailPage;
}

export async function requestAnalyticsCapabilities(
  options: AnalyticsRequestOptions = {},
): Promise<AnalyticsCapabilitiesResponse> {
  const response = await fetch("/api/business/analytics/capabilities", {
    headers: {
      Accept: "application/json",
      ...(options.apiKey ? { "X-API-Key": options.apiKey } : {}),
    },
    signal: options.signal,
  });
  if (!response.ok) throw new AnalyticsApiError(await response.text(), response.status);
  return (await response.json()) as AnalyticsCapabilitiesResponse;
}

export async function freezeAnalysisReport(
  detailId: string,
  options: AnalyticsRequestOptions & { createdBy?: string } = {},
): Promise<ReportSnapshotSummary> {
  const response = await fetch(`/api/business/analytics/${encodeURIComponent(detailId)}/report`, {
    method: "POST",
    headers: {
      Accept: "application/json",
      "Content-Type": "application/json",
      ...(options.apiKey ? { "X-API-Key": options.apiKey } : {}),
    },
    body: JSON.stringify({ created_by: options.createdBy ?? "api-user" }),
    signal: options.signal,
  });
  if (!response.ok) throw new AnalyticsApiError(await response.text(), response.status);
  return (await response.json()) as ReportSnapshotSummary;
}

export interface BusinessTurnRequest {
  reasoningEffort?: import("@shared/modelAccess").ReasoningEffort | null;
  message: string;
  sessionId: string;
  history: ChatTurn[];
  /** Required only when the server owns the conversation memory. */
  clientCorrelationId?: string;
  /** Server-issued session revision used to reject stale concurrent turns. */
  expectedSessionRevision?: number;
  /** Opaque, session-scoped references returned by the chat attachment API. */
  attachmentRefs?: string[];
  attachmentAnalysisRefresh?: boolean;
  clarificationResume?: ClarificationResume;
  requestedAnalysisOutputRef?: RequestedAnalysisOutputRefV2;
  networkBinding?: SessionNetworkBindingV1;
}

export interface BusinessTurnOptions {
  observeRunId?: string;
  onRun?: (runId: string) => void;
  apiKey?: string;
  signal?: AbortSignal;
  onStatus?: (status: BusinessExecutionStatus) => void;
  onAnswerDelta?: (content: string) => void;
  /**
   * Every event forwarded from the existing chat SSE stream.  Consumers use
   * this for a truthful processing timeline; it does not alter the wire
   * contract or synthesize progress events.
   */
  onChatEvent?: (event: ChatEvent) => void;
}

export async function runBusinessTurn(
  request: BusinessTurnRequest,
  options: BusinessTurnOptions = {},
): Promise<BusinessMessagePayload> {
  options.onStatus?.("planning");
  return runChatTurn(request, options);
}

async function runChatTurn(
  request: BusinessTurnRequest,
  options: BusinessTurnOptions,
): Promise<BusinessMessagePayload> {
  const startedAt = performance.now();
  const events: ChatEvent[] = [];
  const answerParts: string[] = [];
  const warnings: WarningEvent[] = [];
  const errors: ErrorEvent[] = [];
  const tables: TableEvent[] = [];
  let citations: WireCitation[] = [];
  let requestId = "";
  let serverLatency = 0;
  options.onStatus?.("querying");

  try {
    const { status } = await streamChat(
      {
        message: request.message,
        ...(request.reasoningEffort != null ? { reasoning_effort: request.reasoningEffort } : {}),
        session_id: request.sessionId,
        history: request.history,
        stream: true,
        workspace_mode: "auto",
        execution_progress_version: "execution-task-progress.v2",
        report_delivery_progress_version: "report-delivery-progress.v1",
        delivery_stream_version: "delivery-stream.v2",
        verified_section_stream_version: "verified-section-stream.v1",
        client_correlation_id: request.clientCorrelationId,
        expected_session_revision: request.expectedSessionRevision,
        attachment_refs: request.attachmentRefs ?? [],
        attachment_analysis_refresh: request.attachmentAnalysisRefresh ?? false,
        clarification_resume: request.clarificationResume,
        delivery_preference: request.requestedAnalysisOutputRef ? "report" : "answer",
        requested_analysis_output_ref: request.requestedAnalysisOutputRef,
        ...(request.networkBinding ? {
          network_contract_version: "network-policy.v1" as const,
          answer_method: request.networkBinding.answer_method,
          expected_network_binding_revision: request.networkBinding.revision,
        } : {}),
      },
      {
        apiKey: options.apiKey,
        signal: options.signal,
        observeRunId: options.observeRunId,
        onRun: options.onRun,
        onEvent: (event) => {
          events.push(event);
          options.onChatEvent?.(event);
          if (event.type === "start") requestId = event.request_id;
          if (event.type === "answer_delta") {
            if (!isRetrievalProgressDelta(event.content)) {
              answerParts.push(event.content);
              options.onAnswerDelta?.(event.content);
            }
          }
          if (event.type === "table") tables.push(event);
          if (event.type === "warning") warnings.push(event);
          if (event.type === "error") errors.push(event);
          if (event.type === "citations") citations = event.items;
          if (event.type === "done") {
            requestId = event.request_id;
            serverLatency = event.latency_ms;
          }
        },
      },
    );
    const table = tables.at(-1) ?? null;
    // Query Routing owns execution; the client only projects canonical SSE
    // facts and never infers an engine from a separate preflight decision.
    const terminalError = errors.at(-1) ?? null;
    if (terminalError?.code === AGENT_SCOPE_CHANGED) {
      const denied = failurePayload(new Error(terminalError.message), CHAT_ENDPOINT, startedAt);
      denied.status = "permission_denied";
      denied.text = terminalError.message;
      denied.diagnostics.request_id = requestId;
      denied.diagnostics.http_status = status;
      denied.diagnostics.error_code = AGENT_SCOPE_CHANGED;
      denied.citations = [];
      return denied;
    }
    const answerText = answerParts.join("");
    const latestFirst = [...events].reverse();
    const answerView = latestFirst.find((event) => event.type === "answer_view");
    const terminalRoute = latestFirst.find((event) => event.type === "route");
    const finalProgress = latestFirst.find((event) => event.type === "task_progress")?.progress;
    const compositeFailed = terminalRoute?.reason === "multi_goal_delivery_v1"
      && (finalProgress?.status === "failed" || finalProgress?.status === "refused");
    const hasBusinessRows = citations.some((item) => item.source_type === "db_row");
    const capability = terminalRoute?.route === "clarify" ? "clarify"
      : chatCapability(request.message, table, warnings, terminalRoute?.route === "db" || hasBusinessRows);
    const routeRejected = isRouteFailure(terminalRoute);
    // A rejected execution can also reflect document scope or release validation.
    const routeCodes = terminalRoute?.flags.reason_codes;
    const executionPermissionRefusal = terminalRoute?.terminal_stage === "execution"
      && (isPermissionDenial(terminalRoute.reason) || isPermissionDenial(terminalError?.code)
        || (Array.isArray(routeCodes) && routeCodes.some(isPermissionDenial))
        || refusedGoalCodes(finalProgress?.supervisor_state).some(isPermissionDenial));
    const responseStatus = routeRejected && (
      terminalRoute?.terminal_stage === "authorization" || executionPermissionRefusal
    )
      ? "permission_denied"
      : terminalError
      ? "failed"
      : routeRejected
        ? "failed"
        : compositeFailed || (answerView && ["refused", "failed"].includes(answerView.view_model.status))
          ? "failed"
          : isRouteCancellation(terminalRoute) ? "success" : chatStatus(capability, table, warnings, hasBusinessRows, answerView?.view_model);
    return {
      kind: table ? "lookup" : "text",
      capability,
      status: responseStatus,
      text: answerText.trim() || !terminalError ? answerText : terminalError.message.trim(),
      decision: null,
      analytics: null,
      lookup: table
        ? {
            columns: table.columns,
            rows: table.rows,
            table_name: table.table_name ?? null,
            presentation: table.presentation ?? null,
          }
        : null,
      source: table
        ? tableSource(table)
        : latestResourceSelection(events)
          ? knowledgeSource(latestResourceSelection(events))
          : noDataSource(),
      diagnostics: {
        request_id: requestId,
        endpoint: CHAT_ENDPOINT,
        http_status: status,
        latency_ms: serverLatency || elapsed(startedAt),
        error_code: terminalError?.code ?? (routeRejected ? terminalRoute?.reason : warnings[0]?.code) ?? null,
      },
      raw_response: { events },
      citations,
    };
  } catch (error) {
    const failed = failurePayload(error, CHAT_ENDPOINT, startedAt);
    if (events.length || (error instanceof SseContractError && error.code === "stream_incomplete")) {
      // Transport state belongs to recovery UI, never to the answer or its copy/export.
      failed.text = answerParts.join("");
      failed.diagnostics.request_id = requestId;
      failed.diagnostics.error_code = error instanceof SseContractError ? error.code : "stream_incomplete";
      failed.raw_response = { events };
      failed.citations = citations;
    }
    return failed;
  }
}

function isRetrievalProgressDelta(content: string): boolean {
  return content.trim().startsWith(RETRIEVAL_PROGRESS_PREFIX);
}

function chatCapability(
  message: string,
  table: TableEvent | null,
  warnings: WarningEvent[],
  hasBusinessRoute: boolean,
): BusinessCapability {
  if (table?.source?.source_kind === "analytics") return "descriptive_analytics";
  if (table || hasBusinessRoute || ORDER_ID_RE.test(message)) return "business_lookup";
  if (warnings.some((warning) => warning.code.includes("clarif"))) return "clarify";
  if (message.trim().length <= 1) return "clarify";
  return "general_chat";
}

function chatStatus(
  capability: BusinessCapability,
  table: TableEvent | null,
  warnings: WarningEvent[],
  hasBusinessRows: boolean,
  answerView?: AnswerViewModel,
): BusinessExecutionStatus {
  const hasAnswerView = Boolean(answerView && ["ready", "partial"].includes(answerView.status));
  const warningStatus = statusFromWarnings(
    warnings.map((warning) => warning.code),
    Boolean(table) || hasAnswerView || hasBusinessRows,
  );
  if (warningStatus !== "success") return warningStatus;
  if (capability === "business_lookup" && !table && !hasBusinessRows && !(hasAnswerView &&
      answerView?.blocks.some((block) => block.kind === "data_table" && block.rows.length > 0))) {
    return "no_data";
  }
  return "success";
}

function statusFromWarnings(warnings: string[], hasResult: boolean): BusinessExecutionStatus {
  if (warnings.includes("capability_not_ready")) return "capability_not_ready";
  if (warnings.includes("source_binding_not_ready")) return "source_binding_not_ready";
  if (warnings.includes("access_denied") || warnings.includes("permission_denied")) {
    return "permission_denied";
  }
  if (warnings.includes("source_unavailable") || warnings.includes("analytics_execution_failed")) {
    return "source_unavailable";
  }
  if (warnings.length && !hasResult && !warnings.includes("analytics_plan_missing"))
    return "failed";
  return "success";
}

function failurePayload(
  error: unknown,
  endpoint: typeof CHAT_ENDPOINT,
  startedAt: number,
): BusinessMessagePayload {
  const status =
    error instanceof AnalyticsApiError || error instanceof ChatApiError ? error.status : null;
  const executionStatus = status === 401 || status === 403 ? "permission_denied" : "failed";
  const ingressCode = chatIngressErrorCode(error);
  const streamTimeout = error instanceof SseContractError && error.code === "stream_timeout";
  return {
    kind: "text",
    capability: "general_chat",
    status: executionStatus,
    text:
      executionStatus === "permission_denied"
        ? "当前账号无权执行该请求。"
        : streamTimeout ? "" : "请求失败，请稍后重试。",
    decision: null,
    analytics: null,
    lookup: null,
    source: noDataSource(),
    diagnostics: makeDiagnostics(
      endpoint,
      status,
      startedAt,
      ingressCode ?? (streamTimeout ? "stream_timeout" : executionStatus === "permission_denied" ? "permission_denied" : "request_failed"),
    ),
    raw_response: {
      error: error instanceof Error ? error.message : String(error),
    },
  };
}

/**
 * FastAPI returns structured ingress errors as { detail: { code, ... } }.
 * Keep only supported memory-contract codes at this boundary. The dialogue
 * store can then recover a stale revision without parsing server prose.
 */
function chatIngressErrorCode(error: unknown): string | null {
  if (!(error instanceof ChatApiError)) return null;
  try {
    const parsed: unknown = JSON.parse(error.message);
    if (!parsed || typeof parsed !== "object") return null;
    const detail = (parsed as { detail?: unknown }).detail;
    if (!detail || typeof detail !== "object") return null;
    const code = (detail as { code?: unknown }).code;
    return typeof code === "string" && (SESSION_MEMORY_INGRESS_CODES.has(code) ||
      /^(network_|egress_|source_|purpose_model_|sensitive_input_|required_audit_|revision_conflict$)/.test(code))
      ? code
      : null;
  } catch {
    return null;
  }
}

function tableSource(table: TableEvent): BusinessSourceMetadata {
  const source = table.source;
  if (!source) {
    return {
      source_profile: "unknown",
      freshness: "本次结果未携带数据源标识",
      data_as_of: null,
      limitations: ["后端表格事件未提供受治理数据源元数据。"],
      production_binding_enabled: false,
    };
  }
  return {
    source_profile: source.source_profile,
    source_name: source.source_name?.trim() || source.source_id,
    freshness: "本次受治理查询结果",
    data_as_of: null,
    limitations: [],
    production_binding_enabled: source.source_profile === "production",
  };
}

function noDataSource(): BusinessSourceMetadata {
  return {
    source_profile: "unknown",
    freshness: "不涉及结构化数据查询",
    data_as_of: null,
    limitations: ["生产销售分析数据源尚未启用。"],
    production_binding_enabled: false,
  };
}

function knowledgeSource(
  selection: ResourceSelectionTrace | null,
): BusinessSourceMetadata {
  const failedCount = selection?.failed_resource_ids.length ?? 0;
  return {
    source_profile: "unknown",
    source_name: "自动检索已授权企业知识",
    freshness: selection
      ? `已搜索 ${selection.searched_resource_ids.length} 个范围，命中 ${selection.hit_resource_ids.length} 个`
      : "等待后端返回实际资源选择结果",
    data_as_of: null,
    limitations: [
      "知识库证据用于说明与背景补充，不替代经营数据计算。",
      ...(failedCount ? [`${failedCount} 个授权范围检索失败，答案基于其余可用证据。`] : []),
    ],
    production_binding_enabled: false,
  };
}

function latestResourceSelection(events: ChatEvent[]): ResourceSelectionTrace | null {
  for (let index = events.length - 1; index >= 0; index -= 1) {
    const event = events[index];
    if (event?.type === "retrieval" && event.resource_selection) {
      return event.resource_selection;
    }
  }
  return null;
}

function makeDiagnostics(
  endpoint: BusinessRequestDiagnostics["endpoint"],
  status: number | null,
  startedAt: number,
  errorCode: string | null,
): BusinessRequestDiagnostics {
  return {
    request_id: "",
    endpoint,
    http_status: status,
    latency_ms: elapsed(startedAt),
    error_code: errorCode,
  };
}

function elapsed(startedAt: number): number {
  return Math.max(0, Math.round(performance.now() - startedAt));
}
