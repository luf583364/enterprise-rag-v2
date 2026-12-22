/** Model Access v1. Read DTOs never contain credential values or references. */
export type ModelPurposeId =
  | "analysis_planning"
  | "answer" | "question_decompose" | "query_rewrite" | "conversation_title"
  | "query_understanding" | "workspace_intent" | "attachment_analysis"
  | "knowledge_analysis" | "knowledge_base_rerank" | "knowledge_base_profile"
  | "document_topics"
  | "document_rerank" | "embedding" | "ocr";
export type ModelKind = "chat" | "embedding" | "rerank" | "ocr";
export type ModelNetworkMode = "intranet" | "connected";
export type ModelCapabilityName = "streaming" | "vision" | "structured_output" | "tool_calls";
export type ModelValidationState = "draft" | "validation_failed" | "ready";

export interface ModelAccessRequestV1 { schema_version: "model-access.v1" }

/** Read-only startup configuration; never contains endpoints or credential values. */
export interface EnvironmentModelConfigurationV1 {
  schema_version: "environment-models.v1";
  enabled: boolean;
  runtime_mode: "compatibility" | "managed" | "test" | null;
  models: {
    provider_key: "glm" | "ollama";
    model_id: string;
    role: "primary" | "fallback";
    credential_configured: boolean;
  }[];
}

export interface ProviderDescriptorV1 {
  provider_key: string;
  display_name: string;
  logo_asset_id?: string | null;
  adapter_ids: string[];
  catalog_discovery: "unsupported" | "public" | "authenticated";
}

export interface DestinationSummaryV1 {
  destination_id: string;
  destination_revision: number;
  display_name: string;
  network_mode: ModelNetworkMode;
  base_url: string;
}

export interface ConnectionInputV1 {
  display_name: string;
  provider_key: string;
  adapter_id: string;
  service_kind: "model" | "search";
  base_url: string;
  destination_id: string;
  destination_revision: number;
  logo_asset_id?: string | null;
}

/** Write-only; never persist this union in browser storage or telemetry. */
export type CredentialInputV1 =
  | { action: "retain" }
  | { action: "replace"; value: string }
  | { action: "remove" };

export interface ConnectionDraftV1 extends ConnectionInputV1 {
  connection_id: string;
  revision: number;
  credential_configured: boolean;
  credential_source: "none" | "encrypted" | "env_compat";
  state: "draft" | "validation_failed" | "ready" | "disabled";
  updated_at: string;
}

export interface ModelCapabilitiesV1 {
  context_tokens?: number | null;
  max_output_tokens?: number | null;
  streaming?: boolean | null;
  vision?: boolean | null;
  structured_output?: boolean | null;
  tool_calls?: boolean | null;
  embedding_dimensions?: number | null;
  embedding_space_id?: string | null;
}

export interface MetadataProvenanceWriteV1 {
  source: "builtin" | "official" | "admin_confirmed";
  source_ref?: string | null;
}

export interface MetadataProvenanceV1 extends MetadataProvenanceWriteV1 {
  confirmed_by?: string | null;
  confirmed_at: string;
  catalog_version?: string | null;
}

export type ReasoningEffort = "none" | "low" | "high" | "max";
export const reasoningLabels: Record<ReasoningEffort, string> = { none: "关闭", low: "轻量 Low", high: "增强 High", max: "深度 Max" };

export interface ModelEntryWriteV1 {
  recorded_version?: string | null;
  reasoning_effort?: ReasoningEffort | null;
  model_entry_id?: string | null;
  model_id: string;
  display_name: string;
  model_kind: ModelKind;
  capabilities: ModelCapabilitiesV1;
  metadata_provenance: MetadataProvenanceWriteV1;
}

export interface ModelEntryV1 {
  recorded_version?: string | null;
  reasoning_effort?: ReasoningEffort | null;
  model_entry_id: string;
  revision: number;
  connection_id: string;
  model_id: string;
  display_name: string;
  model_kind: ModelKind;
  capabilities: ModelCapabilitiesV1;
  metadata_provenance: MetadataProvenanceV1;
  catalog_presence: "listed" | "missing" | "unknown" | "manual";
  validation_state: ModelValidationState;
}

export interface CatalogEntryV1 {
  reasoning_levels?: ReasoningEffort[];
  provider_key: string;
  model_id: string;
  display_name: string;
  source: "builtin" | "discovered" | "manual" | "official";
  model_version?: string | null;
  version_source?: "account" | "deepseek_official" | "reference" | null;
  reference_date?: string | null;
  documentation_unavailable?: boolean;
  previous_version?: string | null;
  previous_display_name?: string | null;
  metadata?: ModelCapabilitiesV1 | null;
  model_kind?: ModelKind | null;
  metadata_source_ref?: string | null;
  account_listed: boolean;
  last_seen_at?: string | null;
  needs_review: boolean;
}

