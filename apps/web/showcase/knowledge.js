import sample from "./trade-sample.json";
import seed from "virtual:showcase-seed";
export const kb = "demo-trade",
  at = sample.asOf + "T12:00:00Z";
const name = "贸易运营知识库（合成）",
  release = kb + "-v1";
const space = {
  kb_id: kb,
  name,
  owner_actor_id: "visitor",
  owner_display_name: "演示访客",
  created_at: at,
  updated_at: at,
};
const documents = sample.documents.map((d) => ({
  ...seed.catalog.documents[0],
  document_id: d.id,
  revision_id: d.id + "-v1",
  display_name: d.title + ".txt",
  media_type: "text/plain",
  byte_size: new TextEncoder().encode(d.paragraphs.join("\n\n")).length,
  chunk_count: d.paragraphs.length,
  created_at: at,
}));
const sources = sample.documents.flatMap((d) =>
  d.paragraphs.map((p, i) => ({
    citation_id: d.id + "-" + (i + 1),
    file_id: d.id,
    file_name: d.title + ".txt",
    source_type: "chunk",
    source_span: "第 " + (i + 1) + " 段",
    preview_text: p,
  })),
);
export function search(text) {
  const normalize = (s) => s.toLowerCase().replace(/[^\p{L}\p{N}]/gu, "");
  const q = normalize(text),
    tokens = [
      ...new Set(Array.from({ length: Math.max(0, q.length - 1) }, (_, i) => q.slice(i, i + 2))),
    ];
  const preset = sample.questions.find((row) => normalize(row.question) === q);
  return sources
    .map((item) => {
      const passage = normalize(item.preview_text);
      const score =
        tokens.filter((t) => passage.includes(t)).length +
        (preset && item.citation_id === preset.docId + "-" + (preset.paragraph + 1)
          ? tokens.length
          : 0);
      return { ...item, score };
    })
    .filter((x) => x.score > 0)
    .sort((a, b) => b.score - a.score)
    .slice(0, 5);
}
const index = {
  schema_version: "knowledge-retrieval-preview-index.v1",
  release_id: release,
  index_version: 1,
  embedding_model: null,
};
export function knowledge(path, method, input) {
  if (path === "/api/knowledge-bases/" + kb + "/retrieval-preview") {
    if (method === "GET") return index;
    if (method === "POST" && input.expected_release_id === release)
      return {
        index,
        schema_version: "knowledge-retrieval-preview-result.v1",
        method: "local_lexical",
        request_id: crypto.randomUUID(),
        hits: search(input.query),
      };
  }
  if (method !== "GET") return;
  if (path === "/api/admin/kb") return [{ ...space, file_count: documents.length }];
  if (path === "/api/knowledge-bases") return [{ ...space, collection_name: kb }];
  if (path === "/api/knowledge-bases/accessible")
    return {
      schema_version: "readable-knowledge-base-catalog.v1",
      authorization_revision: 1,
      evaluated_at: at,
      authorization_revalidate_at: null,
      catalog_visibility: "granted",
      unavailable_count: 0,
      knowledge_bases: [
        {
          ...space,
          description: "出口交接、物流签收、销售指标与外贸线索",
          business_domains: ["贸易运营"],
          entity_types: [],
          active_release_id: release,
          release_ready_at: at,
          published_document_count: documents.length,
          grant_sources: ["direct_user"],
        },
      ],
    };
  if (path === `/api/admin/knowledge-base-operations/kb/${kb}/documents`)
    return {
      ...seed.catalog,
      kb_id: kb,
      content_version_id: release,
      active_release_id: release,
      documents,
      document_count: documents.length,
      chunk_count: sources.length,
    };
  if (path === `/api/admin/knowledge-base-operations/kb/${kb}/publish-readiness`)
    return {
      ...seed.readiness,
      kb_id: kb,
      expected_active_release_id: release,
      candidate_content_version_id: release,
      candidate_document_count: documents.length,
      active_document_count: documents.length,
    };
  if (path === `/api/admin/kb/${kb}/files`)
    return documents.map((d) => ({
      file_id: d.document_id,
      kb_id: kb,
      filename: d.display_name,
      content_type: d.media_type,
      size_bytes: d.byte_size,
      status: "ready",
      enabled: true,
      error: null,
      chunk_count: d.chunk_count,
      stage: "current_release",
      progress: 100,
      created_at: at,
      uploaded_at: at,
      updated_at: at,
    }));
  if (path === "/api/admin/vector/collections") return [{ collection: kb, vector_count: 0 }];
  if (path === "/api/admin/knowledge-bases/runtime") {
    const base = seed.records[path],
      template = base.knowledgeBases[0];
    return {
      ...base,
      persistenceBackend: "浏览器合成快照",
      embeddingModel: "本地词项匹配",
      kpis: {
        totalKnowledgeBases: 1,
        healthyKnowledgeBases: 1,
        indexingKnowledgeBases: 0,
        attentionDocuments: 0,
      },
      knowledgeBases: [
        {
          ...template,
          kbId: kb,
          name,
          health: "healthy",
          healthNote: "合成语料已载入",
          fileCount: documents.length,
          readyFileCount: documents.length,
          attentionFileCount: 0,
          activeChunkCount: sources.length,
          storedChunkCount: sources.length,
          uniqueChunkCount: sources.length,
          documents: documents.map((d) => ({
            ...template.documents[0],
            fileId: d.document_id,
            jobId: d.revision_id,
            filename: d.display_name,
            contentType: d.media_type,
            status: "ready",
            stage: "current_release",
            progress: 100,
            enabled: true,
            error: null,
            dataState: "ready",
            retrievable: true,
            activeChunkCount: d.chunk_count,
            storedChunkCount: d.chunk_count,
            uniqueChunkCount: d.chunk_count,
          })),
        },
      ],
    };
  }
  const match = /^\/api\/admin\/files\/(KB-\d+)\/(chunks|download)$/.exec(path);
  const doc = match && sample.documents.find((d) => d.id === match[1]);
  if (doc) {
    if (match[2] === "download")
      return new Response(doc.paragraphs.join("\n\n"), {
        headers: { "Content-Type": "text/plain;charset=utf-8" },
      });
    return {
      file_id: doc.id,
      quality_stats: {},
      chunks: sources
        .filter((s) => s.file_id === doc.id)
        .map((s) => ({
          chunk_id: s.citation_id,
          text_preview: s.preview_text,
          source_span: s.source_span,
          chunk_type: "text",
          page: null,
        })),
    };
  }
}
