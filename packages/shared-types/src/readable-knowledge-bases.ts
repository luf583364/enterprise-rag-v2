export type ReadableKnowledgeBaseGrantSource = "organization" | "department" | "direct_user";

export interface ReadableKnowledgeBaseV1 {
  kb_id: string;
  name: string;
  description: string;
  business_domains: string[];
  entity_types: string[];
  active_release_id: string;
  release_ready_at: string;
  published_document_count: number;
  grant_sources: ReadableKnowledgeBaseGrantSource[];
}

export interface ReadableKnowledgeBaseCatalogV1 {
  schema_version: "readable-knowledge-base-catalog.v1";
  authorization_revision: number;
  evaluated_at: string;
  authorization_revalidate_at: string | null;
  knowledge_bases: ReadableKnowledgeBaseV1[];
  unavailable_count: number;
}
