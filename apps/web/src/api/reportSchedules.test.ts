import { afterEach, describe, expect, it, vi } from "vitest";

import {
  activateReportSchedule,
  listReportScheduleRuns,
  listReportSchedules,
  retryLatestReportBackfill,
  reviseReportScheduleRecipients,
} from "@/api/reportSchedules";

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("report schedule API", () => {
  it("uses server-owned list/run projections and explicit preview confirmation", async () => {
    const fetchMock = vi.fn()
      .mockResolvedValueOnce(json({ items: [] }))
      .mockResolvedValueOnce(json({ schedule: { revision: 2 } }))
      .mockResolvedValueOnce(json({ items: [] }))
      .mockResolvedValueOnce(json({ schedule: { revision: 3 } }));
    vi.stubGlobal("fetch", fetchMock);

    await listReportSchedules("active");
    await activateReportSchedule("schedule/1", {
      expected_revision: 1,
      preview_report_snapshot_id: "report-1",
      preview_report_snapshot_revision: 2,
    });
    await listReportScheduleRuns("schedule/1");
    await reviseReportScheduleRecipients("schedule/1", 2, ["actor-2"]);

    expect(fetchMock.mock.calls[0]?.[0]).toBe("/api/report-schedules?status=active");
    expect(fetchMock.mock.calls[1]?.[0]).toBe(
      "/api/report-schedules/schedule%2F1/activate",
    );
    expect(JSON.parse(String(fetchMock.mock.calls[1]?.[1]?.body))).toMatchObject({
      expected_revision: 1,
      preview_report_snapshot_revision: 2,
    });
    expect(fetchMock.mock.calls[2]?.[0]).toBe(
      "/api/report-schedules/schedule%2F1/runs",
    );
    expect(fetchMock.mock.calls[3]?.[0]).toBe(
      "/api/report-schedules/schedule%2F1/recipients",
    );
  });

  it("lets the server choose the latest due backfill period", async () => {
    const fetchMock = vi.fn().mockResolvedValueOnce(json({ status: "inactive" }));
    vi.stubGlobal("fetch", fetchMock);

    await retryLatestReportBackfill("schedule/1", 4);

    expect(JSON.parse(String(fetchMock.mock.calls[0]?.[1]?.body))).toEqual({
      expected_revision: 4,
    });
  });
});

function json(body: unknown): Response {
  return new Response(JSON.stringify(body), {
    status: 200,
    headers: { "Content-Type": "application/json" },
  });
}
