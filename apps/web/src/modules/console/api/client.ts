import { useAuthStore } from "@/stores/auth";

import { ConsoleApiError } from "@/modules/console/api/types";

function assertConsoleApiPath(path: string): void {
  if (!path.startsWith("/api/admin/") && !path.startsWith("/api/observability/")) {
    throw new ConsoleApiError("error", `Console API path is not allowed: ${path}`);
  }
}

function mergeHeaders(headers?: HeadersInit, json = true): HeadersInit {
  const auth = useAuthStore();
  return {
    ...(json ? { "Content-Type": "application/json" } : {}),
    ...auth.authHeaders(),
    ...(headers ?? {}),
  };
}

export async function consoleFetchJson<T>(path: string, init?: RequestInit): Promise<T> {
  assertConsoleApiPath(path);

  const response = await fetch(path, {
    ...init,
    credentials: "include",
    headers: mergeHeaders(init?.headers, init?.body instanceof FormData ? false : true),
  });

  if (response.status === 401) {
    useAuthStore().clearSession();
    throw new ConsoleApiError("permission-denied", "登录会话已失效，请重新登录。", response.status);
  }

  if (response.status === 403) {
    throw new ConsoleApiError("permission-denied", "当前账号没有执行此操作的权限。", response.status);
  }

  if (response.status === 404) {
    throw new ConsoleApiError("error", "后端控制台接口尚未实现。", response.status);
  }

  if (!response.ok) {
    const message = await response.text();
    throw new ConsoleApiError("error", message || `请求失败：HTTP ${response.status}`, response.status);
  }

  return (await response.json()) as T;
}
