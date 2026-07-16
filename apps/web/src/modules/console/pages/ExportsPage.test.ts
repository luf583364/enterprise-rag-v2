import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";

import { describe, expect, it } from "vitest";

const source = readFileSync(fileURLToPath(new URL("./ExportsPage.vue", import.meta.url)), "utf-8");

describe("ExportsPage", () => {
  it("uses the real report export API and exposes loading, error and empty states", () => {
    expect(source).toContain("listReportSnapshots");
    expect(source).toContain("createReportExport");
    expect(source).toContain("downloadReportExport");
    expect(source).toContain("正在生成…");
    expect(source).toContain("暂无可导出的报告");
    expect(source).toContain("errorMessage");
  });

  it("offers only the four supported formats and marks PDF as postponed", () => {
    for (const format of ["markdown", "html", "csv", "xlsx"]) {
      expect(source).toContain(`value: "${format}"`);
    }
    expect(source).not.toContain('value: "pdf"');
    expect(source).toContain("PDF 已后置");
  });
});
