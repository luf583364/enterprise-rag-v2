export interface ReportNotification {
  delivery_record_id: string;
  delivery_revision: number;
  opened_at: string | null;
  body: {
    report_name: string;
    period: string;
    data_as_of: string;
    status: "complete" | "limited" | "corrected_complete" | "corrected_limited";
    material_limitations: string[];
    secure_link: string;
  };
}

export interface ReportNotificationOpen {
  notification: ReportNotification;
  report_snapshot_id: string;
  report_snapshot_revision: number;
  secure_report_path: string;
}

export async function listReportNotifications(): Promise<{
  items: ReportNotification[];
  unread_count: number;
}> {
  return request("/api/report-notifications");
}

export async function openReportNotification(deliveryRecordId: string) {
  return request<ReportNotificationOpen>(
    `/api/report-notifications/${encodeURIComponent(deliveryRecordId)}/open`,
    { method: "POST" },
  );
}

async function request<T>(url: string, init: RequestInit = {}): Promise<T> {
  const response = await fetch(url, {
    ...init,
    headers: { Accept: "application/json", ...init.headers },
  });
  if (!response.ok) {
    const body = (await response.json().catch(() => ({}))) as { detail?: string };
    throw new Error(body.detail || `报告通知请求失败（HTTP ${response.status}）`);
  }
  return (await response.json()) as T;
}
