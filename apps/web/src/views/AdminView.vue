<script setup lang="ts">
import { onMounted } from "vue";

import { adminApi } from "@/api/admin";
import DetailColumn from "@/components/admin/DetailColumn.vue";
import FileColumn from "@/components/admin/FileColumn.vue";
import KbColumn from "@/components/admin/KbColumn.vue";
import { useAdminStore } from "@/stores/admin";
import type { AdminFile, AdminKb } from "@/types/admin";

const store = useAdminStore();

onMounted(() => {
  if (store.apiKey) {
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
  <div class="admin">
    <div class="keybar">
      <label>API Key</label>
      <input
        :value="store.apiKey"
        type="password"
        placeholder="X-API-Key"
        @change="store.setApiKey(($event.target as HTMLInputElement).value)"
      >
      <button type="button" @click="store.loadKbs()">加载</button>
      <span v-if="store.loading" class="state">加载中</span>
      <span v-if="store.detailLoading" class="state">详情刷新中</span>
      <span v-if="store.error" class="state err">{{ store.error }}</span>
    </div>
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
  </div>
</template>

<style scoped>
.admin {
  display: flex;
  flex-direction: column;
  height: calc(100vh - 110px);
  min-height: 520px;
  background: #eef3f8;
  color: #1d2635;
}
.keybar {
  display: flex;
  align-items: center;
  gap: 0.5rem;
  min-height: 44px;
  padding: 0.45rem 0.75rem;
  border-bottom: 1px solid #d6dee9;
  background: #f9fbfd;
  font-size: 0.8rem;
}
.keybar label {
  color: #596579;
}
.keybar input {
  width: min(360px, 36vw);
  padding: 0.34rem 0.5rem;
  border: 1px solid #ccd5e2;
  border-radius: 5px;
}
.keybar button {
  min-height: 30px;
  padding: 0.25rem 0.7rem;
  border: 0;
  border-radius: 5px;
  background: #2d66d8;
  color: #fff;
  cursor: pointer;
}
.keybar .state {
  color: #667286;
}
.keybar .state.err {
  color: #a33b2f;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.columns {
  display: grid;
  grid-template-columns: 260px minmax(420px, 1fr) 380px;
  flex: 1;
  min-height: 0;
}
@media (max-width: 980px) {
  .admin {
    height: auto;
  }
  .columns {
    grid-template-columns: 1fr;
  }
}
</style>
