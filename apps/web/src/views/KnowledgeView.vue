<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref } from "vue";
import { useRouter } from "vue-router";

import { adminApi } from "@/api/admin";
import AppIcon from "@/components/AppIcon.vue";
import { useAdminStore } from "@/stores/admin";
import { useAuthStore } from "@/stores/auth";
import { useChatStore } from "@/stores/chat";
import type { AdminFile, AdminKb } from "@/types/admin";

const auth = useAuthStore();
const chat = useChatStore();
const store = useAdminStore();
const router = useRouter();

const newKbId = ref("");
const newKbName = ref("");
const docCompany = ref("");
const uploadInputRef = ref<HTMLInputElement | null>(null);
const dragging = ref(false);
const knowledgeBodyRef = ref<HTMLElement | null>(null);
const sidebarWidth = ref(300);

const selectedKb = computed(
  () => store.kbs.find((kb) => kb.kb_id === store.selectedKbId) ?? null,
);
const selectedFile = computed(() => store.selectedFile);
const qualityRows = computed(() => Object.entries(store.fileChunks?.quality_stats ?? {}));
const filteredKbs = computed(() => store.kbs);

onMounted(() => {
  restoreSidebarWidth();
  if (auth.hasUsableApiKey) void refreshAll();
});

onBeforeUnmount(() => {
  removeResizeListeners();
  document.body.classList.remove("kb-resizing");
});

async function refreshAll(): Promise<void> {
  await store.loadKbs();
  if (!store.selectedKbId && store.kbs.length) {
    await store.selectKb(store.kbs[0].kb_id);
  } else if (store.selectedKbId) {
    await store.selectKb(store.selectedKbId);
  }
}

async function createKb(): Promise<void> {
  const kbId = newKbId.value.trim();
  if (!kbId) return;
  try {
    await adminApi.createKb(store.apiKey, { kb_id: kbId, name: newKbName.value.trim() || kbId });
    newKbId.value = "";
    newKbName.value = "";
    await refreshAll();
    await store.selectKb(kbId);
  } catch (caught) {
    store.error = caught instanceof Error ? caught.message : String(caught);
  }
}

async function removeKb(kb: AdminKb): Promise<void> {
  if (!window.confirm(`确认删除知识库？\n${kb.name} (${kb.kb_id})`)) return;
  try {
    await adminApi.deleteKb(store.apiKey, kb.kb_id);
    store.selectedKbId = null;
    store.selectedFileId = null;
    await refreshAll();
  } catch (caught) {
    store.error = caught instanceof Error ? caught.message : String(caught);
  }
}

function bindSelectedKbToChat(): void {
  if (!selectedKb.value) return;
  chat.kbId = selectedKb.value.kb_id;
  void router.push("/");
}

function openUploadPicker(): void {
  if (!store.selectedKbId || store.uploading) return;
  uploadInputRef.value?.click();
}

function onFileSelected(event: Event): void {
  const input = event.target as HTMLInputElement;
  const file = input.files?.[0];
  if (file) void uploadFile(file);
  input.value = "";
}

function onDrop(event: DragEvent): void {
  dragging.value = false;
  const file = event.dataTransfer?.files?.[0];
  if (file) void uploadFile(file);
}

async function uploadFile(file: File): Promise<void> {
  if (!store.selectedKbId) {
    store.error = "请先选择知识库";
    return;
  }
  await store.uploadDocument(file, docCompany.value.trim());
  docCompany.value = "";
}

async function lifecycle(action: () => Promise<unknown>): Promise<void> {
  try {
    await action();
    const selected = store.selectedFileId;
    if (store.selectedKbId) await store.selectKb(store.selectedKbId);
    if (selected && store.files.some((file) => file.file_id === selected)) {
      await store.selectFile(selected);
    }
  } catch (caught) {
    store.error = caught instanceof Error ? caught.message : String(caught);
  }
}

function toggleEnabled(file: AdminFile): void {
  void lifecycle(() => adminApi.setEnabled(store.apiKey, file.file_id, !file.enabled));
}

function reprocess(file: AdminFile): void {
  void lifecycle(() => adminApi.reprocessFile(store.apiKey, file.file_id));
}

