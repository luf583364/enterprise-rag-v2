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
    headers: mergeHeaders(init?.headers, init?.body instanceof FormData ? false : true),
  });

  if (response.status === 401 || response.status === 403) {
    useAuthStore().clearApiKey();
    throw new ConsoleApiError("permission-denied", "API key 已失效，请重新输入。", response.status);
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
