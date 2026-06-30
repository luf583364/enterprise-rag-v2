// P4-C admin store. Holds the three-column selection state + the API key the
// admin pastes in (persisted to sessionStorage, never to the repo). Actions wrap
// the admin API and surface errors (including 501s) for the UI to render.

import { defineStore } from "pinia";
import { computed, ref } from "vue";

import { adminApi } from "@/api/admin";
import type { AdminFile, AdminKb } from "@/types/admin";

const _API_KEY_STORAGE = "v2_admin_api_key";

export const useAdminStore = defineStore("admin", () => {
  const apiKey = ref(sessionStorage.getItem(_API_KEY_STORAGE) ?? "");
  const kbs = ref<AdminKb[]>([]);
  const files = ref<AdminFile[]>([]);
  const selectedKbId = ref<string | null>(null);
  const selectedFileId = ref<string | null>(null);
  const error = ref<string | null>(null);
  const loading = ref(false);

  const selectedFile = computed<AdminFile | null>(
    () => files.value.find((file) => file.file_id === selectedFileId.value) ?? null,
  );

  function setApiKey(value: string): void {
    apiKey.value = value;
    sessionStorage.setItem(_API_KEY_STORAGE, value);
  }

  async function loadKbs(): Promise<void> {
    await run(async () => {
      kbs.value = await adminApi.listKbs(apiKey.value);
    });
  }

  async function selectKb(kbId: string): Promise<void> {
    selectedKbId.value = kbId;
    selectedFileId.value = null;
    await run(async () => {
      files.value = await adminApi.listFiles(apiKey.value, kbId);
    });
  }

  function selectFile(fileId: string): void {
    selectedFileId.value = fileId;
  }

  async function run(action: () => Promise<void>): Promise<void> {
    loading.value = true;
    error.value = null;
    try {
      await action();
    } catch (caught) {
      error.value = caught instanceof Error ? caught.message : String(caught);
    } finally {
      loading.value = false;
    }
  }

  return {
    apiKey,
    kbs,
    files,
    selectedKbId,
    selectedFileId,
    selectedFile,
    error,
    loading,
    setApiKey,
    loadKbs,
    selectKb,
    selectFile,
  };
});
