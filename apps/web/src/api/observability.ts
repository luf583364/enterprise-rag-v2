import type { AuditRecord, BadCaseRecord, BadCaseStatus, QueryLogRecord } from "@/types/observability";

function headers(apiKey: string): HeadersInit {
  return apiKey ? { "X-API-Key": apiKey } : {};
}

async function getJson<T>(url: string, apiKey: string): Promise<T> {
  const res = await fetch(url, { headers: headers(apiKey) });
  if (!res.ok) {
    throw new Error(`${res.status} ${await res.text()}`);
  }
  return (await res.json()) as T;
}

async function postJson<T>(url: string, apiKey: string): Promise<T> {
  const res = await fetch(url, { method: "POST", headers: headers(apiKey) });
  if (!res.ok) {
    throw new Error(`${res.status} ${await res.text()}`);
  }
  return (await res.json()) as T;
}

export const observabilityApi = {
  queries: (apiKey: string, limit = 200) =>
    getJson<QueryLogRecord[]>(`/api/observability/queries?limit=${limit}`, apiKey),
  audit: (apiKey: string, limit = 200) =>
    getJson<AuditRecord[]>(`/api/observability/audit?limit=${limit}`, apiKey),
  badcases: (apiKey: string, status?: BadCaseStatus) => {
    const query = status ? `?status=${status}` : "";
    return getJson<BadCaseRecord[]>(`/api/observability/badcases${query}`, apiKey);
  },
  promoteBadcase: (apiKey: string, caseId: string) =>
    postJson<BadCaseRecord>(`/api/observability/badcases/${caseId}/promote`, apiKey),
};
