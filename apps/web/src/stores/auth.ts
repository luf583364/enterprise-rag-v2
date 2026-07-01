import { defineStore } from "pinia";
import { computed, ref } from "vue";

const API_KEY_STORAGE = "v2_api_key";
const PLACEHOLDER_KEY = "change_me";

export const useAuthStore = defineStore("auth", () => {
  const apiKey = ref(readStoredApiKey());

  const normalizedApiKey = computed(() => apiKey.value.trim());
  const hasApiKey = computed(() => normalizedApiKey.value.length > 0);
  const hasUsableApiKey = computed(
    () => hasApiKey.value && normalizedApiKey.value !== PLACEHOLDER_KEY,
  );

  function setApiKey(value: string): void {
    apiKey.value = value;
    if (hasSessionStorage()) {
      sessionStorage.setItem(API_KEY_STORAGE, value);
    }
  }

  function clearApiKey(): void {
    apiKey.value = "";
    if (hasSessionStorage()) {
      sessionStorage.removeItem(API_KEY_STORAGE);
    }
  }

  function authHeaders(): HeadersInit {
    return hasUsableApiKey.value ? { "X-API-Key": normalizedApiKey.value } : {};
  }

  return {
    apiKey,
    normalizedApiKey,
    hasApiKey,
    hasUsableApiKey,
    setApiKey,
    clearApiKey,
    authHeaders,
  };
});

function readStoredApiKey(): string {
  return hasSessionStorage() ? (sessionStorage.getItem(API_KEY_STORAGE) ?? "") : "";
}

function hasSessionStorage(): boolean {
  return typeof sessionStorage !== "undefined";
}
