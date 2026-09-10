import { createPinia, setActivePinia } from "pinia";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import {
  captureBadCandidate,
  getKnowledgeBaseRuntime,
  getOperationSnapshot,
  getQueryActors,
  getTraceQueries,
  updateBadCaseReview,
} from "@/modules/console/api";
import { ConsoleApiError } from "@/modules/console/api/types";
import { useAuthStore } from "@/stores/auth";

describe("console observability api", () => {
  beforeEach(() => {
    setActivePinia(createPinia());
    useAuthStore().setApiKey("console-secret");
  });

  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it("filters request records by the selected account on the server", async () => {
    const fetchMock = vi.fn(async () => new Response("[]"));
    vi.stubGlobal("fetch", fetchMock);
    await getTraceQueries(200, "actor /人事");
    expect(fetchMock).toHaveBeenCalledWith(
      `/api/observability/queries?limit=200&actor_id=${encodeURIComponent("actor /人事")}`,
      expect.anything(),
    );
    await getQueryActors();
    expect(fetchMock).toHaveBeenLastCalledWith("/api/observability/query-actors", expect.anything());
    await getTraceQueries(200);
    expect(fetchMock).toHaveBeenLastCalledWith("/api/observability/queries?limit=200", expect.anything());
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
        headers: expect.not.objectContaining({ "X-API-Key": expect.anything() }),
      }),
    );
  });

  it("loads and maps a payload-free operation snapshot with session credentials only", async () => {
    const fetchMock = vi.fn(
      async () =>
        new Response(
          JSON.stringify({
            schema_version: "operation-snapshot.v1",
            request_id: "request-1",
            trace_id: "request-1",
            generated_at: "2026-08-10T11:00:00Z",
            overall_status: "partial",
            runtime: {
              release_id: "release-1",
              configuration_version: null,
              capability_registry_version: "registry-1",
              data_profile_version: "profile-1",
              source_binding_version: "binding-1",
              policy_snapshot_version: "policy-1",
              index_versions: ["index-1"],
            },
            stages: [
              {
                layer: "query_routing",
                status: "succeeded",
                authority: "primary",
                source_kinds: ["runtime_span"],
                duration_ms: 12,
                artifact_refs: [
                  {
                    artifact_type: "route_plan",
                    artifact_id: "route-1",
                    artifact_hash: "a".repeat(64),
                    revision: 1,
                  },
                ],
                metrics: [{ name: "routing.goal_count", value: 2, unit: "count" }],
                reason_codes: ["ROUTE_PLAN_AVAILABLE"],
              },
              ...["execution", "evidence", "analysis", "delivery"].map((layer) => ({
                layer,
                status: "not_recorded",
                authority: "none",
                source_kinds: [],
                duration_ms: null,
                artifact_refs: [],
                metrics: [],
                reason_codes: ["SOURCE_NOT_RECORDED"],
              })),
            ],
            availability: [
              {
                source_kind: "runtime_span",
                status: "available",
                reason_codes: ["RUNTIME_SPAN_AVAILABLE"],
              },
            ],
            audit_summary: {
              record_count: 3,
              allowed_count: 2,
              denied_count: 1,
              failed_count: 0,
              reason_codes: [],
            },
          }),
        ),
    );
    vi.stubGlobal("fetch", fetchMock);

    await expect(getOperationSnapshot("request /1")).resolves.toEqual(
      expect.objectContaining({
        schemaVersion: "operation-snapshot.v1",
        requestId: "request-1",
        traceId: "request-1",
        generatedAt: "2026-08-10T11:00:00Z",
        overallStatus: "partial",
        runtime: expect.objectContaining({ releaseId: "release-1", indexVersions: ["index-1"] }),
        stages: expect.arrayContaining([
          expect.objectContaining({
            layer: "query_routing",
            sourceKinds: ["runtime_span"],
            durationMs: 12,
            artifactRefs: [
              expect.objectContaining({
                artifactType: "route_plan",
                artifactId: "route-1",
                artifactHash: "a".repeat(64),
              }),
            ],
            reasonCodes: ["ROUTE_PLAN_AVAILABLE"],
          }),
        ]),
        availability: [
          expect.objectContaining({
            sourceKind: "runtime_span",
            reasonCodes: ["RUNTIME_SPAN_AVAILABLE"],
          }),
        ],
        auditSummary: expect.objectContaining({ recordCount: 3, deniedCount: 1 }),
      }),
    );
    expect(fetchMock).toHaveBeenCalledWith(
      "/api/admin/operations/requests/request%20%2F1",
      expect.objectContaining({
        credentials: "include",
        headers: expect.not.objectContaining({ "X-API-Key": expect.anything() }),
      }),
    );
  });

  it.each([
    [403, "permission-denied", "operation_snapshot_forbidden"],
    [404, "empty", "operation_snapshot_not_found"],
    [503, "error", "operation_snapshot_unavailable"],
  ] as const)(
    "maps operation snapshot HTTP %i to a stable console error",
    async (status, kind, code) => {
      vi.stubGlobal(
        "fetch",
        vi.fn(async () => new Response(JSON.stringify({ detail: "safe" }), { status })),
      );

      const error = await getOperationSnapshot("request-1").catch((caught) => caught);

      expect(error).toBeInstanceOf(ConsoleApiError);
      expect(error).toMatchObject({ kind, status, code });
    },
  );
});
