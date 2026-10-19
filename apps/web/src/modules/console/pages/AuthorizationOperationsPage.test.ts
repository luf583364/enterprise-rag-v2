import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { describe, expect, it } from "vitest";

const source = readFileSync(
  fileURLToPath(new URL("./AuthorizationOperationsPage.vue", import.meta.url)),
  "utf8",
);

describe("AuthorizationOperationsPage", () => {
  it("is a read-only administrator diagnostics surface backed by formal APIs", () => {
    expect(source).toContain("explainEffectiveAccess");
    expect(source).toContain("getAccessReview");
    expect(source).toContain("getAuthorizationCutoverReadiness");
    expect(source).toContain('resource_type: resourceType.value');
    expect(source).toContain('value: "DATABASE_SOURCE"');
    expect(source).toContain('value: "DATA_QUERY_RULE"');
    expect(source).toContain('action: "QUERY"');
    expect(source).not.toContain("createGrant");
    expect(source).not.toContain("updateMembership");
    expect(source).not.toContain("runtimeMode =");
  });

  it("renders readiness, review, decision layers and an expandable technical evidence view", () => {
    for (const text of [
      "切换就绪状态",
      "有效访问解释",
      "访问审查",
      "资源授权 / V1",
      "资源授权 / V2",
      "技术证据",
    ]) {
      expect(source).toContain(text);
    }
    expect(source).toContain("readiness?.blocker_codes");
    expect(source).toContain("review?.summary.BLOCKER");
  });

  it("renders Chinese display labels without changing protocol values", () => {
    expect(source).toContain("SEVERITY_OPTIONS");
    expect(source).toContain("CATEGORY_OPTIONS");
    expect(source).toContain("displayProtocolValue");
    expect(source).toContain("findingTitle");
    expect(source).toContain("findingSummary");
    expect(source).toContain("findingAction");
    expect(source).toContain('resource_type: resourceType.value');
    expect(source).toContain('action: "QUERY"');
    expect(source).not.toContain("<label>Severity");
    expect(source).not.toContain("<label>Category");
    expect(source).not.toContain("<th>Finding</th>");
    expect(source).not.toContain("{{ finding.severity }}");
    expect(source).not.toContain("{{ finding.code }}");
  });

  it("paginates review findings client-side in pages of twenty", () => {
    expect(source).toContain("const REVIEW_PAGE_SIZE = 20;");
    expect(source).toContain("const reviewPage = ref(1);");
    expect(source).toContain("const reviewPageCount = computed(");
    expect(source).toContain("const pagedFindings = computed(");
    expect(source).toContain("findings.value.slice");
    expect(source).toContain("reviewPage.value = 1;");
    expect(source).toContain('v-for="finding in pagedFindings"');
    expect(source).toContain('aria-label="审查发现分页"');
    expect(source).toContain("每页 {{ REVIEW_PAGE_SIZE }} 条");
    expect(source).toContain("上一页");
    expect(source).toContain("下一页");
  });
});
