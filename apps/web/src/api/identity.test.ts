import { afterEach, describe, expect, it, vi } from "vitest";

import { IdentityApiError, identityApi } from "./identity";

describe("identity department api", () => {
  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it("loads the server-owned current-user access context", async () => {
    const fetchMock = vi.fn(async () =>
      new Response(
        JSON.stringify({
          user_id: "user-1",
          status: "ACTIVE",
          roles: [{ key: "admin", name: "系统管理员", type: "BUILTIN" }],
          capabilities: ["system.platform.manage"],
          authorization_revision: 7,
        }),
      ),
    );
    vi.stubGlobal("fetch", fetchMock);

    await identityApi.accessContext();

    expect(fetchMock).toHaveBeenCalledWith("/api/auth/me/access-context", {
      credentials: "include",
      headers: {},
    });
  });

  it("loads canonical departments through the admin session", async () => {
    const fetchMock = vi.fn(async () => new Response(JSON.stringify([])));
    vi.stubGlobal("fetch", fetchMock);

    await identityApi.listDepartments();

    expect(fetchMock).toHaveBeenCalledWith("/api/admin/departments", {
      credentials: "include",
      headers: {},
    });
  });

  it("sets and clears a user's primary department through dedicated endpoints", async () => {
    const fetchMock = vi.fn(async () => new Response(JSON.stringify({ user_id: "user-1" })));
    vi.stubGlobal("fetch", fetchMock);

    await identityApi.setPrimaryDepartment("user-1", "department-1");
    await identityApi.clearPrimaryDepartment("user-1");

    expect(fetchMock).toHaveBeenNthCalledWith(1, "/api/admin/users/user-1/primary-department", {
      method: "PUT",
      credentials: "include",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ department_id: "department-1" }),
    });
    expect(fetchMock).toHaveBeenNthCalledWith(2, "/api/admin/users/user-1/primary-department", {
      method: "DELETE",
      credentials: "include",
      headers: {},
    });
  });

  it("keeps organization memberships on dedicated administration routes", async () => {
    const fetchMock = vi.fn(async () => new Response(JSON.stringify([])));
    vi.stubGlobal("fetch", fetchMock);

    await identityApi.listUserDepartmentMemberships("user-1");
    await identityApi.createUserDepartmentMembership("user-1", {
      department_id: "department-2",
      membership_type: "SECONDARY",
      access_enabled: false,
      assign_reason: "cross-functional collaboration",
    });
    await identityApi.updateUserDepartmentMembership("user-1", "membership-2", {
      expected_revision: 1,
      status: "INACTIVE",
      assign_reason: "assignment ended",
    });

    expect(fetchMock).toHaveBeenNthCalledWith(1, "/api/admin/users/user-1/memberships", {
      credentials: "include",
      headers: {},
    });
    expect(fetchMock).toHaveBeenNthCalledWith(2, "/api/admin/users/user-1/memberships", {
      method: "POST",
      credentials: "include",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        department_id: "department-2",
        membership_type: "SECONDARY",
        access_enabled: false,
        assign_reason: "cross-functional collaboration",
      }),
    });
    expect(fetchMock).toHaveBeenNthCalledWith(3, "/api/admin/users/user-1/memberships/membership-2", {
      method: "PATCH",
      credentials: "include",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        expected_revision: 1,
        status: "INACTIVE",
        assign_reason: "assignment ended",
      }),
    });
  });

  it("creates and updates canonical departments with revision control", async () => {
    const fetchMock = vi.fn(
      async () => new Response(JSON.stringify({ department_id: "department-1" })),
    );
    vi.stubGlobal("fetch", fetchMock);

    await identityApi.createDepartment({
      department_code: "HR",
      display_name: "人力资源部",
      status: "ACTIVE",
    });
    await identityApi.updateDepartment("department-1", {
      expected_revision: 3,
      display_name: "人力与行政部",
      status: "INACTIVE",
    });

    expect(fetchMock).toHaveBeenNthCalledWith(1, "/api/admin/departments", {
      method: "POST",
      credentials: "include",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        department_code: "HR",
        display_name: "人力资源部",
        status: "ACTIVE",
      }),
    });
    expect(fetchMock).toHaveBeenNthCalledWith(2, "/api/admin/departments/department-1", {
      method: "PATCH",
      credentials: "include",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        expected_revision: 3,
        display_name: "人力与行政部",
        status: "INACTIVE",
      }),
    });
  });

  it("uses explicit lifecycle routes and reserves DELETE for confirmed purge", async () => {
    const fetchMock = vi.fn(async () => new Response(JSON.stringify({ status: "DISABLED" })));
    vi.stubGlobal("fetch", fetchMock);

    await identityApi.deactivateUser("user-1", "人员离岗");
    await identityApi.reactivateUser("user-1", "确认返岗");
    await identityApi.archiveUser("user-1", "人员离职");
    await identityApi.restoreUser("user-1", "撤销归档");
    await identityApi.purgeUser("user-1", "example", "确认误建");

    const calls = fetchMock.mock.calls as unknown as Array<
      [RequestInfo | URL, RequestInit | undefined]
    >;
    expect(calls.map(([path, init]) => [path, init?.method])).toEqual([
      ["/api/admin/users/user-1/deactivate", "POST"],
      ["/api/admin/users/user-1/reactivate", "POST"],
      ["/api/admin/users/user-1/archive", "POST"],
      ["/api/admin/users/user-1/restore", "POST"],
      ["/api/admin/users/user-1", "DELETE"],
    ]);
    expect(calls[4]?.[1]).toMatchObject({
      body: JSON.stringify({ username_confirmation: "example", reason: "确认误建" }),
    });
  });

  it("preserves structured purge blockers from an API conflict", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(
        async () =>
          new Response(
            JSON.stringify({
              detail: {
                code: "PURGE_BLOCKED",
                message: "user is not eligible for permanent purge",
                eligibility: {
                  eligible: false,
                  target_user_id: "user-1",
                  current_status: "ARCHIVED",
                  blockers: [
                    { code: "HAS_LOGIN_HISTORY", message: "已登录", count: 1, transferable: false },
                  ],
                },
              },
            }),
            { status: 409 },
          ),
      ),
    );

    const error = await identityApi
      .purgeUser("user-1", "example", "确认清除")
      .catch((caught) => caught);

    expect(error).toBeInstanceOf(IdentityApiError);
    expect(error.code).toBe("PURGE_BLOCKED");
    expect(error.eligibility?.blockers[0]?.code).toBe("HAS_LOGIN_HISTORY");
  });
});
