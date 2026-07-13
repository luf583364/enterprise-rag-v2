// Canonical frontend mirror of the Batch 3 descriptive analytics contract.
// Decimal-backed metric, quantity, ratio and table values stay as strings.

export type AnalysisType =
  | "total"
  | "trend"
  | "ranking"
  | "distribution"
  | "contribution"
  | "listing";

export type ComparisonType = "none" | "previous_period" | "yoy" | "mom";
export type NarrativeMode = "template" | "template_llm" | "pure_llm";
export type ChartType = "line" | "bar" | "pie" | "table";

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
  top_n: number | null;
  filters: Record<string, string>;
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
  value: string;
  previous_value?: string;
  delta?: string;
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
}

export interface BusinessAnalyticsRequest {
  message: string;
  session_id?: string;
  narrative_mode?: NarrativeMode;
}

export interface BusinessAnalyticsResponse {
  decision: AnalyticsRouterDecision;
  result: StructuredAnalysisResult | null;
  narrative: string;
  narrative_mode: NarrativeMode;
  fallback_used: boolean;
  warnings: string[];
}
