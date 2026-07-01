import { createPinia, setActivePinia } from "pinia";
import { beforeEach, describe, expect, it } from "vitest";

import { useChatStore } from "./chat";

describe("chat session isolation", () => {
  beforeEach(() => {
    setActivePinia(createPinia());
  });

  it("keeps messages isolated by session", () => {
    const store = useChatStore();

    store.beginTurn("s1", "first");
    store.applyEvent({ type: "answer_delta", content: "one" });
    store.applyEvent({ type: "done", request_id: "r1", latency_ms: 1 });
    expect(store.messages).toHaveLength(2);

    expect(store.selectSession("s2")).toBe(true);
    expect(store.messages).toHaveLength(0);

    store.beginTurn("s2", "second");
    store.applyEvent({ type: "answer_delta", content: "two" });
    store.applyEvent({ type: "done", request_id: "r2", latency_ms: 1 });
    expect(store.messages[1].content).toBe("two");

    expect(store.selectSession("s1")).toBe(true);
    expect(store.messages[1].content).toBe("one");
  });
});
