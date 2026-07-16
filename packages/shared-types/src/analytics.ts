// Canonical frontend mirror of the Batch 3 descriptive analytics contract.
// Decimal-backed metric, quantity, ratio and table values stay as strings.

export type AnalysisType =
  | "total"
  | "trend"
  | "ranking"
  | "distribution"
  | "contribution"
  | "listing";

export type ComparisonType =
  | "none"
  | "previous_period"
  | "yoy"
  | "mom"
  | "explicit_period";
export type AnalyticsTimeGranularity =
  | "day"
  | "week"
  | "month"
  | "quarter"
  | "year";
export type NarrativeMode = "template" | "template_llm" | "pure_llm";
export type ChartType = "line" | "bar" | "pie" | "table";
export type AnalyticsPresentationTemplate =
  | "summary"
  | "trend"
  | "comparison"
  | "ranking"
  | "distribution"
  | "listing"
  | "empty";
export type AnalyticsPrimaryChart =
  | "line"
  | "bar"
  | "pie"
  | "comparison_bar"
  | "none";
export type AnalyticsPresentationSection =
  | "context"
  | "kpis"
  | "primary_chart"
  | "summary"
  | "primary_table"
  | "actions";
export type AnalyticsSourceProfile = "smoke" | "validation_snapshot";

export interface AnalyticsSourceMetadata {
  source_profile: AnalyticsSourceProfile;
  source_name: string;
  production_binding_enabled: boolean;
  limitations: string[];
}

export interface AnalyticsTimeRange {
  period_type:
    | "day"
    | "week"
    | "month"
    | "quarter"
    | "half_year"
    | "year"
    | "custom";
  start: string;
  end: string;
  timezone: string;
}

export interface AnalyticsQueryPlan {
  plan_id: string;
  analysis_type: AnalysisType;
  metric_ids: string[];
  dimension_ids: string[];
  time_range: AnalyticsTimeRange;
  comparison: ComparisonType;
  comparison_time_range: AnalyticsTimeRange | null;
  granularity: AnalyticsTimeGranularity | null;
  top_n: number | null;
  filters: Record<string, string>;
  product_master_id?: string | null;
  source_product_ids?: string[];
  requested_by_role: string;
}

export interface AnalyticsRouterDecision {
  capability:
    | "business_lookup"
    | "descriptive_analytics"
    | "report_generation"
    | "general_chat"
    | "clarify";
  confidence: "rule" | "llm_fallback";
  plan: AnalyticsQueryPlan | null;
  reason: string;
}

export interface AnalyticsKpi {
  metric_id: string;
  value: string | null;
  missing_reason?: string;
  previous_value?: string | null;
  previous_missing_reason?: string;
  delta?: string | null;
  delta_pct?: string | null;
}

export interface ChartPayload {
  chart_type: ChartType;
  series: Array<Record<string, unknown>>;
}

export interface AnalysisTable {
  columns: string[];
  rows: unknown[][];
  title?: string;
  warnings?: string[];
}

export interface KnowledgeEnrichment {
  status: "available" | "unbound" | "no_evidence" | "degraded";
  product_master_id: string | null;
  kb_id: string | null;
  citations: import("./events").CitationItem[];
  disclaimer: string;
  message: string;
}

export interface AnalysisTraceStep {
  step_id: string;
  label: string;
  status: "completed" | "skipped" | "degraded";
  summary: string;
  evidence_count: number | null;
}

export interface AnalysisTrace {
  trust_level: "T0" | "T1";
  steps: AnalysisTraceStep[];
  limitations: string[];
}

export interface AnalyticsPresentationSpec {
  template: AnalyticsPresentationTemplate;
  title: string;
  summary: string;
  primary_chart: AnalyticsPrimaryChart;
  primary_metric_id: string | null;
  primary_chart_index: number | null;
  primary_table_index: number | null;
  show_kpis: boolean;
  detail_mode: "none" | "aggregate_table" | "pageable_rows";
  display_order: AnalyticsPresentationSection[];
  comparison_labels: string[];
}

export interface StructuredAnalysisResult {
  plan_id: string;
  generated_at: string;
  data_as_of: string;
  kpis: AnalyticsKpi[];
  charts: ChartPayload[];
  tables: AnalysisTable[];
  row_count: number;
  source_query_ids: string[];
  narrative_facts: Record<string, unknown>;
  presentation?: AnalyticsPresentationSpec | null;
  knowledge_enrichment?: KnowledgeEnrichment | null;
  analysis_trace?: AnalysisTrace | null;
}

export interface BusinessAnalyticsRequest {
  message: string;
  session_id?: string;
  narrative_mode?: NarrativeMode;
  routing_trace_id?: string | null;
}

export interface AnalysisDetailSummary {
  detail_id: string;
  plan_id: string;
  source_version: string;
  data_as_of: string;
  total_rows: number;
  columns: string[];
  page_size: number;
}

export interface AnalysisDetailPage extends AnalysisDetailSummary {
  offset: number;
  limit: number;
  rows: unknown[][];
}

export interface AnalyticsClarificationOption {
  option_id: string;
  label: string;
  message: string;
}

export interface AnalyticsCapabilitiesResponse {
  metric_ids: string[];
  dimension_ids: string[];
  time_expressions: string[];
  recommended_questions: string[];
  source: AnalyticsSourceMetadata;
}

export interface BusinessAnalyticsResponse {
  decision: AnalyticsRouterDecision;
  result: StructuredAnalysisResult | null;
  narrative: string;
  narrative_mode: NarrativeMode;
  fallback_used: boolean;
  warnings: string[];
  source: AnalyticsSourceMetadata;
  detail?: AnalysisDetailSummary | null;
  clarifications?: AnalyticsClarificationOption[];
  trace_id?: string | null;
}
