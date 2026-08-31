import type {
  KnowledgeBaseAccessGrant,
  KnowledgeBaseQueryScopeMode,
} from "@/types/knowledgeBaseGovernance";

export interface GrantSynchronizationPlan {
  desiredDepartmentIds: string[];
  organizationDesired: boolean;
  grantsToDeactivate: KnowledgeBaseAccessGrant[];
}

export function deriveQueryScope(
  grants: KnowledgeBaseAccessGrant[],
  ownerDepartmentId: string | null,
): { mode: KnowledgeBaseQueryScopeMode; departmentIds: string[] } {
  // V1 scope configuration intentionally ignores V2 USER exceptions. They remain
  // shadow/pre-cutover data and must never be deactivated by this V1 planner.
  const activeGrants = grants.filter(
    (grant) => grant.status === "ACTIVE" && grant.subject_type !== "USER",
  );
  const departmentIds = activeGrants
    .filter((grant) => grant.subject_type === "DEPARTMENT")
    .map((grant) => grant.subject_id);
  if (activeGrants.some((grant) => grant.subject_type === "ORGANIZATION")) {
    return { mode: "organization", departmentIds };
  }
  if (departmentIds.length === 1 && departmentIds[0] === ownerDepartmentId) {
    return { mode: "owner_department", departmentIds };
  }
  return { mode: "specified_departments", departmentIds };
}

export function planGrantSynchronization(
  existingGrants: KnowledgeBaseAccessGrant[],
  mode: KnowledgeBaseQueryScopeMode,
  ownerDepartmentId: string | null,
  selectedDepartmentIds: string[],
): GrantSynchronizationPlan {
  const desiredDepartmentIds = new Set<string>();
  const organizationDesired = mode === "organization";
  if (mode === "owner_department" && ownerDepartmentId) {
    desiredDepartmentIds.add(ownerDepartmentId);
  }
  if (mode === "specified_departments") {
    selectedDepartmentIds.forEach((departmentId) => desiredDepartmentIds.add(departmentId));
  }
  const grantsToDeactivate = existingGrants.filter((grant) => {
    if (grant.status !== "ACTIVE" || grant.subject_type === "USER") return false;
    if (grant.subject_type === "ORGANIZATION") return !organizationDesired;
    return !desiredDepartmentIds.has(grant.subject_id);
  });
  return {
    desiredDepartmentIds: Array.from(desiredDepartmentIds),
    organizationDesired,
    grantsToDeactivate,
  };
}
