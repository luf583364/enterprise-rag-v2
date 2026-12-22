import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";

import { describe, expect, it } from "vitest";

const source = readFileSync(
  fileURLToPath(new URL("./ReportNotificationsPage.vue", import.meta.url)),
  "utf8",
);

describe("ReportNotificationsPage", () => {
  it("lists unread notifications and opens the recipient-secure HTML endpoint", () => {
    expect(source).toContain("listReportNotifications");
    expect(source).toContain("!item.opened_at");
    expect(source).toContain("openReportNotification(item.delivery_record_id)");
    expect(source).toContain("result.secure_report_path");
    expect(source).toContain('window.open(result.secure_report_path, "_blank"');
  });

  it("does not add a read acknowledgement workflow", () => {
    expect(source).not.toContain("acknowledge");
    expect(source).not.toContain("markAsRead");
  });
});
