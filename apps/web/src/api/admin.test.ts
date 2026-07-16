import { afterEach, describe, expect, it, vi } from "vitest";

import { adminApi } from "./admin";

describe("admin api", () => {
  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it("sends enable state through the existing file lifecycle endpoint", async () => {
    const fetchMock = vi.fn(async () => new Response(JSON.stringify({ ok: true, detail: "", fields: {} })));
    vi.stubGlobal("fetch", fetchMock);

    await adminApi.setEnabled("secret-key", "file-1", false);

    expect(fetchMock).toHaveBeenCalledWith("/api/admin/files/file-1/enable?enabled=false", {
      method: "POST",
      credentials: "include",
      headers: { "X-API-Key": "secret-key", "Content-Type": "application/json" },
      body: undefined,
    });
  });
});
