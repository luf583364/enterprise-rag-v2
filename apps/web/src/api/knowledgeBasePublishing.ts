import type {
  KnowledgeBaseChangeJob,
  KnowledgeBaseDocumentCatalog,
  KnowledgeBaseLegacyImportPreview,
  KnowledgeBaseLegacyImportResult,
  KnowledgeBaseProfileSuggestion,
  KnowledgeBasePublishReadiness,
  KnowledgeBasePublishResult,
  PublishKnowledgeBaseRequest,
} from "@/types/knowledgeBasePublishing";

const PREFIX = "/api/admin/knowledge-base-operations";

function authHeaders(apiKey: string): HeadersInit {
  return apiKey ? { "X-API-Key": apiKey } : {};
}

async function parseJson<T>(response: Response): Promise<T> {
  if (!response.ok) {
    const body = await response.text();
    throw new Error(`${response.status} ${body}`);
  }
  return (await response.json()) as T;
}

export const knowledgeBasePublishingApi = {
  changeJobs: async (
    apiKey: string,
    kbId: string,
    limit = 100,
  ): Promise<KnowledgeBaseChangeJob[]> => {
    const boundedLimit = Math.max(1, Math.min(100, Math.trunc(limit) || 100));
    const response = await fetch(
      `${PREFIX}/jobs?kb_id=${encodeURIComponent(kbId)}&limit=${boundedLimit}`,
      {
        credentials: "include",
        headers: authHeaders(apiKey),
      },
    );
    return parseJson<KnowledgeBaseChangeJob[]>(response);
  },

  documents: async (apiKey: string, kbId: string): Promise<KnowledgeBaseDocumentCatalog> => {
    const response = await fetch(`${PREFIX}/kb/${encodeURIComponent(kbId)}/documents`, {
      credentials: "include",
      headers: authHeaders(apiKey),
    });
    return parseJson<KnowledgeBaseDocumentCatalog>(response);
  },

  readiness: async (apiKey: string, kbId: string): Promise<KnowledgeBasePublishReadiness> => {
    const response = await fetch(`${PREFIX}/kb/${encodeURIComponent(kbId)}/publish-readiness`, {
      credentials: "include",
      headers: authHeaders(apiKey),
    });
    return parseJson<KnowledgeBasePublishReadiness>(response);
  },

  profileSuggestion: async (
    apiKey: string,
    kbId: string,
  ): Promise<KnowledgeBaseProfileSuggestion> => {
    const response = await fetch(`${PREFIX}/kb/${encodeURIComponent(kbId)}/profile-suggestion`, {
      credentials: "include",
      headers: authHeaders(apiKey),
    });
    return parseJson<KnowledgeBaseProfileSuggestion>(response);
  },

  legacyImportPreview: async (
    apiKey: string,
    kbId: string,
  ): Promise<KnowledgeBaseLegacyImportPreview> => {
    const response = await fetch(`${PREFIX}/kb/${encodeURIComponent(kbId)}/legacy-import/preview`, {
      credentials: "include",
      headers: authHeaders(apiKey),
    });
    return parseJson<KnowledgeBaseLegacyImportPreview>(response);
  },

  importLegacyFiles: async (
    apiKey: string,
    kbId: string,
    expectedPlanHash: string,
  ): Promise<KnowledgeBaseLegacyImportResult> => {
    const response = await fetch(`${PREFIX}/kb/${encodeURIComponent(kbId)}/legacy-import`, {
      method: "POST",
      credentials: "include",
      headers: {
        "Content-Type": "application/json",
        ...authHeaders(apiKey),
      },
      body: JSON.stringify({ expected_plan_hash: expectedPlanHash }),
    });
    return parseJson<KnowledgeBaseLegacyImportResult>(response);
  },

  publish: async (
    apiKey: string,
    kbId: string,
    request: PublishKnowledgeBaseRequest,
  ): Promise<KnowledgeBasePublishResult> => {
    const response = await fetch(`${PREFIX}/kb/${encodeURIComponent(kbId)}/publish`, {
      method: "POST",
      credentials: "include",
      headers: {
        "Content-Type": "application/json",
        ...authHeaders(apiKey),
      },
      body: JSON.stringify(request),
    });
    return parseJson<KnowledgeBasePublishResult>(response);
  },
};
