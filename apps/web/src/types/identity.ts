import type {
  AuthorizationRoleReference,
  UserRoleAssignmentSummary,
} from "@/types/authorization";

export type UserRole = "admin" | "analyst" | "viewer";
export type UserStatus = "ACTIVE" | "DISABLED" | "ARCHIVED";

export type CapabilityKey =
  | "model_access.read"
  | "model_access.manage"
  | "model_access.publish"
  | "network.external_model.use"
  | "network.web_search.use"
  | "network.egress_grant.manage"
  | "identity.user.read"
  | "identity.user.create"
  | "identity.user.edit"
  | "identity.user.reset_password"
  | "identity.user.deactivate"
  | "identity.user.reactivate"
  | "identity.user.archive"
  | "identity.user.restore"
  | "identity.user.purge"
  | "identity.role.assign"
  | "identity.department.read"
  | "identity.department.manage"
  | "identity.department.assign"
  | "authorization.grant.read"
  | "authorization.grant.manage"
  | "authorization.resource.query_all"
  | "knowledge.query.execute"
  | "knowledge.kb.read"
  | "knowledge.kb.manage"
  | "knowledge.release.read"
  | "knowledge.release.manage"
  | "knowledge.release.publish"
  | "knowledge.release.activate"
  | "business.analytics.execute"
  | "system.platform.manage"
  | "system.runtime.read"
  | "system.audit.read"
  | "system.badcase.read"
  | "system.badcase.manage"
  | "system.mapping.read"
  | "system.mapping.manage"
  | "system.data_policy.read"
  | "system.entity_registry.read"
  | "system.entity_registry.manage"
  | "system.entity_registry.publish"
  | "report.generate"
  | "report.read"
  | "report.export"
  | "report.schedule.manage"
  | "report.template.manage";

export interface AccessContext {
  user_id: string;
  status: UserStatus;
  roles: AuthorizationRoleReference[];
  capabilities: CapabilityKey[];
  authorization_revision: number;
}

export type DepartmentStatus = "ACTIVE" | "INACTIVE";
export type MembershipStatus = "ACTIVE" | "INACTIVE";
export type MembershipType = "PRIMARY" | "SECONDARY";

export interface DepartmentReference {
  department_id: string;
  department_code: string;
  display_name: string;
  status: DepartmentStatus;
}

export interface Department extends DepartmentReference {
  revision: number;
  parent_id: string | null;
  sort_order: number;
}

export interface CreateDepartmentInput {
  department_code: string;
  display_name: string;
  status: DepartmentStatus;
  parent_id?: string | null;
  sort_order?: number;
}

export interface UpdateDepartmentInput {
  expected_revision: number;
  department_code?: string;
  display_name?: string;
  status?: DepartmentStatus;
  parent_id?: string | null;
  sort_order?: number;
}

/**
 * An organizational relationship only. Resource authorization is server-owned
 * and is deliberately not inferred by the browser from this record.
 */
export interface DepartmentMembership {
  membership_id: string;
  user_id: string;
  department_id: string;
  department: DepartmentReference;
  membership_type: MembershipType;
  status: MembershipStatus;
  access_enabled: boolean;
  valid_from: string | null;
  valid_until: string | null;
  assign_reason: string | null;
  revision: number;
}

export interface CreateDepartmentMembershipInput {
  department_id: string;
  membership_type: MembershipType;
  access_enabled: boolean;
  valid_from?: string | null;
  valid_until?: string | null;
  assign_reason?: string | null;
}

export interface UpdateDepartmentMembershipInput {
  expected_revision: number;
  membership_type?: MembershipType;
  status?: MembershipStatus;
  access_enabled?: boolean;
  valid_from?: string | null;
  valid_until?: string | null;
  assign_reason?: string | null;
}

export interface IdentityUser {
  user_id: string;
  username: string;
  display_name: string;
  email: string | null;
  /** Compatibility display label only. Authorization uses primary_department. */
  department: string | null;
  primary_department_id: string | null;
  primary_department: DepartmentReference | null;
  phone: string | null;
  position: string | null;
  timezone: string;
  language: string;
  /** Compatibility projection only. New role writes use role assignments. */
  role: UserRole;
  status: UserStatus;
  is_active: boolean;
  status_changed_at: string | null;
  status_changed_by: string | null;
  must_change_password: boolean;
  failed_login_count: number;
  locked_until: string | null;
  last_login_at: string | null;
  created_at: string | null;
  updated_at: string | null;
}

export interface CreateUserInput {
  username: string;
  display_name: string;
  password: string;
  role?: UserRole;
  email?: string | null;
}

export interface UserActivity {
  activity_id: number;
  action: string;
  module: string;
  outcome: string;
  detail: string;
  ip_address: string | null;
  created_at: string;
  actor_user_id: string | null;
  previous_status: UserStatus | null;
  new_status: UserStatus | null;
  reason: string | null;
}

export interface UserPreferences {
  default_kb_id: string | null;
  page_size: number;
  streaming_output: boolean;
  updated_at: string | null;
}

export interface UpdatePreferencesInput {
  default_kb_id?: string | null;
  page_size?: number;
  streaming_output?: boolean;
}

export interface IdentitySession {
  session_id: string;
  created_at: string;
  expires_at: string;
  last_seen_at: string | null;
  is_current: boolean;
}

/** Self-service subset. `role`/`is_active` are absent by design — privilege
 * changes go through the administrator routes in UpdateUserInput. */
export interface UpdateOwnProfileInput {
  display_name?: string;
  email?: string | null;
  phone?: string | null;
  position?: string | null;
  timezone?: string;
  language?: string;
}

export interface UpdateUserInput {
  display_name?: string;
  role?: UserRole;
  email?: string | null;
  phone?: string | null;
  position?: string | null;
}

export interface UserActionAvailability {
  allowed: boolean;
  reason: string | null;
}

export interface UserDirectoryItem extends IdentityUser {
  /** Effective roles only; inactive/scheduled history remains in role_assignments. */
  roles: AuthorizationRoleReference[];
  /** Server-owned assignment summaries. The browser never derives authorization from dates. */
  role_assignments: UserRoleAssignmentSummary[];
  actions: Record<
    "edit" | "reset_password" | "deactivate" | "reactivate" | "archive" | "restore" | "purge",
    UserActionAvailability
  >;
}

export interface UserDirectoryResponse {
  items: UserDirectoryItem[];
  total: number;
  page: number;
  page_size: number;
  status_counts: { active: number; disabled: number; archived: number };
  active_admin_count: number;
  locked_count: number;
}

export interface PurgeBlocker {
  code: string;
  message: string;
  count: number | null;
  transferable: boolean;
}

export interface PurgeEligibility {
  eligible: boolean;
  target_user_id: string;
  current_status: UserStatus;
  blockers: PurgeBlocker[];
}

export interface PurgeResult {
  purged: true;
  target_user_id: string;
  audit_activity_id: number;
}
