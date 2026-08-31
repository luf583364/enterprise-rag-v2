// P4-C admin store. Holds the three-column selection state. The apiKey getter is
// a temporary compatibility seam; browser authentication uses an HttpOnly cookie. Actions wrap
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
  IngestionJob,
  QueryLogRecord,
} from "@/types/admin";

// P1-1: terminal IngestionStatus values — polling stops here, progress=100.
const TERMINAL_JOB_STATUSES = new Set(["ready", "pending_activation", "failed", "needs_ocr"]);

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
  let selectionGeneration = 0;
  let detailGeneration = 0;

  const selectedFile = computed<AdminFile | null>(
    () => files.value.find((file) => file.file_id === selectedFileId.value) ?? null,
  );

  function setApiKey(value: string): void {
    auth.setApiKey(value);
  }

  async function loadKbs(): Promise<void> {
    await run(async () => {
      const [loadedKbs, vectorStats] = await Promise.all([
        adminApi.listKbs(apiKey.value),
        adminApi.vectorCollections(apiKey.value),
      ]);
      kbs.value = await hydrateKbTimesFromFiles(loadedKbs);
      collections.value = vectorStats;
    });
  }

  async function selectKb(kbId: string): Promise<void> {
    const generation = ++selectionGeneration;
    detailGeneration += 1;
    selectedKbId.value = kbId;
    selectedFileId.value = null;
    files.value = [];
    fileChunks.value = null;
    detailLoading.value = false;
    loading.value = true;
    error.value = null;
    try {
      const loadedFiles = await adminApi.listFiles(apiKey.value, kbId);
      if (generation === selectionGeneration && selectedKbId.value === kbId) {
        files.value = loadedFiles;
      }
    } catch (caught) {
      if (generation === selectionGeneration && selectedKbId.value === kbId) {
        error.value = caught instanceof Error ? caught.message : String(caught);
      }
    } finally {
      if (generation === selectionGeneration && selectedKbId.value === kbId) {
        loading.value = false;
      }
    }
  }

  async function selectFile(fileId: string): Promise<void> {
    selectedFileId.value = fileId;
    await loadFileDetail(fileId);
  }

  async function loadFileDetail(fileId: string): Promise<void> {
    const kbId = selectedKbId.value;
    if (!kbId) {
      error.value = "Select a knowledge base before loading file details.";
      return;
    }
    const generation = ++detailGeneration;
    const selectedGeneration = selectionGeneration;
    detailLoading.value = true;
    error.value = null;
    try {
      const [chunks, queries, audit, vectorStats] = await Promise.all([
        adminApi.fileChunks(apiKey.value, fileId, kbId),
        adminApi.queryLogs(apiKey.value),
        adminApi.auditLogs(apiKey.value),
        adminApi.vectorCollections(apiKey.value),
      ]);
      if (
        generation !== detailGeneration ||
        selectedGeneration !== selectionGeneration ||
        selectedKbId.value !== kbId ||
        selectedFileId.value !== fileId
      ) {
        return;
      }
      fileChunks.value = chunks;
      patchFileChunkCount(fileId, chunks.chunks.length);
      queryLogs.value = queries;
      auditLogs.value = audit;
      collections.value = vectorStats;
    } catch (caught) {
      if (
        generation === detailGeneration &&
        selectedGeneration === selectionGeneration &&
        selectedKbId.value === kbId &&
        selectedFileId.value === fileId
      ) {
        error.value = caught instanceof Error ? caught.message : String(caught);
      }
    } finally {
      if (generation === detailGeneration) {
        detailLoading.value = false;
      }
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
    const kbId = selectedKbId.value;
    if (!kbId) {
      error.value = "Select a knowledge base before uploading.";
      return;
    }
    uploading.value = true;
    error.value = null;
    try {
      const job = await adminApi.uploadDocument(apiKey.value, kbId, file, docCompany);
      if (selectedKbId.value === kbId) {
        await selectKb(kbId);
      }
      // Async pipeline (P1-1): don't block the dropzone on the full ingest —
      // poll in the background and patch the file row's progress in place.
      void pollJobUntilDone(job.job_id);
    } catch (caught) {
      error.value = caught instanceof Error ? caught.message : String(caught);
    } finally {
      uploading.value = false;
    }
  }

  async function pollJobUntilDone(jobId: string, intervalMs = 900, maxAttempts = 200): Promise<void> {
    for (let attempt = 0; attempt < maxAttempts; attempt += 1) {
      await sleep(intervalMs);
      let job: IngestionJob;
      try {
        job = await adminApi.getJob(apiKey.value, jobId);
      } catch {
        return; // best-effort polling: stop quietly on a network/404 error
      }
      patchFileFromJob(job);
      if (TERMINAL_JOB_STATUSES.has(job.status)) {
        if (selectedKbId.value === job.kb_id) {
          try {
            files.value = await adminApi.listFiles(apiKey.value, job.kb_id);
          } catch {
            return;
          }
        }
        if (selectedKbId.value === job.kb_id && selectedFileId.value === job.file_id) {
          await loadFileDetail(job.file_id);
        }
        return;
      }
    }
  }

  function patchFileFromJob(job: IngestionJob): void {
    if (selectedKbId.value !== job.kb_id) {
      return;
    }
    const index = files.value.findIndex((file) => file.file_id === job.file_id);
    if (index === -1) {
      return;
    }
    files.value[index] = {
      ...files.value[index],
      status: job.status,
      error: job.error,
      stage: job.stage,
      progress: job.progress,
    };
  }

  function patchFileChunkCount(fileId: string, chunkCount: number): void {
    const index = files.value.findIndex((file) => file.file_id === fileId);
    if (index === -1) {
      return;
    }
    files.value[index] = {
      ...files.value[index],
      chunk_count: chunkCount,
    };
  }

  async function hydrateKbTimesFromFiles(loadedKbs: AdminKb[]): Promise<AdminKb[]> {
    const missingTimeKbs = loadedKbs.filter(
      (kb) => !kb.created_at && !kb.updated_at && kb.file_count > 0,
    );
    if (missingTimeKbs.length === 0) {
      return loadedKbs;
    }

    const timestampsByKb = new Map<string, { created_at?: string; updated_at?: string }>();
    await Promise.all(
      missingTimeKbs.map(async (kb) => {
        try {
          const kbFiles = await adminApi.listFiles(apiKey.value, kb.kb_id);
          const created_at = pickBoundaryTimestamp(kbFiles, "created", "min");
          const updated_at = pickBoundaryTimestamp(kbFiles, "updated", "max");
          if (created_at || updated_at) {
            timestampsByKb.set(kb.kb_id, { created_at, updated_at });
          }
        } catch {
          // Best-effort fallback: the KB list should still render if one file
          // list request fails.
        }
      }),
    );

    return loadedKbs.map((kb) => {
      const timestamps = timestampsByKb.get(kb.kb_id);
      if (!timestamps) {
        return kb;
      }
      return {
        ...kb,
        created_at: kb.created_at ?? timestamps.created_at ?? timestamps.updated_at,
        updated_at: kb.updated_at ?? timestamps.updated_at ?? timestamps.created_at,
      };
    });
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

function sleep(ms: number): Promise<void> {
  return new Promise((resolve) => setTimeout(resolve, ms));
}

function pickBoundaryTimestamp(
  files: AdminFile[],
  source: "created" | "updated",
  boundary: "max" | "min",
): string | undefined {
  const timestamps = files
    .map((file) =>
      source === "created"
        ? file.uploaded_at ?? file.created_at ?? file.updated_at
        : file.updated_at ?? file.uploaded_at ?? file.created_at,
    )
    .filter((value): value is string => Boolean(value));
  if (timestamps.length === 0) {
    return undefined;
  }
  return timestamps.reduce((selected, current) => {
    const selectedTime = Date.parse(selected);
    const currentTime = Date.parse(current);
    if (Number.isNaN(selectedTime) || Number.isNaN(currentTime)) {
      return boundary === "min" ? selected : current;
    }
    return boundary === "min"
      ? currentTime < selectedTime ? current : selected
      : currentTime > selectedTime ? current : selected;
  });
}
