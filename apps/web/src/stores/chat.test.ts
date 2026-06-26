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
});
