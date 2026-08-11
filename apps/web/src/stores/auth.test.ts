import { createPinia, setActivePinia } from "pinia";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { AUTH_SESSION_HINT_KEY, useAuthStore } from "@/stores/auth";

const admin = {
  user_id: "user-1",
  username: "admin",
  display_name: "系统管理员",
  email: null,
  department: "信息部",
  role: "admin" as const,
  is_active: true,
  must_change_password: false,
  failed_login_count: 0,
  locked_until: null,
  last_login_at: null,
  created_at: null,
  updated_at: null,
};

describe("database-backed authentication store", () => {
  beforeEach(() => {
    setActivePinia(createPinia());
    vi.stubGlobal("localStorage", memoryStorage());
  });
  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it("logs in with username/password and relies on the HttpOnly cookie", async () => {
    const fetchMock = vi.fn(async () => new Response(JSON.stringify({ user: admin }), { status: 200 }));
    vi.stubGlobal("fetch", fetchMock);
    const auth = useAuthStore();

    await auth.login("admin", "not-returned-to-the-ui");

    expect(auth.user?.username).toBe("admin");
    expect(auth.isAdmin).toBe(true);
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
