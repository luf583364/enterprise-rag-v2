import type { AuthorityRef, HubCatalog } from "@shared/dataServiceHub";
import { consoleFetchJson } from "./client";

function object(value: unknown): value is Record<string, unknown> { return value !== null && typeof value === "object" && !Array.isArray(value); }
const oneOf = (value: unknown, allowed: readonly string[]) => typeof value === "string" && allowed.includes(value);
const text = (value: unknown): value is string => typeof value === "string" && value.length > 0 && value.length <= 512;
const nullableText = (value: unknown) => value === null || text(value);
const strings = (value: unknown): value is string[] => Array.isArray(value) && value.length <= 1000 && value.every(text);
const nullableBoolean = (value: unknown) => value === null || typeof value === "boolean";
const resourceKeys = ["knowledge", "sales", "logistics", "foreign_trade"];
function issues(value: unknown): boolean {
  return value === undefined || Array.isArray(value) && value.length <= 1000 && value.every(item => object(item)
    && oneOf(item.authority, ["queries", "knowledge", "foreign_trade", "entity_registry", "unknown"])
    && oneOf(item.status, ["disabled", "forbidden", "unavailable", "unknown"])
    && oneOf(item.reason_code, ["CATALOG_DISABLED", "CATALOG_READ_FORBIDDEN", "CATALOG_DEPENDENCY_UNAVAILABLE", "CATALOG_VERSION_CHANGED",
      "CATALOG_METADATA_UNKNOWN", "CATALOG_LIMIT_EXCEEDED", "CATALOG_NOT_WIRED", "CATALOG_NOT_PREPARED", "CATALOG_AUDIT_UNAVAILABLE"]));
}
function reference(value: unknown): value is AuthorityRef {
  return object(value) && oneOf(value.kind, ["query_rule", "knowledge_base", "kb_release", "entity_registry_release", "foreign_trade_snapshot"])
    && text(value.id) && nullableText(value.version)
    && (value.definition_hash === null || typeof value.definition_hash === "string" && /^[a-f0-9]{64}$/.test(value.definition_hash));
}
function verification(value: unknown): boolean {
  return object(value) && oneOf(value.status, ["not_verified", "verified", "failed"])
    && nullableText(value.checked_at) && nullableText(value.basis_ref)
    && (value.subject_ref == null || reference(value.subject_ref))
    && (value.dependency_refs === undefined || (Array.isArray(value.dependency_refs) && value.dependency_refs.every(reference)))
    && (value.coverage_ref == null || text(value.coverage_ref)) && (value.valid_until == null || text(value.valid_until));
}
function resource(value: unknown): boolean {
  return object(value) && oneOf(value.resource_key, resourceKeys) && text(value.display_name)
    && oneOf(value.mode, ["knowledge_release", "read_only_database", "offline_snapshot"]) && strings(value.source_ids)
    && oneOf(value.configuration, ["ready", "incomplete", "disabled", "unknown"])
    && oneOf(value.publication, ["published", "not_published", "unknown"]) && Array.isArray(value.authority_refs)
    && value.authority_refs.every(reference) && nullableText(value.data_as_of) && verification(value.verification) && strings(value.limitations);
}
function service(value: unknown): boolean {
  return object(value) && oneOf(value.resource_key, resourceKeys) && text(value.display_name)
    && oneOf(value.kind, ["controlled_query", "knowledge_retrieval", "snapshot_read"]) && reference(value.authority_ref)
    && nullableText(value.source_id) && nullableText(value.source_version) && nullableText(value.data_as_of)
    && [value.enabled, value.ready, value.source_ready].every(nullableBoolean)
    && (value.revision === null || typeof value.revision === "number" && Number.isSafeInteger(value.revision) && value.revision >= 0)
    && nullableText(value.metric_id) && strings(value.input_summary) && strings(value.output_summary)
    && verification(value.verification) && strings(value.limitations);
}
function mapping(value: unknown): boolean {
  return object(value) && oneOf(value.resource_key, resourceKeys) && reference(value.registry_release_ref)
    && value.registry_release_ref.kind === "entity_registry_release" && text(value.source_id)
    && typeof value.reviewed_binding_count === "number" && Number.isSafeInteger(value.reviewed_binding_count)
    && value.reviewed_binding_count >= 0 && strings(value.metric_ids);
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
