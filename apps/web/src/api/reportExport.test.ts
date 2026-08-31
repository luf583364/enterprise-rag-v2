import { afterEach, describe, expect, it, vi } from "vitest";

import {
  createReportExport,
  createReportExportById,
  downloadReportExport,
  getReportPreview,
  getReportPreviewHtml,
  getReportExportStatus,
  listReportSnapshots,
  listReportSnapshotsWithIntegrity,
  type ReportExportArtifact,
  type ReportSnapshotSummary,
} from "./reportExport";

describe("report snapshot export api", () => {
  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it("loads real snapshots and sends the frozen role with the export request", async () => {
    const fetchMock = vi
      .fn()
      .mockResolvedValueOnce(jsonResponse([report]))
      .mockResolvedValueOnce(jsonResponse(artifact));
    vi.stubGlobal("fetch", fetchMock);

    const reports = await listReportSnapshots({ headers: { Authorization: "session" } });
    const created = await createReportExport(reports[0], "xlsx", {
      headers: { Authorization: "session" },
    });

    expect(created.artifact_id).toBe("artifact-1");
    expect(fetchMock.mock.calls[0][0]).toBe("/api/reports");
    expect(fetchMock.mock.calls[1][0]).toBe("/api/reports/report-%E4%B8%AD%E6%96%87/export");
    expect(JSON.parse(String(fetchMock.mock.calls[1][1].body))).toEqual({
      format: "xlsx",
      role: "system",
      created_by: "owner",
    });
  });

  it("returns the protected integrity count without changing the report array", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async () =>
        jsonResponse([report], { "X-Report-Integrity-Failure-Count": "2" }),
      ),
    );

    const result = await listReportSnapshotsWithIntegrity();

    expect(result.reports).toEqual([report]);
    expect(result.integrityFailureCount).toBe(2);
  });

  it("renders the safe integrity message from a structured 409", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async () =>
        new Response(
          JSON.stringify({
            detail: {
              code: "REPORT_SNAPSHOT_INTEGRITY_FAILED",
              message: "报告完整性校验失败，当前不可查看或导出",
            },
          }),
          { status: 409, headers: { "Content-Type": "application/json" } },
        ),
      ),
    );

    await expect(createReportExportById(report.report_id, "csv")).rejects.toThrow(
      "报告完整性校验失败，当前不可查看或导出",
    );
  });

  it("exports a report artifact directly from a chat delivery action", async () => {
    const fetchMock = vi.fn().mockResolvedValueOnce(jsonResponse(artifact));
    vi.stubGlobal("fetch", fetchMock);

    const created = await createReportExportById(report.report_id, "csv", {
      headers: { Authorization: "session" },
    });

    expect(created.artifact_id).toBe("artifact-1");
    expect(fetchMock).toHaveBeenCalledWith(
      "/api/reports/report-%E4%B8%AD%E6%96%87/export",
      expect.objectContaining({
        method: "POST",
        headers: expect.objectContaining({ Authorization: "session" }),
        body: JSON.stringify({ format: "csv" }),
      }),
    );
  });

  it("downloads the generated artifact and triggers the browser save action", async () => {
    const click = vi.fn();
    const revokeObjectURL = vi.fn();
    vi.stubGlobal(
      "fetch",
      vi.fn(
        async () =>
          new Response(new Blob(["销售额,33775.89"]), {
            status: 200,
            headers: {
              "Content-Disposition":
                "attachment; filename*=utf-8''%E9%94%80%E5%94%AE%E6%9C%88%E6%8A%A5.csv",
            },
          }),
      ),
    );
    vi.stubGlobal("URL", {
      createObjectURL: vi.fn(() => "blob:report-export"),
      revokeObjectURL,
    });
    vi.stubGlobal("document", {
      createElement: vi.fn(() => ({ href: "", download: "", click })),
    });

    await downloadReportExport({ ...artifact, format: "csv" });

    expect(click).toHaveBeenCalledOnce();
    expect(revokeObjectURL).toHaveBeenCalledWith("blob:report-export");
  });

  it("polls the durable PDF artifact status", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async () => jsonResponse({ ...artifact, status: "running" })),
    );

    const status = await getReportExportStatus(report.report_id, "artifact-pdf", {
      headers: { "X-API-Key": "secret" },
    });

    expect(status.status).toBe("running");
    expect(fetch).toHaveBeenCalledWith(
      "/api/reports/report-%E4%B8%AD%E6%96%87/export/artifact-pdf",
      expect.objectContaining({ headers: { Accept: "application/json", "X-API-Key": "secret" } }),
    );
  });

  it("loads the bounded preview model and controlled HTML document", async () => {
    const fetchMock = vi
      .fn()
      .mockResolvedValueOnce(jsonResponse(preview))
      .mockResolvedValueOnce(
        new Response("<!doctype html><title>正式报告</title>", {
          status: 200,
          headers: { "Content-Type": "text/html; charset=utf-8" },
        }),
      );
    vi.stubGlobal("fetch", fetchMock);

    const model = await getReportPreview(report.report_id, {
      headers: { "X-API-Key": "secret" },
    });
    const html = await getReportPreviewHtml(report.report_id, {
      headers: { "X-API-Key": "secret" },
    });

    expect(model.detail.preview_rows).toHaveLength(1);
    expect(html).toContain("正式报告");
    expect(fetchMock.mock.calls[0][0]).toBe("/api/reports/report-%E4%B8%AD%E6%96%87/preview");
    expect(fetchMock.mock.calls[1][0]).toBe("/api/reports/report-%E4%B8%AD%E6%96%87/preview.html");
    expect(fetchMock.mock.calls[1][1].headers).toEqual({
      Accept: "text/html",
      "X-API-Key": "secret",
    });
  });
});

