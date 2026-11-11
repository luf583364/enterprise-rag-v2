/** notification-center.v1. These are pointers to results, never replacement results. */
export interface NotificationItem {
  id: string;
  kind: "conversation" | "report" | "attachment" | "system";
  status: "complete" | "partial" | "failed" | "info";
  title: string;
  description: string;
  occurred_at: string;
  read: boolean;
  target_id: string;
  session_id: string | null;
  announcement_kind: AnnouncementKind | null;
}
export type AnnouncementKind = "update" | "maintenance" | "incident" | "recovery";
export interface AnnouncementWrite { publication_key: string; kind: AnnouncementKind; title: string; body: string }
export interface AnnouncementDetail { id: string; kind: AnnouncementKind; title: string; body: string; published_at: string }
export interface NotificationList {
  schema_version: "notification-center.v1";
  enabled: boolean;
  items: NotificationItem[];
  unread_count: number;
  truncated: boolean;
  unavailable_sources: "report"[];
}
