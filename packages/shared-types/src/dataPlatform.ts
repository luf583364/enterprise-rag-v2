import type { AnswerViewModelV2 } from "./answer-view-model";

export type SalesDataRuleId =
  | "sales_order_count"
  | "sales_amount_total"
  | "sales_actual_payable_total";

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
