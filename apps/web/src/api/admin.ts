// Admin API client (P4-C). Browser requests use the HttpOnly session cookie.
// The optional header remains only for deployment-tool compatibility.

import type {
  ActionResult,
  AdminFile,
  AdminKb,
  AdminSummary,
  ArchivedFile,
  ArchivedKb,
  AuditRecord,
  CollectionStat,
  FileChunksResponse,
  IngestionJob,
  QueryLogRecord,
} from "@/types/admin";

function headers(apiKey: string): HeadersInit {
  return apiKey ? { "X-API-Key": apiKey } : {};
}

async function getJson<T>(url: string, apiKey: string): Promise<T> {
  const res = await fetch(url, { headers: headers(apiKey), credentials: "include" });
  if (!res.ok) {
    throw new Error(`${res.status} ${await res.text()}`);
  }
  return (await res.json()) as T;
}

async function send<T>(
  url: string,
  method: "POST" | "DELETE",
  apiKey: string,
  body?: unknown,
): Promise<T> {
  const res = await fetch(url, {
    method,
    credentials: "include",
    headers: { ...headers(apiKey), "Content-Type": "application/json" },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  if (!res.ok) {
    throw new Error(`${res.status} ${await res.text()}`);
  }
  return (await res.json()) as T;
}

async function downloadBlob(url: string, apiKey: string): Promise<Blob> {
  const res = await fetch(url, { headers: headers(apiKey), credentials: "include" });
  if (!res.ok) {
    throw new Error(`${res.status} ${await res.text()}`);
  }
  return await res.blob();
}

async function uploadMultipart(
  url: string,
  apiKey: string,
  file: File,
  docCompany: string,
  asyncMode: boolean,
): Promise<IngestionJob> {
  const form = new FormData();
  form.set("file", file);
  if (docCompany) {
    form.set("doc_company", docCompany);
  }
  if (asyncMode) {
    form.set("async_mode", "true");
  }
  const res = await fetch(url, {
    method: "POST",
    credentials: "include",
    headers: headers(apiKey),
    body: form,
  });
  if (!res.ok) {
    throw new Error(`${res.status} ${await res.text()}`);
  }
  return (await res.json()) as IngestionJob;
}

function fileOperationUrl(fileId: string, suffix: string, kbId?: string): string {
  const base = `/api/admin/files/${encodeURIComponent(fileId)}${suffix}`;
  return kbId ? `${base}?kb_id=${encodeURIComponent(kbId)}` : base;
}

export const adminApi = {
  listKbs: (apiKey: string) => getJson<AdminKb[]>("/api/admin/kb", apiKey),
  createKb: (apiKey: string, kb: { kb_id: string; name: string }) =>
    send<AdminKb>("/api/admin/kb", "POST", apiKey, kb),
  archiveKb: (apiKey: string, kbId: string) =>
    send<ActionResult>(`/api/admin/kb/${encodeURIComponent(kbId)}/archive`, "POST", apiKey),
  archivedKbs: (apiKey: string) => getJson<ArchivedKb[]>("/api/admin/kb/archived", apiKey),
  restoreKb: (apiKey: string, kb: ArchivedKb) =>
    send<ActionResult>(`/api/admin/kb/${encodeURIComponent(kb.kb_id)}/restore`, "POST", apiKey,
      { row_version: kb.row_version }),
  purgeKb: (apiKey: string, kb: ArchivedKb, confirmation: string) =>
    send<ActionResult>(`/api/admin/kb/${encodeURIComponent(kb.kb_id)}/purge`, "POST", apiKey,
      { row_version: kb.row_version, confirm_kb_id: confirmation }),
  archivedFiles: (apiKey: string, kbId: string, offset: number, limit = 50) =>
    getJson<ArchivedFile[]>(
      `/api/knowledge-bases/${encodeURIComponent(kbId)}/deleted-files?offset=${offset}&limit=${limit}`, apiKey,
    ),
  archiveFile: (apiKey: string, kbId: string, fileId: string) =>
    send<ActionResult>(
      `/api/admin/kb/${encodeURIComponent(kbId)}/files/${encodeURIComponent(fileId)}/archive`, "POST", apiKey,
    ),
  restoreFile: (apiKey: string, kbId: string, file: ArchivedFile) =>
    send<{ status: string; kb_id: string; target_document_id: string }>(
      `/api/knowledge-bases/${encodeURIComponent(kbId)}/files/${encodeURIComponent(file.document_id)}` +
      `/restore?source_content_version_id=${encodeURIComponent(file.source_content_version_id)}`, "POST", apiKey,
    ),
  purgeFile: (apiKey: string, kbId: string, file: ArchivedFile, name: string) =>
    send<ActionResult>(
      `/api/admin/kb/${encodeURIComponent(kbId)}/files/${encodeURIComponent(file.document_id)}/purge`,
      "POST", apiKey, { confirm_name: name, source_content_version_id: file.source_content_version_id },
    ),
  listFiles: (apiKey: string, kbId: string) =>
    getJson<AdminFile[]>(`/api/admin/kb/${kbId}/files`, apiKey),
  fileChunks: (apiKey: string, fileId: string, kbId?: string, candidateRevisionId?: string) => {
    const url = fileOperationUrl(fileId, "/chunks", kbId);
    const revision = candidateRevisionId
      ? `${kbId ? "&" : "?"}candidate_revision_id=${encodeURIComponent(candidateRevisionId)}`
      : "";
    return getJson<FileChunksResponse>(url + revision, apiKey);
  },
  summary: (apiKey: string) => getJson<AdminSummary>("/api/admin/summary", apiKey),
  vectorCollections: (apiKey: string) =>
    getJson<CollectionStat[]>("/api/admin/vector/collections", apiKey),
  clearVectors: (apiKey: string) => send<ActionResult>("/api/admin/vector/clear", "POST", apiKey),
  queryLogs: (apiKey: string) =>
    getJson<QueryLogRecord[]>("/api/observability/queries?limit=20", apiKey),
  auditLogs: (apiKey: string) =>
    getJson<AuditRecord[]>("/api/observability/audit?limit=20", apiKey),

  setEnabled: (apiKey: string, fileId: string, enabled: boolean, kbId?: string) =>
    send<ActionResult>(
      `/api/admin/files/${encodeURIComponent(fileId)}/enable?enabled=${enabled}${
        kbId ? `&kb_id=${encodeURIComponent(kbId)}` : ""
      }`,
      "POST",
      apiKey,
    ),
  deleteFile: (apiKey: string, fileId: string, kbId?: string) =>
    send<ActionResult>(fileOperationUrl(fileId, "", kbId), "DELETE", apiKey),
  reprocessFile: (apiKey: string, fileId: string, kbId?: string) =>
    send<ActionResult>(fileOperationUrl(fileId, "/reprocess", kbId), "POST", apiKey),
  downloadFile: (apiKey: string, fileId: string, kbId?: string) =>
    downloadBlob(fileOperationUrl(fileId, "/download", kbId), apiKey),
  uploadDocument: (apiKey: string, kbId: string, file: File, docCompany = "", asyncMode = true) =>
    uploadMultipart(`/api/knowledge-bases/${kbId}/documents`, apiKey, file, docCompany, asyncMode),

  // P1-1: async upload polling (documents.py is not admin-gated server-side).
  getJob: (apiKey: string, jobId: string) => getJson<IngestionJob>(`/api/documents/${jobId}`, apiKey),
  getJobLogs: (apiKey: string, jobId: string) =>
    getJson<{ ts: string; stage: string; message: string }[]>(`/api/documents/${jobId}/logs`, apiKey),
};
