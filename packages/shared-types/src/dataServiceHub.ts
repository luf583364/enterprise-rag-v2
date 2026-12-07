/** Administrator metadata only. This contract cannot authorize or execute tools. */
export type ResourceKey = "knowledge" | "sales" | "logistics" | "foreign_trade";
export type SectionStatus = "ready" | "partial" | "empty" | "disabled" | "forbidden" | "unavailable" | "unknown";
export interface AuthorityRef {
  kind: "query_rule" | "knowledge_base" | "kb_release" | "entity_registry_release" | "foreign_trade_snapshot";
  id: string; version: string | null; definition_hash: string | null;
}
export interface Verification {
  status: "not_verified" | "verified" | "failed"; checked_at: string | null; basis_ref: string | null;
  // Additive optional fields agreed in the incremental plan; old v0.1 readers remain compatible.
  subject_ref?: AuthorityRef | null; dependency_refs?: AuthorityRef[]; coverage_ref?: string | null; valid_until?: string | null;
}
export interface Section<T> { status: SectionStatus; observed_at: string | null; reason_code: string | null; items: T[] }
export interface ResourceView {
  resource_key: ResourceKey; display_name: string; mode: "knowledge_release" | "read_only_database" | "offline_snapshot";
  source_ids: string[]; configuration: "ready" | "incomplete" | "disabled" | "unknown";
  publication: "published" | "not_published" | "unknown"; authority_refs: AuthorityRef[];
  data_as_of: string | null; verification: Verification; limitations: string[];
}
export interface ServiceView {
  resource_key: ResourceKey; display_name: string; kind: "controlled_query" | "knowledge_retrieval" | "snapshot_read";
  authority_ref: AuthorityRef; source_id: string | null; source_version: string | null; data_as_of: string | null;
  enabled: boolean | null; ready: boolean | null; source_ready: boolean | null; revision: number | null;
  metric_id: string | null; input_summary: string[]; output_summary: string[]; verification: Verification; limitations: string[];
}
export interface MappingView {
  resource_key: ResourceKey; registry_release_ref: AuthorityRef; source_id: string;
  reviewed_binding_count: number; metric_ids: string[];
}
export interface HubCatalog {
  schema_version: "data-service-hub.catalog.v0.1"; request_id: string; generated_at: string; consistency: "per_authority";
  resources: Section<ResourceView>; services: Section<ServiceView>; mappings: Section<MappingView>;
  issues?: CatalogReadIssue[];
}
export interface CatalogReadIssue {
  authority: "queries" | "knowledge" | "foreign_trade" | "entity_registry" | "unknown";
  status: "disabled" | "forbidden" | "unavailable" | "unknown";
  reason_code: "CATALOG_DISABLED" | "CATALOG_READ_FORBIDDEN" | "CATALOG_DEPENDENCY_UNAVAILABLE"
    | "CATALOG_VERSION_CHANGED" | "CATALOG_METADATA_UNKNOWN" | "CATALOG_LIMIT_EXCEEDED"
    | "CATALOG_NOT_WIRED" | "CATALOG_NOT_PREPARED" | "CATALOG_AUDIT_UNAVAILABLE";
}
