import { useAuthStore } from "@/stores/auth";

import { ConsoleApiError } from "@/modules/console/api/types";

function assertConsoleApiPath(path: string): void {
  if (!path.startsWith("/api/admin/") && !path.startsWith("/api/observability/")) {
    throw new ConsoleApiError("error", `Console API path is not allowed: ${path}`);
  }
}

export type ConsoleCredentialMode = "session-and-api-key" | "session-only";

export interface ConsoleFetchOptions {
  credentialMode?: ConsoleCredentialMode;
}

function toHeaderRecord(headers?: HeadersInit): Record<string, string> {
  if (!headers) return {};
  if (headers instanceof Headers) return Object.fromEntries(headers.entries());
  if (Array.isArray(headers)) return Object.fromEntries(headers);
  return { ...headers };
}

function mergeHeaders(
  headers?: HeadersInit,
  json = true,
  credentialMode: ConsoleCredentialMode = "session-and-api-key",
): HeadersInit {
  const auth = useAuthStore();
  const merged: Record<string, string> = {
    ...(json ? { "Content-Type": "application/json" } : {}),
    ...(credentialMode === "session-and-api-key" ? toHeaderRecord(auth.authHeaders()) : {}),
    ...toHeaderRecord(headers),
  };
  if (credentialMode === "session-only") {
    for (const name of Object.keys(merged)) {
      if (name.toLowerCase() === "x-api-key") delete merged[name];
    }
  }
  return merged;
}

export async function consoleFetchJson<T>(
  path: string,
  init?: RequestInit,
  options: ConsoleFetchOptions = {},
): Promise<T> {
  assertConsoleApiPath(path);

  const response = await fetch(path, {
    ...init,
    credentials: "include",
    headers: mergeHeaders(
      init?.headers,
      init?.body instanceof FormData ? false : true,
      options.credentialMode,
    ),
  });

  if (response.status === 401) {
    useAuthStore().clearSession();
    throw new ConsoleApiError("permission-denied", "登录会话已失效，请重新登录。", response.status);
  }

  if (response.status === 403) {
    throw new ConsoleApiError(
      "permission-denied",
      "当前账号没有执行此操作的权限。",
      response.status,
    );
  }

  if (response.status === 404) {
    throw new ConsoleApiError("error", "后端控制台接口尚未实现。", response.status);
  }

  if (!response.ok) {
    const message = await response.text();
    throw new ConsoleApiError(
      "error",
      message || `请求失败：HTTP ${response.status}`,
      response.status,
    );
  }

  return (await response.json()) as T;
}
