import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { describe, expect, it } from "vitest";

const source = readFileSync(
  fileURLToPath(new URL("./ExecutionEvidenceComparisonPage.vue", import.meta.url)),
  "utf8",
);
const apiSource = readFileSync(fileURLToPath(new URL("../api/index.ts", import.meta.url)), "utf8");
const matrixSource = readFileSync(
  fileURLToPath(new URL("../components/execution-evidence/ComparisonDiffMatrix.vue", import.meta.url)),
  "utf8",
);
const trendSource = readFileSync(
  fileURLToPath(new URL("../components/execution-evidence/ComparisonTrendChart.vue", import.meta.url)),
  "utf8",
);

describe("ExecutionEvidenceComparisonPage", () => {
  it("uses all real EE-11 endpoints with server-side pagination and no comparison mock", () => {
    for (const name of [
      "getExecutionEvidenceComparisonSummary",
      "getExecutionEvidenceComparisonCoverage",
      "getExecutionEvidenceComparisons",
      "getExecutionEvidenceComparisonDetail",
      "getExecutionEvidenceComparisonGraph",
      "getExecutionEvidenceRestrictedView",
    ]) {
      expect(apiSource).toContain(name);
    }
    expect(apiSource).toContain("page_size: String(query.pageSize)");
    expect(apiSource).toContain('params.set("verdict"');
    expect(apiSource).toContain('params.set("capability_id"');
    expect(apiSource).not.toContain("comparisonMock");
    expect(source).not.toContain("mock fallback");
  });
  it("shows a real request-to-comparison coverage funnel", () => {
    expect(source).toContain("ComparisonCoverageFunnel");
    expect(apiSource).toContain('`${comparisonBasePath}/coverage`');
    expect(source).not.toContain("coverageMock");
  });
  it("exposes required truthful states and equal-height workbench", () => {
    for (const state of [
      "loading",
      "permission-denied",
      "feature-disabled",
      "尚无真实对比运行",
      "部分数据",
      "数据可能陈旧",
    ]) {
      expect(source).toContain(state);
    }
    expect(source).toMatch(/--comparison-workbench-height:\s*760px/);
    expect(source).toMatch(/align-items:\s*stretch/);
    expect(apiSource).toContain("page_size");
  });
  it("names comparison tables without absolutely positioned hidden captions", () => {
    expect(matrixSource).toContain('aria-label="Legacy 与 v1 差异矩阵"');
    expect(trendSource).toContain('aria-label="当前页结论分布"');
    expect(matrixSource).not.toContain('<caption class="sr-only">');
    expect(trendSource).not.toContain('<caption class="sr-only">');
  });
});
