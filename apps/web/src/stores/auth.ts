import { defineStore } from "pinia";
import { computed, ref } from "vue";

import { identityApi, IdentityApiError } from "@/api/identity";
import type { AccessContext, CapabilityKey, IdentityUser } from "@/types/identity";

// This is only a probe hint. The HttpOnly cookie and backend remain the
// authentication source of truth; the value contains no identity or token.
export const AUTH_SESSION_HINT_KEY = "enterprise-rag-v2:session-present";

export const useAuthStore = defineStore("auth", () => {
  const user = ref<IdentityUser | null>(null);
  const accessContext = ref<AccessContext | null>(null);
  const accessContextError = ref("");
  const initialized = ref(false);
  const loading = ref(false);
  const error = ref("");

  // Temporary, in-memory-only compatibility seam for old unit tests and
  // deployment-key tooling. The browser UI never asks for or persists it.
  const apiKey = ref("");
  const normalizedApiKey = computed(() => apiKey.value.trim());
  const hasApiKey = computed(() => normalizedApiKey.value.length > 0);
  const isAuthenticated = computed(() => user.value !== null);
  const capabilities = computed<CapabilityKey[]>(() => {
    const context = accessContext.value;
    if (
      !context ||
      context.status !== "ACTIVE" ||
      user.value?.status !== "ACTIVE" ||
      context.user_id !== user.value.user_id
    ) {
      return [];
    }
    return context.capabilities;
  });
  const isAdmin = computed(() => hasCapability("system.platform.manage"));
  // Compatibility seam for management clients that still accept a deployment
  // key. Authorization for session users comes from AccessContext.
  const hasUsableApiKey = computed(() => isAdmin.value || hasApiKey.value);

  function hasCapability(key: CapabilityKey): boolean {
    return capabilities.value.includes(key);
  }

  async function initialize(force = false): Promise<void> {
    if (initialized.value && !force) return;
    if (!force && !hasSessionHint()) {
      user.value = null;
      clearAccessContext();
      error.value = "";
      initialized.value = true;
      loading.value = false;
      return;
    }
    loading.value = true;
    error.value = "";
    clearAccessContext();
    try {
      user.value = await identityApi.me();
      rememberSessionHint();
      await loadAccessContext();
    } catch (caught) {
      user.value = null;
      if (caught instanceof IdentityApiError && caught.status === 401) {
        forgetSessionHint();
      } else {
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
    clearAccessContext();
    try {
      const result = await identityApi.login(username, password);
      user.value = result.user;
      initialized.value = true;
      rememberSessionHint();
      await loadAccessContext();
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
    clearAccessContext();
    apiKey.value = "";
    initialized.value = true;
    forgetSessionHint();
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

  async function loadAccessContext(): Promise<void> {
    accessContext.value = null;
    accessContextError.value = "";
    try {
      accessContext.value = await identityApi.accessContext();
    } catch (caught) {
      accessContext.value = null;
      accessContextError.value = "权限上下文暂时不可用，管理功能已安全关闭。";
      if (caught instanceof IdentityApiError && caught.status === 401) clearSession();
    }
  }

  function clearAccessContext(): void {
    accessContext.value = null;
    accessContextError.value = "";
  }

  return {
    user,
    accessContext,
    accessContextError,
    capabilities,
    initialized,
    loading,
    error,
    apiKey,
    normalizedApiKey,
    hasApiKey,
    hasUsableApiKey,
    isAuthenticated,
    isAdmin,
    hasCapability,
    initialize,
    login,
    logout,
    clearSession,
    loadAccessContext,
    setApiKey,
    clearApiKey,
    authHeaders,
  };
});

function hasSessionHint(): boolean {
  return sessionHintStorage()?.getItem(AUTH_SESSION_HINT_KEY) === "1";
}

function rememberSessionHint(): void {
  sessionHintStorage()?.setItem(AUTH_SESSION_HINT_KEY, "1");
}

function forgetSessionHint(): void {
  sessionHintStorage()?.removeItem(AUTH_SESSION_HINT_KEY);
}

function sessionHintStorage(): Storage | null {
  try {
    return typeof globalThis.localStorage === "undefined" ? null : globalThis.localStorage;
  } catch {
    return null;
  }
}

function loginErrorMessage(caught: unknown): string {
  if (caught instanceof IdentityApiError) {
    if (caught.status === 401) return "账号或密码错误，请重新输入。";
    if (caught.status === 429) return "尝试次数过多，请稍后再试。";
    return caught.message;
  }
  return "暂时无法连接登录服务，请稍后重试。";
}
