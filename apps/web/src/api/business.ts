import {
  AnalyticsApiError,
  requestAnalyticsDetailed,
  type AnalyticsRequestOptions,
} from "@/api/analytics";
import { ChatApiError, streamChat } from "@/api/chat";
import { routeWorkspaceTurn } from "@/api/workspaceRouting";
import type {
  ChatEvent,
  ChatTurn,
  CitationItem,
  ErrorEvent,
  ResourceSelectionTrace,
  TableEvent,
  WarningEvent,
} from "@/types/events";
import type {
  AnalysisDetailPage,
  AnalyticsCapabilitiesResponse,
  BusinessAnalyticsResponse,
} from "@shared/analytics";
import type { ReportSnapshotSummary } from "@/api/reportExport";
import type {
  BusinessCapability,
  BusinessExecutionStatus,
  BusinessMessagePayload,
  BusinessRequestDiagnostics,
  BusinessSourceMetadata,
} from "@shared/business";
import type {
  RoutingPreference,
  WorkspaceRouteResponse,
} from "@shared/workspace-routing";
import type { ResourceScopeMode } from "@shared/chat";

const ANALYTICS_ENDPOINT = "/api/business/analytics" as const;
const CHAT_ENDPOINT = "/api/chat" as const;
const ROUTING_ENDPOINT = "/api/workspace/route" as const;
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
  message: string;
  sessionId: string;
  history: ChatTurn[];
  routingPreference?: RoutingPreference;
  resourceScopeMode?: ResourceScopeMode;
  resourceIds?: string[];
  /** Legacy single-resource projection. Prefer resourceIds. */
  kbId?: string | null;
}

export interface BusinessTurnOptions {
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
  /** The server-side workspace routing decision that selected this engine. */
  onWorkspaceRoute?: (routing: WorkspaceRouteResponse) => void;
}

export async function runBusinessTurn(
  request: BusinessTurnRequest,
  options: BusinessTurnOptions = {},
): Promise<BusinessMessagePayload> {
  options.onStatus?.("planning");
  let routing: WorkspaceRouteResponse;
  const routingStartedAt = performance.now();
  const resourceScope = normalizeResourceScope(request);
  try {
    routing = await routeWorkspaceTurn(
      {
        message: request.message,
        session_id: request.sessionId,
        routing_preference: request.routingPreference ?? "auto",
        resource_scope_mode: resourceScope.mode,
        resource_ids: resourceScope.ids,
        kb_id: resourceScope.legacyKbId,
        history: request.history,
      },
      { apiKey: options.apiKey, signal: options.signal },
    );
  } catch (error) {
    return failurePayload(error, ROUTING_ENDPOINT, routingStartedAt);
  }
  options.onWorkspaceRoute?.(routing);

  if (routing.decision.route === "clarify") {
    return workspaceClarificationPayload(routing);
  }
  if (routing.decision.route === "knowledge") {
    return runChatTurn(request, options, "knowledge", routing);
  }
  return runAnalyticsTurn(request, options, routing);
}

async function runAnalyticsTurn(
  request: BusinessTurnRequest,
  options: BusinessTurnOptions,
  routing: WorkspaceRouteResponse,
): Promise<BusinessMessagePayload> {
  const startedAt = performance.now();
  try {
    options.onStatus?.("querying");
    const { data, status, requestId } = await requestAnalyticsDetailed(
      {
        message: request.message,
        session_id: request.sessionId,
        routing_trace_id: routing.trace_id,
      },
      { apiKey: options.apiKey, signal: options.signal },
    );
    const diagnostics = makeDiagnostics(
      ANALYTICS_ENDPOINT,
      status,
      startedAt,
      firstErrorCode(data.warnings),
    );
    diagnostics.request_id = requestId;
    if (!diagnostics.request_id) diagnostics.request_id = data.trace_id ?? "";

    // Clarifications returned by the analytics endpoint are authoritative only
    // when the analytics planner actually selected its clarify capability.
    // Other capabilities belong to the governed chat route even if the
    // analytics probe attached generic clarification suggestions.
    const analyticsOwnsResult =
      data.decision.capability === "descriptive_analytics" ||
      data.decision.capability === "clarify" ||
      (data.decision.capability === "report_generation" && Boolean(data.result));
    if (!analyticsOwnsResult) {
      return runChatTurn(request, options, "business", routing, data.decision.capability);
    }

    const responseStatus = statusFromWarnings(data.warnings, Boolean(data.result));
    return withWorkspaceRoute(
      {
        kind: data.result ? "analytics" : "text",
        capability: data.decision.capability,
        status: responseStatus,
        text: data.narrative,
        decision: data.decision,
        analytics: data,
        lookup: null,
        source: analyticsSource(data, data.result?.data_as_of ?? null),
        diagnostics,
        raw_response: data,
      },
      routing,
    );
  } catch (error) {
    return withWorkspaceRoute(failurePayload(error, ANALYTICS_ENDPOINT, startedAt), routing);
  }
}

