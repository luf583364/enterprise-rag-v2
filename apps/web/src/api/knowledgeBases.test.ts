import { afterEach, describe, expect, it, vi } from "vitest";

import { listKnowledgeBases } from "./knowledgeBases";

describe("knowledge base discovery api", () => {
  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it("loads the backend knowledge-base registry for the dialogue selector", async () => {
    const fetchMock = vi.fn(async () =>
      new Response(
        JSON.stringify([
          {
            kb_id: "product-manuals",
            name: "产品手册",
            collection_name: "kb_product-manuals",
            created_at: null,
            updated_at: null,
          },
        ]),
        { status: 200, headers: { "Content-Type": "application/json" } },
      ),
    );
    vi.stubGlobal("fetch", fetchMock);

    await expect(listKnowledgeBases()).resolves.toEqual([
      expect.objectContaining({ kb_id: "product-manuals", name: "产品手册" }),
    ]);
    expect(fetchMock).toHaveBeenCalledWith("/api/knowledge-bases", {
      credentials: "include",
      headers: { Accept: "application/json" },
    });
  });
});
