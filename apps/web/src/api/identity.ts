import type {
  AccessContext,
  CreateUserInput,
  CreateDepartmentInput,
  CreateDepartmentMembershipInput,
  Department,
  DepartmentMembership,
  IdentitySession,
  IdentityUser,
  PurgeEligibility,
  PurgeResult,
  UpdatePreferencesInput,
  UpdateOwnProfileInput,
  UpdateDepartmentInput,
  UpdateDepartmentMembershipInput,
  UpdateUserInput,
  UserActivity,
  UserDirectoryResponse,
  UserPreferences,
  UserStatus,
} from "@/types/identity";

interface StructuredIdentityError {
  code?: string;
  message?: string;
  eligibility?: PurgeEligibility;
}

export class IdentityApiError extends Error {
  constructor(
    message: string,
    readonly status: number,
    readonly code?: string,
    readonly eligibility?: PurgeEligibility,
  ) {
    super(message);
    this.name = "IdentityApiError";
  }
}

export async function requestIdentityJson<T>(path: string, init: RequestInit = {}): Promise<T> {
  const response = await fetch(path, {
    ...init,
    credentials: "include",
    headers: {
      ...(init.body === undefined || init.body instanceof FormData ? {} : { "Content-Type": "application/json" }),
      ...(init.headers ?? {}),
    },
  });
  if (!response.ok) {
    let message = `请求失败（HTTP ${response.status}）`;
    let code: string | undefined;
    let eligibility: PurgeEligibility | undefined;
    try {
      const payload = (await response.json()) as {
        detail?: string | Array<{ msg?: string }> | StructuredIdentityError;
      };
      if (typeof payload.detail === "string") message = payload.detail;
      if (Array.isArray(payload.detail)) {
        message = payload.detail.map((item) => item.msg).filter(Boolean).join("；") || message;
      }
      if (payload.detail && !Array.isArray(payload.detail) && typeof payload.detail === "object") {
        const detail = payload.detail as StructuredIdentityError;
        message = detail.message || message;
        code = detail.code;
        eligibility = detail.eligibility;
      }
    } catch {
      // Keep the stable fallback when a proxy returns a non-JSON error page.
    }
    throw new IdentityApiError(message, response.status, code, eligibility);
  }
  return (await response.json()) as T;
}

const request = requestIdentityJson;

export const identityApi = {
  login: (username: string, password: string) =>
    request<{ user: IdentityUser }>("/api/auth/login", {
      method: "POST",
      body: JSON.stringify({ username, password }),
    }),
  me: () => request<IdentityUser>("/api/auth/me"),
  accessContext: (signal?: AbortSignal) => request<AccessContext>("/api/auth/me/access-context", { signal }),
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
  listUsers: (params: { status?: "ALL" | UserStatus; query?: string; page?: number; pageSize?: number } = {}) => {
    const query = new URLSearchParams({
      status: params.status ?? "ALL",
      page: String(params.page ?? 1),
      page_size: String(params.pageSize ?? 50),
    });
    if (params.query?.trim()) query.set("q", params.query.trim());
    return request<UserDirectoryResponse>(`/api/admin/users?${query.toString()}`);
  },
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
  listUserDepartmentMemberships: (userId: string) =>
    request<DepartmentMembership[]>(
      `/api/admin/users/${encodeURIComponent(userId)}/memberships`,
    ),
  createUserDepartmentMembership: (userId: string, payload: CreateDepartmentMembershipInput) =>
    request<DepartmentMembership>(
      `/api/admin/users/${encodeURIComponent(userId)}/memberships`,
      { method: "POST", body: JSON.stringify(payload) },
    ),
  updateUserDepartmentMembership: (
    userId: string,
    membershipId: string,
    payload: UpdateDepartmentMembershipInput,
  ) =>
    request<DepartmentMembership>(
      `/api/admin/users/${encodeURIComponent(userId)}/memberships/${encodeURIComponent(membershipId)}`,
      { method: "PATCH", body: JSON.stringify(payload) },
    ),
  deactivateUser: (userId: string, reason: string) =>
    lifecycleAction(userId, "deactivate", reason),
  reactivateUser: (userId: string, reason: string) =>
    lifecycleAction(userId, "reactivate", reason),
  archiveUser: (userId: string, reason: string) => lifecycleAction(userId, "archive", reason),
  restoreUser: (userId: string, reason: string) => lifecycleAction(userId, "restore", reason),
  getPurgeEligibility: (userId: string) =>
    request<PurgeEligibility>(
      `/api/admin/users/${encodeURIComponent(userId)}/purge-eligibility`,
    ),
  purgeUser: (userId: string, usernameConfirmation: string, reason: string) =>
    request<PurgeResult>(`/api/admin/users/${encodeURIComponent(userId)}`, {
      method: "DELETE",
      body: JSON.stringify({ username_confirmation: usernameConfirmation, reason }),
    }),
  resetPassword: (userId: string, newPassword: string) =>
    request<IdentityUser>(`/api/admin/users/${encodeURIComponent(userId)}/reset-password`, {
      method: "POST",
      body: JSON.stringify({ new_password: newPassword }),
    }),
};

function lifecycleAction(
  userId: string,
  action: "deactivate" | "reactivate" | "archive" | "restore",
  reason: string,
): Promise<IdentityUser> {
  return request<IdentityUser>(
    `/api/admin/users/${encodeURIComponent(userId)}/${action}`,
    { method: "POST", body: JSON.stringify({ reason }) },
  );
}
