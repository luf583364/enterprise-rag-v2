import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";

import { describe, expect, it } from "vitest";

const source = readFileSync(fileURLToPath(new URL("./ReportSchedulesPage.vue", import.meta.url)), "utf8");

describe("ReportSchedulesPage", () => {
  it("hides management without capability and requires preview before activation", () => {
    expect(source).toContain('auth.hasCapability("report.schedule.manage")');
    expect(source).toContain('v-if="!canManage"');
    expect(source).toContain("previewReportSchedule");
    expect(source).toContain(':disabled="!confirmed[item.schedule.schedule_id]"');
    expect(source).toContain("activateReportSchedule");
  });

  it("recovers server-projected run delivery snapshot and export status", () => {
    expect(source).toContain("listReportSchedules");
    expect(source).toContain("listReportScheduleRuns");
    expect(source).toContain("snapshot_quality");
    expect(source).toContain("delivery_status");
    expect(source).toContain("export_status");
    expect(source).toContain("保存为新版本");
  });
});
