import { createPinia, setActivePinia } from "pinia";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { useAdminStore } from "./admin";
import { useAuthStore } from "./auth";

function jsonResponse(body: unknown): Response {
  return new Response(JSON.stringify(body), { status: 200 });
}

function adminFile(kbId: string, fileId: string) {
  return {
    file_id: fileId,
    kb_id: kbId,
    filename: `${fileId}.pdf`,
    content_type: "application/pdf",
    status: "ready",
    enabled: true,
    error: null,
    chunk_count: 0,
    uploaded_at: "2026-08-28T00:00:00Z",
    created_at: "2026-08-28T00:00:00Z",
    updated_at: "2026-08-28T00:00:00Z",
  };
}

describe("admin store", () => {
  beforeEach(() => {
    setActivePinia(createPinia());
    useAuthStore().setApiKey("secret-key");
  });

  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it("hydrates missing knowledge-base created_at from the earliest file upload time", async () => {
    const fetchMock = vi.fn(async (input: RequestInfo | URL) => {
      const url = String(input);
      if (url === "/api/admin/kb") {
        return jsonResponse([
          { kb_id: "pdf", name: "测试", file_count: 2 },
          { kb_id: "word", name: "ceshi", file_count: 0 },
        ]);
      }
      if (url === "/api/admin/vector/collections") {
        return jsonResponse([]);
      }
      if (url === "/api/admin/kb/pdf/files") {
        return jsonResponse([
          {
            file_id: "f2",
            kb_id: "pdf",
            filename: "b.pdf",
            content_type: "application/pdf",
            status: "ready",
            enabled: true,
            error: null,
            chunk_count: 1,
            uploaded_at: "2026-07-06T07:40:02Z",
            created_at: "2026-07-06T07:40:02Z",
            updated_at: "2026-07-06T07:40:03Z",
          },
          {
            file_id: "f1",
            kb_id: "pdf",
            filename: "a.pdf",
            content_type: "application/pdf",
            status: "ready",
            enabled: true,
            error: null,
            chunk_count: 1,
            uploaded_at: "2026-07-06T07:39:52Z",
            created_at: "2026-07-06T07:39:52Z",
            updated_at: "2026-07-06T07:39:53Z",
          },
        ]);
      }
      throw new Error(`unexpected fetch: ${url}`);
    });
    vi.stubGlobal("fetch", fetchMock);

    const store = useAdminStore();
    await store.loadKbs();

    expect(store.kbs.find((kb) => kb.kb_id === "pdf")?.created_at).toBe("2026-07-06T07:39:52Z");
    expect(store.kbs.find((kb) => kb.kb_id === "pdf")?.updated_at).toBe("2026-07-06T07:40:03Z");
    expect(store.kbs.find((kb) => kb.kb_id === "word")?.created_at).toBeUndefined();
    expect(fetchMock).not.toHaveBeenCalledWith("/api/admin/kb/word/files", expect.anything());
  });

  it("does not let a slower previous knowledge-base selection overwrite the current files", async () => {
    let resolveFirst: ((response: Response) => void) | undefined;
    const firstResponse = new Promise<Response>((resolve) => {
      resolveFirst = resolve;
    });
    const fetchMock = vi.fn(async (input: RequestInfo | URL) => {
      const url = String(input);
      if (url === "/api/admin/kb/kb-a/files") {
        return await firstResponse;
      }
      if (url === "/api/admin/kb/kb-b/files") {
        return jsonResponse([adminFile("kb-b", "file-b")]);
      }
      throw new Error(`unexpected fetch: ${url}`);
    });
    vi.stubGlobal("fetch", fetchMock);

    const store = useAdminStore();
    const first = store.selectKb("kb-a");
    const second = store.selectKb("kb-b");
    await second;
    resolveFirst?.(jsonResponse([adminFile("kb-a", "file-a")]));
    await first;

    expect(store.selectedKbId).toBe("kb-b");
    expect(store.files.map((file) => file.file_id)).toEqual(["file-b"]);
    expect(store.loading).toBe(false);
  });

  it("always sends the selected knowledge-base id when loading file chunks", async () => {
    const requested: string[] = [];
    const fetchMock = vi.fn(async (input: RequestInfo | URL) => {
      const url = String(input);
      requested.push(url);
      if (url === "/api/admin/kb/kb-b/files") {
        return jsonResponse([adminFile("kb-b", "file-b")]);
      }
      if (url === "/api/admin/files/file-b/chunks?kb_id=kb-b") {
        return jsonResponse({ file_id: "file-b", chunks: [], quality_stats: {} });
      }
      if (
        url === "/api/observability/queries?limit=20" ||
        url === "/api/observability/audit?limit=20" ||
        url === "/api/admin/vector/collections"
      ) {
        return jsonResponse([]);
      }
      throw new Error(`unexpected fetch: ${url}`);
    });
    vi.stubGlobal("fetch", fetchMock);

    const store = useAdminStore();
    await store.selectKb("kb-b");
    await store.selectFile("file-b");

    expect(requested).toContain("/api/admin/files/file-b/chunks?kb_id=kb-b");
    expect(store.fileChunks?.file_id).toBe("file-b");
  });
});