function remove(file: AdminFile): void {
  if (!window.confirm(`确认删除文件？\n${file.filename}`)) return;
  void lifecycle(() => adminApi.deleteFile(store.apiKey, file.file_id));
}

async function download(file: AdminFile): Promise<void> {
  try {
    const blob = await adminApi.downloadFile(store.apiKey, file.file_id);
    const url = URL.createObjectURL(blob);
    const link = document.createElement("a");
    link.href = url;
    link.download = file.filename;
    document.body.appendChild(link);
    link.click();
    link.remove();
    URL.revokeObjectURL(url);
  } catch (caught) {
    store.error = caught instanceof Error ? caught.message : String(caught);
  }
}

function statusClass(value: string): string {
  const normalized = value.toLowerCase();
  if (normalized.includes("fail") || normalized.includes("error")) return "danger";
  if (normalized.includes("ocr") || normalized.includes("pending") || normalized.includes("process")) return "warning";
  if (normalized.includes("ready") || normalized.includes("complete") || normalized.includes("indexed")) return "success";
  return "neutral";
}

function shortId(value: string): string {
  return value.length > 12 ? value.slice(0, 12) : value;
}

function fileType(file: AdminFile): string {
  const fromContentType = file.content_type?.split("/").pop();
  const suffix = file.filename.includes(".") ? file.filename.split(".").pop() : "";
  return suffix || fromContentType || "unknown";
}

function progressValue(file: AdminFile): number | null {
  const normalized = file.status.toLowerCase();
  if (normalized.includes("complete") || normalized.includes("ready") || normalized.includes("indexed")) return 100;
  if (normalized.includes("fail") || normalized.includes("error")) return 100;
  if (normalized.includes("pending") || normalized.includes("process")) return 45;
  return null;
}

function restoreSidebarWidth(): void {
  const raw = window.localStorage.getItem("knowledge_sidebar_width");
  const saved = Number(raw);
  sidebarWidth.value = Number.isFinite(saved) ? clampSidebarWidth(saved) : 300;
}

function startResize(event: MouseEvent): void {
  event.preventDefault();
  document.body.classList.add("kb-resizing");
  window.addEventListener("mousemove", resizeSidebar);
  window.addEventListener("mouseup", stopResize);
}

function resizeSidebar(event: MouseEvent): void {
  const rect = knowledgeBodyRef.value?.getBoundingClientRect();
  if (!rect) return;
  sidebarWidth.value = clampSidebarWidth(event.clientX - rect.left);
}

function stopResize(): void {
  sidebarWidth.value = clampSidebarWidth(sidebarWidth.value);
  window.localStorage.setItem("knowledge_sidebar_width", String(sidebarWidth.value));
  document.body.classList.remove("kb-resizing");
  removeResizeListeners();
}

function removeResizeListeners(): void {
  window.removeEventListener("mousemove", resizeSidebar);
  window.removeEventListener("mouseup", stopResize);
}

function clampSidebarWidth(value: number): number {
  const pageWidth = knowledgeBodyRef.value?.clientWidth || window.innerWidth;
  const max = Math.min(380, Math.floor(pageWidth * 0.42));
  return Math.max(260, Math.min(max, Math.round(value)));
}
</script>

