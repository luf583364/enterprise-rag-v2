export type ScheduleStatus = "draft" | "active" | "paused" | "suspended" | "archived";

export interface ArtifactRef {
  schema_version: string;
  artifact_id: string;
  artifact_schema_version: string;
  revision: number;
  artifact_hash: string;
}

export interface ScheduleRecurrence {
  frequency: "daily" | "weekly" | "monthly";
  local_time: string;
  weekday?: number | null;
  day_of_month?: number | null;
}

export interface ReportSchedule {
  schedule_id: string;
  revision: number;
  organization_id: string;
  owner_actor_id: string;
  definition_ref: ArtifactRef;
  template_ref: ArtifactRef;
  recipient_revision_ref: ArtifactRef;
  timezone: string;
  recurrence: ScheduleRecurrence;
  readiness_deadline_minutes: number;
  retry_policy: { max_attempts: number; retry_delay_seconds: number };
  backfill_policy: "latest_only";
  status: ScheduleStatus;
  activation_confirmation: Record<string, unknown> | null;
  suspension_reason_code?: string | null;
  created_at: string;
  archived_at?: string | null;
}

export interface ReportRunProjection {
  run: {
    run_id: string;
    revision: number;
    status: string;
    nominal_period: { period_type: string; period_start: string; period_end: string };
    report_snapshot_ref?: ArtifactRef | null;
    planned_at: string;
    finished_at?: string | null;
  };
  snapshot_quality: "complete" | "limited" | null;
  delivery_status: string;
  export_status: string;
  status_reason?: string | null;
}

export interface ReportScheduleProjection {
  schedule: ReportSchedule;
  definition_name: string;
  pinned_template_ref: ArtifactRef;
  authorized_scope_ref?: { grant_id: string; revision: number } | null;
  version_count: number;
  can_manage: boolean;
  action_reason?: string | null;
  latest_run?: ReportRunProjection | null;
}

export interface ReportScheduleDraft {
  definition_ref: ArtifactRef;
  recurrence: ScheduleRecurrence;
  timezone: string;
  readiness_deadline_minutes: number;
  retry_policy: { max_attempts: number; retry_delay_seconds: number };
  recipient_actor_ids: string[];
}

export interface ReportSchedulePreviewInput {
  expected_revision: number;
  preview_report_snapshot_id: string;
  preview_report_snapshot_revision: number;
}

export interface ReportSchedulePreview {
  schedule_id: string;
  schedule_revision: number;
  definition_ref: ArtifactRef;
  template_ref: ArtifactRef;
  preview_report_snapshot_ref: ArtifactRef;
  authorized_scope_ref: { grant_id: string; revision: number };
  previewed_at: string;
}

export async function listReportSchedules(status?: ScheduleStatus) {
  const query = status ? `?status=${encodeURIComponent(status)}` : "";
  return request<{ items: ReportScheduleProjection[] }>(`/api/report-schedules${query}`);
}

export async function createReportSchedule(body: ReportScheduleDraft) {
  return request<ReportScheduleProjection>("/api/report-schedules", post(body));
}

export async function previewReportSchedule(id: string, body: ReportSchedulePreviewInput) {
  return request<ReportSchedulePreview>(`${path(id)}/preview`, post(body));
}

export async function activateReportSchedule(id: string, body: ReportSchedulePreviewInput) {
  return request<ReportScheduleProjection>(`${path(id)}/activate`, post(body));
}

export async function pauseReportSchedule(id: string, expectedRevision: number) {
  return revisionAction(id, "pause", expectedRevision);
}

export async function resumeReportSchedule(id: string, expectedRevision: number) {
  return revisionAction(id, "resume", expectedRevision);
}

export async function archiveReportSchedule(id: string, expectedRevision: number) {
  return revisionAction(id, "archive", expectedRevision);
}

export async function editReportSchedule(
  id: string,
  body: Omit<ReportScheduleDraft, "definition_ref" | "recipient_actor_ids"> & {
    expected_revision: number;
  },
) {
  return request<ReportScheduleProjection>(`${path(id)}/edit`, post(body));
}

export async function upgradeReportScheduleTemplate(
  id: string,
  expectedRevision: number,
  definitionRef: ArtifactRef,
) {
  return request<ReportScheduleProjection>(
    `${path(id)}/template-upgrade`,
    post({ expected_revision: expectedRevision, definition_ref: definitionRef }),
  );
}

export async function reviseReportScheduleRecipients(
  id: string,
  expectedRevision: number,
  recipientActorIds: string[],
) {
  return request<ReportScheduleProjection>(
    `${path(id)}/recipients`,
    post({ expected_revision: expectedRevision, recipient_actor_ids: recipientActorIds }),
  );
}

export async function listReportScheduleRuns(id: string) {
  return request<{ items: ReportRunProjection[] }>(`${path(id)}/runs`);
}

export async function retryLatestReportBackfill(
  id: string,
  expectedRevision: number,
) {
  return request<{ status: string; reason_code: string; run: unknown | null }>(
    `${path(id)}/retry-latest-backfill`,
    post({ expected_revision: expectedRevision }),
  );
}

async function revisionAction(id: string, action: string, expectedRevision: number) {
  return request<ReportScheduleProjection>(
    `${path(id)}/${action}`,
    post({ expected_revision: expectedRevision }),
  );
}

function path(id: string): string {
  return `/api/report-schedules/${encodeURIComponent(id)}`;
}

function post(body: unknown): RequestInit {
  return {
    method: "POST",
    headers: { "Content-Type": "application/json", Accept: "application/json" },
    body: JSON.stringify(body),
  };
}

async function request<T>(url: string, init: RequestInit = {}): Promise<T> {
  const response = await fetch(url, {
    ...init,
    headers: { Accept: "application/json", ...init.headers },
  });
  if (!response.ok) {
    const body = (await response.json().catch(() => ({}))) as { detail?: string };
    throw new Error(body.detail || `报告计划请求失败（HTTP ${response.status}）`);
  }
  return (await response.json()) as T;
}
