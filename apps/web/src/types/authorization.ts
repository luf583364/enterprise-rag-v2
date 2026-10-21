import type { CapabilityKey, UserStatus } from "@/types/identity";
import type { RoleArchiveMetadataV1, RoleLifecycleInputV1 } from "@shared/authorization";
export type { DeleteArchivedRoleInputV1 } from "@shared/authorization";

export type RoleType = "BUILTIN" | "CUSTOM";
export type RoleStatus = "ACTIVE" | "DISABLED";
export type CapabilityRiskLevel = "LOW" | "MEDIUM" | "HIGH" | "CRITICAL";
export interface AuthorizationRoleReference {
  key: string;
  name: string;
  type: RoleType;
}

export interface RoleReference extends AuthorizationRoleReference {
  id: string;
  status: RoleStatus;
  protected: boolean;
}

export interface CapabilityDefinition {
  key: CapabilityKey;
  module: string;
  name: string;
  description: string;
  risk_level: CapabilityRiskLevel;
  builtin: boolean;
}

export interface RoleActionAvailability {
  allowed: boolean;
  reason: string | null;
}

export interface RoleSummary extends RoleArchiveMetadataV1 {
  id: string;
  key: string;
  name: string;
  description: string;
  type: RoleType;
  status: RoleStatus;
  protected: boolean;
  version: number;
  capability_count: number;
  member_count: number;
  created_by: string;
  created_at: string;
  updated_at: string;
  actions?: Partial<
    Record<"edit" | "activate" | "deactivate" | "set_capabilities" | "archive" | "restore" | "delete", RoleActionAvailability>
  >;
}

export type RoleDetail = RoleSummary;

export interface RoleListResponse {
  items: RoleSummary[];
  archive_enabled?: boolean;
}

export interface RoleCapabilityResponse {
  role: RoleSummary;
  capabilities: CapabilityDefinition[];
}

export interface UserRoleAssignmentSummary {
  assignment_id: string;
  user_id: string;
  role: RoleReference;
  valid_from: string | null;
  valid_until: string | null;
  assigned_by: string;
  reason: string;
  created_at: string;
  updated_at: string;
  effective: boolean;
}

export interface RoleMember {
  username: string;
  display_name: string;
  user_id: string;
  status: UserStatus;
  assignment: UserRoleAssignmentSummary;
}

export interface RoleMemberResponse {
  items: RoleMember[];
  total: number;
}

export interface UserRoleAssignmentResponse {
  user_id: string;
  status: UserStatus;
  roles: RoleReference[];
  assignments: UserRoleAssignmentSummary[];
  capabilities: CapabilityKey[];
  authorization_revision: number;
  compatibility_role: "admin" | "analyst" | "viewer";
}

export interface CreateRoleInput {
  key: string;
  name: string;
  description?: string;
  capability_keys: CapabilityKey[];
  reason: string;
}

export interface UpdateRoleInput {
  name?: string;
  description?: string | null;
  expected_version: number;
  reason: string;
}

export type RoleStatusChangeInput = RoleLifecycleInputV1;

export interface ReplaceRoleCapabilitiesInput extends RoleStatusChangeInput {
  capability_keys: CapabilityKey[];
}

export interface AssignUserRoleInput {
  role_id: string;
  expected_role_version: number;
  valid_from?: string | null;
  valid_until?: string | null;
  reason: string;
}

export interface RevokeUserRoleInput {
  expected_role_version: number;
  reason: string;
}

export interface UpdateUserRoleAssignmentInput extends RevokeUserRoleInput {
  valid_from?: string | null;
  valid_until?: string | null;
}

export interface RoleChangePreviewInput {
  action: "SET_CAPABILITIES" | "DEACTIVATE";
  capability_keys?: CapabilityKey[];
}

export interface UserRoleChangePreviewInput {
  action: "REVOKE" | "UPDATE_VALIDITY";
  valid_from?: string | null;
  valid_until?: string | null;
}

export interface AuthorizationBlocker {
  code: string;
  message: string;
}

export interface RoleChangePreview {
  allowed: boolean;
  affected_users: number;
  active_users: number;
  inactive_users: number;
  added_capabilities: CapabilityKey[];
  removed_capabilities: CapabilityKey[];
  affects_platform_manager: boolean;
  blockers: AuthorizationBlocker[];
}