async function runChatTurn(
  request: BusinessTurnRequest,
  options: BusinessTurnOptions,
  workspaceMode: "knowledge" | "business",
  routing: WorkspaceRouteResponse,
  resolvedCapability?: BusinessCapability,
): Promise<BusinessMessagePayload> {
  const startedAt = performance.now();
  const events: ChatEvent[] = [];
  const answerParts: string[] = [];
  const warnings: WarningEvent[] = [];
  const errors: ErrorEvent[] = [];
  const tables: TableEvent[] = [];
  let citations: CitationItem[] = [];
  let requestId = "";
  let serverLatency = 0;
  const resourceScope = normalizeResourceScope(request);
  options.onStatus?.("querying");

  try {
    const { status } = await streamChat(
      {
        message: request.message,
        session_id: request.sessionId,
        history: request.history,
        resource_scope_mode: workspaceMode === "knowledge" ? resourceScope.mode : "auto",
        resource_ids: workspaceMode === "knowledge" ? resourceScope.ids : [],
        kb_id: workspaceMode === "knowledge" ? resourceScope.legacyKbId : null,
        stream: true,
        workspace_mode: workspaceMode,
        routing_trace_id: routing.trace_id,
      },
      {
        apiKey: options.apiKey,
        signal: options.signal,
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
    const observedCapability =
      workspaceMode === "knowledge" ? "general_chat" : chatCapability(request.message, table);
    // A governed table event is stronger execution evidence than a stale
    // general-chat decision returned by the analytics probe. Preserve explicit
    // non-table capabilities (for example report_generation) when no table was
    // emitted, but never hide a real lookup result behind general_chat.
    const capability = table ? "business_lookup" : (resolvedCapability ?? observedCapability);
    const terminalError = errors.at(-1) ?? null;
    const responseStatus = terminalError ? "failed" : chatStatus(capability, table, warnings);
    return withWorkspaceRoute(
      {
        kind: table ? "lookup" : "text",
        capability,
        status: responseStatus,
        text: terminalError?.message.trim() || answerParts.join(""),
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
        source:
          workspaceMode === "knowledge"
            ? knowledgeSource(latestResourceSelection(events), resourceScope.mode)
            : table
              ? tableSource(table)
              : noDataSource(),
        diagnostics: {
          request_id: requestId,
          endpoint: CHAT_ENDPOINT,
          http_status: status,
          latency_ms: serverLatency || elapsed(startedAt),
          error_code: terminalError?.code ?? warnings[0]?.code ?? null,
        },
        raw_response: { events },
        citations,
      },
      routing,
    );
  } catch (error) {
    return withWorkspaceRoute(failurePayload(error, CHAT_ENDPOINT, startedAt), routing);
  }
}

function isRetrievalProgressDelta(content: string): boolean {
  return content.trim().startsWith(RETRIEVAL_PROGRESS_PREFIX);
}

function chatCapability(message: string, table: TableEvent | null): BusinessCapability {
  if (table || ORDER_ID_RE.test(message)) return "business_lookup";
  if (message.trim().length <= 1) return "clarify";
  return "general_chat";
}

function chatStatus(
  capability: BusinessCapability,
  table: TableEvent | null,
  warnings: WarningEvent[],
): BusinessExecutionStatus {
  const warningStatus = statusFromWarnings(
    warnings.map((warning) => warning.code),
    Boolean(table),
  );
  if (warningStatus !== "success") return warningStatus;
  if (capability === "business_lookup" && !table) return "no_data";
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
  endpoint: typeof ANALYTICS_ENDPOINT | typeof CHAT_ENDPOINT | typeof ROUTING_ENDPOINT,
  startedAt: number,
): BusinessMessagePayload {
  const status =
    error instanceof AnalyticsApiError || error instanceof ChatApiError ? error.status : null;
  const executionStatus = status === 401 || status === 403 ? "permission_denied" : "failed";
  return {
    kind: "text",
    capability: "general_chat",
    status: executionStatus,
    text:
      executionStatus === "permission_denied"
        ? "当前账号无权执行该请求。"
        : "请求失败，请稍后重试。",
    decision: null,
    analytics: null,
    lookup: null,
    source: noDataSource(),
    diagnostics: makeDiagnostics(
      endpoint,
      status,
      startedAt,
      executionStatus === "permission_denied" ? "permission_denied" : "request_failed",
    ),
    raw_response: {
      error: error instanceof Error ? error.message : String(error),
    },
  };
}

function workspaceClarificationPayload(routing: WorkspaceRouteResponse): BusinessMessagePayload {
  return withWorkspaceRoute(
    {
      kind: "text",
      capability: "clarify",
      status: "success",
      text: "我暂时不能可靠判断该问题应查询经营数据还是企业知识。请选择“经营数据”或“企业知识”后重试。",
      decision: null,
      analytics: null,
      lookup: null,
      source: noDataSource(),
      diagnostics: {
        request_id: routing.trace_id,
        endpoint: ROUTING_ENDPOINT,
        http_status: 200,
        latency_ms: 0,
        error_code: "workspace_route_clarify",
      },
      raw_response: routing,
    },
    routing,
  );
}

function withWorkspaceRoute(
  payload: BusinessMessagePayload,
  routing: WorkspaceRouteResponse,
): BusinessMessagePayload {
  payload.workspace_route = routing.decision.route;
  payload.workspace_trace_id = routing.trace_id;
  return payload;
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

function analyticsSource(
  response: BusinessAnalyticsResponse,
  dataAsOf: string | null,
): BusinessSourceMetadata {
  return {
    source_profile: response.source.source_profile,
    source_name: response.source.source_name,
    freshness: dataAsOf ? `截至 ${dataAsOf}` : "尚无可展示数据",
    data_as_of: dataAsOf,
    limitations: response.source.limitations,
    production_binding_enabled: response.source.production_binding_enabled,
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
  requestedMode: ResourceScopeMode,
): BusinessSourceMetadata {
  const names = selection?.selected_resources.map((resource) => resource.name) ?? [];
  const failedCount = selection?.failed_resource_ids.length ?? 0;
  const modeName: Record<ResourceScopeMode, string> = {
    auto: "自动选择授权资源",
    scoped: "指定业务范围",
    all_authorized: "全部授权资源",
  };
  return {
    source_profile: "unknown",
    source_name: names.length ? names.join("、") : modeName[requestedMode],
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

function normalizeResourceScope(request: BusinessTurnRequest): {
  mode: ResourceScopeMode;
  ids: string[];
  legacyKbId: string | null;
} {
  const ids = [
    ...new Set(
      (request.resourceIds?.length ? request.resourceIds : [request.kbId ?? ""])
        .map((value) => value.trim())
        .filter(Boolean),
    ),
  ].slice(0, 10);
  const mode = request.resourceScopeMode ?? (ids.length ? "scoped" : "auto");
  const scopedIds = mode === "scoped" ? ids : [];
  return {
    mode,
    ids: scopedIds,
    legacyKbId: mode === "scoped" && scopedIds.length === 1 ? scopedIds[0] : null,
  };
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

function firstErrorCode(warnings: string[]): string | null {
  return warnings[0] ?? null;
}

function elapsed(startedAt: number): number {
  return Math.max(0, Math.round(performance.now() - startedAt));
}
