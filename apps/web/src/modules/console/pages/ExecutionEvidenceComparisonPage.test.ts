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
  it("owns Execution and Evidence checks without claiming to score answer quality", () => {
    expect(source).toContain("执行链路对比");
    expect(source).toContain("本页负责 · Execution + Evidence");
    expect(source).toContain("本页不判断");
    expect(source).toContain("答案表达是否正确、清楚或更好");
    expect(source).toContain("open-analysis-review");
  });
  it("uses ten rows by default and paginates without reloading the whole workbench", () => {
    expect(source).toContain("const pageSize = ref(10)");
    expect(source).toContain("page_size: 10");
    expect(source).toContain("async function loadResultPage(targetPage: number)");
    expect(source).toContain("void loadResultPage(next)");
    expect(source).toContain(':busy="listBusy || detailBusy"');
    expect(source).toContain(':error="listError"');
    expect(source.match(/function changePage[\s\S]*?\n\}/)?.[0]).not.toContain("loadWorkbench");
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
