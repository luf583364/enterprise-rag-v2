export type KnowledgeBasePublishStatus = "no_content" | "profile_required" | "ready" | "up_to_date";

export type KnowledgeBaseChangeJobStatus =
  | "queued"
  | "running"
  | "succeeded"
  | "failed"
  | "cancelled";

export type KnowledgeBaseChangeType =
  | "add_document"
  | "replace_document"
  | "rename_document"
  | "set_document_enabled"
  | "delete_document"
  | "restore_document";

export interface KnowledgeBaseChangeJobError {
  code: string;
  message_key: string;
  retryable: boolean;
}

export interface KnowledgeBaseChangeJob {
  schema_version: "knowledge-base-change-job-response.v1";
  change_job_id: string;
  kb_id: string;
  target_document_id: string;
  status: KnowledgeBaseChangeJobStatus;
  change_type: KnowledgeBaseChangeType;
  attempt_count: number;
  max_attempts: number;
  base_content_version_id: string | null;
  result_content_version_id: string | null;
  created_at: string;
  updated_at: string;
  started_at: string | null;
  completed_at: string | null;
  error: KnowledgeBaseChangeJobError | null;
}

export interface KnowledgeBasePublishReadiness {
  schema_version: "knowledge-base-publish-readiness.v1";
  kb_id: string;
  status: KnowledgeBasePublishStatus;
  expected_active_release_id: string | null;
  expected_row_version: number;
  candidate_content_version_id: string | null;
  candidate_content_manifest_hash: string | null;
  candidate_document_count: number;
  active_document_count: number;
  profile_required: boolean;
  business_date_review_enabled: boolean;
  document_topic_suggestion_enabled?: boolean;
  document_topic_confirmation_enabled?: boolean;
  document_topic_review_enabled: boolean;
}

export interface KnowledgeBaseProfileSuggestion {
  schema_version: "knowledge-base-profile-suggestion.v1";
  kb_id: string;
  content_version_id: string;
  content_manifest_hash: string;
  name: string;
  description: string;
  routing_terms: string[];
  business_domains: string[];
  entity_types: string[];
  generation_method: "model" | "deterministic_fallback";
  confidence: "high" | "medium" | "low";
  document_count: number;
  analyzed_document_count: number;
  evidence_documents: string[];
  warnings: string[];
  outlier_documents: string[];
}

export interface KnowledgeBaseDocumentCatalogItem {
  schema_version: "knowledge-base-document-catalog-item.v1";
  document_id: string;
  revision_id: string;
  revision_number: number;
  display_name: string;
  media_type: string;
  byte_size: number;
  content_hash: string;
  enabled: boolean;
  status: "active" | "pending_activation";
  chunk_count: number | null;
  created_at: string;
  reviewed_effective_date?: string | null;
  reviewed_validity_term?: DocumentValidityTerm | null;
}

export interface KnowledgeBaseDocumentCatalog {
  schema_version: "knowledge-base-document-catalog.v1";
  kb_id: string;
  content_version_id: string | null;
  active_release_id: string | null;
  document_count: number;
  chunk_count: number | null;
  documents: KnowledgeBaseDocumentCatalogItem[];
  /** Same-KB content matches for operator review; never an automatic deletion or publication rule. */
  duplicate_content_groups?: string[][];
}

export interface KnowledgeBaseLegacyImportPreview {
  schema_version: "knowledge-base-legacy-import-preview.v1";
  kb_id: string;
  status: "ready" | "not_found" | "already_imported" | "blocked";
  document_count: number;
  total_bytes: number;
  plan_hash: string | null;
}

export interface KnowledgeBaseLegacyImportResult {
  schema_version: "knowledge-base-legacy-import-result.v1";
  kb_id: string;
  content_version_id: string;
  document_count: number;
  plan_hash: string;
  status: "ready";
}

export interface KnowledgeBaseFirstReleaseProfile {
  name: string;
  description: string;
  routing_terms: string[];
  business_domains: string[];
  entity_types: string[];
  human_confirmed: true;
}

export type DocumentValidityTerm = "one_year" | "two_years" | "permanent";

export interface KnowledgeBaseDocumentTopicSuggestions {
  content_version_id: string;
  content_manifest_hash: string;
  document_topics: NonNullable<PublishKnowledgeBaseRequest["document_topics"]>;
  unapproved_document_ids?: string[];
  disclosure?: {
    document_id: string;
    revision_id: string;
    model: string;
    recipient: string;
    full_text: string;
    confirmation_id: string;
  } | null;
  next_offset: number | null;
}

export interface PublishKnowledgeBaseRequest {
  expected_active_release_id: string | null;
  expected_row_version: number;
  expected_content_version_id: string;
  expected_content_manifest_hash: string;
  model_access_snapshot_id: string;
  network_mode: "intranet" | "connected";
  reason: string;
  first_release_profile?: KnowledgeBaseFirstReleaseProfile;
  document_title?: {
    document_id: string;
    revision_id: string;
    content_hash: string;
    alias: string;
  };
  business_dates?: Array<{
    document_id: string;
    revision_id: string;
    content_hash: string;
    effective_date: string;
    validity_term?: DocumentValidityTerm;
  }>;
  document_topics?: Array<{
    document_id: string;
    revision_id: string;
    content_hash: string;
    topics: string[];
  }>;
}

export interface KnowledgeBasePublishResult {
  schema_version: "knowledge-base-publish-result.v1";
  kb_id: string;
  document_count: number;
  profile_version_id: string;
  profile_index_version_id: string;
  release: {
    release_id: string;
    release_number: number;
    status: "building" | "ready" | "failed";
  };
  activation_event: {
    activation_event_id: string;
    previous_release_id: string | null;
    release_id: string;
    resulting_row_version: number;
  };
}
