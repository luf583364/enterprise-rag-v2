import { createPinia, setActivePinia } from "pinia";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { captureBadCandidate, getKnowledgeBaseRuntime, updateBadCaseReview } from "@/modules/console/api";
import { useAuthStore } from "@/stores/auth";

describe("console observability api", () => {
  beforeEach(() => {
    setActivePinia(createPinia());
    useAuthStore().setApiKey("console-secret");
  });

  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it("captures an auto-screened candidate into the bad-case queue", async () => {
    const payload = {
      label: "context_resolution",
      target_module: "context_resolution",
      expected_answer: "",
      note: "manual capture",
    };
    const fetchMock = vi.fn(
      async () =>
        new Response(
          JSON.stringify({
            case_id: "bc-1",
            status: "pending",
            query: "你好啊",
            label: "context_resolution",
            metadata: {},
            created_at: "2026-07-07T00:00:00Z",
            promoted_at: null,
            schema_version: 1,
          }),
        ),
    );
    vi.stubGlobal("fetch", fetchMock);

    await captureBadCandidate("request-1", payload);

    expect(fetchMock).toHaveBeenCalledWith(
      "/api/observability/bad-candidates/request-1/capture",
      expect.objectContaining({
        method: "POST",
        body: JSON.stringify(payload),
        headers: expect.objectContaining({
          "Content-Type": "application/json",
          "X-API-Key": "console-secret",
        }),
      }),
    );
  });

  it("persists manual review metadata before promote or reject", async () => {
    const payload = {
      label: "retrieval_no_hits",
      target_module: "retrieval",
      expected_answer: "应该返回知识库证据",
      note: "reviewed",
    };
    const fetchMock = vi.fn(
      async () =>
        new Response(
          JSON.stringify({
            case_id: "bc-1",
            status: "pending",
            query: "问题",
            label: "retrieval_no_hits",
            metadata: { expected_answer: "应该返回知识库证据" },
            created_at: "2026-07-07T00:00:00Z",
            promoted_at: null,
            schema_version: 1,
          }),
        ),
    );
    vi.stubGlobal("fetch", fetchMock);

    await updateBadCaseReview("bc-1", payload);

    expect(fetchMock).toHaveBeenCalledWith(
      "/api/observability/badcases/bc-1/review",
      expect.objectContaining({
        method: "PATCH",
        body: JSON.stringify(payload),
        headers: expect.objectContaining({
          "Content-Type": "application/json",
          "X-API-Key": "console-secret",
        }),
      }),
    );
  });

  it("loads the database-backed knowledge-base runtime snapshot", async () => {
    const fetchMock = vi.fn(
      async () =>
        new Response(
          JSON.stringify({
            generatedAt: "2026-07-21T12:00:00Z",
            source: "runtime_state",
            persistenceBackend: "sqlite",
            embeddingModel: "embedding-3",
            embeddingFingerprint: "fp",
            kpis: {
              totalKnowledgeBases: 1,
              healthyKnowledgeBases: 0,
              indexingKnowledgeBases: 0,
              attentionDocuments: 1,
            },
            knowledgeBases: [],
          }),
        ),
    );
    vi.stubGlobal("fetch", fetchMock);

    await expect(getKnowledgeBaseRuntime()).resolves.toEqual(
      expect.objectContaining({ source: "runtime_state", persistenceBackend: "sqlite" }),
    );
    expect(fetchMock).toHaveBeenCalledWith(
      "/api/admin/knowledge-bases/runtime",
      expect.objectContaining({
        credentials: "include",
        headers: expect.objectContaining({ "X-API-Key": "console-secret" }),
      }),
    );
  });
});
