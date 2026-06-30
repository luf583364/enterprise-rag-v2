// Admin API client (P4-C). Every call carries the X-API-Key header — admin
// routes are gated by require_api_key on the server. Read calls are wired;
// mutations are declared against the frozen contract and currently 501 server-side
// (Codex implements). UI shows the 501 detail rather than pretending success.

import type { ActionResult, AdminFile, AdminKb, AdminSummary } from "@/types/admin";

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

export const adminApi = {
  listKbs: (apiKey: string) => getJson<AdminKb[]>("/api/admin/kb", apiKey),
  createKb: (apiKey: string, kb: { kb_id: string; name: string }) =>
    send<AdminKb>("/api/admin/kb", "POST", apiKey, kb),
  listFiles: (apiKey: string, kbId: string) =>
    getJson<AdminFile[]>(`/api/admin/kb/${kbId}/files`, apiKey),
  summary: (apiKey: string) => getJson<AdminSummary>("/api/admin/summary", apiKey),

  // TODO(codex): wired to 501 stubs until P4-C backend lands.
  setEnabled: (apiKey: string, fileId: string, enabled: boolean) =>
    send<ActionResult>(`/api/admin/files/${fileId}/enable?enabled=${enabled}`, "POST", apiKey),
  deleteFile: (apiKey: string, fileId: string) =>
    send<ActionResult>(`/api/admin/files/${fileId}`, "DELETE", apiKey),
  reprocessFile: (apiKey: string, fileId: string) =>
    send<ActionResult>(`/api/admin/files/${fileId}/reprocess`, "POST", apiKey),
};
