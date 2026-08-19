import { afterEach, describe, expect, it, vi } from "vitest";

import { knowledgeBaseGovernanceApi } from "./knowledgeBaseGovernance";

describe("knowledge base governance api", () => {
  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it("uses the admin session for governance reads and writes", async () => {
    const fetchMock = vi.fn(
      async () =>
        new Response(
          JSON.stringify({
            knowledge_base: { kb_id: "kb-1" },
            grants: [],
          }),
        ),
    );
    vi.stubGlobal("fetch", fetchMock);

    await knowledgeBaseGovernanceApi.getAccessControl("kb-1");
    await knowledgeBaseGovernanceApi.updateGovernance("kb-1", {
      owner_department_id: "department-1",
      classification_status: "CONFIRMED",
      expected_revision: 2,
    });

    expect(fetchMock).toHaveBeenNthCalledWith(1, "/api/admin/knowledge-bases/kb-1/access-control", {
      credentials: "include",
      headers: {},
    });
    expect(fetchMock).toHaveBeenNthCalledWith(2, "/api/admin/knowledge-bases/kb-1/governance", {
      method: "PUT",
      credentials: "include",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        owner_department_id: "department-1",
        classification_status: "CONFIRMED",
        expected_revision: 2,
      }),
    });
    expect(fetchMock.mock.calls.flat().join(" ")).not.toContain("X-API-Key");
  });

  it("never accepts an organization id from the browser", async () => {
    const fetchMock = vi.fn(async () => new Response(JSON.stringify({ grant_id: "grant-1" })));
    vi.stubGlobal("fetch", fetchMock);

    await knowledgeBaseGovernanceApi.upsertOrganizationGrant("kb-1", "ACTIVE");
    await knowledgeBaseGovernanceApi.upsertDepartmentGrant("kb-1", "department-1", "ACTIVE");
    await knowledgeBaseGovernanceApi.updateGrantStatus("kb-1", "grant-1", {
      status: "INACTIVE",
      expected_revision: 4,
    });

    expect(fetchMock).toHaveBeenNthCalledWith(
      1,
      "/api/admin/knowledge-bases/kb-1/query-grants/organization",
      expect.objectContaining({ body: JSON.stringify({ status: "ACTIVE" }) }),
    );
    expect(fetchMock).toHaveBeenNthCalledWith(
      2,
      "/api/admin/knowledge-bases/kb-1/query-grants/departments/department-1",
      expect.objectContaining({ body: JSON.stringify({ status: "ACTIVE" }) }),
    );
    expect(fetchMock).toHaveBeenNthCalledWith(
      3,
      "/api/admin/knowledge-bases/kb-1/query-grants/grant-1",
      expect.objectContaining({
        method: "PATCH",
        body: JSON.stringify({ status: "INACTIVE", expected_revision: 4 }),
      }),
    );
  });
});