<template>
  <section class="knowledge-page">
    <header class="kb-header">
      <div class="title-block">
        <h1>Knowledge Base</h1>
        <p>创建知识库并上传文件，处理完成后可返回聊天页面基于文件内容提问。</p>
      </div>
      <div class="header-actions">
        <button class="ghost-btn" type="button" :disabled="store.loading" @click="refreshAll">
          <AppIcon name="refresh" :size="14" />
          <span>{{ store.loading ? "Refreshing" : "Refresh" }}</span>
        </button>
        <button class="primary-btn" type="button" @click="newKbId ? createKb() : undefined">
          <AppIcon name="plus" :size="14" />
          <span>New Knowledge Base</span>
        </button>
        <button class="ghost-btn" type="button" @click="router.push('/')">
          <AppIcon name="message" :size="14" />
          <span>Go To Chat</span>
        </button>
      </div>
    </header>

    <p v-if="!auth.hasUsableApiKey" class="notice">请先在左侧栏填写有效 X-API-Key，再管理知识库。</p>
    <p v-else-if="store.error" class="notice danger">{{ store.error }}</p>

    <div
      v-if="auth.hasUsableApiKey"
      ref="knowledgeBodyRef"
      class="knowledge-body"
      :style="{ '--knowledge-sidebar-width': `${sidebarWidth}px` }"
    >
      <aside class="kb-sidebar">
        <div class="sidebar-head">
          <div>
            <h2>Knowledge Bases</h2>
            <p>{{ filteredKbs.length }} / {{ store.kbs.length }}</p>
          </div>
          <span>{{ store.kbs.length }}</span>
        </div>

        <div class="kb-list">
          <article
            v-for="kb in filteredKbs"
            :key="kb.kb_id"
            class="kb-card"
            :class="{ active: kb.kb_id === store.selectedKbId }"
            role="button"
            tabindex="0"
            @click="store.selectKb(kb.kb_id)"
            @keydown.enter.prevent="store.selectKb(kb.kb_id)"
          >
            <div class="kb-card-header">
              <div class="kb-title-wrap">
                <div class="kb-name" :title="kb.name">{{ kb.name || "Untitled knowledge base" }}</div>
                <div class="kb-desc" :title="kb.kb_id">{{ kb.kb_id }} · {{ kb.file_count }} files</div>
              </div>
              <button class="kb-delete-btn" type="button" title="Delete knowledge base" @click.stop="removeKb(kb)">
                <AppIcon name="trash" :size="15" />
              </button>
            </div>
          </article>

          <div v-if="!filteredKbs.length" class="empty-state">
            <strong>No knowledge bases</strong>
            <p>Create one to start uploading files.</p>
          </div>
        </div>

        <form class="kb-create" @submit.prevent="createKb">
          <input v-model="newKbId" placeholder="kb_id">
          <input v-model="newKbName" placeholder="名称（可选）">
          <button type="submit">Create</button>
        </form>
      </aside>

      <div
        class="knowledge-resizer"
        role="separator"
        aria-orientation="vertical"
        title="拖拽调整知识库列表宽度"
        @mousedown="startResize"
      />

      <main class="detail-panel">
        <section v-if="selectedKb" class="kb-detail-card">
          <div class="detail-title-row">
            <div class="detail-title">
              <h2>{{ selectedKb.name }}</h2>
              <p>
                <span :title="selectedKb.kb_id">{{ shortId(selectedKb.kb_id) }}</span>
                <span> · {{ selectedKb.file_count }} files</span>
                <span v-if="store.collections.length"> · {{ store.collections.length }} collections</span>
              </p>
            </div>
            <div class="detail-actions">
              <button type="button" @click="bindSelectedKbToChat">绑定到聊天</button>
            </div>
          </div>

          <div class="info-strip">
            <span><AppIcon name="info" :size="14" /></span>
            <p>文件上传后会进入解析、切分、向量化流程；完成后即可返回聊天页面基于该知识库提问。</p>
          </div>

          <section
            class="upload-panel"
            :class="{ dragging, disabled: !store.selectedKbId }"
            @dragover.prevent="dragging = true"
            @dragleave.prevent="dragging = false"
            @drop.prevent="onDrop"
          >
            <input
              ref="uploadInputRef"
              class="file-input"
              type="file"
              accept=".txt,.md,.pdf,.doc,.docx,.xls,.xlsx,.csv"
              :disabled="!store.selectedKbId || store.uploading"
              @change="onFileSelected"
            >
            <button class="upload-area" type="button" :disabled="!store.selectedKbId || store.uploading" @click="openUploadPicker">
              <span class="upload-icon"><AppIcon name="upload" :size="42" /></span>
              <strong class="upload-title">
                <template v-if="store.uploading">Uploading and processing...</template>
                <template v-else>
                  <span>Drop a file here, or </span>
                  <span class="upload-link">click to upload</span>
                </template>
              </strong>
            </button>
            <div class="upload-meta">
              <p>Supports txt, md, pdf, doc, docx, xls, xlsx, csv. Single file limit follows backend config.</p>
              <input v-model="docCompany" type="text" placeholder="doc_company optional">
            </div>
          </section>

          <section class="file-section">
            <div class="file-head">
              <div>
                <h3>Uploaded Files</h3>
                <p>{{ store.files.length }} files</p>
              </div>
              <button type="button" @click="store.refreshFiles">Refresh</button>
            </div>

            <div class="table-wrap">
              <table>
                <thead>
                  <tr>
                    <th class="file-col">File</th>
                    <th class="enable-col">Enable</th>
                    <th class="chunks-col">Chunks</th>
                    <th class="type-col">Type</th>
                    <th class="status-col">Status</th>
                    <th class="progress-col">Progress</th>
                    <th class="action-col">Action</th>
                  </tr>
                </thead>
                <tbody>
                  <tr
                    v-for="file in store.files"
                    :key="file.file_id"
                    :class="{ active: file.file_id === store.selectedFileId, disabled: !file.enabled }"
                    @click="store.selectFile(file.file_id)"
                  >
                    <td class="file-cell">
                      <span class="file-name" :title="file.filename">{{ file.filename }}</span>
                      <small :title="file.file_id">{{ shortId(file.file_id) }}</small>
                    </td>
                    <td class="enable-cell">
                      <button
                        class="enable-switch"
                        type="button"
                        role="switch"
                        :aria-checked="file.enabled"
                        :class="{ on: file.enabled }"
                        :title="file.enabled ? '禁用文件检索' : '启用文件检索'"
                        @click.stop="toggleEnabled(file)"
                      >
                        <span />
                      </button>
                    </td>
                    <td class="chunks-cell">{{ file.file_id === store.selectedFileId ? store.fileChunks?.chunks.length ?? "-" : "-" }}</td>
                    <td class="type-cell">{{ fileType(file) }}</td>
                    <td class="status-cell">
                      <span class="status" :class="statusClass(file.status)">{{ file.status }}</span>
                      <small v-if="file.error" class="error-text" :title="file.error">{{ file.error }}</small>
                    </td>
                    <td class="progress-cell">
                      <div v-if="progressValue(file) !== null" class="progress-track">
                        <span :style="{ width: `${progressValue(file)}%` }" />
                      </div>
                      <span v-else class="progress-empty">-</span>
                    </td>
                    <td class="action-cell" @click.stop>
                      <button class="icon-action" type="button" title="查看 chunks" @click="store.selectFile(file.file_id)">
                        <AppIcon name="eye" />
                      </button>
                      <button class="icon-action" type="button" title="下载原文件" @click="download(file)">
                        <AppIcon name="download" />
                      </button>
                      <button class="icon-action" type="button" title="重新处理" @click="reprocess(file)">
                        <AppIcon name="refresh" />
                      </button>
                      <button class="icon-action danger" type="button" title="删除文件和向量" @click="remove(file)">
                        <AppIcon name="trash" />
                      </button>
                    </td>
                  </tr>
                  <tr v-if="!store.files.length">
                    <td class="empty-row" colspan="7">No uploaded files yet.</td>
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
  min-height: 100vh;
  overflow: hidden;
  background: var(--c-bg);
  color: var(--c-text);
  padding: 12px 16px 16px;
}

