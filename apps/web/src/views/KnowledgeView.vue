<script setup lang="ts">
import { computed, onMounted, ref } from "vue";
import { useRouter } from "vue-router";

import { adminApi } from "@/api/admin";
import UploadPanel from "@/components/admin/UploadPanel.vue";
import { useAuthStore } from "@/stores/auth";
import { useAdminStore } from "@/stores/admin";
import type { AdminFile, AdminKb } from "@/types/admin";

const auth = useAuthStore();
const store = useAdminStore();
const router = useRouter();
const newKbId = ref("");
const newKbName = ref("");

const selectedKb = computed(
  () => store.kbs.find((kb) => kb.kb_id === store.selectedKbId) ?? null,
);
const selectedFile = computed(() => store.selectedFile);
const qualityRows = computed(() => Object.entries(store.fileChunks?.quality_stats ?? {}));

onMounted(() => {
  if (auth.hasUsableApiKey) {
    store.loadKbs();
  }
});

async function refreshAll(): Promise<void> {
  await store.loadKbs();
  if (store.selectedKbId) {
    await store.selectKb(store.selectedKbId);
  }
}

async function createKb(): Promise<void> {
  const kbId = newKbId.value.trim();
  if (!kbId) {
    return;
  }
  try {
    await adminApi.createKb(store.apiKey, { kb_id: kbId, name: newKbName.value.trim() || kbId });
    newKbId.value = "";
    newKbName.value = "";
    await store.loadKbs();
    await store.selectKb(kbId);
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

function statusClass(value: string): string {
  const normalized = value.toLowerCase();
  if (normalized.includes("fail") || normalized.includes("error")) return "danger";
  if (normalized.includes("ocr") || normalized.includes("pending")) return "warning";
  if (normalized.includes("ready") || normalized.includes("complete")) return "success";
  return "neutral";
}
</script>

<template>
  <section class="knowledge-page">
    <header class="knowledge-header">
      <div>
        <h1>知识库管理</h1>
        <p>文件上传后进入解析、切分、向量化流程，完成后即可回到聊天页提问。</p>
      </div>
      <div class="header-actions">
        <button type="button" class="btn-ghost" @click="router.push('/')">返回聊天</button>
        <button type="button" class="btn-ghost" :disabled="store.loading" @click="refreshAll">
          {{ store.loading ? "刷新中" : "刷新" }}
        </button>
      </div>
    </header>

    <p v-if="!auth.hasUsableApiKey" class="notice">
      请先在左侧栏填写有效 X-API-Key，再管理知识库。
    </p>
    <p v-else-if="store.error" class="notice danger">{{ store.error }}</p>

    <div v-if="auth.hasUsableApiKey" class="knowledge-body">
      <aside class="kb-sidebar">
        <div class="kb-sidebar-head">
          <strong>知识库</strong>
          <span>{{ store.kbs.length }}</span>
        </div>

        <div class="kb-list">
          <button
            v-for="kb in store.kbs"
            :key="kb.kb_id"
            type="button"
            class="kb-item"
            :class="{ active: kb.kb_id === store.selectedKbId }"
            @click="store.selectKb(kb.kb_id)"
          >
            <span class="kb-name">{{ kb.name }}</span>
            <span class="kb-meta">{{ kb.kb_id }} · {{ kb.file_count }} files</span>
            <span class="kb-delete" title="删除知识库" @click.stop="removeKb(kb)">×</span>
          </button>
          <p v-if="!store.kbs.length" class="empty">暂无知识库</p>
        </div>

        <form class="kb-create" @submit.prevent="createKb">
          <input v-model="newKbId" placeholder="kb_id">
          <input v-model="newKbName" placeholder="名称（可选）">
          <button type="submit">New Knowledge Base</button>
        </form>
      </aside>

      <div class="knowledge-resizer" role="separator" aria-orientation="vertical" />

      <main class="detail-panel">
        <section v-if="selectedKb" class="kb-detail-card">
          <div class="detail-title-row">
            <div class="detail-title">
              <h2>{{ selectedKb.name }}</h2>
              <p>
                <span>{{ selectedKb.kb_id }}</span>
                <span> · {{ selectedKb.file_count }} files</span>
                <span v-if="store.collections.length"> · {{ store.collections.length }} collections</span>
              </p>
            </div>
            <div class="detail-actions">
              <button type="button" @click="store.selectKb(selectedKb.kb_id)">刷新文件</button>
            </div>
          </div>

          <div class="info-strip">
            <span>i</span>
            <p>上传入口走 V2 真实 multipart API，文件状态、chunks 与质量统计来自后端管理接口。</p>
          </div>

          <UploadPanel
            :kb-selected="!!store.selectedKbId"
            :uploading="store.uploading"
            @upload="store.uploadDocument($event.file, $event.docCompany)"
          />

          <section class="file-table-card">
            <header>
              <h3>文件列表</h3>
              <span>{{ store.files.length }} files</span>
            </header>
            <div class="file-table-wrap">
              <table>
                <thead>
                  <tr>
                    <th>文件</th>
                    <th>类型</th>
                    <th>状态</th>
                    <th>启用</th>
                    <th>操作</th>
                  </tr>
                </thead>
                <tbody>
                  <tr
                    v-for="file in store.files"
                    :key="file.file_id"
                    :class="{ active: file.file_id === store.selectedFileId, disabled: !file.enabled }"
                    @click="store.selectFile(file.file_id)"
                  >
                    <td>
                      <strong>{{ file.filename }}</strong>
                      <small>{{ file.file_id }}</small>
                    </td>
                    <td>{{ file.content_type || "unknown" }}</td>
                    <td><span class="status" :class="statusClass(file.status)">{{ file.status }}</span></td>
                    <td>{{ file.enabled ? "是" : "否" }}</td>
                    <td class="actions" @click.stop>
                      <button type="button" @click="toggleEnabled(file)">
                        {{ file.enabled ? "停用" : "启用" }}
                      </button>
                      <button type="button" @click="reprocess(file)">重跑</button>
                      <button type="button" @click="download(file)">下载</button>
                      <button type="button" class="danger" @click="remove(file)">删除</button>
                    </td>
                  </tr>
                  <tr v-if="!store.files.length">
                    <td colspan="5" class="empty">该知识库暂无文件</td>
                  </tr>
                </tbody>
              </table>
            </div>
          </section>

          <section v-if="selectedFile" class="file-detail-inline">
            <header>
              <div>
                <h3>{{ selectedFile.filename }}</h3>
                <p>{{ selectedFile.file_id }}</p>
              </div>
              <span class="status" :class="statusClass(selectedFile.status)">{{ selectedFile.status }}</span>
            </header>

            <div v-if="qualityRows.length" class="quality-grid">
              <div v-for="[key, value] in qualityRows" :key="key">
                <span>{{ key }}</span>
                <strong>{{ value }}</strong>
              </div>
            </div>

            <ol v-if="store.fileChunks?.chunks.length" class="chunk-list">
              <li v-for="chunk in store.fileChunks.chunks.slice(0, 6)" :key="chunk.chunk_id">
                <strong>{{ chunk.chunk_type || "chunk" }} · {{ chunk.source_span || "-" }}</strong>
                <p>{{ chunk.text_preview }}</p>
              </li>
            </ol>
            <p v-else class="empty">暂无 chunks 详情</p>
          </section>
        </section>

        <section v-else class="empty-detail">
          <h2>选择或创建一个知识库</h2>
          <p>创建知识库后上传文件，解析完成即可返回聊天页面进行 RAG 问答。</p>
        </section>
      </main>
    </div>
  </section>
</template>

<style scoped>
.knowledge-page {
  display: flex;
  flex-direction: column;
  height: 100vh;
  min-height: 620px;
  background: var(--c-bg);
}

.knowledge-header {
  flex: none;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 16px;
  min-height: 64px;
  border-bottom: 1px solid var(--c-border);
  background: var(--c-surface);
  padding: 0 22px;
}

.knowledge-header h1,
.detail-title h2,
.empty-detail h2,
.file-detail-inline h3 {
  margin: 0;
  color: var(--c-text);
}

.knowledge-header h1 {
  font-size: 20px;
}

.knowledge-header p,
.detail-title p,
.empty-detail p,
.file-detail-inline p {
  margin: 4px 0 0;
  color: var(--c-text-muted);
  font-size: 12px;
}

.header-actions,
.detail-actions,
.actions {
  display: flex;
  align-items: center;
  gap: 8px;
}

.btn-ghost,
.detail-actions button,
.actions button,
.kb-create button {
  min-height: 32px;
  border: 1px solid var(--c-border);
  border-radius: var(--r-md);
  background: var(--c-surface);
  color: var(--c-text-sub);
  padding: 0 12px;
  font-size: 12px;
  font-weight: 600;
}

.btn-ghost:hover,
.detail-actions button:hover,
.actions button:hover {
  border-color: var(--c-brand);
  color: var(--c-brand);
}

.notice {
  margin: 14px 22px 0;
  border: 1px solid var(--c-border);
  border-radius: var(--r-md);
  background: var(--c-surface);
  color: var(--c-text-sub);
  padding: 10px 12px;
  font-size: 13px;
}

.notice.danger {
  border-color: #e3b5ae;
  background: var(--c-danger-bg);
  color: var(--c-danger);
}

.knowledge-body {
  --knowledge-sidebar-width: 300px;
  flex: 1;
  min-height: 0;
  display: grid;
  grid-template-columns: var(--knowledge-sidebar-width) 8px minmax(0, 1fr);
  padding: 16px;
}

.kb-sidebar {
  min-width: 0;
  border: 1px solid var(--c-border);
  border-radius: var(--r-lg) 0 0 var(--r-lg);
  background: var(--c-surface);
  display: flex;
  flex-direction: column;
  overflow: hidden;
}

.kb-sidebar-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  min-height: 48px;
  border-bottom: 1px solid var(--c-border);
  padding: 0 14px;
}

.kb-sidebar-head strong {
  font-size: 14px;
}

.kb-sidebar-head span {
  color: var(--c-text-muted);
  font-size: 12px;
}

.kb-list {
  flex: 1;
  min-height: 0;
  overflow: auto;
  padding: 10px;
}

.kb-item {
  position: relative;
  display: grid;
  gap: 2px;
  width: 100%;
  min-height: 54px;
  border: 1px solid transparent;
  border-radius: var(--r-md);
  background: transparent;
  color: var(--c-text-sub);
  padding: 8px 30px 8px 10px;
  text-align: left;
}

.kb-item:hover,
.kb-item.active {
  border-color: #bdd0eb;
  background: var(--c-brand-soft);
  color: var(--c-brand);
}

.kb-name,
.kb-meta {
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.kb-name {
  color: var(--c-text);
  font-size: 13px;
  font-weight: 700;
}

.kb-meta {
  color: var(--c-text-muted);
  font-size: 11px;
}

.kb-delete {
  position: absolute;
  top: 12px;
  right: 8px;
  display: grid;
  place-items: center;
  width: 22px;
  height: 22px;
  border-radius: var(--r-sm);
  color: var(--c-text-muted);
}

.kb-delete:hover {
  background: var(--c-danger-bg);
  color: var(--c-danger);
}

.kb-create {
  display: grid;
  gap: 8px;
  border-top: 1px solid var(--c-border);
  padding: 12px;
}

.kb-create input {
  min-width: 0;
  height: 32px;
  border: 1px solid var(--c-border);
  border-radius: var(--r-sm);
  background: var(--c-surface-2);
  padding: 0 9px;
  font-size: 12px;
}

.kb-create button {
  border-color: var(--c-brand);
  background: var(--c-brand);
  color: #fff;
}

.knowledge-resizer {
  background: linear-gradient(90deg, transparent, var(--c-border), transparent);
}

.detail-panel {
  min-width: 0;
  overflow: auto;
  border: 1px solid var(--c-border);
  border-left: 0;
  border-radius: 0 var(--r-lg) var(--r-lg) 0;
  background: var(--c-surface-2);
  padding: 16px;
}

.kb-detail-card,
.empty-detail {
  border: 1px solid var(--c-border);
  border-radius: var(--r-lg);
  background: var(--c-surface);
  box-shadow: var(--sh-1);
  padding: 16px;
}

.detail-title-row,
.file-table-card header,
.file-detail-inline header {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 16px;
}

.detail-title h2 {
  font-size: 22px;
}

.info-strip {
  display: flex;
  align-items: flex-start;
  gap: 10px;
  margin: 16px 0;
  border: 1px solid #d5e2f5;
  border-radius: var(--r-md);
  background: var(--c-brand-soft);
  color: var(--c-brand);
  padding: 10px 12px;
}

.info-strip span {
  display: grid;
  flex: none;
  place-items: center;
  width: 18px;
  height: 18px;
  border-radius: 999px;
  background: var(--c-brand);
  color: #fff;
  font-size: 12px;
  font-weight: 700;
}

.info-strip p {
  margin: 0;
  color: var(--c-text-sub);
  font-size: 12px;
}

.file-table-card,
.file-detail-inline {
  margin-top: 16px;
  border: 1px solid var(--c-border);
  border-radius: var(--r-md);
  background: var(--c-surface);
  overflow: hidden;
}

.file-table-card header,
.file-detail-inline header {
  min-height: 48px;
  border-bottom: 1px solid var(--c-border);
  padding: 12px 14px;
}

.file-table-card h3,
.file-detail-inline h3 {
  margin: 0;
  font-size: 15px;
}

.file-table-card header span {
  color: var(--c-text-muted);
  font-size: 12px;
}

.file-table-wrap {
  overflow: auto;
}

table {
  width: 100%;
  border-collapse: collapse;
  font-size: 13px;
}

th,
td {
  border-bottom: 1px solid var(--c-border);
  padding: 10px 12px;
  text-align: left;
  vertical-align: top;
}

th {
  background: var(--c-surface-2);
  color: var(--c-text-muted);
  font-size: 12px;
}

tr.active {
  background: var(--c-brand-soft);
}

tr.disabled {
  opacity: 0.62;
}

td strong,
td small {
  display: block;
  min-width: 0;
  overflow-wrap: anywhere;
}

td small {
  margin-top: 2px;
  color: var(--c-text-muted);
  font-size: 11px;
}

.status {
  display: inline-flex;
  border-radius: 999px;
  padding: 2px 8px;
  font-size: 12px;
  font-weight: 700;
}

.status.success {
  background: var(--c-success-bg);
  color: var(--c-success);
}

.status.warning {
  background: var(--c-warning-bg);
  color: var(--c-warning);
}

.status.danger {
  background: var(--c-danger-bg);
  color: var(--c-danger);
}

.status.neutral {
  background: var(--c-surface-hover);
  color: var(--c-text-sub);
}

.actions {
  flex-wrap: wrap;
}

.actions button.danger {
  border-color: #e3b5ae;
  color: var(--c-danger);
}

.file-detail-inline {
  padding-bottom: 14px;
}

.quality-grid {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: 10px;
  padding: 14px;
}

.quality-grid div {
  display: grid;
  gap: 3px;
  border-radius: var(--r-md);
  background: var(--c-surface-2);
  padding: 10px;
}

.quality-grid span {
  color: var(--c-text-muted);
  font-size: 11px;
}

.quality-grid strong {
  color: var(--c-text);
  font-size: 18px;
}

.chunk-list {
  display: grid;
  gap: 10px;
  margin: 0;
  padding: 0 14px;
  list-style: none;
}

.chunk-list li {
  border: 1px solid var(--c-border);
  border-radius: var(--r-md);
  background: var(--c-surface-2);
  padding: 10px;
}

.chunk-list strong {
  color: var(--c-text-sub);
  font-size: 12px;
}

.chunk-list p {
  margin: 6px 0 0;
  color: var(--c-text);
  font-size: 12px;
  line-height: 1.5;
}

.empty,
.empty-detail {
  color: var(--c-text-muted);
  font-size: 13px;
}

.empty-detail {
  display: grid;
  place-content: center;
  min-height: 420px;
  text-align: center;
}

@media (max-width: 1060px) {
  .knowledge-page {
    height: auto;
  }

  .knowledge-body {
    grid-template-columns: 1fr;
  }

  .knowledge-resizer {
    display: none;
  }

  .kb-sidebar,
  .detail-panel {
    border-radius: var(--r-lg);
  }

  .detail-panel {
    border-left: 1px solid var(--c-border);
    border-top: 0;
  }
}
</style>
