export interface KnowledgeBaseSummary {
  kb_id: string;
  name: string;
  owner_actor_id: string | null;
  owner_display_name: string | null;
  collection_name: string;
  created_at: string | null;
  updated_at: string | null;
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
