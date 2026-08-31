import { afterEach, describe, expect, it, vi } from "vitest";

import { knowledgeBasePublishingApi } from "./knowledgeBasePublishing";

describe("knowledge base publishing api", () => {
  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it("loads persisted change-job history for one knowledge base", async () => {
    const fetchMock = vi.fn(async () => new Response(JSON.stringify([])));
    vi.stubGlobal("fetch", fetchMock);

    await knowledgeBasePublishingApi.changeJobs("local-key", "kb / 1", 500);

    expect(fetchMock).toHaveBeenCalledWith(
      "/api/admin/knowledge-base-operations/jobs?kb_id=kb%20%2F%201&limit=100",
      {
        credentials: "include",
        headers: { "X-API-Key": "local-key" },
      },
    );
  });
});
