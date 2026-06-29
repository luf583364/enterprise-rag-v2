import { createPinia, setActivePinia } from "pinia";
import { beforeEach, describe, expect, it } from "vitest";
import { useChatStore } from "./chat";

describe("chat store", () => {
  beforeEach(() => {
    setActivePinia(createPinia());
  });

  it("appends answer_delta chunks to one assistant message and seals it on done", () => {
    const store = useChatStore();

    store.beginTurn("s1", "新创碳谷生产什么型号的碳纤维？");
    store.applyEvent({
      type: "start",
      request_id: "r1",
      session_id: "s1",
      timestamp: "2026-06-26T00:00:00Z",
    });
    store.applyEvent({ type: "answer_delta", content: "hello " });
    store.applyEvent({ type: "answer_delta", content: "world" });
    store.applyEvent({
      type: "citations",
      items: [{ citation_id: "c1", source_type: "chunk", preview_text: "source" }],
    });
    store.applyEvent({ type: "done", request_id: "r1", latency_ms: 12 });

    expect(store.messages).toHaveLength(2);
    expect(store.messages[1]).toMatchObject({
      role: "assistant",
      content: "hello world",
      requestId: "r1",
      status: "complete",
    });
    expect(store.messages[1].citations).toHaveLength(1);
    expect(store.isStreaming).toBe(false);
  });

  it("stores retrieval trace and keeps citations out of assistant body", () => {
    const store = useChatStore();

    store.beginTurn("s1", "新创碳谷生产什么型号？");
    store.applyEvent({
      type: "route",
      route: "db",
      reason: "DB_ORDER_ID_FOUND",
      flags: { reason_codes: ["DB_ORDER_ID_FOUND"] },
    });
    store.applyEvent({
      type: "retrieval",
      planner: "table_fact_first_vector_fallback",
      table_fact_hits: 1,
      vector_hits: 2,
      rerank_hits: 0,
    });
    store.applyEvent({
      type: "table",
      columns: ["order_no", "brand"],
      rows: [["RD0792504250068", "T700"]],
      table_name: "order_info",
    });
    store.applyEvent({ type: "answer_delta", content: "XC-12" });
    store.applyEvent({
      type: "citations",
      items: [
        {
          citation_id: "c1",
          source_type: "table_fact",
          file_id: "f1",
          table_id: "t1",
          source_span: "row:1",
          score: 1,
          preview_text: "新创碳谷 XC-12",
        },
      ],
    });

    expect(store.trace.route?.flags.reason_codes).toEqual(["DB_ORDER_ID_FOUND"]);
    expect(store.trace.retrieval?.table_fact_hits).toBe(1);
    expect(store.messages[1].content).toBe("XC-12");
    expect(store.messages[1].table?.table_name).toBe("order_info");
    expect(store.messages[1].table?.rows[0][0]).toBe("RD0792504250068");
    expect(store.messages[1].citations[0]).toMatchObject({
      citation_id: "c1",
      source_type: "table_fact",
      preview_text: "新创碳谷 XC-12",
    });
  });
});
