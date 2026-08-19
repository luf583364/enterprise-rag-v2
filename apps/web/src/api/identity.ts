import type {
  CreateUserInput,
  CreateDepartmentInput,
  Department,
  IdentitySession,
  IdentityUser,
  UpdatePreferencesInput,
  UpdateOwnProfileInput,
  UpdateDepartmentInput,
  UpdateUserInput,
  UserActivity,
  UserPreferences,
} from "@/types/identity";

export class IdentityApiError extends Error {
  constructor(
    message: string,
    readonly status: number,
  ) {
    super(message);
    this.name = "IdentityApiError";
  }
}

async function request<T>(path: string, init: RequestInit = {}): Promise<T> {
  const response = await fetch(path, {
    ...init,
    credentials: "include",
    headers: {
      ...(init.body === undefined ? {} : { "Content-Type": "application/json" }),
      ...(init.headers ?? {}),
    },
  });
  if (!response.ok) {
    let message = `请求失败（HTTP ${response.status}）`;
    try {
      const payload = (await response.json()) as { detail?: string | Array<{ msg?: string }> };
      if (typeof payload.detail === "string") message = payload.detail;
      if (Array.isArray(payload.detail)) {
        message = payload.detail.map((item) => item.msg).filter(Boolean).join("；") || message;
      }
    } catch {
      // Keep the stable fallback when a proxy returns a non-JSON error page.
    }
    throw new IdentityApiError(message, response.status);
  }
  return (await response.json()) as T;
}

export const identityApi = {
  login: (username: string, password: string) =>
    request<{ user: IdentityUser }>("/api/auth/login", {
      method: "POST",
      body: JSON.stringify({ username, password }),
    }),
  me: () => request<IdentityUser>("/api/auth/me"),
  updateOwnProfile: (payload: UpdateOwnProfileInput) =>
    request<IdentityUser>("/api/auth/me", {
      method: "PATCH",
      body: JSON.stringify(payload),
    }),
  listOwnActivity: (limit = 50) =>
    request<UserActivity[]>(`/api/auth/me/activity?limit=${limit}`),
  getOwnPreferences: () => request<UserPreferences>("/api/auth/me/preferences"),
  updateOwnPreferences: (payload: UpdatePreferencesInput) =>
    request<UserPreferences>("/api/auth/me/preferences", {
      method: "PUT",
      body: JSON.stringify(payload),
    }),
  listOwnSessions: () => request<IdentitySession[]>("/api/auth/me/sessions"),
  revokeOwnSession: (sessionId: string) =>
    request<{ ok: boolean; detail: string }>(
      `/api/auth/me/sessions/${encodeURIComponent(sessionId)}`,
      { method: "DELETE" },
    ),
  revokeOtherSessions: () =>
    request<{ revoked: number; detail: string }>("/api/auth/me/sessions/revoke-others", {
      method: "POST",
    }),
  logout: () => request<{ ok: boolean; detail: string }>("/api/auth/logout", { method: "POST" }),
  changePassword: (currentPassword: string, newPassword: string) =>
    request<{ ok: boolean; detail: string }>("/api/auth/change-password", {
      method: "POST",
      body: JSON.stringify({ current_password: currentPassword, new_password: newPassword }),
    }),
  listUsers: () => request<IdentityUser[]>("/api/admin/users"),
  listDepartments: () => request<Department[]>("/api/admin/departments"),
  createDepartment: (payload: CreateDepartmentInput) =>
    request<Department>("/api/admin/departments", {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  updateDepartment: (departmentId: string, payload: UpdateDepartmentInput) =>
    request<Department>(`/api/admin/departments/${encodeURIComponent(departmentId)}`, {
      method: "PATCH",
      body: JSON.stringify(payload),
    }),
  createUser: (payload: CreateUserInput) =>
    request<IdentityUser>("/api/admin/users", {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  updateUser: (userId: string, payload: UpdateUserInput) =>
    request<IdentityUser>(`/api/admin/users/${encodeURIComponent(userId)}`, {
      method: "PATCH",
      body: JSON.stringify(payload),
    }),
  setPrimaryDepartment: (userId: string, departmentId: string) =>
    request<unknown>(
      `/api/admin/users/${encodeURIComponent(userId)}/primary-department`,
      {
        method: "PUT",
        body: JSON.stringify({ department_id: departmentId }),
      },
    ),
  clearPrimaryDepartment: (userId: string) =>
    request<unknown>(
      `/api/admin/users/${encodeURIComponent(userId)}/primary-department`,
      { method: "DELETE" },
    ),
  deactivateUser: (userId: string) =>
    request<IdentityUser>(`/api/admin/users/${encodeURIComponent(userId)}`, { method: "DELETE" }),
  resetPassword: (userId: string, newPassword: string) =>
    request<IdentityUser>(`/api/admin/users/${encodeURIComponent(userId)}/reset-password`, {
      method: "POST",
      body: JSON.stringify({ new_password: newPassword }),
    }),
};
