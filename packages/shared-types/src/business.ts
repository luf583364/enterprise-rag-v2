import type {
  AnalyticsRouterDecision,
  AnalyticsSourceProfile,
  BusinessAnalyticsResponse,
  StructuredAnalysisResult,
} from "./analytics";
import type { WireCitation, TablePresentationMeta } from "./events";
import type { WorkspaceRoute } from "./workspace-routing";

export type BusinessCapability =
  | "business_lookup"
  | "descriptive_analytics"
  | "report_generation"
  | "general_chat"
  | "clarify";

export type BusinessExecutionStatus =
  | "idle"
  | "submitting"
  | "planning"
  | "querying"
  | "success"
  | "no_data"
  | "capability_not_ready"
  | "source_binding_not_ready"
  | "permission_denied"
  | "source_unavailable"
  | "failed";

export type BusinessMessageKind = "text" | "lookup" | "analytics";
export type BusinessSourceProfile =
  | AnalyticsSourceProfile
  | "production"
  | "unbound"
  | "unknown";

export interface BusinessRequestDiagnostics {
  request_id: string;
  endpoint: "/api/chat" | "/api/business/analytics" | "/api/workspace/route";
  http_status: number | null;
  latency_ms: number;
  error_code: string | null;
}

export interface BusinessSourceMetadata {
  source_profile: BusinessSourceProfile;
  source_name?: string;
  freshness: string;
  data_as_of: string | null;
  limitations: string[];
  production_binding_enabled: boolean;
}

export interface BusinessLookupResult {
  columns: string[];
  rows: unknown[][];
  table_name: string | null;
  presentation?: TablePresentationMeta | null;
}

export interface BusinessMessagePayload {
  kind: BusinessMessageKind;
  capability: BusinessCapability;
  status: BusinessExecutionStatus;
  text: string;
  decision: AnalyticsRouterDecision | null;
  analytics: BusinessAnalyticsResponse | null;
  lookup: BusinessLookupResult | null;
  source: BusinessSourceMetadata;
  diagnostics: BusinessRequestDiagnostics;
  raw_response: unknown;
  workspace_route?: WorkspaceRoute;
  workspace_trace_id?: string;
  citations?: WireCitation[];
}

export interface BusinessAnalysisContext {
  business_capability: BusinessCapability;
  analysis_type: string | null;
  metric_ids: string[];
  dimension_ids: string[];
  period_start: string | null;
  period_end: string | null;
  comparison: string | null;
  top_n: number | null;
  source_profile: BusinessSourceProfile;
  data_as_of: string | null;
  row_count: number | null;
  execution_status: BusinessExecutionStatus;
}

export function analysisContextFromPayload(
  payload: BusinessMessagePayload,
): BusinessAnalysisContext {
  const plan = payload.decision?.plan ?? null;
  const result: StructuredAnalysisResult | null = payload.analytics?.result ?? null;
  return {
    business_capability: payload.capability,
    analysis_type: plan?.analysis_type ?? null,
    metric_ids: plan?.metric_ids ?? [],
    dimension_ids: plan?.dimension_ids ?? [],
    period_start: plan?.time_range.start ?? null,
    period_end: plan?.time_range.end ?? null,
    comparison: plan?.comparison ?? null,
    top_n: plan?.top_n ?? null,
    source_profile: payload.source.source_profile,
    data_as_of: result?.data_as_of ?? payload.source.data_as_of,
    row_count: result?.row_count ?? payload.lookup?.rows.length ?? null,
    execution_status: payload.status,
  };
}
