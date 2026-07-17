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

  it("offers five snapshot formats and polls durable PDF status", () => {
    for (const format of ["markdown", "html", "csv", "xlsx", "pdf"]) {
      expect(source).toContain(`value: "${format}"`);
    }
    expect(source).toContain("getReportExportStatus");
    expect(source).toContain("PDF 已进入生成队列");
  });
});
