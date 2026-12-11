import { afterEach, describe, expect, it, vi } from "vitest";

import { adminApi } from "./admin";

describe("admin api", () => {
  afterEach(() => {
    vi.unstubAllGlobals();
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
