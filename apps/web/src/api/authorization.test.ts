import { afterEach, describe, expect, it, vi } from "vitest";

import { authorizationApi, AuthorizationApiError } from "./authorization";

describe("authorization role api", () => {
  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it("uses the archive view and versioned lifecycle routes with explicit deletion confirmation", async () => {
    const fetchMock = vi.fn(async () => new Response(null, { status: 204 }));
    vi.stubGlobal("fetch", fetchMock);
    const payload = { expected_version: 3, reason: "清理旧角色" };
    await authorizationApi.listRoles(true);
    await authorizationApi.archiveRole("custom/one", payload);
    await authorizationApi.restoreRole("custom/one", payload);
    await authorizationApi.deleteRole("custom/one", { ...payload, confirm_key: "custom.one" });
    const calls = fetchMock.mock.calls as unknown as Array<[string, RequestInit]>;
    expect(calls.map(([path]) => path)).toEqual([
      "/api/admin/roles?archived=true", "/api/admin/roles/custom%2Fone/archive",
      "/api/admin/roles/custom%2Fone/restore", "/api/admin/roles/custom%2Fone",
    ]);
    expect(calls[3][1]).toMatchObject({ method: "DELETE", credentials: "include" });
    expect(JSON.parse(String(calls[3][1].body))).toEqual({ ...payload, confirm_key: "custom.one" });
  });

  it("uses the frozen role, catalog and preview endpoints with the session cookie", async () => {
    const fetchMock = vi.fn(async () => new Response(JSON.stringify({ items: [] })));
    vi.stubGlobal("fetch", fetchMock);

    await authorizationApi.listCapabilities();
    await authorizationApi.listRoles();
    await authorizationApi.getRole("角色/一");
    await authorizationApi.getRoleCapabilities("角色/一");
    await authorizationApi.listRoleUsers("角色/一");
    await authorizationApi.previewRoleChange("角色/一", {
      action: "DEACTIVATE",
    });

    const calls = fetchMock.mock.calls as unknown as Array<
      [RequestInfo | URL, RequestInit | undefined]
    >;
    expect(calls.map(([path]) => path)).toEqual([
      "/api/admin/capabilities",
      "/api/admin/roles",
      "/api/admin/roles/%E8%A7%92%E8%89%B2%2F%E4%B8%80",
      "/api/admin/roles/%E8%A7%92%E8%89%B2%2F%E4%B8%80/capabilities",
      "/api/admin/roles/%E8%A7%92%E8%89%B2%2F%E4%B8%80/users",
      "/api/admin/roles/%E8%A7%92%E8%89%B2%2F%E4%B8%80/change-preview",
    ]);
    for (const [, init] of calls) {
      expect(init).toEqual(expect.objectContaining({ credentials: "include" }));
    }
  });

  it("keeps assignment and revoke reason payloads on their dedicated endpoints", async () => {
    const fetchMock = vi.fn(async () => new Response(JSON.stringify({ items: [] })));
    vi.stubGlobal("fetch", fetchMock);

    await authorizationApi.assignUserRole("user/一", {
      role_id: "role/一",
      expected_role_version: 4,
      valid_from: null,
      valid_until: "2027-01-01T00:00:00Z",
      reason: "项目期间授权",
    });
    await authorizationApi.updateUserRole("user/一", "role/一", {
      expected_role_version: 4,
      valid_from: null,
      valid_until: "2027-06-01T00:00:00Z",
      reason: "延长项目周期",
    });
    await authorizationApi.revokeUserRole("user/一", "role/一", {
      expected_role_version: 4,
      reason: "项目结束",
    });
    await authorizationApi.previewUserRoleChange("user/一", "role/一", {
      action: "REVOKE",
    });

    expect(fetchMock).toHaveBeenNthCalledWith(
      1,
      "/api/admin/users/user%2F%E4%B8%80/roles",
      expect.objectContaining({
        method: "POST",
        body: JSON.stringify({
          role_id: "role/一",
          expected_role_version: 4,
          valid_from: null,
          valid_until: "2027-01-01T00:00:00Z",
          reason: "项目期间授权",
        }),
      }),
    );
    expect(fetchMock).toHaveBeenNthCalledWith(
      2,
      "/api/admin/users/user%2F%E4%B8%80/roles/role%2F%E4%B8%80",
      expect.objectContaining({
        method: "PATCH",
        body: JSON.stringify({
          expected_role_version: 4,
          valid_from: null,
          valid_until: "2027-06-01T00:00:00Z",
          reason: "延长项目周期",
        }),
      }),
    );
    expect(fetchMock).toHaveBeenNthCalledWith(
      3,
      "/api/admin/users/user%2F%E4%B8%80/roles/role%2F%E4%B8%80",
      expect.objectContaining({
        method: "DELETE",
        body: JSON.stringify({ expected_role_version: 4, reason: "项目结束" }),
      }),
    );
    const calls = fetchMock.mock.calls as unknown as Array<
      [RequestInfo | URL, RequestInit | undefined]
    >;
    expect(calls[3]?.[0]).toBe(
      "/api/admin/users/user%2F%E4%B8%80/roles/role%2F%E4%B8%80/change-preview",
    );
  });

  it("preserves stable conflict blockers and the current version", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => new Response(JSON.stringify({
      detail: {
        code: "LAST_PLATFORM_MANAGER",
        message: "不能移除最后平台管理员",
        blockers: [{ code: "LAST_PLATFORM_MANAGER", message: "至少保留一个有效平台管理员" }],
        current_version: 7,
      },
    }), { status: 409 })));

    const caught = await authorizationApi.deactivateRole("role-1", {
      expected_version: 6,
      reason: "停用角色",
    }).catch((error) => error);

    expect(caught).toBeInstanceOf(AuthorizationApiError);
    expect(caught.code).toBe("LAST_PLATFORM_MANAGER");
    expect(caught.blockers).toEqual([
      { code: "LAST_PLATFORM_MANAGER", message: "至少保留一个有效平台管理员" },
    ]);
    expect(caught.currentVersion).toBe(7);
  });
});
