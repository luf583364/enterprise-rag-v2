export type ReportExportFormat = "markdown" | "html" | "csv" | "xlsx" | "pdf";

export interface ReportSnapshotSummary {
  report_id: string;
  report_type: string;
  period_type: "day" | "week" | "month" | "quarter" | "half_year" | "year" | "custom";
  period_start: string;
  period_end: string;
  data_as_of: string;
  created_at: string;
  created_by: string;
  created_by_role: string;
  status: "ready";
  content_hash: string;
  is_latest: boolean;
}

export interface ReportSnapshotListResult {
  reports: ReportSnapshotSummary[];
  integrityFailureCount: number | null;
}

export type ReportCenterStatus = "generated" | "failed" | "delayed" | "suspended";
export type ReportCenterQuality = "complete" | "limited" | "unknown";

export interface ReportCenterVersion {
  report_id: string;
  revision: number;
  schema_version: string;
  definition_id: string;
  report_family: string;
  report_profile_id: string;
  report_profile_revision: number;
  title: string;
  granularity: string;
  period_mode: string;
  period_label: string;
  period_start: string;
  period_end_exclusive: string;
  quality: ReportCenterQuality;
  limitation_codes: string[];
  material_limitations: string[];
  data_as_of: string;
  created_at: string;
  created_by: string;
  status: ReportCenterStatus;
  is_latest: boolean;
  is_archived: boolean;
  legacy_read_only: boolean;
  available_formats: Array<"html" | "pdf" | "xlsx" | "csv">;
}

export interface ReportCenterGroup {
  group_key: string;
  definition_id: string;
  report_family: string;
  title: string;
  granularity: string;
  period_mode: string;
  period_label: string;
  period_start: string;
  period_end_exclusive: string;
  latest: ReportCenterVersion;
  versions: ReportCenterVersion[];
}

export interface ReportCenterPage {
  items: ReportCenterGroup[];
  page: number;
  page_size: number;
  total_groups: number;
  total_versions: number;
  integrity_failure_count: number | null;
}

export interface HistoricalAnalysisOutputRef {
  artifact_id: string;
  artifact_schema_version: "analysis-output-envelope.v2";
  revision: number;
  artifact_hash: string;
}

export interface HistoricalAnalysisSummary {
  analysis_output_ref: HistoricalAnalysisOutputRef;
  metric_ids: string[];
  dimension_ids: string[];
  outcome: "deliverable" | "deliverable_with_limitations";
  limitation_codes: string[];
  data_as_of: string | null;
  produced_at: string;
}

export interface HistoricalAnalysisList {
  items: HistoricalAnalysisSummary[];
}

export interface ReportCenterQuery {
  page?: number;
  pageSize?: number;
  family?: string;
  granularity?: string;
  periodMode?: string;
  periodStartFrom?: string;
  periodStartTo?: string;
  status?: ReportCenterStatus;
  owner?: string;
  archived?: boolean;
  q?: string;
}

export interface ReportExportJob {
  artifact_id: string;
  report_id: string;
  report_title?: string;
  report_revision: number | null;
  format: ReportExportFormat;
  status: "queued" | "running" | "ready" | "denied" | "failed";
  created_at: string;
  created_by: string;
  file_size_bytes: number;
  row_count: number | null;
  snapshot_content_hash: string | null;
  artifact_sha256: string | null;
  media_type: string | null;
  error_message: string | null;
}

export interface ReportExportArtifact {
  artifact_id: string;
  report_id: string;
  format: ReportExportFormat;
  file_size_bytes: number;
  content_hash: string;
  created_at: string;
  created_by: string;
  row_count: number | null;
  status: "queued" | "running" | "ready" | "denied" | "failed";
  snapshot_content_hash?: string | null;
  render_input_hash?: string | null;
  template_id?: string | null;
  template_version?: string | null;
  renderer_version?: string | null;
  artifact_sha256?: string | null;
  media_type?: string | null;
  byte_size?: number | null;
  artifact_rendered_at?: string | null;
  artifact_requested_by?: string | null;
  error_message?: string | null;
}

export interface ReportPreviewHeader {
  report_id: string;
  title: string;
  subtitle: string;
  report_type: string;
  period_label: string;
  period_start: string;
  period_end: string;
  data_as_of: string;
  source_name: string;
  source_version: string;
  snapshot_content_hash: string;
  trace_id: string | null;
  report_created_at: string;
  report_created_by: string;
  report_created_by_role: string;
}

export interface ReportPreviewKpi {
  metric_id: string;
  label: string;
  raw_decimal_string: string | null;
  display_value: string;
  unit: string | null;
  comparison_value: string | null;
  comparison_rate: string | null;
  status: string;
}

export interface ReportPreviewChartSeries {
  name: string;
  decimal_values: string[];
  display_values: string[];
}