.kb-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 16px;
  min-height: 62px;
  border: 1px solid var(--c-border);
  border-radius: var(--r-lg);
  background: var(--c-surface);
  box-shadow: var(--sh-1);
  padding: 12px 18px;
}

.title-block {
  min-width: 0;
}

.title-block h1 {
  margin: 0;
  color: var(--c-text);
  font-size: 20px;
  line-height: 1.25;
}

.title-block p {
  margin: 6px 0 0;
  color: var(--c-text-sub);
  font-size: 14px;
}

.header-actions,
.detail-actions {
  display: flex;
  align-items: center;
  justify-content: flex-end;
  gap: 10px;
  flex-wrap: wrap;
}

.primary-btn,
.ghost-btn,
.detail-actions button,
.kb-create button {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  gap: 6px;
  height: 30px;
  border-radius: var(--r-md);
  padding: 0 12px;
  font-size: 12px;
  font-weight: 600;
}

.primary-btn,
.detail-actions button,
.kb-create button {
  border: 1px solid var(--c-brand);
  background: var(--c-brand);
  color: #fff;
}

.ghost-btn {
  border: 1px solid var(--c-border);
  background: var(--c-surface);
  color: var(--c-text-sub);
}

.primary-btn:hover,
.detail-actions button:hover,
.kb-create button:hover {
  border-color: var(--c-brand-hover);
  background: var(--c-brand-hover);
}

