import { createPinia, setActivePinia } from "pinia";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { AUTH_SESSION_HINT_KEY, useAuthStore } from "@/stores/auth";
import type { AccessContext, CapabilityKey, UserStatus } from "@/types/identity";

const admin = {
  user_id: "user-1",
  username: "admin",
  display_name: "系统管理员",
  email: null,
  department: "信息部",
  role: "admin" as const,
  status: "ACTIVE" as const,
  is_active: true,
  status_changed_at: null,
  status_changed_by: null,
  must_change_password: false,
  failed_login_count: 0,
  locked_until: null,
  last_login_at: null,
  created_at: null,
  updated_at: null,
};

function accessContext(
  capabilities: CapabilityKey[] = ["system.platform.manage"],
  status: UserStatus = "ACTIVE",
  userId = admin.user_id,
): AccessContext {
  return {
    user_id: userId,
    status,
    roles: [{ key: admin.role, name: "系统管理员", type: "BUILTIN" }],
    capabilities,
    authorization_revision: 3,
  };
}

describe("database-backed authentication store", () => {
  beforeEach(() => {
    setActivePinia(createPinia());
    vi.stubGlobal("localStorage", memoryStorage());
  });
  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it("logs in with username/password and relies on the HttpOnly cookie", async () => {
    const fetchMock = vi
      .fn()
      .mockResolvedValueOnce(new Response(JSON.stringify({ user: admin }), { status: 200 }))
      .mockResolvedValueOnce(new Response(JSON.stringify(accessContext()), { status: 200 }));
    vi.stubGlobal("fetch", fetchMock);
    const auth = useAuthStore();

    await auth.login("admin", "not-returned-to-the-ui");

    expect(auth.user?.username).toBe("admin");
    expect(auth.isAdmin).toBe(true);
    expect(auth.hasCapability("system.platform.manage")).toBe(true);
    expect(auth.accessContext?.authorization_revision).toBe(3);
    expect(auth.authHeaders()).toEqual({});
    expect(localStorage.getItem(AUTH_SESSION_HINT_KEY)).toBe("1");
    expect(fetchMock).toHaveBeenCalledWith(
      "/api/auth/login",
      expect.objectContaining({
        method: "POST",
        credentials: "include",
        body: JSON.stringify({ username: "admin", password: "not-returned-to-the-ui" }),
      }),
    );
    expect(fetchMock).toHaveBeenCalledWith("/api/auth/me/access-context", {
      credentials: "include",
      headers: {},
    });
  });

  it("treats an expired session as signed out without exposing an API key prompt", async () => {
    localStorage.setItem(AUTH_SESSION_HINT_KEY, "1");
    vi.stubGlobal("fetch", vi.fn(async () => new Response(JSON.stringify({ detail: "authentication required" }), { status: 401 })));
    const auth = useAuthStore();

    await auth.initialize();

    expect(auth.initialized).toBe(true);
    expect(auth.isAuthenticated).toBe(false);
    expect(auth.apiKey).toBe("");
    expect(localStorage.getItem(AUTH_SESSION_HINT_KEY)).toBeNull();
  });

  it("loads access-context while restoring an existing browser session", async () => {
    localStorage.setItem(AUTH_SESSION_HINT_KEY, "1");
    const fetchMock = vi
      .fn()
      .mockResolvedValueOnce(new Response(JSON.stringify(admin), { status: 200 }))
      .mockResolvedValueOnce(new Response(JSON.stringify(accessContext()), { status: 200 }));
    vi.stubGlobal("fetch", fetchMock);
    const auth = useAuthStore();

    await auth.initialize();

    expect(auth.isAuthenticated).toBe(true);
    expect(auth.hasCapability("system.platform.manage")).toBe(true);
    expect(fetchMock).toHaveBeenNthCalledWith(2, "/api/auth/me/access-context", {
      credentials: "include",
      headers: {},
    });
  });

  it("does not probe the protected identity endpoint for a fresh anonymous browser", async () => {
    const fetchMock = vi.fn();
    vi.stubGlobal("fetch", fetchMock);
    const auth = useAuthStore();

    await auth.initialize();

    expect(auth.initialized).toBe(true);
    expect(auth.isAuthenticated).toBe(false);
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it("does not abort the initial login route when the session probe is temporarily unavailable", async () => {
    localStorage.setItem(AUTH_SESSION_HINT_KEY, "1");
    vi.stubGlobal("fetch", vi.fn(async () => Promise.reject(new TypeError("Failed to fetch"))));
    const auth = useAuthStore();

    await expect(auth.initialize()).resolves.toBeUndefined();

    expect(auth.initialized).toBe(true);
    expect(auth.isAuthenticated).toBe(false);
    expect(auth.error).toBe("暂时无法连接登录服务，请检查后端是否已启动后重试。");
  });

  it("fails closed when access-context cannot be loaded after authentication", async () => {
    vi.stubGlobal(
      "fetch",
      vi
        .fn()
        .mockResolvedValueOnce(new Response(JSON.stringify({ user: admin }), { status: 200 }))
        .mockResolvedValueOnce(
          new Response(JSON.stringify({ detail: "temporarily unavailable" }), { status: 503 }),
        ),
    );
    const auth = useAuthStore();

    await auth.login("admin", "not-returned-to-the-ui");

    expect(auth.isAuthenticated).toBe(true);
    expect(auth.capabilities).toEqual([]);
    expect(auth.isAdmin).toBe(false);
    expect(auth.hasCapability("system.platform.manage")).toBe(false);
    expect(auth.accessContextError).toContain("安全关闭");
  });

  it("does not derive administrator access from the legacy role string", async () => {
    vi.stubGlobal(
      "fetch",
      vi
        .fn()
        .mockResolvedValueOnce(new Response(JSON.stringify({ user: admin }), { status: 200 }))
        .mockResolvedValueOnce(new Response(JSON.stringify(accessContext([])), { status: 200 })),
    );
    const auth = useAuthStore();

    await auth.login("admin", "not-returned-to-the-ui");

    expect(auth.user?.role).toBe("admin");
    expect(auth.isAdmin).toBe(false);
  });

  it("accepts multiple server role references while deriving access only from capabilities", async () => {
    const context = accessContext(["identity.user.read"]);
    context.roles = [
      { key: "viewer", name: "只读用户", type: "BUILTIN" },
      { key: "sales_ops", name: "销售运营", type: "CUSTOM" },
    ];
    vi.stubGlobal(
      "fetch",
      vi
        .fn()
        .mockResolvedValueOnce(new Response(JSON.stringify({ user: admin }), { status: 200 }))
        .mockResolvedValueOnce(new Response(JSON.stringify(context), { status: 200 })),
    );
    const auth = useAuthStore();

    await auth.login("admin", "not-returned-to-the-ui");

    expect(auth.accessContext?.roles.map((role) => role.key)).toEqual(["viewer", "sales_ops"]);
    expect(auth.hasCapability("identity.user.read")).toBe(true);
    expect(auth.isAdmin).toBe(false);
  });

  it("rejects capabilities from an inactive access context", async () => {
    vi.stubGlobal(
      "fetch",
      vi
        .fn()
        .mockResolvedValueOnce(new Response(JSON.stringify({ user: admin }), { status: 200 }))
        .mockResolvedValueOnce(
          new Response(JSON.stringify(accessContext(["system.platform.manage"], "DISABLED")), {
            status: 200,
          }),
        ),
    );
    const auth = useAuthStore();

    await auth.login("admin", "not-returned-to-the-ui");

    expect(auth.capabilities).toEqual([]);
    expect(auth.isAdmin).toBe(false);
  });

  it("clears the access context with the browser session", async () => {
    vi.stubGlobal(
      "fetch",
      vi
        .fn()
        .mockResolvedValueOnce(new Response(JSON.stringify({ user: admin }), { status: 200 }))
        .mockResolvedValueOnce(new Response(JSON.stringify(accessContext()), { status: 200 })),
    );
    const auth = useAuthStore();
    await auth.login("admin", "not-returned-to-the-ui");

    auth.clearSession();

    expect(auth.user).toBeNull();
    expect(auth.accessContext).toBeNull();
    expect(auth.capabilities).toEqual([]);
    expect(auth.isAdmin).toBe(false);
  });
});

function memoryStorage(): Storage {
  const values = new Map<string, string>();
  return {
    get length() {
      return values.size;
    },
    clear: () => values.clear(),
    getItem: (key) => values.get(key) ?? null,
    key: (index) => [...values.keys()][index] ?? null,
    removeItem: (key) => values.delete(key),
    setItem: (key, value) => values.set(key, String(value)),
  };
}
