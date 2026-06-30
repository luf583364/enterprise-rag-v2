<script setup lang="ts">
import { onMounted } from "vue";

import DetailColumn from "@/components/admin/DetailColumn.vue";
import FileColumn from "@/components/admin/FileColumn.vue";
import KbColumn from "@/components/admin/KbColumn.vue";
import { adminApi } from "@/api/admin";
import { useAdminStore } from "@/stores/admin";
import type { AdminFile } from "@/types/admin";

// P4-C KB-management shell (three columns: KB · files · detail). Layout mirrors
// V1 admin_static/kb_admin.html, rebuilt as typed Vue. Lifecycle mutations call
// the admin API (501 until Codex lands the backend); errors surface in the bar.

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

async function lifecycle(action: () => Promise<unknown>): Promise<void> {
  try {
    await action();
    if (store.selectedKbId) {
      await store.selectKb(store.selectedKbId);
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
      <span v-if="store.loading" class="state">加载中…</span>
      <span v-if="store.error" class="state err">{{ store.error }}</span>
    </div>
    <div class="columns">
      <KbColumn
        :kbs="store.kbs"
        :selected-kb-id="store.selectedKbId"
        @select="store.selectKb($event)"
        @create="createKb"
      />
      <FileColumn
        :files="store.files"
        :selected-file-id="store.selectedFileId"
        :kb-selected="!!store.selectedKbId"
        @select="store.selectFile($event)"
        @toggle-enabled="toggleEnabled"
        @reprocess="reprocess"
        @remove="remove"
      />
      <DetailColumn :file="store.selectedFile" />
    </div>
  </div>
</template>

<style scoped>
.admin {
  display: flex;
  flex-direction: column;
  height: calc(100vh - 110px);
}
.keybar {
  display: flex;
  align-items: center;
  gap: 0.5rem;
  padding: 0.5rem 0.75rem;
  border-bottom: 1px solid #e1e5ec;
  font-size: 0.8rem;
}
.keybar input {
  padding: 0.3rem 0.5rem;
  border: 1px solid #d4dae3;
  border-radius: 6px;
}
.keybar .state {
  color: #6b7585;
}
.keybar .state.err {
  color: #a33b2f;
}
.columns {
  display: grid;
  grid-template-columns: 240px 1fr 320px;
  flex: 1;
  min-height: 0;
}
</style>