.ghost-btn:hover {
  background: var(--c-surface-hover);
}

.notice {
  margin: 14px 0 0;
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
  display: flex;
  align-items: stretch;
  width: 100%;
  min-height: calc(100vh - 104px);
  max-height: calc(100vh - 104px);
  margin-top: 8px;
  overflow: hidden;
}

.kb-sidebar {
  flex: 0 0 var(--knowledge-sidebar-width, 300px);
  width: var(--knowledge-sidebar-width, 300px);
  min-width: 0;
  max-width: min(380px, 42vw);
  border: 1px solid var(--c-border);
  border-radius: var(--r-lg);
  background: var(--c-surface);
  box-shadow: var(--sh-1);
  overflow: hidden;
}

.sidebar-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  min-height: 54px;
  border-bottom: 1px solid var(--c-border);
  padding: 0 12px;
}

.sidebar-head h2 {
  margin: 0;
  color: var(--c-text);
  font-size: 15px;
}

.sidebar-head p {
  margin: 4px 0 0;
  color: var(--c-text-muted);
  font-size: 12px;
}

.sidebar-head > span {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  min-width: 26px;
  height: 24px;
  border-radius: var(--r-md);
  background: var(--c-brand-soft);
  color: var(--c-brand);
  font-size: 12px;
  font-weight: 700;
}

.kb-list {
  max-height: calc(100vh - 276px);
  overflow-x: hidden;
  overflow-y: auto;
  display: grid;
  gap: 8px;
  padding: 10px;
}

.kb-card {
  min-width: 0;
  border: 1px solid transparent;
  border-radius: var(--r-lg);
  background: var(--c-surface-2);
  padding: 10px;
}

.kb-card:hover {
  background: var(--c-brand-soft);
}

.kb-card.active {
  border-color: #9cc2ff;
  background: var(--c-brand-soft);
  box-shadow: inset 3px 0 0 var(--c-brand);
}

.kb-card-header {
  display: flex;
  align-items: flex-start;
  gap: 8px;
  min-width: 0;
}

.kb-title-wrap {
  flex: 1;
  min-width: 0;
  display: grid;
  gap: 5px;
}

