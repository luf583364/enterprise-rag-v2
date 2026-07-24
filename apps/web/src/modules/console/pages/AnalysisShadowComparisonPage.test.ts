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
    ]) {
      expect(apiSource).toContain(name);
    }
    expect(apiSource).toContain('params.set("verdict"');
    expect(apiSource).toContain('params.set("analysis_kind"');
    expect(apiSource).toContain('params.set("capability_id"');
    expect(source).not.toContain("analysisShadowMock");
  });

  it("compares the same request's legacy preview with verified shadow output", () => {
    expect(source).toContain("getQueryDetail(nextDetail.request_ref.request_id)");
    expect(source).toContain("现网答案预览");
    expect(source).toContain("Shadow 验证输出");
    expect(source).toContain("Verified Snapshot");
    expect(source).toContain("claim.evidence_refs");
    expect(source).toContain("cell.evidence_ids");
    expect(source).toContain("Routing → AnalysisDirective");
    expect(source).toContain("detail.directive.source");
    expect(source).toContain("missingDirectiveSubjects");
    expect(source).toContain("missingDirectiveDimensions");
  });

  it("keeps shadow non-authoritative and exposes truthful terminal states", () => {
    expect(source).toContain("不替换现网答案");
    expect(source).toContain("管理员");
    expect(source).toContain("FF_V2_ANALYSIS_SHADOW_V1");
    expect(source).toContain("Query Log 已过期或不可用");
    expect(source).toMatch(/--workbench-h:\s*760px/);
  });
});
