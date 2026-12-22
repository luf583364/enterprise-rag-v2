import { afterEach, describe, expect, it, vi } from "vitest";

import { adminApi } from "./admin";

describe("admin api", () => {
  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it("pins file archive actions to the library and selected revision", async () => {
    const fetchMock = vi.fn<[string, RequestInit], Promise<Response>>(async () => new Response("{}"));
    vi.stubGlobal("fetch", fetchMock);
    const file = { document_id: "d 1", source_content_version_id: "v/2", display_name: "制度.pdf", deleted_at: "" };
    await adminApi.archiveFile("", "kb 1", file.document_id);
    await adminApi.archivedFiles("", "kb 1", 10, 11);
    await adminApi.restoreFile("", "kb 1", file);
    await adminApi.purgeFile("", "kb 1", file, file.display_name);
    expect(fetchMock.mock.calls.map(([url]) => url)).toEqual([
      "/api/admin/kb/kb%201/files/d%201/archive",
      "/api/knowledge-bases/kb%201/deleted-files?offset=10&limit=11",
      "/api/knowledge-bases/kb%201/files/d%201/restore?source_content_version_id=v%2F2",
      "/api/admin/kb/kb%201/files/d%201/purge",
    ]);
    expect(JSON.parse(String(fetchMock.mock.calls[3][1].body))).toEqual({
      confirm_name: "制度.pdf", source_content_version_id: "v/2",
    });
  });

  it("sends a KB-scoped enable state through the existing file lifecycle endpoint", async () => {
    const fetchMock = vi.fn(async () => new Response(JSON.stringify({ ok: true, detail: "", fields: {} })));
    vi.stubGlobal("fetch", fetchMock);

    await adminApi.setEnabled("secret-key", "file-1", false, "kb one");

    expect(fetchMock).toHaveBeenCalledWith("/api/admin/files/file-1/enable?enabled=false&kb_id=kb%20one", {
      method: "POST",
      credentials: "include",
      headers: { "X-API-Key": "secret-key", "Content-Type": "application/json" },
      body: undefined,
    });
  });

  it.each([undefined, "示例公司"])("uploads a single file asynchronously with optional legacy company %s", async (company) => {
    const fetchMock = vi.fn(async () => new Response(JSON.stringify({ job_id: "job-1" })));
    vi.stubGlobal("fetch", fetchMock);
    const file = new File(["hello"], "one.md", { type: "text/markdown" });

    await adminApi.uploadDocument("secret-key", "kb-1", file, company);

    expect(fetchMock).toHaveBeenCalledOnce();
    const [url, init] = fetchMock.mock.calls[0] as unknown as [string, RequestInit];
    expect(url).toBe("/api/knowledge-bases/kb-1/documents");
    expect(init.method).toBe("POST");
    expect(init.body).toBeInstanceOf(FormData);
    const form = init.body as FormData;
    expect(form.get("file")).toBe(file);
    expect(form.get("doc_company")).toBe(company ?? null);
    expect(form.get("async_mode")).toBe("true");
  });
});
