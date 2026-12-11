import { requestIdentityJson as request } from "@/api/identity";
import type {
  DataQueryRule, DataQueryRuleGrant, DataQueryRuleGrantInput,
  DataQueryRequestV1, DataQueryResponseV1, PeriodDataQuery, PeriodDataResult, SalesPublicationStatus,
} from "@shared/dataPlatform";
export type { DataQueryRule, DataQueryRuleGrant, DataQueryRuleGrantInput } from "@shared/dataPlatform";

const adminPath = "/api/admin/data-query-rules";
const rulePath = (rule: string) => `${adminPath}/${encodeURIComponent(rule)}`;
export const dataPlatformApi = {
  salesPublication: (signal?: AbortSignal) => request<SalesPublicationStatus>("/api/admin/sales/publication", { signal }),
  refreshSalesPublication: (signal?: AbortSignal) => request<SalesPublicationStatus>("/api/admin/sales/publication/refresh", { method: "POST", signal }),
  rules: (signal?: AbortSignal) => request<DataQueryRule[]>("/api/data/query-rules", { signal }),
  query: (input: DataQueryRequestV1, signal?: AbortSignal) => request<DataQueryResponseV1>(
    input.schema_version === "logistics-data-query.v1" ? "/api/data/logistics/query" : "/api/data/sales/query",
    { method: "POST", body: JSON.stringify(input), signal },
  ),
  period: (input: PeriodDataQuery, signal?: AbortSignal) => request<PeriodDataResult>(
    "/api/data/period/query", { method: "POST", body: JSON.stringify(input), signal },
  ),
  adminRules: (signal?: AbortSignal) => request<DataQueryRule[]>(adminPath, { signal }),
  setEnabled: (rule: DataQueryRule, enabled: boolean, reason: string, signal?: AbortSignal) => request<DataQueryRule>(
    rulePath(rule.rule_id), { method: "PATCH", signal, body: JSON.stringify({
      enabled, expected_revision: rule.revision, definition_hash: rule.definition_hash, reason,
    }) },
  ),
  grants: (rule: string, signal?: AbortSignal) => request<DataQueryRuleGrant[]>(`${rulePath(rule)}/grants`, { signal }),
  grant: (rule: string, input: DataQueryRuleGrantInput, signal?: AbortSignal) => request<DataQueryRuleGrant>(
    `${rulePath(rule)}/grants`, { method: "POST", signal, body: JSON.stringify(input) },
  ),
  revoke: (rule: string, grant: DataQueryRuleGrant, signal?: AbortSignal) => request<DataQueryRuleGrant>(
    `${rulePath(rule)}/grants/${encodeURIComponent(grant.grant_id)}`, {
      method: "PATCH", signal, body: JSON.stringify({ status: "REVOKED", expected_revision: grant.revision }),
    },
  ),
};
