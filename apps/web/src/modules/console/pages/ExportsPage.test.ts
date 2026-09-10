import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";

import { describe, expect, it } from "vitest";

const source = readFileSync(fileURLToPath(new URL("./ExportsPage.vue", import.meta.url)), "utf-8");

describe("ExportsPage", () => {
  it("uses the report-center API and exposes loading, error and empty states", () => {
    expect(source).toContain("listReportCenter");
    expect(source).toContain("createReportCenterExport");
    expect(source).toContain("downloadReportExport");
    expect(source).toContain("正在加载报告中心");
    expect(source).toContain("暂无符合条件的报告");
    expect(source).toContain("errorMessage");
  });

  it("offers the four governed formats and restores durable export jobs", () => {
    for (const format of ["html", "csv", "xlsx", "pdf"]) {
      expect(source).toContain(format);
    }
    expect(source).toContain("getReportExportStatus");
    expect(source).toContain("listReportExportJobs");
    expect(source).toContain("导出仍在后台处理中，可稍后从任务列表恢复");
  });

  it("shows governed metadata, history and archive while creation stays in chat", () => {
    expect(source).toContain("report_profile_id");
    expect(source).toContain("material_limitations");
    expect(source).toContain("data_as_of");
    expect(source).toContain("查看不可变版本历史");
    expect(source).toContain("setReportArchived");
    expect(source).toContain('path: "/dialogue"');
    expect(source).not.toContain('/api/reports/generate');
  });
});
