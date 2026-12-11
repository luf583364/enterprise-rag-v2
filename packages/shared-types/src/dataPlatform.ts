import type { AnswerViewModelV2 } from "./answer-view-model";

export type SalesDataRuleId =
  | "sales_order_count"
  | "sales_amount_total"
  | "sales_actual_payable_total";

export type LogisticsDataRuleId = "shipment_count" | "delivery_quantity_total";

export interface SalesDataQueryRequestV1 {
  schema_version: "sales-data-query.v1";
  rule_id: SalesDataRuleId;
  rule_version: "1";
  definition_hash: string;
  period_start: string;
  period_end_exclusive: string;
  granularity: "month";
}

export interface SalesDataQueryResponseV1 {
  schema_version: "sales-data-result.v1";
  request_id: string;
  trace_id: string;
  rule_id: SalesDataRuleId;
  rule_version: "1";
  definition_hash: string;
  period_start: string;
  period_end_exclusive: string;
  granularity: "month";
  source_id: string;
  answer_view: AnswerViewModelV2;
}

export interface LogisticsDataQueryRequestV1 extends Omit<SalesDataQueryRequestV1, "schema_version" | "rule_id"> {
  schema_version: "logistics-data-query.v1";
  rule_id: LogisticsDataRuleId;
}

export interface LogisticsDataQueryResponseV1 extends Omit<SalesDataQueryResponseV1, "schema_version" | "rule_id"> {
  schema_version: "logistics-data-result.v1";
  rule_id: LogisticsDataRuleId;
}

export type DataQueryRequestV1 = SalesDataQueryRequestV1 | LogisticsDataQueryRequestV1;
export type DataQueryResponseV1 = SalesDataQueryResponseV1 | LogisticsDataQueryResponseV1;

export type PeriodRuleId = "period_sales_volume" | "period_sales_orders" | "period_sales_amount"
  | "period_sales_payable" | "period_logistics_overview";
export type PeriodGrain = "day" | "week" | "month";

export interface PeriodDataQuery {
  schema_version: "period-data-query.v1";
  rule_id: PeriodRuleId;
  rule_version: "1";
  definition_hash: string;
  period_start: string;
  period_end_exclusive: string;
  granularity: PeriodGrain;
}

export interface PeriodDataResult extends Omit<PeriodDataQuery, "schema_version" | "rule_version"> {
  schema_version: "period-data-result.v1";
  source_id: string;
  request_id: string;
  trace_id: string;
  content_hash: string;
  receipt_id: string;
  data_version: string;
  data_as_of: string;
  verified_at: string;
  expires_at: string;
  snapshot_state: "created" | "updated" | "reused";
  title: string;
  summary: string[];
  columns: string[];
  rows: { label: string; cells: string[]; bar_percent: number | null }[];
}

export interface DataQueryRule {
  rule_id: string;
  source_id: string;
  source_version: string;
  data_as_of: string | null;
  display_name: string;
  metric_id: string;
  rule_version: "1";
  definition_hash: string;
  enabled: boolean;
  ready: boolean;
  source_ready: boolean;
  revision: number;
  can_execute: boolean;
  reason_code: string;
}

export interface DataQueryRuleGrant {
  grant_id: string;
  resource_type: "DATA_QUERY_RULE";
  resource_id: string;
  subject_type: "ORGANIZATION" | "DEPARTMENT" | "USER";
  subject_id: string;
  capability: "QUERY";
  status: "ACTIVE" | "INACTIVE" | "REVOKED";
  valid_from: string | null;
  valid_until: string | null;
  grant_reason: string | null;
  revision: number;
}

export interface DataQueryRuleStateInput {
  enabled: boolean;
  expected_revision: number;
  definition_hash: string;
  reason: string;
}

export interface DataQueryRuleGrantInput {
  subject_type: "DEPARTMENT" | "USER";
  subject_id: string;
  grant_reason: string;
  valid_until: string | null;
  expected_revision: number;
}

export interface SalesPublicationStatus {
  enabled: boolean;
  data_version: string | null;
  refreshed_at: string | null;
}