.kb-name,
.kb-desc {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.kb-name {
  color: var(--c-text);
  font-size: 13px;
  font-weight: 800;
}

.kb-desc {
  color: var(--c-text-sub);
  font-size: 12px;
}

.kb-delete-btn {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  flex: none;
  width: 26px;
  height: 26px;
  border: 0;
  border-radius: var(--r-md);
  background: transparent;
  color: var(--c-danger);
}

.kb-delete-btn:hover {
  background: var(--c-danger-bg);
}

.kb-create {
  display: grid;
  gap: 8px;
  border-top: 1px solid var(--c-border);
  padding: 10px;
}

.kb-create input,
.upload-meta input {
  min-width: 0;
  height: 32px;
  border: 1px solid var(--c-border);
  border-radius: var(--r-md);
  background: var(--c-surface);
  color: var(--c-text);
  padding: 0 10px;
  font-size: 12px;
}

.knowledge-resizer {
  flex: 0 0 8px;
  position: relative;
  width: 8px;
  cursor: col-resize;
}

.knowledge-resizer::after {
  content: "";
  position: absolute;
  top: 12px;
  bottom: 12px;
  left: 3px;
  width: 2px;
  border-radius: var(--r-pill);
  background: var(--c-border);
}

.knowledge-resizer:hover::after {
  background: var(--c-brand);
}

.detail-panel {
  flex: 1;
  min-width: 0;
  overflow: hidden;
}

.kb-detail-card,
.empty-detail {
  min-height: 100%;
  border: 1px solid var(--c-border);
  border-radius: var(--r-lg);
  background: var(--c-surface);
  box-shadow: var(--sh-1);
}

.kb-detail-card {
  height: 100%;
  min-height: 0;
  display: flex;
  flex-direction: column;
  gap: 12px;
  padding: 16px 18px 14px;
}

.detail-title-row {
  flex: none;
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 16px;
  min-height: 38px;
  border-bottom: 1px solid var(--c-border);
  padding-bottom: 10px;
}

.detail-title h2 {
  margin: 0;
  color: var(--c-text);
  font-size: 17px;
  font-weight: 600;
}

.detail-title p {
  margin: 6px 0 0;
  color: var(--c-text-sub);
  font-size: 12px;
}

.info-strip {
  flex: none;
  display: flex;
  align-items: center;
  gap: 8px;
  min-height: 34px;
  border: 1px solid rgba(31, 74, 133, 0.12);
  border-radius: var(--r-md);
  background: var(--c-brand-soft);
  color: var(--c-brand);
  padding: 8px 12px;
  font-size: 12px;
}

.info-strip span {
  display: inline-flex;
  align-items: center;
  justify-content: center;
}

.info-strip p {
  margin: 0;
  color: var(--c-text-sub);
}

.upload-panel {
  flex: none;
}

.upload-panel.disabled {
  opacity: 0.65;
}

.file-input {
  display: none;
}

.upload-area {
  display: flex;
  align-items: center;
  justify-content: center;
  flex-direction: column;
  gap: 8px;
  width: 100%;
  height: 124px;
  border: 1px dashed #bfdbfe;
  border-radius: var(--r-md);
  background: #f8fbff;
  color: var(--c-text-sub);
}

.upload-panel.dragging .upload-area {
  border-color: #93c5fd;
  box-shadow: 0 0 0 4px rgba(147, 197, 253, 0.18);
}

.upload-area:hover:not(:disabled) {
  background: rgba(239, 246, 255, 0.55);
}

.upload-icon {
  display: inline-flex;
  color: #a3a9b3;
}

.upload-title {
  color: var(--c-text);
  font-size: 14px;
  font-weight: 500;
}

.upload-link {
  color: var(--c-brand-link);
  font-weight: 600;
  text-decoration: underline;
  text-underline-offset: 3px;
}

.upload-meta {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  margin-top: 6px;
}

.upload-meta p {
  margin: 0;
  color: var(--c-text-sub);
  font-size: 12px;
}

.file-section {
  flex: 1;
  min-height: 0;
  display: grid;
  grid-template-rows: auto minmax(0, 1fr);
  gap: 8px;
}

.file-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 16px;
}

.file-head h3 {
  margin: 0;
  color: var(--c-text);
  font-size: 15px;
}

.file-head p {
  margin: 3px 0 0;
  color: var(--c-text-muted);
  font-size: 12px;
}

.file-head button {
  height: 28px;
  border: 1px solid var(--c-border);
  border-radius: var(--r-md);
  background: var(--c-surface);
  color: var(--c-text-sub);
}

.table-wrap {
  min-height: 0;
  overflow: auto;
  border: 1px solid var(--c-border);
  border-radius: var(--r-lg);
  background: var(--c-surface);
}

table {
  width: 100%;
  min-width: 980px;
  border-collapse: collapse;
  table-layout: fixed;
  font-size: 13px;
}

th,
td {
  height: 50px;
  border-bottom: 1px solid var(--c-border);
  color: var(--c-text-sub);
  padding: 0 10px;
  text-align: left;
  vertical-align: middle;
}

th {
  position: sticky;
  top: 0;
  z-index: 1;
  background: var(--c-surface);
  color: var(--c-text-muted);
  font-weight: 700;
}

tbody tr:hover,
tbody tr.active {
  background: var(--c-surface-2);
}

tbody tr.disabled .file-name {
  color: var(--c-text-muted);
}

.enable-col { width: 76px; text-align: center; }
.chunks-col { width: 80px; text-align: center; }
.type-col { width: 92px; }
.status-col { width: 132px; text-align: center; }
.progress-col { width: 132px; text-align: center; }
.action-col { width: 142px; text-align: right; }

