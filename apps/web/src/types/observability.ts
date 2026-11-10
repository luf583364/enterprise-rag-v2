import type { QueryActorIdentityV1 } from "@shared/observability";

export type JsonPrimitive = string | number | boolean | null;
export type JsonValue = JsonPrimitive | JsonValue[] | { [key: string]: JsonValue };

export interface QueryLogRecord extends Partial<QueryActorIdentityV1> {
  request_id: string;
  session_id?: string | null;
  record_source?: "runtime" | "session_history";
  ts: string;
  route: string;
  query_type: string;
  kb_id: string | null;
  db_query_id: string | null;
  // P6 reproducibility spine (apps/api app/domain/observability/models.py):
  // the pipeline release the request ran under. Optional: mocks and pre-P6
  // records don't carry it.
  release_id?: string | null;
  standalone_query?: string;
  latency_ms: number;
  table_fact_hits: number;
  vector_hits: number;
  rerank_hits: number;
  retrieved_count?: number;
  context_selected_count?: number;
  context_rollout_mode?: string;
  context_selected_assembly?: string;
  context_rollout_bucket?: number;
  context_quality_gate_id?: string;
  context_quality_gate_passed?: boolean;
  context_rollout_fallback?: boolean;
  context_rollout_reason_codes?: string[];
  context_query_allocated_tokens?: number;
  context_query_used_tokens?: number;
  context_memory_allocated_tokens?: number;
  context_memory_used_tokens?: number;
  context_memory_dropped_blocks?: number;
  context_memory_drop_reason_codes?: string[];
  context_evidence_allocated_tokens?: number;
  context_evidence_used_tokens?: number;
  context_evidence_dropped_blocks?: number;
  context_evidence_drop_reason_codes?: string[];
  context_output_allocated_tokens?: number;
  context_output_used_tokens?: number;
  refused: boolean;
  reason_codes: string[];
  disposition?: "proceed" | "clarify" | "reject";
  terminal_stage?: "routing" | "authorization" | "execution" | "evidence" | "analysis" | "delivery";
  authorization_outcome?: "full" | "partial" | "denied" | "unavailable";
  execution_invoked?: boolean;
  retrieval_invoked?: boolean;
  answer_preview: string;
  schema_version: number;
}

export interface QueryActor extends QueryActorIdentityV1 {
  actor_id: string;
}

export interface AuditRecord {
  request_id: string;
  ts: string;
  db_slot: string;
  query_id: string;
  release_id?: string | null; // P6: see QueryLogRecord.release_id
  query_type: string;
  slot_keys: string[];
  row_count: number;
  outcome: "ok" | "denied" | "error";
  reason: string;
  latency_ms: number;
  schema_version: number;
}

export type BadCaseStatus = "pending" | "promoted" | "rejected";

export interface BadCaseRecord {
  case_id: string;
  status: BadCaseStatus;
  query: string;
  label: string;
  metadata: Record<string, JsonValue>;
  created_at: string;
  promoted_at: string | null;
  schema_version: number;
}

export interface DonutItem {
  label: string;
  value: number;
  color: string;
}

export interface OverviewMetric {
  label: string;
  value: string;
  sub: string;
  tone: "neutral" | "success" | "warning" | "danger" | "info";
}

export type ConsoleSection =
  | "overview"
  | "queries"
  | "audit"
  | "badcases"
  | "track-b"
  | "releases"
  | "experiments"
  | "datasets"
  | "query-catalog"
  | "policy"
  | "data-sources"
  | "index-tree";

export interface ConsoleStub {
  id: ConsoleSection;
  title: string;
  phase: string;
  description: string;
  backendReady: boolean;
}
