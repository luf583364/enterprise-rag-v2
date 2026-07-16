import { createPinia, setActivePinia } from "pinia";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import type { BusinessAnalyticsResponse } from "@shared/analytics";
import { useAnalyticsStore } from "./analytics";

const SUCCESS_RESPONSE: BusinessAnalyticsResponse = {
  decision: {
    capability: "descriptive_analytics",
    confidence: "rule",
    reason: "rule_match",
    plan: null,
  },
  result: {
    plan_id: "analytics-total",
    generated_at: "2026-07-13T06:00:00Z",
    data_as_of: "2026-07-13T06:00:00Z",
    kpis: [{ metric_id: "sales_amount_total", value: "33775.89" }],
    charts: [],
    tables: [],
    row_count: 7,
    source_query_ids: ["analytics-total"],
    narrative_facts: {},
  },
  narrative: "本月销售额为 33775.89。",
  narrative_mode: "template",
  fallback_used: false,
  warnings: [],
  source: {
    source_profile: "smoke",
    source_name: "Sales Smoke Dataset",
    production_binding_enabled: false,
    limitations: ["测试数据"],
  },
};

function jsonResponse(body: unknown): Response {
  return new Response(JSON.stringify(body), {
    status: 200,
    headers: { "Content-Type": "application/json" },
  });
}

describe("analytics store", () => {
  beforeEach(() => {
    setActivePinia(createPinia());
  });

  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it("moves from empty through loading to a real API success payload", async () => {
    let release: ((response: Response) => void) | undefined;
    vi.stubGlobal(
      "fetch",
      vi.fn(
        () =>
          new Promise<Response>((resolve) => {
            release = resolve;
          }),
      ),
    );
    const store = useAnalyticsStore();

    expect(store.status).toBe("empty");
    const pending = store.analyze("本月销售额是多少？", { apiKey: "secret-key" });
    expect(store.status).toBe("loading");

    release?.(jsonResponse(SUCCESS_RESPONSE));
    await pending;

    expect(store.status).toBe("success");
    expect(store.response?.result?.kpis[0]?.value).toBe("33775.89");
    expect(fetch).toHaveBeenCalledWith(
      "/api/business/analytics",
      expect.objectContaining({
        method: "POST",
        headers: expect.objectContaining({ "X-API-Key": "secret-key" }),
      }),
    );
  });

  it("distinguishes an unopened capability from an execution error", async () => {
    const capabilityResponse = {
      ...SUCCESS_RESPONSE,
      result: null,
      narrative: "该业务能力尚未开放。",
      warnings: ["capability_not_ready"],
    } satisfies BusinessAnalyticsResponse;
    const fetchMock = vi
      .fn()
      .mockResolvedValueOnce(jsonResponse(capabilityResponse))
      .mockResolvedValueOnce(
        jsonResponse({
          ...capabilityResponse,
          narrative: "描述性分析暂时不可用，请稍后重试。",
          warnings: ["analytics_execution_failed"],
        }),
      );
    vi.stubGlobal("fetch", fetchMock);
    const store = useAnalyticsStore();

    await store.analyze("生成销售月报");
    expect(store.status).toBe("error");
    expect(store.failure?.kind).toBe("capability_not_ready");

    await store.analyze("本月销售额");
    expect(store.failure?.kind).toBe("query_error");
  });

  it("resets an error back to the empty state", async () => {
    vi.stubGlobal("fetch", vi.fn().mockRejectedValue(new Error("network unavailable")));
    const store = useAnalyticsStore();

    await store.analyze("本月销售额");
    expect(store.status).toBe("error");

    store.reset();
    expect(store.status).toBe("empty");
    expect(store.response).toBeNull();
    expect(store.failure).toBeNull();
  });
});
