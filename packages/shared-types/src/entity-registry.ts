/**
 * entity-registry.v1 shared administration contract.
 *
 * These objects intentionally expose only logical identifiers. Physical
 * database topology, SQL, credentials and arbitrary expressions are outside
 * this public boundary.
 */

export interface EntityAlias {
  value: string;
}

export interface EntitySourceBinding {
  source_id: string;
  logical_field_ref: string;
  match_value: string;
}

/** A server-reviewed logical field that may be selected for an entity binding. */
export interface EntityRegistryBindingOption {
  source_id: string;
  logical_field_ref: string;
  display_name: string;
}

/** An enabled runtime source; it may be visible without supporting field binding. */
export interface EntityRegistryBindingSource {
  source_id: string;
  display_name: string;
  source_type: "knowledge" | "analytics";
  binding_enabled: boolean;
}

export interface EntityDraft {
  entity_id: string;
  revision: number;
  canonical_name: string;
  entity_type: string;
  aliases: EntityAlias[];
  source_bindings: EntitySourceBinding[];
  enabled: boolean;
  created_at: string;
  updated_at: string;
}

export interface EntityRegistryValidationIssue {
  code: string;
  path: string;
  message: string;
}

export interface EntityRegistryValidationResult {
  valid: boolean;
  blocking_issues: EntityRegistryValidationIssue[];
  warnings: EntityRegistryValidationIssue[];
}

export interface EntityRegistryRelease {
  release_id: string;
  release_version: number;
  content_sha256: string;
  entity_content_version: string;
  entities: EntityDraft[];
  associations?: import("./associations").AssociationDraft[];
  published_at: string;
  published_by: string;
  change_summary: string;
}

export interface EntityRegistryRuntimeState {
  active_release_id: string | null;
  active_release_version: number | null;
  entity_content_version: string | null;
  updated_at: string;
}

export interface CreateEntityRequest {
  entity_id: string;
  canonical_name: string;
  entity_type: string;
  aliases: EntityAlias[];
  source_bindings: EntitySourceBinding[];
  enabled: boolean;
}

export interface UpdateEntityRequest {
  revision: number;
  canonical_name: string;
  entity_type: string;
  aliases: EntityAlias[];
  source_bindings: EntitySourceBinding[];
  enabled: boolean;
}

export interface PublishEntityRegistryRequest {
  idempotency_key: string;
  expected_draft_revisions: Record<string, number>;
  expected_active_release_id: string | null;
  expected_association_revisions?: Record<string, number>;
}

export interface ActivateEntityRegistryReleaseRequest {
  expected_active_release_id: string | null;
  reason: string;
}

export interface EntityRegistryPublicationPreview {
  validation: EntityRegistryValidationResult;
  active_release_id: string | null;
  active_release_version: number | null;
  added_entity_ids: string[];
  changed_entity_ids: string[];
  removed_entity_ids: string[];
  changed_association_ids?: string[];
  association_revisions?: Record<string, number>;
}

export interface EntityRegistryOverview {
  runtime_state: EntityRegistryRuntimeState | null;
  preview: EntityRegistryPublicationPreview;
}

export interface PublishEntityRegistryResponse {
  release: EntityRegistryRelease;
  runtime_state: EntityRegistryRuntimeState;
  idempotent_replay: boolean;
}
