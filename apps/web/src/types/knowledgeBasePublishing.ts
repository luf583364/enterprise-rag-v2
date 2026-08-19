export type KnowledgeBasePublishStatus = "no_content" | "profile_required" | "ready" | "up_to_date";

export interface KnowledgeBasePublishReadiness {
  schema_version: "knowledge-base-publish-readiness.v1";
  kb_id: string;
  status: KnowledgeBasePublishStatus;
  expected_active_release_id: string | null;
  expected_row_version: number;
  candidate_document_count: number;
  active_document_count: number;
  profile_required: boolean;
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
}

export interface KnowledgeBaseDocumentCatalog {
  schema_version: "knowledge-base-document-catalog.v1";
  kb_id: string;
  content_version_id: string | null;
  active_release_id: string | null;
  document_count: number;
  chunk_count: number | null;
  documents: KnowledgeBaseDocumentCatalogItem[];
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

export interface PublishKnowledgeBaseRequest {
  expected_active_release_id: string | null;
  expected_row_version: number;
  reason: string;
  first_release_profile?: KnowledgeBaseFirstReleaseProfile;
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
