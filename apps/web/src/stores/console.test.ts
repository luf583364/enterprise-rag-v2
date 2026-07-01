import { createPinia, setActivePinia } from "pinia";
import { beforeEach, describe, expect, it } from "vitest";

import { useConsoleStore } from "./console";

describe("console store", () => {
  beforeEach(() => {
    setActivePinia(createPinia());
  });

  it("aggregates overview and donut data from query and audit records", () => {
    const store = useConsoleStore();

    store.queries = [
      {
        request_id: "r1",
        ts: "2026-07-01T00:00:00Z",
        route: "doc",
        query_type: "doc",
        kb_id: "kb1",
        db_query_id: null,
        latency_ms: 100,
        table_fact_hits: 1,
        vector_hits: 2,
        rerank_hits: 0,
        refused: false,
        reason_codes: ["doc_route"],
        answer_preview: "ok",
        schema_version: 1,
      },
      {
        request_id: "r2",
        ts: "2026-07-01T00:00:01Z",
        route: "db",
        query_type: "sales_order",
        kb_id: null,
        db_query_id: "sales_order",
        latency_ms: 2000,
        table_fact_hits: 0,
        vector_hits: 0,
        rerank_hits: 0,
        refused: true,
        reason_codes: ["missing_slot"],
        answer_preview: "not found",
        schema_version: 1,
      },
    ];
    store.audit = [
      {
        request_id: "r2",
        ts: "2026-07-01T00:00:01Z",
        db_slot: "order_no",
        query_id: "sales_order",
        query_type: "sales_order",
        slot_keys: ["order_no"],
        row_count: 0,
        outcome: "denied",
        reason: "access_denied",
        latency_ms: 8,
        schema_version: 1,
      },
    ];

    expect(store.routeDonut.map((item) => [item.label, item.value])).toEqual([
      ["doc", 1],
      ["db", 1],
    ]);
    expect(store.overviewMetrics.find((item) => item.label === "Refused")?.value).toBe("1");
    expect(store.topIssues.some((item) => item.label === "audit_denied_access_denied")).toBe(true);
  });
});
