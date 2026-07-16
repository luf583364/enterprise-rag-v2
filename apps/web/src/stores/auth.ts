import { defineStore } from "pinia";
import { computed, ref } from "vue";

import { identityApi, IdentityApiError } from "@/api/identity";
import type { IdentityUser } from "@/types/identity";

export const useAuthStore = defineStore("auth", () => {
  const user = ref<IdentityUser | null>(null);
  const initialized = ref(false);
  const loading = ref(false);
  const error = ref("");

  // Temporary, in-memory-only compatibility seam for old unit tests and
  // deployment-key tooling. The browser UI never asks for or persists it.
  const apiKey = ref("");
  const normalizedApiKey = computed(() => apiKey.value.trim());
  const hasApiKey = computed(() => normalizedApiKey.value.length > 0);
  const isAuthenticated = computed(() => user.value !== null);
  const isAdmin = computed(() => user.value?.role === "admin");
  const hasUsableApiKey = computed(() => isAdmin.value || hasApiKey.value);

  async function initialize(force = false): Promise<void> {
    if (initialized.value && !force) return;
    loading.value = true;
    error.value = "";
    try {
      user.value = await identityApi.me();
    } catch (caught) {
      user.value = null;
      if (!(caught instanceof IdentityApiError) || caught.status !== 401) {
        error.value = "暂时无法连接登录服务，请检查后端是否已启动后重试。";
      }
    } finally {
      initialized.value = true;
      loading.value = false;
    }
  }

  async function login(username: string, password: string): Promise<IdentityUser> {
    loading.value = true;
    error.value = "";
    try {
      const result = await identityApi.login(username, password);
      user.value = result.user;
      initialized.value = true;
      return result.user;
    } catch (caught) {
      error.value = loginErrorMessage(caught);
      throw caught;
    } finally {
      loading.value = false;
    }
  }

  async function logout(): Promise<void> {
    try {
      await identityApi.logout();
    } finally {
      clearSession();
    }
  }

  function clearSession(): void {
    user.value = null;
    apiKey.value = "";
    initialized.value = true;
  }

  function setApiKey(value: string): void {
    apiKey.value = value;
  }

  function clearApiKey(): void {
    apiKey.value = "";
  }

  function authHeaders(): HeadersInit {
    return hasApiKey.value ? { "X-API-Key": normalizedApiKey.value } : {};
  }

  return {
    user,
    initialized,
    loading,
    error,
    apiKey,
    normalizedApiKey,
    hasApiKey,
    hasUsableApiKey,
    isAuthenticated,
    isAdmin,
    initialize,
    login,
    logout,
    clearSession,
    setApiKey,
    clearApiKey,
    authHeaders,
  };
});

function loginErrorMessage(caught: unknown): string {
  if (caught instanceof IdentityApiError) {
    if (caught.status === 401) return "账号或密码错误，请重新输入。";
    if (caught.status === 429) return "尝试次数过多，请稍后再试。";
    return caught.message;
  }
  return "暂时无法连接登录服务，请稍后重试。";
}
