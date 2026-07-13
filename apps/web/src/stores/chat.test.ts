import { createPinia, setActivePinia } from "pinia";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { useChatStore } from "./chat";
import { useSettingsStore } from "./settings";

describe("chat store", () => {
  beforeEach(() => {
    setActivePinia(createPinia());
  });

  it("appends answer_delta chunks to one assistant message and seals it on done", () => {
    // Streaming-output reveal is timer-based (see utils/typewriter); disable it
    // here so these assertions can stay synchronous. The buffered path has its
    // own coverage below.
    useSettingsStore().setStreamingOutputEnabled(false);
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
    useSettingsStore().setStreamingOutputEnabled(false);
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

  it("attaches the completed retrieval trace to the assistant message", () => {
    useSettingsStore().setStreamingOutputEnabled(false);
    const store = useChatStore();

    store.beginTurn("s1", "辽宁奥亿达主要生产什么类型的碳纤维产品？");
    store.applyEvent({
      type: "start",
      request_id: "r-trace",
      session_id: "s1",
      timestamp: "2026-07-09T00:00:00Z",
    });
    store.applyEvent({
      type: "route",
      route: "doc",
      reason: "DOC_QUERY",
      flags: { query_type: "summary" },
    });
    store.applyEvent({
      type: "retrieval",
      planner: "table_fact_first_vector_fallback",
      table_fact_hits: 0,
      vector_hits: 10,
      rerank_hits: 10,
    });
    store.applyEvent({ type: "answer_delta", content: "辽宁奥亿达主要生产碳纤维。" });
    store.applyEvent({ type: "done", request_id: "r-trace", latency_ms: 11470 });

    expect(store.messages[1].traceSnapshot).toMatchObject({
      requestId: "r-trace",
      sessionId: "s1",
      latencyMs: 11470,
      route: { route: "doc" },
      retrieval: {
        vector_hits: 10,
        table_fact_hits: 0,
        rerank_hits: 10,
      },
    });
  });

  it("does not replace table-only results with an empty-answer fallback", () => {
    useSettingsStore().setStreamingOutputEnabled(false);
    const store = useChatStore();

    store.beginTurn("s1", "查询订单列表");
    store.applyEvent({
      type: "table",
      columns: ["订单号", "状态"],
      rows: [["RD0792504250068", "已发货"]],
      table_name: "orders",
    });
    store.applyEvent({ type: "done", request_id: "r1", latency_ms: 8 });

    expect(store.messages[1].status).toBe("complete");
    expect(store.messages[1].content).toBe("");
    expect(store.messages[1].table?.rows).toEqual([["RD0792504250068", "已发货"]]);
  });

  it("keeps retrieval progress as transient activity instead of assistant content", () => {
    useSettingsStore().setStreamingOutputEnabled(false);
    const store = useChatStore();

    store.beginTurn("s1", "介绍一下东华能源");
    store.applyEvent({
      type: "answer_delta",
      content: "正在检索知识库并整理回答，请稍候...\n\n",
    });

    expect(store.messages[1].content).toBe("");
    expect(store.messages[1].activity).toBe("retrieving");

    store.applyEvent({ type: "answer_delta", content: "东华能源是一家能源化工企业。" });
    store.applyEvent({ type: "done", request_id: "r1", latency_ms: 12 });

    expect(store.messages[1].content).toBe("东华能源是一家能源化工企业。");
    expect(store.messages[1].activity).toBeUndefined();
    expect(store.messages[1].status).toBe("complete");
  });

  describe("streaming-output reveal (enabled by default)", () => {
    beforeEach(() => {
      vi.useFakeTimers();
    });

    afterEach(() => {
      vi.useRealTimers();
    });

    it("reveals answer_delta content gradually instead of all at once", () => {
      const store = useChatStore();
      store.beginTurn("s1", "问题");
      store.applyEvent({ type: "answer_delta", content: "hello world" });

      // Nothing revealed yet — the reveal is paced by a timer, not synchronous.
      expect(store.messages[1].content).toBe("");

      vi.advanceTimersByTime(10000);
      expect(store.messages[1].content).toBe("hello world");
    });

    it("done() flushes any still-buffered text so the tail is never lost", () => {
      const store = useChatStore();
      store.beginTurn("s1", "问题");
      store.applyEvent({ type: "answer_delta", content: "hello world" });
      store.applyEvent({ type: "done", request_id: "r1", latency_ms: 5 });

      expect(store.messages[1].content).toBe("hello world");
      expect(store.messages[1].status).toBe("complete");
    });

    it("error() flushes any still-buffered text before sealing", () => {
      const store = useChatStore();
      store.beginTurn("s1", "问题");
      store.applyEvent({ type: "answer_delta", content: "partial answer" });
      store.applyEvent({ type: "error", code: "chat_pipeline_error", message: "boom" });

      expect(store.messages[1].content).toBe("partial answer");
      expect(store.messages[1].status).toBe("error");
    });
  });
});