export interface ReportPreviewChart {
  chart_id: string;
  title: string;
  chart_type: "line" | "bar" | "pie" | "table";
  labels: string[];
  series: ReportPreviewChartSeries[];
  unit: string | null;
  x_axis_label: string | null;
  y_axis_label: string | null;
  render_warning: string | null;
}

export interface ReportPreviewTable {
  table_id: string;
  title: string;
  columns: string[];
  rows: unknown[][];
  total_rows: number;
  is_detail: boolean;
  render_warning: string | null;
}

export interface ReportPreviewModel {
  schema_version: number;
  template_id: string;
  template_version: string;
  renderer_version: string;
  render_input_hash: string;
  report: ReportPreviewHeader;
  executive_summary: { narrative: string; limitations: string[] };
  kpis: ReportPreviewKpi[];
  charts: ReportPreviewChart[];
  tables: ReportPreviewTable[];
  detail: {
    available: boolean;
    unavailable_reason: string | null;
    frozen_row_count: number;
    columns: string[];
    preview_rows: unknown[][];
  };
  data_as_of: string;
  source: Record<string, unknown>;
  limitations: string[];
}

export interface ReportExportOptions {
  headers?: HeadersInit;
  signal?: AbortSignal;
}

export interface ReportRequestRecovery {
  request_id: string;
  report_id: string;
  revision: number;
  secure_report_path: string;
}

export type ReportInteractionState = import("@shared/reporting").ReportInteractionStateV1;

export async function listReportInteractionTasks(sessionId: string, options: ReportExportOptions = {}): Promise<ReportInteractionState[]> {
  return parseJson(await fetch(`/api/reports/tasks?session_id=${encodeURIComponent(sessionId)}`, { headers: { Accept: "application/json", ...options.headers }, signal: options.signal }));
}

export async function reportInteractionState(requestId: string, options: ReportExportOptions = {}): Promise<ReportInteractionState> {
  return parseJson(await fetch(`/api/reports/tasks/by-request/${encodeURIComponent(requestId)}`, { headers: { Accept: "application/json", ...options.headers }, signal: options.signal }));
}

export async function cancelReportInteraction(requestId: string, options: ReportExportOptions = {}): Promise<ReportInteractionState> {
  return parseJson(await fetch(`/api/reports/tasks/by-request/${encodeURIComponent(requestId)}/cancel`, { method: "POST", headers: { Accept: "application/json", ...options.headers }, signal: options.signal }));
}

export async function retryReportInteraction(requestId: string, options: ReportExportOptions = {}): Promise<ReportRequestRecovery> {
  return parseJson(await fetch(`/api/reports/tasks/by-request/${encodeURIComponent(requestId)}/retry`, { method: "POST", headers: { Accept: "application/json", ...options.headers }, signal: options.signal }));
}

export async function recoverCompletedReport(requestId: string, apiKey: string, signal: AbortSignal, maxAttempts = 12): Promise<ReportRequestRecovery | null> {
  for (let attempt = 0; attempt < maxAttempts && !signal.aborted; attempt += 1) {
    try {
      return await recoverReportByRequest(requestId, { headers: apiKey ? { "X-API-Key": apiKey } : undefined, signal });
    } catch (error) {
      if (!(error instanceof ReportExportApiError) || error.status !== 404) return null;
      if (attempt < maxAttempts - 1) await reportPollDelay(500, signal);
    }
  }
  return null;
}

export function reportPollDelay(milliseconds: number, signal: AbortSignal): Promise<void> {
  return new Promise(resolve => {
    if (signal.aborted) return resolve();
    const finish = () => { clearTimeout(timer); signal.removeEventListener("abort", finish); resolve(); };
    const timer = setTimeout(finish, milliseconds);
    signal.addEventListener("abort", finish, { once: true });
  });
}

export class ReportExportApiError extends Error {
  constructor(
    message: string,
    readonly status: number,
  ) {
    super(message);
    this.name = "ReportExportApiError";
  }
}

export async function listReportCenter(
  query: ReportCenterQuery = {},
  options: ReportExportOptions = {},
): Promise<ReportCenterPage> {
  const params = new URLSearchParams();
  if (query.page !== undefined) params.set("page", String(query.page));
  if (query.pageSize !== undefined) params.set("page_size", String(query.pageSize));
  if (query.family) params.set("family", query.family);
  if (query.granularity) params.set("granularity", query.granularity);
  if (query.periodMode) params.set("period_mode", query.periodMode);
  if (query.periodStartFrom) params.set("period_start_from", query.periodStartFrom);
  if (query.periodStartTo) params.set("period_start_to", query.periodStartTo);
  if (query.status) params.set("status", query.status);
  if (query.owner) params.set("owner", query.owner);
  if (query.archived !== undefined) params.set("archived", String(query.archived));
  if (query.q?.trim()) params.set("q", query.q.trim());
  const suffix = params.size ? `?${params.toString()}` : "";
  const response = await fetch(`/api/reports/center${suffix}`, {
    headers: { Accept: "application/json", ...options.headers },
    signal: options.signal,
  });
  return parseJson<ReportCenterPage>(response);
}

