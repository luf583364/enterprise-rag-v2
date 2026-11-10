import type { AnnouncementDetail, AnnouncementWrite, NotificationList } from "@shared/notifications";
export type { AnnouncementDetail, AnnouncementWrite, AnnouncementKind, NotificationItem } from "@shared/notifications";

async function request<T>(path: string, method = "GET", body?: unknown): Promise<T> {
  const response = await fetch(`/api/notifications${path}`, {
    method, headers: { Accept: "application/json", "Content-Type": "application/json" },
    ...(body === undefined ? {} : { body: JSON.stringify(body) }),
  });
  // A pre-notification-center backend retains the original report bell.
  if (path === "/capability" && response.status === 404) return { enabled: false } as T;
  if (!response.ok) {
    const message = response.status === 401 ? "登录状态已失效，请重新登录。"
      : response.status === 403 ? "当前账号无权执行此操作。"
      : response.status === 404 ? "通知已撤回、不可访问，或通知中心尚未启用。"
      : response.status === 409 ? "这条公告已提交过不同内容，请关闭编辑框后重新发布。"
      : "通知服务暂时不可用，请重试。";
    throw new Error(message);
  }
  return response.status === 204 ? undefined as T : response.json();
}
export const notificationApi = {
  capability: () => request<{ enabled: boolean }>("/capability"),
  list: () => request<NotificationList>(""),
  read: (ids: string[]) => request<void>("/read", "POST", { ids }),
  announcement: (id: string) => request<AnnouncementDetail>(`/announcements/${encodeURIComponent(id)}`),
  publish: (body: AnnouncementWrite) => request<AnnouncementDetail>("/announcements", "POST", body),
  withdraw: (id: string) => request<void>(`/announcements/${encodeURIComponent(id)}/withdraw`, "POST", {}),
};
