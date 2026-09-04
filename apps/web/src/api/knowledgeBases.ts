export interface KnowledgeBaseSummary {
  kb_id: string;
  name: string;
  owner_actor_id: string | null;
  owner_display_name: string | null;
  collection_name: string;
  created_at: string | null;
  updated_at: string | null;
}

export interface ReadableKnowledgeBase {
  kb_id: string;
  name: string;
  description: string;
  business_domains: string[];
  entity_types: string[];
  active_release_id: string;
  release_ready_at: string;
  published_document_count: number;
  grant_sources: Array<"organization" | "department" | "direct_user">;
}

export interface ReadableKnowledgeBaseCatalog {
  schema_version: "readable-knowledge-base-catalog.v1";
  authorization_revision: number;
  evaluated_at: string;
  authorization_revalidate_at: string | null;
  catalog_visibility: "granted" | "platform_manager";
  knowledge_bases: ReadableKnowledgeBase[];
  unavailable_count: number;
}

export async function listKnowledgeBases(): Promise<KnowledgeBaseSummary[]> {
  const response = await fetch("/api/knowledge-bases", {
    credentials: "include",
    headers: { Accept: "application/json" },
  });
  if (!response.ok) {
    throw new Error(`知识库列表加载失败（HTTP ${response.status}）`);
  }
  return (await response.json()) as KnowledgeBaseSummary[];
}

export async function listAccessibleKnowledgeBases(): Promise<ReadableKnowledgeBaseCatalog> {
  const response = await fetch("/api/knowledge-bases/accessible", {
    credentials: "include",
    headers: { Accept: "application/json" },
  });
  if (!response.ok) {
    throw new Error(`可访问知识库加载失败（HTTP ${response.status}）`);
  }
  return (await response.json()) as ReadableKnowledgeBaseCatalog;
}
