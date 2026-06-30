// P4-C KB-management wire types. Mirror app/schemas/admin.py (single source of
// truth: the backend DTO). Keep in sync if the contract changes (iron law #10).

export interface AdminKb {
  kb_id: string;
  name: string;
  file_count: number;
}

export interface AdminFile {
  file_id: string;
  kb_id: string;
  filename: string;
  content_type: string;
  status: string;
  enabled: boolean;
  error: string | null;
}

export interface AdminSummary {
  kb_count: number;
  file_count: number;
  collection_count: number;
}

export interface CollectionStat {
  collection: string;
  vector_count: number;
}

export interface AdminChunk {
  chunk_id: string;
  text_preview: string;
  chunk_type: string;
  page: number | null;
  source_span: string | null;
}

export interface FileChunksResponse {
  file_id: string;
  chunks: AdminChunk[];
  quality_stats: Record<string, number>;
}

export interface QueryLogRecord {
  request_id: string;
  ts: string;
  route: string;
  query_type: string;
  kb_id: string | null;
  db_query_id: string | null;
  latency_ms: number;
  table_fact_hits: number;
  vector_hits: number;
  rerank_hits: number;
  refused: boolean;
  reason_codes: string[];
  answer_preview: string;
  schema_version: number;
}

export interface AuditRecord {
  request_id: string;
  ts: string;
  db_slot: string;
  query_id: string;
  query_type: string;
  slot_keys: string[];
  row_count: number;
  outcome: "ok" | "denied" | "error";
  reason: string;
  latency_ms: number;
  schema_version: number;
}

export interface ActionResult {
  ok: boolean;
  detail: string;
  fields: Record<string, string>;
}