const report: ReportSnapshotSummary = {
  report_id: "report-中文",
  report_type: "sales_summary",
  period_type: "month",
  period_start: "2025-12-01",
  period_end: "2025-12-31",
  data_as_of: "2026-07-14T09:00:00+08:00",
  created_at: "2026-07-14T09:00:00+08:00",
  created_by: "owner",
  created_by_role: "system",
  status: "ready",
  content_hash: "hash",
  is_latest: true,
};

const artifact: ReportExportArtifact = {
  artifact_id: "artifact-1",
  report_id: report.report_id,
  format: "xlsx",
  file_size_bytes: 1024,
  content_hash: "hash",
  created_at: "2026-07-14T09:01:00+08:00",
  created_by: "owner",
  row_count: 8,
  status: "ready",
};

const preview = {
  schema_version: 1,
  template_id: "sales_analysis_v1",
  template_version: "1.0.0",
  renderer_version: "report-renderer-2.0.0",
  render_input_hash: "render-hash",
  report: {
    report_id: report.report_id,
    title: "销售分析报告",
    subtitle: "确定性经营分析",
    report_type: report.report_type,
    period_label: "2025-12",
    period_start: report.period_start,
    period_end: report.period_end,
    data_as_of: report.data_as_of,
    source_name: "Sales Snapshot",
    source_version: "v1",
    snapshot_content_hash: report.content_hash,
    trace_id: null,
    report_created_at: report.created_at,
    report_created_by: report.created_by,
    report_created_by_role: report.created_by_role,
  },
  executive_summary: { narrative: "冻结结论", limitations: [] },
  kpis: [],
  charts: [],
  tables: [],
  detail: {
    available: true,
    unavailable_reason: null,
    frozen_row_count: 1,
    columns: ["order_id"],
    preview_rows: [["SO-1"]],
  },
  data_as_of: report.data_as_of,
  source: { source_name: "Sales Snapshot" },
  limitations: [],
};

function jsonResponse(value: unknown, headers: Record<string, string> = {}): Response {
  return new Response(JSON.stringify(value), {
    status: 200,
    headers: { "Content-Type": "application/json", ...headers },
  });
}
