<script setup lang="ts">
import { onMounted } from "vue";

import { adminApi } from "@/api/admin";
import DetailColumn from "@/components/admin/DetailColumn.vue";
import FileColumn from "@/components/admin/FileColumn.vue";
import KbColumn from "@/components/admin/KbColumn.vue";
import UploadPanel from "@/components/admin/UploadPanel.vue";
import { useAuthStore } from "@/stores/auth";
import { useAdminStore } from "@/stores/admin";
import type { AdminFile, AdminKb } from "@/types/admin";

const auth = useAuthStore();
const store = useAdminStore();

onMounted(() => {
  if (auth.hasUsableApiKey) {
    store.loadKbs();
  }
});

async function createKb(kb: { kb_id: string; name: string }): Promise<void> {
  try {
    await adminApi.createKb(store.apiKey, kb);
    await store.loadKbs();
  } catch (caught) {
    store.error = caught instanceof Error ? caught.message : String(caught);
  }
}

async function removeKb(kb: AdminKb): Promise<void> {
  try {
    await adminApi.deleteKb(store.apiKey, kb.kb_id);
    store.selectedKbId = null;
    store.selectedFileId = null;
    await store.loadKbs();
  } catch (caught) {
    store.error = caught instanceof Error ? caught.message : String(caught);
  }
}

async function lifecycle(action: () => Promise<unknown>): Promise<void> {
  try {
    await action();
    const selected = store.selectedFileId;
    if (store.selectedKbId) {
      await store.selectKb(store.selectedKbId);
    }
    if (selected && store.files.some((file) => file.file_id === selected)) {
      await store.selectFile(selected);
    }
  } catch (caught) {
    store.error = caught instanceof Error ? caught.message : String(caught);
  }
}

function toggleEnabled(file: AdminFile): void {
  lifecycle(() => adminApi.setEnabled(store.apiKey, file.file_id, !file.enabled));
}

function reprocess(file: AdminFile): void {
  lifecycle(() => adminApi.reprocessFile(store.apiKey, file.file_id));
}

function remove(file: AdminFile): void {
  lifecycle(() => adminApi.deleteFile(store.apiKey, file.file_id));
}

async function download(file: AdminFile): Promise<void> {
  try {
    const blob = await adminApi.downloadFile(store.apiKey, file.file_id);
    const url = URL.createObjectURL(blob);
    const link = document.createElement("a");
    link.href = url;
    link.download = file.filename;
    link.click();
    URL.revokeObjectURL(url);
  } catch (caught) {
    store.error = caught instanceof Error ? caught.message : String(caught);
  }
}
</script>

<template>
  <section class="knowledge-view">
    <header class="page-head">
      <div>
        <h1>Knowledge</h1>
        <p>KB files, upload, chunks, quality stats, and retrieval lifecycle.</p>
      </div>
      <button type="button" :disabled="!auth.hasUsableApiKey || store.loading" @click="store.loadKbs">
        {{ store.loading ? "Loading" : "Refresh" }}
      </button>
    </header>

    <div v-if="!auth.hasUsableApiKey" class="gate">
      Paste a valid X-API-Key in the left sidebar to manage knowledge bases.
    </div>

    <template v-else>
      <UploadPanel
        :kb-selected="!!store.selectedKbId"
        :uploading="store.uploading"
        @upload="store.uploadDocument($event.file, $event.docCompany)"
      />
      <p v-if="store.error" class="error">{{ store.error }}</p>
      <div class="columns">
        <KbColumn
          :kbs="store.kbs"
          :selected-kb-id="store.selectedKbId"
          @select="store.selectKb($event)"
          @create="createKb"
          @remove="removeKb"
        />
        <FileColumn
          :files="store.files"
          :selected-file-id="store.selectedFileId"
          :kb-selected="!!store.selectedKbId"
          @select="store.selectFile($event)"
          @toggle-enabled="toggleEnabled"
          @reprocess="reprocess"
          @download="download"
          @remove="remove"
        />
        <DetailColumn
          :file="store.selectedFile"
          :chunks="store.fileChunks"
          :query-logs="store.queryLogs"
          :audit-logs="store.auditLogs"
          :collections="store.collections"
          :loading="store.detailLoading"
          @refresh="store.refreshTrace"
          @clear-vectors="store.clearVectors"
        />
      </div>
    </template>
  </section>
</template>

<style scoped>
.knowledge-view {
  display: grid;
  grid-template-rows: auto auto minmax(0, 1fr);
  gap: var(--sp-3);
  height: 100vh;
  min-height: 620px;
  padding: var(--sp-4);
  color: var(--c-text);
}

.page-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: var(--sp-4);
}

.page-head h1 {
  margin: 0;
  font-size: 22px;
}

.page-head p {
  margin: 3px 0 0;
  color: var(--c-text-muted);
  font-size: 13px;
}

.page-head button {
  min-height: 36px;
  border: 1px solid var(--c-brand);
  border-radius: var(--r-sm);
  background: var(--c-brand);
  color: #fff;
  padding: 0 14px;
  font-weight: 700;
}

.page-head button:disabled {
  border-color: var(--c-border-strong);
  background: #b8c1cc;
}

.gate,
.error {
  border-radius: var(--r-md);
  padding: var(--sp-3);
  font-size: 13px;
}

.gate {
  border: 1px solid var(--c-border);
  background: var(--c-surface);
  color: var(--c-text-muted);
}

.error {
  border: 1px solid #e3b5ae;
  background: var(--c-danger-soft);
  color: var(--c-danger);
}

.columns {
  display: grid;
  grid-template-columns: 260px minmax(420px, 1fr) 380px;
  min-height: 0;
  overflow: hidden;
  border: 1px solid var(--c-border);
  border-radius: var(--r-md);
  background: var(--c-surface);
}

@media (max-width: 1120px) {
  .knowledge-view {
    height: auto;
  }

  .columns {
    grid-template-columns: 1fr;
    overflow: visible;
  }
}
</style>
