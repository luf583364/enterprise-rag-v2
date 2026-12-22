import { describe, expect, it } from "vitest";

import type { KnowledgeBaseAccessGrant } from "@/types/knowledgeBaseGovernance";
import { deriveQueryScope, planGrantSynchronization, userGrantExpiry } from "./knowledgeBaseAccessControl";

describe("userGrantExpiry", () => {
  it("keeps local time and clamps calendar months and years to their last day", () => {
    const start = new Date(2024, 0, 31, 10, 48);
    const leapDay = new Date(2024, 1, 29, 10, 48);
    expect(userGrantExpiry(7, "day", start)).toBe(new Date(2024, 1, 7, 10, 48).toISOString());
    expect(userGrantExpiry(1, "month", start)).toBe(leapDay.toISOString());
    expect(userGrantExpiry(1, "year", leapDay)).toBe(new Date(2025, 1, 28, 10, 48).toISOString());
  });

  it.each([0, -1, 1.5, NaN, Infinity, 10000])("rejects invalid year count %s", count => {
    expect(userGrantExpiry(count, "year")).toBeNull();
  });
});

function grant(
  grantId: string,
  subjectType: "DEPARTMENT" | "ORGANIZATION" | "USER",
  subjectId: string,
  status: "ACTIVE" | "INACTIVE" = "ACTIVE",
): KnowledgeBaseAccessGrant {
  return {
    grant_id: grantId,
    subject_type: subjectType,
    subject_id: subjectId,
    knowledge_base_id: "kb-1",
    resource_type: "KNOWLEDGE_BASE",
    capability: "QUERY",
    status,
    valid_from: null,
    valid_until: null,
    grant_reason: null,
    revoked_at: null,
    revoked_by: null,
    revision: 2,
    created_at: "2026-08-19T00:00:00Z",
    created_by: "admin",
    updated_at: "2026-08-19T00:00:00Z",
    updated_by: "admin",
  };
}

describe("knowledge base access-control planning", () => {
  it("recognizes an explicit owner-only Department QUERY Grant", () => {
    expect(deriveQueryScope([grant("g-1", "DEPARTMENT", "sales")], "sales")).toEqual({
      mode: "owner_department",
      departmentIds: ["sales"],
    });
  });

  it("does not grant the owner when specified departments are selected", () => {
    const existing = [grant("g-owner", "DEPARTMENT", "sales")];
    const plan = planGrantSynchronization(existing, "specified_departments", "sales", ["finance"]);

    expect(plan.desiredDepartmentIds).toEqual(["finance"]);
    expect(plan.grantsToDeactivate).toEqual(existing);
  });

  it("uses only the canonical organization route for enterprise-wide access", () => {
    const departmentGrant = grant("g-dept", "DEPARTMENT", "sales");
    const plan = planGrantSynchronization([departmentGrant], "organization", "sales", ["finance"]);

    expect(plan.organizationDesired).toBe(true);
    expect(plan.desiredDepartmentIds).toEqual([]);
    expect(plan.grantsToDeactivate).toEqual([departmentGrant]);
  });

  it("deactivates the old Organization Grant when switching to department scope", () => {
    const organizationGrant = grant("g-org", "ORGANIZATION", "organization-default");
    const plan = planGrantSynchronization(
      [organizationGrant],
      "specified_departments",
      "sales",
      ["finance"],
    );

    expect(plan.organizationDesired).toBe(false);
    expect(plan.desiredDepartmentIds).toEqual(["finance"]);
    expect(plan.grantsToDeactivate).toEqual([organizationGrant]);
  });

  it("moves owner-only scope from the old owner department to the new owner department", () => {
    const oldOwnerGrant = grant("g-sales", "DEPARTMENT", "sales");
    const plan = planGrantSynchronization([oldOwnerGrant], "owner_department", "finance", []);

    expect(plan.desiredDepartmentIds).toEqual(["finance"]);
    expect(plan.grantsToDeactivate).toEqual([oldOwnerGrant]);
  });

  it("deduplicates repeated department selections and keeps an identical active grant", () => {
    const existing = grant("g-sales", "DEPARTMENT", "sales");
    const plan = planGrantSynchronization(
      [existing],
      "specified_departments",
      "finance",
      ["sales", "sales"],
    );

    expect(plan.desiredDepartmentIds).toEqual(["sales"]);
    expect(plan.grantsToDeactivate).toEqual([]);
  });

  it("keeps V2 USER exceptions out of V1 query-scope synchronization", () => {
    const userException = grant("g-user", "USER", "user-1");
    const plan = planGrantSynchronization([userException], "specified_departments", null, ["sales"]);

    expect(deriveQueryScope([userException], null)).toEqual({
      mode: "specified_departments",
      departmentIds: [],
    });
    expect(plan.grantsToDeactivate).toEqual([]);
  });
});
