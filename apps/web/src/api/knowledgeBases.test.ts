import { afterEach, describe, expect, it, vi } from "vitest";

import { listAccessibleKnowledgeBases, listKnowledgeBases } from "./knowledgeBases";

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

  it("loads only the current session's granted active releases for the read view", async () => {
    const payload = {
      schema_version: "readable-knowledge-base-catalog.v1",
      authorization_revision: 7,
      evaluated_at: "2026-08-29T09:00:00Z",
      authorization_revalidate_at: null,
      knowledge_bases: [
        {
          kb_id: "quality-kb",
          name: "质量知识库",
          description: "已发布的质量标准。",
          business_domains: ["质量管理"],
          entity_types: ["检验标准"],
          active_release_id: "release-7",
          release_ready_at: "2026-08-29T08:00:00Z",
          published_document_count: 12,
          grant_sources: ["department"],
        },
      ],
      unavailable_count: 0,
    };
    const fetchMock = vi.fn(async () =>
      new Response(JSON.stringify(payload), {
        status: 200,
        headers: { "Content-Type": "application/json" },
      }),
    );
    vi.stubGlobal("fetch", fetchMock);

    await expect(listAccessibleKnowledgeBases()).resolves.toEqual(payload);
    expect(fetchMock).toHaveBeenCalledWith("/api/knowledge-bases/accessible", {
      credentials: "include",
      headers: { Accept: "application/json" },
    });
  });
});
