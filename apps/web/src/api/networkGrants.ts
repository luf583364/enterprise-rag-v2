import { requestIdentityJson as request } from "./identity";
import type { EgressGrantCreateV1, EgressGrantStatusWriteV1, EgressGrantV1 } from "@shared/networkPolicy";
import type { EgressSourceChoicePageV1, EgressSourceVersionV1, EgressRecipientChoicesV1 } from "@shared/networkGrantSelection";

const base = "/api/admin/network-policy/egress-grants";
export interface EgressGrantPage { items: EgressGrantV1[]; next_cursor: string | null }

export const networkGrantsApi = {
  sources: (query: Record<string, string>, signal?: AbortSignal) =>
    request<EgressSourceChoicePageV1>(`${base}/sources?${new URLSearchParams(query)}`, { signal }),
  source: (sourceKind: "document" | "attachment", sourceId: string, signal?: AbortSignal) =>
    request<EgressSourceVersionV1>(`${base}/source?${new URLSearchParams({ source_kind: sourceKind, source_id: sourceId })}`, { signal }),
  recipients: (signal?: AbortSignal) => request<EgressRecipientChoicesV1>(`${base}/recipients`, { signal }),
  list: (sourceKind: "document" | "attachment", sourceId: string, cursor?: string, signal?: AbortSignal) =>
    request<EgressGrantPage>(`${base}?${new URLSearchParams({ source_kind: sourceKind, source_id: sourceId, limit: "100", ...(cursor ? { cursor } : {}) })}`, { signal }),
  create: (value: EgressGrantCreateV1, signal?: AbortSignal) =>
    request<EgressGrantV1>(base, { method: "POST", body: JSON.stringify(value), signal }),
  setStatus: (grantId: string, value: EgressGrantStatusWriteV1, signal?: AbortSignal) =>
    request<EgressGrantV1>(`${base}/${encodeURIComponent(grantId)}`, { method: "PATCH", body: JSON.stringify(value), signal }),
};
