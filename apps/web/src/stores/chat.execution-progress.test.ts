import { createPinia, setActivePinia } from "pinia";
import { beforeEach, describe, expect, it } from "vitest";
import type { ExecutionTaskProgressV2 } from "@shared/events";
import { useChatStore } from "./chat";

const progress: ExecutionTaskProgressV2 = {
  schema_version: "execution-task-progress.v2", request_id: "r1", agent_run_id: "run-1",
  sequence: 4, plan_revision: 1, phase: "analysis", status: "running", nodes: [],
};
describe("request-bound execution progress", () => {
  beforeEach(() => {
    setActivePinia(createPinia());
  });
  function started() {
    const store = useChatStore();
    store.beginTurn("s1", "question");
    store.applyEvent({ type: "start", request_id: "r1", session_id: "s1", timestamp: "t" });
    store.applyEvent({ type: "task_progress", progress });
    return store;
  }
  it("drops duplicate, older revision, foreign request and foreign run events", () => {
    const store = started();
    for (const changes of [{ sequence: 4 }, { sequence: 8, plan_revision: 0 },
      { sequence: 8, request_id: "other" }, { sequence: 8, agent_run_id: "other" }]) {
      store.applyEvent({ type: "task_progress", progress: { ...progress, ...changes } });
      expect(store.messages[1].executionProgress).toEqual(progress);
    }
  });
  it("does not reopen a terminal progress snapshot", () => {
    const store = started();
    store.applyEvent({ type: "task_progress", progress: { ...progress, sequence: 5, status: "completed" } });
    store.applyEvent({ type: "task_progress", progress: { ...progress, sequence: 6 } });
    expect(store.messages[1].executionProgress?.status).toBe("completed");
  });
  it("ignores delayed progress after cancellation and on another turn", () => {
    const store = started();
    store.abortStream();
    store.applyEvent({ type: "task_progress", progress: { ...progress, sequence: 8 } });
    expect(store.messages[1].executionProgress).toEqual(progress);
    store.beginTurn("s2", "new question");
    store.applyEvent({ type: "start", request_id: "r2", session_id: "s2", timestamp: "t" });
    store.applyEvent({ type: "task_progress", progress: { ...progress, sequence: 9 } });
    expect(store.messages[1].executionProgress).toBeUndefined();
  });
});
