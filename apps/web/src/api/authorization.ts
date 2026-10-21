import type {
  AssignUserRoleInput,
  CapabilityDefinition,
  CreateRoleInput,
  DeleteArchivedRoleInputV1,
  ReplaceRoleCapabilitiesInput,
  RevokeUserRoleInput,
  RoleCapabilityResponse,
  RoleChangePreview,
  RoleChangePreviewInput,
  RoleDetail,
  RoleListResponse,
  RoleMemberResponse,
  RoleStatusChangeInput,
  UpdateRoleInput,
  UpdateUserRoleAssignmentInput,
  UserRoleAssignmentSummary,
  UserRoleAssignmentResponse,
  UserRoleChangePreviewInput,
} from "@/types/authorization";

interface StructuredAuthorizationError {
  code?: string;
  message?: string;
  blockers?: Array<{ code: string; message: string }>;
  current_version?: number;
}

export class AuthorizationApiError extends Error {
  constructor(
    message: string,
    readonly status: number,
    readonly code?: string,
    readonly blockers: Array<{ code: string; message: string }> = [],
    readonly currentVersion?: number,
  ) {
    super(message);
    this.name = "AuthorizationApiError";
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
    let code: string | undefined;
    let blockers: Array<{ code: string; message: string }> = [];
    let currentVersion: number | undefined;
    try {
      const payload = (await response.json()) as {
        detail?: string | StructuredAuthorizationError;
      };
      if (typeof payload.detail === "string") message = payload.detail;
      else if (payload.detail) {
        message = payload.detail.message || message;
        code = payload.detail.code;
        blockers = payload.detail.blockers ?? [];
        currentVersion = payload.detail.current_version;
      }
    } catch {
      // Preserve the stable fallback for non-JSON proxy responses.
    }
    throw new AuthorizationApiError(message, response.status, code, blockers, currentVersion);
  }
  if (response.status === 204) return undefined as T;
  return (await response.json()) as T;
}

const rolePath = (roleId: string) => `/api/admin/roles/${encodeURIComponent(roleId)}`;
const userRolePath = (userId: string, roleId?: string) =>
  `/api/admin/users/${encodeURIComponent(userId)}/roles${
    roleId === undefined ? "" : `/${encodeURIComponent(roleId)}`
  }`;

export const authorizationApi = {
  listCapabilities: () => request<CapabilityDefinition[]>("/api/admin/capabilities"),
  listRoles: (archived = false) => request<RoleListResponse>(`/api/admin/roles${archived ? "?archived=true" : ""}`),
  createRole: (payload: CreateRoleInput) =>
    request<RoleDetail>("/api/admin/roles", {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  getRole: (roleId: string) => request<RoleDetail>(rolePath(roleId)),
  updateRole: (roleId: string, payload: UpdateRoleInput) =>
    request<RoleDetail>(rolePath(roleId), {
      method: "PATCH",
      body: JSON.stringify(payload),
    }),
  activateRole: (roleId: string, payload: RoleStatusChangeInput) =>
    request<RoleDetail>(`${rolePath(roleId)}/activate`, {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  deactivateRole: (roleId: string, payload: RoleStatusChangeInput) =>
    request<RoleDetail>(`${rolePath(roleId)}/deactivate`, {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  archiveRole: (roleId: string, payload: RoleStatusChangeInput) =>
    request<RoleDetail>(`${rolePath(roleId)}/archive`, { method: "POST", body: JSON.stringify(payload) }),
  restoreRole: (roleId: string, payload: RoleStatusChangeInput) =>
    request<RoleDetail>(`${rolePath(roleId)}/restore`, { method: "POST", body: JSON.stringify(payload) }),
  deleteRole: (roleId: string, payload: DeleteArchivedRoleInputV1) =>
    request<void>(rolePath(roleId), { method: "DELETE", body: JSON.stringify(payload) }),
  getRoleCapabilities: (roleId: string) =>
    request<RoleCapabilityResponse>(`${rolePath(roleId)}/capabilities`),
  replaceRoleCapabilities: (roleId: string, payload: ReplaceRoleCapabilitiesInput) =>
    request<RoleCapabilityResponse>(`${rolePath(roleId)}/capabilities`, {
      method: "PUT",
      body: JSON.stringify(payload),
    }),
  listRoleUsers: (roleId: string) =>
    request<RoleMemberResponse>(`${rolePath(roleId)}/users`),
  listUserRoles: (userId: string) =>
    request<UserRoleAssignmentResponse>(userRolePath(userId)),
  assignUserRole: (userId: string, payload: AssignUserRoleInput) =>
    request<UserRoleAssignmentSummary>(userRolePath(userId), {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  updateUserRole: (
    userId: string,
    roleId: string,
    payload: UpdateUserRoleAssignmentInput,
  ) =>
    request<UserRoleAssignmentSummary>(userRolePath(userId, roleId), {
      method: "PATCH",
      body: JSON.stringify(payload),
    }),
  revokeUserRole: (userId: string, roleId: string, payload: RevokeUserRoleInput) =>
    request<UserRoleAssignmentSummary>(userRolePath(userId, roleId), {
      method: "DELETE",
      body: JSON.stringify(payload),
    }),
  previewRoleChange: (roleId: string, payload: RoleChangePreviewInput) =>
    request<RoleChangePreview>(`${rolePath(roleId)}/change-preview`, {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  previewUserRoleChange: (
    userId: string,
    roleId: string,
    payload: UserRoleChangePreviewInput,
  ) =>
    request<RoleChangePreview>(`${userRolePath(userId, roleId)}/change-preview`, {
      method: "POST",
      body: JSON.stringify(payload),
    }),
};
