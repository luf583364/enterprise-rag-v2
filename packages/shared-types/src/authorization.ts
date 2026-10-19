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

export interface AuthorizationAccessContextV1 {
  user_id: string;
  status: "ACTIVE" | "DISABLED" | "ARCHIVED";
  roles: string[];
  capabilities: CapabilityKey[];
  authorization_revision: number;
}

export interface RoleArchiveMetadataV1 {
  archived_at?: string | null;
}

export interface RoleLifecycleInputV1 {
  expected_version: number;
  reason: string;
}

export interface DeleteArchivedRoleInputV1 extends RoleLifecycleInputV1 {
  confirm_key: string;
}