export interface CatalogSnapshotV1 {
  catalog_version: string;
  entries: CatalogEntryV1[];
  updated_at?: string | null;
  refresh_state: "never" | "fresh" | "stale" | "failed" | "unsupported";
  last_success_at?: string | null;
  error_code?: string | null;
}

export interface PurposeBindingWriteV1 {
  purpose_id: ModelPurposeId;
  network_mode: ModelNetworkMode;
  model_entry_id: string;
  timeout_seconds: number;
  max_output_tokens?: number | null;
}

export interface PurposeBindingV1 extends PurposeBindingWriteV1 {
  model_revision: number;
  required_capabilities: ModelCapabilityName[];
}

export interface SearchServiceWriteV1 {
  connection_id: string;
  adapter_id: string;
  timeout_seconds?: number;
  max_results?: number;
  max_page_bytes?: number;
  max_total_bytes?: number;
  max_pages?: number;
}

export interface SearchServiceConfigV1 extends Required<SearchServiceWriteV1> {
  connection_revision: number;
}

export interface ConnectionWriteV1 {
  connection_id?: string | null;
  input: ConnectionInputV1;
  credential: CredentialInputV1;
  models: ModelEntryWriteV1[];
}

export interface ModelAccessDraftWriteV1 extends ModelAccessRequestV1 {
  expected_revision: number;
  connections: ConnectionWriteV1[];
  purpose_bindings: PurposeBindingWriteV1[];
  search_service?: SearchServiceWriteV1 | null;
}

export interface ModelAccessDraftV1 {
  draft_id: string;
  revision: number;
  base_release_id?: string | null;
  connections: ConnectionDraftV1[];
  models: ModelEntryV1[];
  purpose_bindings: PurposeBindingV1[];
  search_service?: SearchServiceConfigV1 | null;
  validation_state: ModelValidationState;
  updated_at: string;
}

export interface ModelAccessReleaseV1 {
  release_id: string;
  created_at: string;
  created_by: string;
  source_draft_revision: number;
  previous_release_id?: string | null;
  connections: ConnectionDraftV1[];
  models: ModelEntryV1[];
  purpose_bindings: PurposeBindingV1[];
  search_service?: SearchServiceConfigV1 | null;
  change_reason: string;
}

export interface ModelAccessStateV1 {
  active_release_id?: string | null;
  activation_revision: number;
  disabled_connection_ids: string[];
  last_activation_at?: string | null;
}

export type ConnectionOperationInputV1 =
  | { connection_id: string; connection_revision: number; connection_input?: never; credential?: CredentialInputV1 | null; credential_connection_id?: never }
  | { connection_id?: never; connection_revision?: never; connection_input: ConnectionInputV1; credential: Exclude<CredentialInputV1, { action: "retain" }>; credential_connection_id?: never }
  | { connection_id?: never; connection_revision?: never; connection_input: ConnectionInputV1; credential: { action: "retain" }; credential_connection_id: string };

export type ConnectionTestRequestV1 = ModelAccessRequestV1 & ConnectionOperationInputV1 & {
  model_id?: string | null;
  purpose_id?: ModelPurposeId | null;
};

export type CatalogRefreshRequestV1 = ModelAccessRequestV1 & ConnectionOperationInputV1 & {
  expected_catalog_version?: string | null;
};

export interface ConnectionTestResultV1 {
  test_id: string;
  status: "passed" | "failed";
  checked_at: string;
  expires_at: string;
  connection_fingerprint: string;
  model_id?: string | null;
  purpose_id?: ModelPurposeId | null;
  latency_ms?: number | null;
  error_code?: string | null;
}

export interface DraftValidationRequestV1 extends ModelAccessRequestV1 { expected_revision: number }
export interface DraftValidationIssueV1 { code: string; field_path: string }
export interface DraftValidationResultV1 {
  draft_revision: number;
  status: "ready" | "validation_failed";
  issues: DraftValidationIssueV1[];
}

export interface ReleaseRequestV1 extends ModelAccessRequestV1 {
  expected_draft_revision: number;
  expected_activation_revision: number;
  change_reason: string;
}

export interface RollbackRequestV1 extends ModelAccessRequestV1 {
  target_release_id: string;
  expected_activation_revision: number;
  change_reason: string;
}

export interface ConnectionStateRequestV1 extends ModelAccessRequestV1 {
  expected_activation_revision: number;
  reason: string;
}

export interface ReleaseActivationResultV1 {
  release: ModelAccessReleaseV1;
  state: ModelAccessStateV1;
}

export interface ReleasePageV1 { items: ModelAccessReleaseV1[]; next_cursor?: string | null }
