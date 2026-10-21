import { h } from "vue";
import { renderToString } from "vue/server-renderer";
import { describe, expect, it } from "vitest";
import PendingTaskNotice from "./PendingTaskNotice.vue";

describe("pending task notice", () => {
  it("renders server-bound blockers without exposing internal field names or implying execution", async () => {
    const html = await renderToString(h(PendingTaskNotice, {
      task: { pending_route_state_id: "pending-1", revision: "a".repeat(64), question: "请补充需要查询的时间。", goals: [{ ordinal: 1, goal_type: "business.order.lookup", missing_requirements: ["time_scope"] }], expires_at: "2026-10-16T12:00:00Z", attempt: 1, max_attempts: 3 },
      error: "", busy: false, ready: false, disabled: false,
    }));
    expect(html).toContain("订单记录查询");
    expect(html).toContain("时间范围");
    expect(html).toContain("继续补充");
    expect(html).not.toContain("time_scope");
    expect(html).not.toContain("已执行");
  });
});