export async function listHistoricalAnalyses(
  options: ReportExportOptions = {},
): Promise<HistoricalAnalysisSummary[]> {
  const response = await fetch("/api/reports/analysis-outputs", {
    headers: { Accept: "application/json", ...options.headers },
    signal: options.signal,
  });
  return (await parseJson<HistoricalAnalysisList>(response)).items;
}

export async function listReportExportJobs(
  reportId?: string,
  options: ReportExportOptions = {},
): Promise<ReportExportJob[]> {
  const query = reportId ? `?report_id=${encodeURIComponent(reportId)}` : "";
  const response = await fetch(`/api/reports/export-jobs${query}`, {
    headers: { Accept: "application/json", ...options.headers },
    signal: options.signal,
  });
  return (await parseJson<{ items: ReportExportJob[] }>(response)).items;
}

export async function setReportArchived(
  reportId: string,
  archived: boolean,
  options: ReportExportOptions = {},
): Promise<{ report_id: string; archived: boolean }> {
  const response = await fetch(`/api/reports/${encodeURIComponent(reportId)}/archive`, {
    method: "POST",
    headers: {
      Accept: "application/json",
      "Content-Type": "application/json",
      ...options.headers,
    },
    body: JSON.stringify({ archived }),
    signal: options.signal,
  });
  return parseJson(response);
}

export async function recoverReportByRequest(
  requestId: string,
  options: ReportExportOptions = {},
): Promise<ReportRequestRecovery> {
  const response = await fetch(`/api/reports/by-request/${encodeURIComponent(requestId)}`, {
    headers: { Accept: "application/json", ...options.headers },
    signal: options.signal,
  });
  return parseJson<ReportRequestRecovery>(response);
}

export async function createReportCenterExport(
  report: ReportCenterVersion,
  format: "html" | "pdf" | "xlsx" | "csv",
  options: ReportExportOptions = {},
): Promise<ReportExportArtifact> {
  const response = await fetch(
    `/api/reports/${encodeURIComponent(report.report_id)}/export?revision=${report.revision}`,
    {
      method: "POST",
      headers: {
        Accept: "application/json",
        "Content-Type": "application/json",
        ...options.headers,
      },
      body: JSON.stringify({ format }),
      signal: options.signal,
    },
  );
  return parseJson<ReportExportArtifact>(response);
}

export async function getReportCenterPreviewHtml(
  report: ReportCenterVersion,
  options: ReportExportOptions = {},
): Promise<string> {
  const response = await fetch(
    `/api/reports/${encodeURIComponent(report.report_id)}/preview.html?revision=${report.revision}`,
    {
      headers: { Accept: "text/html", ...options.headers },
      signal: options.signal,
    },
  );
  if (!response.ok)
    throw new ReportExportApiError(await responseMessage(response), response.status);
  return response.text();
}

export async function listReportSnapshots(
  options: ReportExportOptions = {},
): Promise<ReportSnapshotSummary[]> {
  return (await listReportSnapshotsWithIntegrity(options)).reports;
}

export async function listReportSnapshotsWithIntegrity(
  options: ReportExportOptions = {},
): Promise<ReportSnapshotListResult> {
  const response = await fetch("/api/reports", {
    headers: { Accept: "application/json", ...options.headers },
    signal: options.signal,
  });
  const values = await parseJson<unknown[]>(response);
  const rawCount = response.headers.get("X-Report-Integrity-Failure-Count");
  const parsedCount = rawCount === null ? null : Number.parseInt(rawCount, 10);
  return {
    reports: values.map(normalizeReportSnapshot),
    integrityFailureCount:
      parsedCount !== null && Number.isFinite(parsedCount) ? parsedCount : null,
  };
}

export async function createReportExport(
  report: ReportSnapshotSummary,
  format: ReportExportFormat,
  options: ReportExportOptions = {},
): Promise<ReportExportArtifact> {
  const response = await fetch(`/api/reports/${encodeURIComponent(report.report_id)}/export`, {
    method: "POST",
    headers: {
      Accept: "application/json",
      "Content-Type": "application/json",
      ...options.headers,
    },
    body: JSON.stringify({ format, role: report.created_by_role, created_by: report.created_by }),
    signal: options.signal,
  });
  return parseJson<ReportExportArtifact>(response);
}

