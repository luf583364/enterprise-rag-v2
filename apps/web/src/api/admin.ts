// Admin API client (P4-C). Every call carries the X-API-Key header; admin
// routes are gated by require_api_key on the server. Calls stay within the
// frozen P4-C admin contract.

import type {
  ActionResult,
  AdminFile,
  AdminKb,
  AdminSummary,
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
  const res = await fetch(url, { headers: headers(apiKey) });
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
    headers: { ...headers(apiKey), "Content-Type": "application/json" },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  if (!res.ok) {
    throw new Error(`${res.status} ${await res.text()}`);
  }
  return (await res.json()) as T;
}

async function downloadBlob(url: string, apiKey: string): Promise<Blob> {
  const res = await fetch(url, { headers: headers(apiKey) });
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
    headers: headers(apiKey),
    body: form,
  });
  if (!res.ok) {
    throw new Error(`${res.status} ${await res.text()}`);
  }
  return (await res.json()) as IngestionJob;
}

export const adminApi = {
  listKbs: (apiKey: string) => getJson<AdminKb[]>("/api/admin/kb", apiKey),
  createKb: (apiKey: string, kb: { kb_id: string; name: string }) =>
    send<AdminKb>("/api/admin/kb", "POST", apiKey, kb),
  deleteKb: (apiKey: string, kbId: string) =>
    send<ActionResult>(`/api/admin/kb/${kbId}`, "DELETE", apiKey),
  listFiles: (apiKey: string, kbId: string) =>
    getJson<AdminFile[]>(`/api/admin/kb/${kbId}/files`, apiKey),
  fileChunks: (apiKey: string, fileId: string) =>
    getJson<FileChunksResponse>(`/api/admin/files/${fileId}/chunks`, apiKey),
  summary: (apiKey: string) => getJson<AdminSummary>("/api/admin/summary", apiKey),
  vectorCollections: (apiKey: string) =>
    getJson<CollectionStat[]>("/api/admin/vector/collections", apiKey),
  clearVectors: (apiKey: string) => send<ActionResult>("/api/admin/vector/clear", "POST", apiKey),
  queryLogs: (apiKey: string) =>
    getJson<QueryLogRecord[]>("/api/observability/queries?limit=20", apiKey),
  auditLogs: (apiKey: string) =>
    getJson<AuditRecord[]>("/api/observability/audit?limit=20", apiKey),

  setEnabled: (apiKey: string, fileId: string, enabled: boolean) =>
    send<ActionResult>(`/api/admin/files/${fileId}/enable?enabled=${enabled}`, "POST", apiKey),
  deleteFile: (apiKey: string, fileId: string) =>
    send<ActionResult>(`/api/admin/files/${fileId}`, "DELETE", apiKey),
  reprocessFile: (apiKey: string, fileId: string) =>
    send<ActionResult>(`/api/admin/files/${fileId}/reprocess`, "POST", apiKey),
  downloadFile: (apiKey: string, fileId: string) =>
    downloadBlob(`/api/admin/files/${fileId}/download`, apiKey),
  uploadDocument: (apiKey: string, kbId: string, file: File, docCompany: string, asyncMode = true) =>
    uploadMultipart(`/api/knowledge-bases/${kbId}/documents`, apiKey, file, docCompany, asyncMode),

  // P1-1: async upload polling (documents.py — no API key required server-side,
  // but sending it is harmless and keeps one auth convention on the client).
  getJob: (apiKey: string, jobId: string) => getJson<IngestionJob>(`/api/documents/${jobId}`, apiKey),
  getJobLogs: (apiKey: string, jobId: string) =>
    getJson<{ ts: string; stage: string; message: string }[]>(`/api/documents/${jobId}/logs`, apiKey),
};
