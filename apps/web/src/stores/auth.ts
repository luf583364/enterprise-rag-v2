import { defineStore } from "pinia";
import { computed, ref, watch } from "vue";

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
  const identityRevision = ref(0);
  let authRequestRevision = 0;
  let accessRequestRevision = 0;

  // Temporary, in-memory-only compatibility seam for old deployment-key callers.
  // It is authentication state, never a model-provider credential; the browser UI
  // never asks for or persists it.
  const apiKey = ref("");
  const normalizedApiKey = computed(() => apiKey.value.trim());
  // A -> signed out -> A is a new identity lifetime too. Synchronous invalidation
  // prevents a queued promise callback from observing the previous actor's state.
  watch([() => user.value?.user_id, normalizedApiKey], () => {
    clearAccessContext();
    identityRevision.value += 1;
  }, { flush: "sync" });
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
    const requestRevision = ++authRequestRevision;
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
      const restored = await identityApi.me();
      if (requestRevision !== authRequestRevision) return;
      user.value = restored;
      rememberSessionHint();
      await loadAccessContext();
    } catch (caught) {
      if (requestRevision !== authRequestRevision) return;
      user.value = null;
      if (caught instanceof IdentityApiError && caught.status === 401) {
        forgetSessionHint();
      } else {
        error.value = "暂时无法连接登录服务，请检查后端是否已启动后重试。";
      }
    } finally {
      if (requestRevision === authRequestRevision) {
        initialized.value = true;
        loading.value = false;
      }
    }
  }

  async function login(username: string, password: string): Promise<IdentityUser> {
    clearSession();
    const requestRevision = ++authRequestRevision;
    loading.value = true;
    error.value = "";
    clearAccessContext();
    try {
      const result = await identityApi.login(username, password);
      if (requestRevision !== authRequestRevision) {
        throw new DOMException("登录请求已失效。", "AbortError");
      }
      user.value = result.user;
      initialized.value = true;
      rememberSessionHint();
      await loadAccessContext();
      if (requestRevision !== authRequestRevision) {
        throw new DOMException("登录请求已失效。", "AbortError");
      }
      return result.user;
    } catch (caught) {
      if (requestRevision === authRequestRevision) error.value = loginErrorMessage(caught);
      throw caught;
    } finally {
      if (requestRevision === authRequestRevision) loading.value = false;
    }
  }

  async function logout(): Promise<void> {
    const request = identityApi.logout();
    clearSession();
    await request;
  }

  function clearSession(): void {
    authRequestRevision += 1;
    identityRevision.value += 1;
    user.value = null;
    clearAccessContext();
    apiKey.value = "";
    initialized.value = true;
    loading.value = false;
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

  async function loadAccessContext(options: { signal?: AbortSignal; silent?: boolean } = {}): Promise<void> {
    const revision = identityRevision.value;
    const requestRevision = ++accessRequestRevision;
    if (!options.silent) accessContext.value = null;
    accessContextError.value = "";
    try {
      const context = await identityApi.accessContext(options.signal);
      if (revision !== identityRevision.value || requestRevision !== accessRequestRevision || options.signal?.aborted) return;
      accessContext.value = context;
    } catch (caught) {
      if (revision !== identityRevision.value || requestRevision !== accessRequestRevision || options.signal?.aborted) return;
      accessContext.value = null;
      accessContextError.value = "权限上下文暂时不可用，管理功能已安全关闭。";
      if (caught instanceof IdentityApiError && caught.status === 401) clearSession();
    }
  }

  function clearAccessContext(): void {
    accessRequestRevision += 1;
    accessContext.value = null;
    accessContextError.value = "";
  }

  return {
    user,
    identityRevision,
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
