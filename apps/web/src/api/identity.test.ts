import { afterEach, describe, expect, it, vi } from "vitest";

import { identityApi } from "./identity";

describe("identity department api", () => {
  afterEach(() => {
    vi.unstubAllGlobals();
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

  it("creates and updates canonical departments with revision control", async () => {
    const fetchMock = vi.fn(async () => new Response(JSON.stringify({ department_id: "department-1" })));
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
});
