export type KnowledgeBaseClassificationStatus =
  | "PENDING"
  | "CONFIRMED"
  | "SPLIT_REQUIRED"
  | "EXCLUDED";

export type KnowledgeBaseGrantSubjectType = "DEPARTMENT" | "ORGANIZATION" | "USER";
export type KnowledgeBaseGrantStatus = "ACTIVE" | "INACTIVE" | "REVOKED";

export interface KnowledgeBaseGovernance {
  kb_id: string;
  name: string;
  owner_department_id: string | null;
  classification_status: KnowledgeBaseClassificationStatus;
  governance_revision: number;
}

export interface KnowledgeBaseAccessGrant {
  grant_id: string;
  subject_type: KnowledgeBaseGrantSubjectType;
  subject_id: string;
  knowledge_base_id: string;
  /** V1 rows are backfilled as KNOWLEDGE_BASE; V2 remains shadow-only. */
  resource_type: string;
  capability: "QUERY";
  status: KnowledgeBaseGrantStatus;
  valid_from: string | null;
  valid_until: string | null;
  grant_reason: string | null;
  revoked_at: string | null;
  revoked_by: string | null;
  revision: number;
  created_at: string;
  created_by: string;
  updated_at: string;
  updated_by: string;
}

export interface KnowledgeBaseAccessControl {
  knowledge_base: KnowledgeBaseGovernance;
  grants: KnowledgeBaseAccessGrant[];
}

export interface UpdateKnowledgeBaseGovernanceInput {
  owner_department_id: string | null;
  classification_status: KnowledgeBaseClassificationStatus;
  expected_revision: number;
}

export interface UpdateKnowledgeBaseGrantInput {
  status: KnowledgeBaseGrantStatus;
  expected_revision: number;
  valid_from?: string | null;
  valid_until?: string | null;
  grant_reason?: string | null;
}

export interface UpsertKnowledgeBaseGrantMetadata {
  valid_from?: string | null;
  valid_until?: string | null;
  grant_reason?: string | null;
}

export interface CreateUserKnowledgeBaseGrantInput extends UpsertKnowledgeBaseGrantMetadata {
  valid_until: string;
  grant_reason: string;
}

/** Server-owned diagnostic payload. The browser renders but never derives access from it. */
export interface ResourceAuthorizationDiagnostic {
  mutation?: false;
  subject_type?: KnowledgeBaseGrantSubjectType;
  subject_id?: string;
  knowledge_base_id?: string;
  action?: "QUERY";
  current_v2_authorized?: boolean | null;
  proposed_v2_authorized?: boolean | null;
  affected_users?: { total: number; primary: number; secondary: number };
  evaluated_at?: string;
  authorization_revision?: number;
  [key: string]: unknown;
}

export interface ResourceAuthorizationPreviewInput {
  subject_type: "DEPARTMENT" | "USER";
  subject_id: string;
  knowledge_base_id: string;
  valid_from?: string | null;
  valid_until?: string | null;
  grant_reason: string;
}

export type KnowledgeBaseQueryScopeMode =
  | "owner_department"
  | "specified_departments"
  | "organization";
