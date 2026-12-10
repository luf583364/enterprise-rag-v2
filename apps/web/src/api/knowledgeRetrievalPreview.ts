import type { CitationItem } from "@/types/events";

export interface RetrievalPreviewIndex {
  schema_version: "knowledge-retrieval-preview-index.v1";
  release_id: string;
  index_version: number;
  embedding_model: string | null;
  comparison?: { ref: string; service_host: string } | null;
}

interface RetrievalPreviewResponse {
  request_id: string;
  index: RetrievalPreviewIndex;
}

export interface RetrievalPreviewHit extends CitationItem {
  focus_text?: string | null;
}

interface LexicalPreviewResult extends RetrievalPreviewResponse {
  schema_version: "knowledge-retrieval-preview-result.v1";
  method: "local_lexical";
  hits: RetrievalPreviewHit[];
}

export interface ComparedPreviewHit extends RetrievalPreviewHit {
  lexical_rank: number | null;
  vector_rank: number | null;
  lexical_score: number | null;
  vector_score: number | null;
}

interface HybridPreviewResult extends RetrievalPreviewResponse {
  schema_version: "knowledge-retrieval-preview-result.v2";
  method: "hybrid";
  hits: ComparedPreviewHit[];
  lexical_hits: RetrievalPreviewHit[];
  rerank_status?: "unavailable" | "applied" | "failed";
}

export type RetrievalPreviewResult = LexicalPreviewResult | HybridPreviewResult;

export class RetrievalPreviewError extends Error {
  constructor(readonly status: number, readonly code: string) {
    super(code);
  }
}

async function request<T>(kbId: string, options: RequestInit): Promise<T> {
  const response = await fetch(`/api/knowledge-bases/${encodeURIComponent(kbId)}/retrieval-preview`, {
    credentials: "include",
    cache: "no-store",
    ...options,
  });
  const payload = await response.json().catch(() => null);
  if (!response.ok) {
    const detail = payload?.detail;
    const code = typeof detail === "string" ? detail : detail?.code;
    throw new RetrievalPreviewError(response.status, typeof code === "string" ? code : "");
  }
  return payload as T;
}

export const knowledgeRetrievalPreviewApi = {
  index: (kbId: string, signal: AbortSignal) =>
    request<RetrievalPreviewIndex>(kbId, { signal }),
  search: (kbId: string, query: string, releaseId: string, signal: AbortSignal, comparisonRef?: string) =>
    request<RetrievalPreviewResult>(kbId, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ query, expected_release_id: releaseId, comparison_ref: comparisonRef }),
      signal,
    }),
};
