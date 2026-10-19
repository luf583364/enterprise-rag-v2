import { createSSRApp } from "vue";
import { renderToString } from "vue/server-renderer";
import { describe, expect, it } from "vitest";
import type { ExecutionTaskProgressV2 } from "@shared/events";
import ExecutionTaskProgress from "./ExecutionTaskProgress.vue";

const progress: ExecutionTaskProgressV2 = {
  schema_version: "execution-task-progress.v2", request_id: "r1", agent_run_id: "run-1",
  sequence: 4, plan_revision: 1, phase: "analysis", status: "running",
  nodes: [{ node_id: "step-0123456789abcdef", ordinal: 1, status: "completed" }],
};

describe("execution progress", () => {
  it("keeps answer-time progress compact while retaining the current status and steps", async () => {
    const html = await renderToString(createSSRApp(ExecutionTaskProgress, { progress, compact: true, activity: "solving" }));
    expect(html).not.toContain("<details open");
    expect(html).toContain("正在分析并核验结论");
    expect(html).toContain("步骤 1");
    expect(html).toContain('class="thinking-orb"');
  });
  it.each([
    [false, false, true], [true, false, false], [false, true, false],
  ])("animates only a live request (interrupted=%s, awaitingInput=%s)", async (interrupted, awaitingInput, animated) => {
    const html = await renderToString(createSSRApp(ExecutionTaskProgress, {
      progress, activity: "solving", interrupted, awaitingInput,
    }));
    expect(html.includes('class="thinking-orb"')).toBe(animated);
    expect(html.includes("<details open")).toBe(animated);
  });

  it("separates tool completion from answer verification without exposing internal IDs", async () => {
    const html = await renderToString(createSSRApp(ExecutionTaskProgress, { progress }));
    expect(html).toContain("正在分析并核验结论");
    expect(html).toContain("<details open");
    expect(html).toContain("步骤完成后，还需核验资料和答案");
    expect(html).not.toContain("回答已核验");
    expect(html).not.toContain(progress.nodes[0].node_id);
  });
  it("shows verified completion and interrupted transport accurately", async () => {
    const completed = { ...progress, status: "completed" as const };
    const html = await renderToString(createSSRApp(ExecutionTaskProgress, { progress: completed }));
    expect(html).toContain("回答已核验");
    expect(html).not.toContain("<details open");
    const interrupted = await renderToString(createSSRApp(ExecutionTaskProgress, { progress: completed, interrupted: true }));
    expect(interrupted).toContain("进度已停止更新");
    expect(interrupted).not.toContain("回答已核验");
  });
});
