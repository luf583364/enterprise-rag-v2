import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { createSSRApp } from "vue";
import { renderToString } from "@vue/server-renderer";
import { describe, expect, it } from "vitest";

import TracesPage from "./TracesPage.vue";

const source = readFileSync(fileURLToPath(new URL("./TracesPage.vue", import.meta.url)), "utf8");

describe("TracesPage capability navigation", () => {
  it("restores the three current five-layer operations workspaces", () => {
    for (const label of [
      "线上 Trace 诊断",
      "异常请求队列",
      "请求链路",
      "正在加载五层运行快照",
      "Legacy QueryLog 推导视图",
      "请求诊断",
      "执行链路对比",
      "答案质量复核",
    ]) {
      expect(source).toContain(label);
    }

    for (const removedCapability of [
      "线上 Trace 三段验收流程",
      "analysis-shadow",
      "open-execution-comparison",
    ]) {
      expect(source).not.toContain(removedCapability);
    }
  });

  it("renders the diagnostics loading state instead of hiding it inside a bare template", async () => {
    const app = createSSRApp(TracesPage);
    app.component("AppSelect", { render: () => null });
    const html = await renderToString(app);

    expect(html).toContain("trace-view-tabs");
    expect(html).toContain("加载线上 Trace...");
    expect(html).not.toContain("<template");
  });

  it("keeps reason codes compact without expanding the evidence sidebar", () => {
    expect(source).toContain("selectedRecord.reason_codes[0]");
    expect(source).toContain("selectedRecord.reason_codes.length - 1");
    expect(source).toContain('class="reason-codes"');
    expect(source).toContain('class="reason-code-more"');
    expect(source).toContain("selectedRecord.reason_codes.slice(1)");
    expect(source).toContain("其他 reason codes");
    expect(source).toContain("再次点击 +N 收起");
    expect(source).toMatch(/\.evidence-panel\s*\{[^}]*overflow-x:\s*hidden/s);
    expect(source).toMatch(/\.reason-codes code\s*\{[^}]*text-overflow:\s*ellipsis/s);
    expect(source).toMatch(/\.reason-codes\s*\{[^}]*overflow:\s*visible/s);
    expect(source).toMatch(/\.reason-code-popover\s*\{[^}]*position:\s*absolute/s);
    expect(source).toContain(".summary > div");
  });

  it("loads the selected request operation snapshot and keeps an explicit Legacy fallback", () => {
    expect(source).toContain("getOperationSnapshot");
    expect(source).toContain("OperationSnapshotPanel");
    expect(source).toContain("const snapshot = await getOperationSnapshot(requestId)");
    expect(source).toContain("operationSnapshot.value = snapshot");
    expect(source).toContain('snapshotState.value = "ready"');
    expect(source).toContain("operation_snapshot_not_found");
    expect(source).toContain("operation_snapshot_unavailable");
    expect(source).toContain('snapshotState.value = "legacy"');
    expect(source).toContain("Legacy QueryLog 推导视图");
    expect(source).toContain("snapshotState === 'permission-denied'");
  });

  it("loads the selected request review for comparison and quality views", () => {
    expect(source).toContain("getOperationReview");
    expect(source).toContain("ExecutionComparisonPanel");
    expect(source).toContain("AnswerQualityReviewPanel");
    expect(source).toContain("const review = await getOperationReview(requestId)");
    expect(source).toContain('reviewState.value = "ready"');
    expect(source).toContain("operation_review_not_found");
    expect(source).toContain("operation_review_unavailable");
  });

  it("never presents QueryLog hit counts as the real five-layer snapshot", () => {
    expect(source).toContain("v-if=\"snapshotState === 'ready' && operationSnapshot\"");
    expect(source).toContain(':snapshot="operationSnapshot"');
    expect(source).toContain("v-else-if=\"snapshotState === 'legacy'\"");
    expect(source).toContain('class="legacy-chain"');
  });
});
