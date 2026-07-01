// P4-C admin store. Holds the three-column selection state + the API key the
// admin pastes in (persisted to sessionStorage, never to the repo). Actions wrap
// the admin API and surface errors (including 501s) for the UI to render.

import { defineStore } from "pinia";
import { computed, ref } from "vue";

import { adminApi } from "@/api/admin";
import { useAuthStore } from "@/stores/auth";
import type {
  AdminFile,
  AdminKb,
  AuditRecord,
  CollectionStat,
  FileChunksResponse,
  QueryLogRecord,
} from "@/types/admin";

export const useAdminStore = defineStore("admin", () => {
  const auth = useAuthStore();
  const apiKey = computed(() => auth.apiKey);
  const kbs = ref<AdminKb[]>([]);
  const files = ref<AdminFile[]>([]);
  const fileChunks = ref<FileChunksResponse | null>(null);
  const queryLogs = ref<QueryLogRecord[]>([]);
  const auditLogs = ref<AuditRecord[]>([]);
  const collections = ref<CollectionStat[]>([]);
  const selectedKbId = ref<string | null>(null);
  const selectedFileId = ref<string | null>(null);
  const error = ref<string | null>(null);
  const loading = ref(false);
  const detailLoading = ref(false);
  const uploading = ref(false);

  const selectedFile = computed<AdminFile | null>(
    () => files.value.find((file) => file.file_id === selectedFileId.value) ?? null,
  );

  function setApiKey(value: string): void {
    auth.setApiKey(value);
  }

  async function loadKbs(): Promise<void> {
    await run(async () => {
      kbs.value = await adminApi.listKbs(apiKey.value);
      collections.value = await adminApi.vectorCollections(apiKey.value);
    });
  }

  async function selectKb(kbId: string): Promise<void> {
    selectedKbId.value = kbId;
    selectedFileId.value = null;
    fileChunks.value = null;
    await run(async () => {
      files.value = await adminApi.listFiles(apiKey.value, kbId);
    });
  }

  async function selectFile(fileId: string): Promise<void> {
    selectedFileId.value = fileId;
    await loadFileDetail(fileId);
  }

  async function loadFileDetail(fileId: string): Promise<void> {
    detailLoading.value = true;
    error.value = null;
    try {
      const [chunks, queries, audit, vectorStats] = await Promise.all([
        adminApi.fileChunks(apiKey.value, fileId),
        adminApi.queryLogs(apiKey.value),
        adminApi.auditLogs(apiKey.value),
        adminApi.vectorCollections(apiKey.value),
      ]);
      fileChunks.value = chunks;
      queryLogs.value = queries;
      auditLogs.value = audit;
      collections.value = vectorStats;
    } catch (caught) {
      error.value = caught instanceof Error ? caught.message : String(caught);
    } finally {
      detailLoading.value = false;
    }
  }

  async function refreshTrace(): Promise<void> {
    await run(async () => {
      const [queries, audit, vectorStats] = await Promise.all([
        adminApi.queryLogs(apiKey.value),
        adminApi.auditLogs(apiKey.value),
        adminApi.vectorCollections(apiKey.value),
      ]);
      queryLogs.value = queries;
      auditLogs.value = audit;
      collections.value = vectorStats;
    });
  }

  async function refreshFiles(): Promise<void> {
    if (!selectedKbId.value) {
      return;
    }
    await selectKb(selectedKbId.value);
  }

  async function clearVectors(): Promise<void> {
    await run(async () => {
      await adminApi.clearVectors(apiKey.value);
      collections.value = await adminApi.vectorCollections(apiKey.value);
    });
  }

  async function uploadDocument(file: File, docCompany: string): Promise<void> {
    if (!selectedKbId.value) {
      error.value = "Select a knowledge base before uploading.";
      return;
    }
    uploading.value = true;
    error.value = null;
    try {
      await adminApi.uploadDocument(apiKey.value, selectedKbId.value, file, docCompany);
      await selectKb(selectedKbId.value);
    } catch (caught) {
      error.value = caught instanceof Error ? caught.message : String(caught);
    } finally {
      uploading.value = false;
    }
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
    fileChunks,
    queryLogs,
    auditLogs,
    collections,
    selectedKbId,
    selectedFileId,
    selectedFile,
    error,
    loading,
    detailLoading,
    uploading,
    setApiKey,
    loadKbs,
    selectKb,
    selectFile,
    loadFileDetail,
    refreshTrace,
    refreshFiles,
    clearVectors,
    uploadDocument,
  };
});
