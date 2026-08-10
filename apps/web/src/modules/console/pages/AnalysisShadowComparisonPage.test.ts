import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { describe, expect, it } from "vitest";

const source = readFileSync(
  fileURLToPath(new URL("./AnalysisShadowComparisonPage.vue", import.meta.url)),
  "utf8",
);
const apiSource = readFileSync(fileURLToPath(new URL("../api/index.ts", import.meta.url)), "utf8");

describe("AnalysisShadowComparisonPage", () => {
  it("uses the real administrator endpoints and server-side filters", () => {
    for (const name of [
      "getAnalysisShadowSummary",
      "getAnalysisShadowComparisons",
      "getAnalysisShadowDetail",
      "getAnalysisShadowEvaluationSummary",
      "getAnalysisShadowEvaluations",
      "getAnalysisShadowEvaluationDetail",
      "saveAnalysisShadowReview",
    ]) {
      expect(apiSource).toContain(name);
    }
    expect(apiSource).toContain('params.set("verdict"');
    expect(apiSource).toContain('params.set("analysis_kind"');
    expect(apiSource).toContain('params.set("capability_id"');
    expect(apiSource).toContain('params.set("review_status"');
    expect(apiSource).toContain('params.set("judgement"');
    expect(apiSource).toContain('params.set("fault_layer"');
    expect(source).not.toContain("analysisShadowMock");
  });

  it("compares the same request's legacy preview with verified shadow output", () => {
    expect(source).toContain("getQueryDetail(nextDetail.request_ref.request_id)");
    expect(source).toContain("用户实际收到的答案");
    expect(source).toContain("可追溯 Claim 验证");
    expect(source).toContain("Verified Snapshot");
    expect(source).toContain("claim.evidence_refs");
    expect(source).toContain("cell.evidence_ids");
    expect(source).toContain("Routing → AnalysisDirective");
    expect(source).toContain("detail.directive.source");
    expect(source).toContain("missingDirectiveSubjects");
    expect(source).toContain("missingDirectiveDimensions");
    expect(source).toContain("答案质量复核（自动证据检查 + 人工交付判断）");
    expect(source).toContain("assessment.reason_codes");
    expect(source).toContain("reviewDraftFaultLayers");
    expect(source).toContain("expected_revision");
  });

  it("separates answer quality review from upstream execution comparison", () => {
    expect(source).toContain("本页负责 · Analysis + Delivery");
    expect(source).toContain("执行一致性只作为输入信号");
    expect(source).toContain("本页不重新对比数据访问和版本血缘");
    expect(source).toContain("上游根因");
    expect(source).toContain("只归因，不在本页重测");
    expect(source).toContain("现网答案（用户实际收到）");
    expect(source).toContain("受治理证据（上游交接）");
    expect(source).toContain("Shadow 验证结果（旁路）");
    expect(source).toContain("open-execution-comparison");
  });

  it("uses a three-step, accessible human delivery review layout", () => {
    expect(source).toContain("01</span> 判断结论");
    expect(source).toContain("02</span> 问题归因");
    expect(source).toContain("03</span> 复核备注");
    expect(source).toContain("review-decision-grid");
    expect(source).toContain("current-layer");
    expect(source).toContain("upstream-layer");
    expect(source).toContain(':aria-pressed="reviewDraftFaultLayers.includes(option.value)"');
    expect(source).toContain("复核结果仅写入控制库");
  });

  it("keeps shadow non-authoritative and exposes truthful terminal states", () => {
    expect(source).toContain("不替换现网答案");
    expect(source).toContain("管理员");
    expect(source).toContain("FF_V2_ANALYSIS_SHADOW_V1");
    expect(source).toContain("FF_V2_ANALYSIS_SHADOW_REVIEW_V1");
    expect(source).toContain("不会自动进入训练集或切换主链路");
    expect(source).toContain("Query Log 已过期或不可用");
    expect(source).toMatch(/--workbench-h:\s*760px/);
  });
});