.file-name,
.file-cell small {
  display: block;
  max-width: 100%;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.file-name {
  color: var(--c-text);
  font-weight: 700;
}

.file-cell small {
  margin-top: 3px;
  color: var(--c-text-muted);
  font-size: 11px;
}

.enable-cell,
.chunks-cell,
.status-cell,
.progress-cell {
  text-align: center;
}

.enable-switch {
  position: relative;
  width: 34px;
  height: 20px;
  border: 0;
  border-radius: var(--r-pill);
  background: #cbd5e1;
}

.enable-switch span {
  position: absolute;
  top: 3px;
  left: 3px;
  width: 14px;
  height: 14px;
  border-radius: var(--r-pill);
  background: #fff;
  box-shadow: 0 1px 3px rgba(15, 23, 42, 0.16);
  transition: transform 0.15s ease;
}

.enable-switch.on {
  background: #14b8a6;
}

.enable-switch.on span {
  transform: translateX(14px);
}

.status {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  max-width: 118px;
  height: 24px;
  border-radius: var(--r-pill);
  padding: 0 9px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  font-size: 11px;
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

.error-text {
  display: block;
  max-width: 110px;
  margin: 4px auto 0;
  overflow: hidden;
  color: var(--c-danger);
  font-size: 11px;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.progress-track {
  width: 100%;
  height: 7px;
  border-radius: var(--r-pill);
  background: var(--c-surface-hover);
  overflow: hidden;
}

.progress-track span {
  display: block;
  height: 100%;
  border-radius: inherit;
  background: var(--c-brand);
}

.progress-empty {
  color: var(--c-text-muted);
  font-size: 12px;
}

.action-cell {
  display: flex;
  align-items: center;
  justify-content: flex-end;
  gap: 7px;
  height: 50px;
  white-space: nowrap;
}

.icon-action {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 24px;
  height: 24px;
  border: 0;
  border-radius: var(--r-md);
  background: transparent;
  color: var(--c-text-muted);
}

.icon-action:hover {
  background: var(--c-brand-soft);
  color: var(--c-brand);
}

.icon-action.danger:hover {
  background: var(--c-danger-bg);
  color: var(--c-danger);
}

.empty-row {
  height: 130px;
  text-align: center;
  color: var(--c-text-muted);
}

.file-detail-inline {
  flex: none;
  max-height: 260px;
  overflow: auto;
  border: 1px solid var(--c-border);
  border-radius: var(--r-lg);
  background: var(--c-surface);
}

.file-detail-inline header {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 16px;
  min-height: 48px;
  border-bottom: 1px solid var(--c-border);
  padding: 12px 14px;
}

.file-detail-inline h3 {
  margin: 0;
  color: var(--c-text);
  font-size: 15px;
}

.file-detail-inline p {
  margin: 4px 0 0;
  color: var(--c-text-muted);
  font-size: 12px;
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
  padding: 0 14px 14px;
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
.empty-state,
.empty-detail {
  color: var(--c-text-muted);
  font-size: 13px;
}

.empty-state {
  padding: 28px 18px;
}

.empty-state strong,
.empty-detail h2 {
  color: var(--c-text);
}

.empty-detail {
  display: grid;
  place-content: center;
  gap: 12px;
  text-align: center;
  padding: 48px;
}

.empty-detail h2,
.empty-detail p {
  margin: 0;
}

:global(body.kb-resizing) {
  cursor: col-resize;
  user-select: none;
}

@media (max-width: 980px) {
  .knowledge-page {
    overflow: auto;
  }

  .knowledge-body {
    flex-direction: column;
    max-height: none;
    overflow: visible;
  }

  .knowledge-resizer {
    display: none;
  }

  .kb-sidebar {
    width: 100%;
    max-width: none;
    flex-basis: auto;
  }

  .kb-list {
    max-height: 300px;
  }
}

@media (max-width: 640px) {
  .kb-header,
  .detail-title-row,
  .upload-meta {
    align-items: flex-start;
    flex-direction: column;
  }

  .upload-meta input {
    width: 100%;
  }
}
</style>
