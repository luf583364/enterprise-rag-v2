// P4-C KB-management wire types. Mirror app/schemas/admin.py (single source of
// truth: the backend DTO). Keep in sync if the contract changes (iron law #10).

export type { AuditRecord, QueryLogRecord } from "@/types/observability";

export interface AdminKb {
  kb_id: string;
  name: string;
  owner_actor_id?: string | null;
  owner_display_name?: string | null;
  file_count: number;
  created_at?: string | null;
  updated_at?: string | null;
}

export interface ArchivedKb {
  kb_id: string;
  name: string;
  archived_at: string | null;
  row_version: number;
  purging: boolean;
}

export interface ArchivedFile {
  document_id: string;
  display_name: string;
  deleted_at: string;
  source_content_version_id: string;
  purging?: boolean;
}

export interface AdminFile {
  file_id: string;
  kb_id: string;
  filename: string;
  content_type: string;
  size_bytes?: number | null;
  status: string;
  enabled: boolean;
  error: string | null;
  chunk_count: number | null;
  source?: "legacy" | "release";
  content_hash?: string | null;
  revision_id?: string | null;
  // P1-1 async pipeline mirror (apps/api app/schemas/admin.py AdminFile).
  stage?: string | null;
  progress?: number;
  uploaded_at?: string | null;
  created_at?: string | null;
  updated_at?: string | null;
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

export interface ActionResult {
  ok: boolean;
  detail: string;
  fields: Record<string, string>;
}

export interface IngestionJob {
  job_id: string;
  kb_id: string;
  file_id: string;
  file_name: string;
  content_type: string;
  content_hash?: string | null;
  knowledge_metadata?: Record<string, unknown>;
  status: string;
  error: string | null;
  // P1-1 async pipeline mirror (apps/api app/domain/ingestion/models.py):
  // stage echoes the working status; progress walks 0→100. Both stay at
  // defaults on the synchronous path.
  stage?: string | null;
  progress?: number;
  created_at?: string | null;
  updated_at?: string | null;
}
