import type { HubCatalog } from "@shared/dataServiceHub";
import { consoleFetchJson } from "./client";

function object(value: unknown): value is Record<string, any> { return value !== null && typeof value === "object" && !Array.isArray(value); }
const text = (value: unknown): value is string => typeof value === "string" && value.length > 0 && value.length <= 512;
const nullableText = (value: unknown) => value === null || text(value);
const strings = (value: unknown): value is string[] => Array.isArray(value) && value.length <= 1000 && value.every(text);
const nullableBoolean = (value: unknown) => value === null || typeof value === "boolean";
const resourceKeys = ["knowledge", "sales", "logistics", "foreign_trade"];
function issues(value: unknown): boolean {
  return value === undefined || Array.isArray(value) && value.length <= 1000 && value.every(item => object(item)
    && ["queries", "knowledge", "foreign_trade", "entity_registry", "unknown"].includes(item.authority)
    && ["disabled", "forbidden", "unavailable", "unknown"].includes(item.status)
    && ["CATALOG_DISABLED", "CATALOG_READ_FORBIDDEN", "CATALOG_DEPENDENCY_UNAVAILABLE", "CATALOG_VERSION_CHANGED",
      "CATALOG_METADATA_UNKNOWN", "CATALOG_LIMIT_EXCEEDED", "CATALOG_NOT_WIRED", "CATALOG_NOT_PREPARED", "CATALOG_AUDIT_UNAVAILABLE"].includes(item.reason_code));
}
function reference(value: unknown): boolean {
  return object(value) && ["query_rule", "knowledge_base", "kb_release", "entity_registry_release", "foreign_trade_snapshot"].includes(value.kind)
    && text(value.id) && nullableText(value.version) && (value.definition_hash === null || /^[a-f0-9]{64}$/.test(value.definition_hash));
}
function verification(value: unknown): boolean {
  return object(value) && ["not_verified", "verified", "failed"].includes(value.status)
    && nullableText(value.checked_at) && nullableText(value.basis_ref)
    && (value.subject_ref == null || reference(value.subject_ref))
    && (value.dependency_refs === undefined || (Array.isArray(value.dependency_refs) && value.dependency_refs.every(reference)))
    && (value.coverage_ref == null || text(value.coverage_ref)) && (value.valid_until == null || text(value.valid_until));
}
function resource(value: unknown): boolean {
  return object(value) && resourceKeys.includes(value.resource_key) && text(value.display_name)
    && ["knowledge_release", "read_only_database", "offline_snapshot"].includes(value.mode) && strings(value.source_ids)
    && ["ready", "incomplete", "disabled", "unknown"].includes(value.configuration)
    && ["published", "not_published", "unknown"].includes(value.publication) && Array.isArray(value.authority_refs)
    && value.authority_refs.every(reference) && nullableText(value.data_as_of) && verification(value.verification) && strings(value.limitations);
}
function service(value: unknown): boolean {
  return object(value) && resourceKeys.includes(value.resource_key) && text(value.display_name)
    && ["controlled_query", "knowledge_retrieval", "snapshot_read"].includes(value.kind) && reference(value.authority_ref)
    && nullableText(value.source_id) && nullableText(value.source_version) && nullableText(value.data_as_of)
    && [value.enabled, value.ready, value.source_ready].every(nullableBoolean)
    && (value.revision === null || Number.isSafeInteger(value.revision) && value.revision >= 0)
    && nullableText(value.metric_id) && strings(value.input_summary) && strings(value.output_summary)
    && verification(value.verification) && strings(value.limitations);
}
function mapping(value: unknown): boolean {
  return object(value) && resourceKeys.includes(value.resource_key) && reference(value.registry_release_ref)
    && value.registry_release_ref.kind === "entity_registry_release" && text(value.source_id)
    && Number.isSafeInteger(value.reviewed_binding_count) && value.reviewed_binding_count >= 0 && strings(value.metric_ids);
}
export async function fetchDataServiceCatalog(signal: AbortSignal): Promise<HubCatalog> {
  const result = await consoleFetchJson<HubCatalog>("/api/admin/data-services/catalog", { signal, cache: "no-store" }, { credentialMode: "session-only" });
  if (result?.schema_version !== "data-service-hub.catalog.v0.1" || result.consistency !== "per_authority"
    || ![result.resources, result.services, result.mappings].every(section => section && Array.isArray(section.items)
      && ["ready", "partial", "empty", "disabled", "forbidden", "unavailable", "unknown"].includes(section.status)
      && section.items.length <= 1000 && (["ready", "partial"].includes(section.status) || section.items.length === 0))
    || !issues(result.issues) || !text(result.request_id) || !text(result.generated_at) || !result.resources.items.every(resource)
    || !result.services.items.every(service) || !result.mappings.items.every(mapping)
    || [...result.services.items, ...result.mappings.items].some(item => !result.resources.items.some(source =>
      source.resource_key === item.resource_key && item.source_id !== null && source.source_ids.includes(item.source_id)))) {
    throw new Error("catalog_contract_mismatch");
  }
  return result;
}