export async function createReportExportById(
  reportId: string,
  format: ReportExportFormat,
  options: ReportExportOptions = {},
): Promise<ReportExportArtifact> {
  const response = await fetch(`/api/reports/${encodeURIComponent(reportId)}/export`, {
    method: "POST",
    headers: {
      Accept: "application/json",
      "Content-Type": "application/json",
      ...options.headers,
    },
    body: JSON.stringify({ format }),
    signal: options.signal,
  });
  return parseJson<ReportExportArtifact>(response);
}

export async function getReportExportStatus(
  reportId: string,
  artifactId: string,
  options: ReportExportOptions = {},
): Promise<ReportExportArtifact> {
  const response = await fetch(
    `/api/reports/${encodeURIComponent(reportId)}/export/${encodeURIComponent(artifactId)}`,
    {
      headers: { Accept: "application/json", ...options.headers },
      signal: options.signal,
    },
  );
  return parseJson<ReportExportArtifact>(response);
}

export async function getReportPreview(
  reportId: string,
  options: ReportExportOptions = {},
): Promise<ReportPreviewModel> {
  const response = await fetch(`/api/reports/${encodeURIComponent(reportId)}/preview`, {
    headers: { Accept: "application/json", ...options.headers },
    signal: options.signal,
  });
  return parseJson<ReportPreviewModel>(response);
}

export async function getReportPreviewHtml(
  reportId: string,
  options: ReportExportOptions = {},
): Promise<string> {
  const response = await fetch(`/api/reports/${encodeURIComponent(reportId)}/preview.html`, {
    headers: { Accept: "text/html", ...options.headers },
    signal: options.signal,
  });
  if (!response.ok)
    throw new ReportExportApiError(await responseMessage(response), response.status);
  return response.text();
}

export async function downloadReportExport(
  artifact: Pick<ReportExportArtifact, "report_id" | "artifact_id">,
  options: ReportExportOptions = {},
): Promise<void> {
  const response = await fetch(
    `/api/reports/${encodeURIComponent(artifact.report_id)}/export/${encodeURIComponent(artifact.artifact_id)}/download`,
    { headers: options.headers, signal: options.signal },
  );
  if (!response.ok)
    throw new ReportExportApiError(await responseMessage(response), response.status);
  const blobUrl = URL.createObjectURL(await response.blob());
  const anchor = document.createElement("a");
  anchor.href = blobUrl;
  anchor.download =
    dispositionFilename(response.headers.get("content-disposition")) ?? "业务报告导出";
  anchor.click();
  URL.revokeObjectURL(blobUrl);
}

async function parseJson<T>(response: Response): Promise<T> {
  if (!response.ok)
    throw new ReportExportApiError(await responseMessage(response), response.status);
  return (await response.json()) as T;
}

async function responseMessage(response: Response): Promise<string> {
  const body = await response.text();
  if (!body) return `导出请求失败（HTTP ${response.status}）`;
  try {
    const parsed = JSON.parse(body) as {
      code?: unknown;
      message?: unknown;
      detail?: unknown;
    };
    if (typeof parsed.message === "string") return parsed.message;
    if (typeof parsed.detail === "string") return parsed.detail;
    if (isRecord(parsed.detail) && typeof parsed.detail.message === "string") {
      return parsed.detail.message;
    }
    return `导出请求失败（HTTP ${response.status}）`;
  } catch {
    return body;
  }
}

function normalizeReportSnapshot(value: unknown): ReportSnapshotSummary {
  if (!isRecord(value)) throw new Error("报告快照响应格式无效");
  if (typeof value.report_id === "string") return value as unknown as ReportSnapshotSummary;
  const period = value.reporting_period;
  const creator = value.creator_provenance;
  if (
    typeof value.report_snapshot_id !== "string" ||
    typeof value.report_kind !== "string" ||
    typeof value.content_hash !== "string" ||
    !isRecord(period) ||
    !isRecord(creator) ||
    typeof period.period_start !== "string" ||
    typeof period.period_end !== "string" ||
    typeof creator.created_at !== "string" ||
    typeof creator.actor_ref !== "string" ||
    typeof creator.role_id !== "string"
  ) {
    throw new Error("报告快照响应格式无效");
  }
  return {
    report_id: value.report_snapshot_id,
    report_type: value.report_kind === "fixed_sales_monthly" ? "sales_summary" : "analysis_result",
    period_type: "month",
    period_start: period.period_start,
    period_end: period.period_end,
    data_as_of: String(value.data_as_of),
    created_at: creator.created_at,
    created_by: creator.actor_ref,
    created_by_role: creator.role_id,
    status: "ready",
    content_hash: value.content_hash,
    is_latest: true,
  };
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

function dispositionFilename(value: string | null): string | null {
  if (!value) return null;
  const encoded = /filename\*=utf-8''([^;]+)/i.exec(value)?.[1];
  if (encoded) return decodeURIComponent(encoded);
  return /filename="?([^";]+)"?/i.exec(value)?.[1] ?? null;
}
