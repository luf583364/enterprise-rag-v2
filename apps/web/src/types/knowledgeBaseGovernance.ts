export type KnowledgeBaseClassificationStatus =
  | "PENDING"
  | "CONFIRMED"
  | "SPLIT_REQUIRED"
  | "EXCLUDED";

export type KnowledgeBaseGrantSubjectType = "DEPARTMENT" | "ORGANIZATION";
export type KnowledgeBaseGrantStatus = "ACTIVE" | "INACTIVE";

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
  capability: "QUERY";
  status: KnowledgeBaseGrantStatus;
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
}

export type KnowledgeBaseQueryScopeMode =
  | "owner_department"
  | "specified_departments"
  | "organization";
