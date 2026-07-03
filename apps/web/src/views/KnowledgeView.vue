<script setup lang="ts">
import { computed, onMounted, ref } from "vue";
import { useRouter } from "vue-router";
import {
  BookOpen,
  Download,
  Eye,
  Info,
  MessageCircle,
  MessageSquare,
  Plus,
  RefreshCw,
  RotateCw,
  Search,
  Trash2,
  Upload,
} from "@lucide/vue";

import { adminApi } from "@/api/admin";
import { useResizableRail } from "@/composables/useResizableRail";
import { useAdminStore } from "@/stores/admin";
import { useAuthStore } from "@/stores/auth";
import { useChatStore } from "@/stores/chat";
import type { AdminFile, AdminKb } from "@/types/admin";

const auth = useAuthStore();
const chat = useChatStore();
const store = useAdminStore();
const router = useRouter();
const workspaceRail = useResizableRail({
  storageKey: "app_workspace_sidebar_width",
  cssVar: "--workspace-sidebar-w",
  defaultWidth: 300,
  minWidth: 220,
  maxWidth: 460,
});

const newKbId = ref("");
const newKbName = ref("");
const kbSearch = ref("");
const docCompany = ref("");
const uploadInputRef = ref<HTMLInputElement | null>(null);
const dragging = ref(false);

const selectedKb = computed(
  () => store.kbs.find((kb) => kb.kb_id === store.selectedKbId) ?? null,
);
const selectedFile = computed(() => store.selectedFile);
const qualityRows = computed(() => Object.entries(store.fileChunks?.quality_stats ?? {}));
const displayError = computed(() => formatAdminError(store.error));
const filteredKbs = computed(() => {
  const keyword = kbSearch.value.trim().toLowerCase();
  if (!keyword) return store.kbs;
  return store.kbs.filter((kb) => {
    const name = kb.name?.toLowerCase() ?? "";
    const id = kb.kb_id.toLowerCase();
    return name.includes(keyword) || id.includes(keyword);
  });
});

onMounted(() => {
  if (auth.hasUsableApiKey) void refreshAll();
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
  void router.push("/qa");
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

const TERMINAL_STATUSES = new Set(["ready", "failed", "needs_ocr"]);

function progressValue(file: AdminFile): number | null {
  const normalized = file.status.toLowerCase();
  if (TERMINAL_STATUSES.has(normalized)) return 100;
  // Real P1-1 async progress when the job reported one; otherwise a coarse
  // guess for the (still synchronous by default) reprocess path.
  if (typeof file.progress === "number" && file.progress > 0) return file.progress;
  if (normalized.includes("fail") || normalized.includes("error")) return 100;
  if (normalized.includes("pending") || normalized.includes("process")) return 45;
  return null;
}

function formatAdminError(value: string | null): string | null {
  if (!value) return null;
  const featureMatch = value.match(/feature disabled:\s*([A-Z0-9_]+)/i);
  if (featureMatch) {
    return `知识库管理能力暂未启用：${featureMatch[1]}`;
  }
  return value.replace(/^\d+\s*/, "");
}

</script>

<template>
  <section class="knowledge-page">
    <header class="kb-header">
      <div class="title-block">
        <h1>知识库管理</h1>
        <p>管理企业知识库、上传文件并查看解析状态。</p>
      </div>
      <div class="header-actions">
        <button class="ghost-btn" type="button" :disabled="store.loading" @click="refreshAll">
          <RefreshCw :size="14" />
          <span>{{ store.loading ? "刷新中" : "刷新" }}</span>
        </button>
        <button class="primary-btn" type="button" @click="newKbId ? createKb() : undefined">
          <Plus :size="14" />
          <span>新建知识库</span>
        </button>
        <button class="ghost-btn" type="button" @click="router.push('/qa')">
          <MessageSquare :size="14" />
          <span>进入智能问答</span>
        </button>
      </div>
    </header>

    <p v-if="!auth.hasUsableApiKey" class="notice">请先在左侧栏填写有效 X-API-Key，再管理知识库。</p>
    <p v-else-if="displayError" class="notice danger">{{ displayError }}</p>

    <div
      v-if="auth.hasUsableApiKey"
      class="knowledge-body"
      :style="workspaceRail.style.value"
    >
      <aside class="kb-sidebar">
        <div class="sidebar-head">
          <div>
            <h2>知识库列表</h2>
            <p>{{ filteredKbs.length }} / {{ store.kbs.length }}</p>
          </div>
          <span>{{ filteredKbs.length }} / {{ store.kbs.length }}</span>
        </div>

        <label class="kb-search">
          <Search :size="16" />
          <input v-model="kbSearch" type="search" placeholder="搜索知识库...">
        </label>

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
                <div class="kb-desc" :title="kb.kb_id">{{ kb.kb_id }} · {{ kb.file_count }} 个文件</div>
              </div>
              <button class="kb-delete-btn" type="button" title="删除知识库" @click.stop="removeKb(kb)">
                <Trash2 :size="15" />
                <span>删除</span>
              </button>
            </div>
          </article>

          <div v-if="!filteredKbs.length" class="empty-state">
            <strong>未找到知识库</strong>
            <p>调整关键词，或在右侧新建知识库。</p>
          </div>
        </div>

        <form v-if="selectedKb || store.kbs.length" class="kb-create" @submit.prevent="createKb">
          <input v-model="newKbId" placeholder="kb_id">
          <input v-model="newKbName" placeholder="名称（可选）">
          <button type="submit">
            <Plus :size="14" />
            新建
          </button>
        </form>
      </aside>

      <div
        class="knowledge-resizer"
        role="separator"
        aria-orientation="vertical"
        title="拖拽调整知识库列表宽度"
        @pointerdown="workspaceRail.startResize"
      />

      <main class="detail-panel">
        <section v-if="selectedKb" class="kb-detail-card">
          <div class="detail-title-row">
            <div class="detail-title">
              <h2>{{ selectedKb.name }}</h2>
              <p>
                <span :title="selectedKb.kb_id">{{ shortId(selectedKb.kb_id) }}</span>
                <span> · active</span>
                <span> · {{ selectedKb.file_count }} 个文件</span>
              </p>
            </div>
            <div class="detail-actions">
              <button class="ghost-btn" type="button" :disabled="store.loading" @click="refreshAll">
                <RefreshCw :size="14" />
                <span>刷新</span>
              </button>
              <button class="primary-btn" type="button" :disabled="!newKbId.trim()" @click="newKbId ? createKb() : undefined">
                <Plus :size="14" />
                <span>新建知识库</span>
              </button>
              <button class="ghost-btn" type="button" @click="bindSelectedKbToChat">
                <MessageCircle :size="14" />
                <span>前往智能问答</span>
              </button>
            </div>
          </div>

          <div class="info-strip">
            <span><Info :size="14" /></span>
            <p>文件上传后会自动进入解析、切分、向量化流程；完成后即可在智能问答中使用该知识库。</p>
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
              <span class="upload-icon"><Upload :size="42" /></span>
              <strong class="upload-title">
                <template v-if="store.uploading">正在上传并进入处理流程...</template>
                <template v-else>
                  <span>将文件拖拽到此处，或 </span>
                  <span class="upload-link">点击上传</span>
                </template>
              </strong>
            </button>
            <div class="upload-meta">
              <p>支持格式：txt、md、pdf、doc、docx、xls、xlsx、csv。单文件大小限制遵循后端配置。</p>
              <input v-model="docCompany" type="text" placeholder="来源公司（可选）">
            </div>
          </section>

          <section class="file-section">
            <div class="file-head">
              <div>
                <h3>已上传文件</h3>
                <p>{{ store.files.length }} 个文件</p>
              </div>
              <button type="button" @click="store.refreshFiles">
                <RefreshCw :size="14" />
                刷新
              </button>
            </div>

            <div class="file-workspace" :class="{ 'has-detail': selectedFile }">
              <div class="table-wrap">
                <table>
                  <thead>
                    <tr>
                      <th class="file-col">文件</th>
                      <th class="enable-col">启用</th>
                      <th class="chunks-col">Chunks</th>
                      <th class="type-col">信息</th>
                      <th class="status-col">状态</th>
                      <th class="progress-col">进度</th>
                      <th class="action-col">操作</th>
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
                      <td class="chunks-cell">{{ file.chunk_count ?? "-" }}</td>
                      <td class="type-cell">
                        <span>{{ fileType(file) }}</span>
                        <small :title="file.content_type">{{ file.content_type || "-" }}</small>
                      </td>
                      <td class="status-cell">
                        <span class="status" :class="file.enabled ? statusClass(file.status) : 'neutral'">
                          {{ file.enabled ? file.status : "disabled" }}
                        </span>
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
                          <Eye :size="16" />
                        </button>
                        <button class="icon-action" type="button" title="下载原文件" @click="download(file)">
                          <Download :size="16" />
                        </button>
                        <button class="icon-action" type="button" title="重新处理" @click="reprocess(file)">
                          <RotateCw :size="16" />
                        </button>
                        <button class="icon-action danger" type="button" title="删除文件和向量" @click="remove(file)">
                          <Trash2 :size="16" />
                        </button>
                      </td>
                    </tr>
                    <tr v-if="!store.files.length">
                      <td class="empty-row" colspan="7">当前知识库暂无上传文件。</td>
                    </tr>
                  </tbody>
                </table>
              </div>

              <aside v-if="selectedFile" class="file-detail-inline">
                <header>
                  <div>
                    <h3>{{ selectedFile.filename }}</h3>
                    <p>{{ selectedFile.file_id }}</p>
                  </div>
                  <span class="status" :class="statusClass(selectedFile.status)">{{ selectedFile.status }}</span>
                </header>

                <div class="chunk-summary">
                  <span>Chunks</span>
                  <strong>{{ store.fileChunks?.chunks.length ?? selectedFile.chunk_count ?? 0 }}</strong>
                </div>

                <div v-if="qualityRows.length" class="quality-grid">
                  <div v-for="[key, value] in qualityRows" :key="key">
                    <span>{{ key }}</span>
                    <strong>{{ value }}</strong>
                  </div>
                </div>

                <ol v-if="store.fileChunks?.chunks.length" class="chunk-list">
                  <li v-for="chunk in store.fileChunks.chunks" :key="chunk.chunk_id">
                    <strong>{{ chunk.chunk_type || "chunk" }} · {{ chunk.source_span || "-" }}</strong>
                    <p>{{ chunk.text_preview }}</p>
                  </li>
                </ol>
                <p v-else class="empty">暂无 chunks 详情</p>
              </aside>
            </div>
          </section>
        </section>

        <section v-else class="empty-detail">
          <div class="empty-detail-card">
            <span class="empty-icon"><BookOpen :size="34" /></span>
            <h2>选择或创建一个知识库</h2>
            <p>创建知识库后上传文件，解析完成即可在智能问答中使用。</p>
            <div class="empty-actions">
              <input v-model="newKbId" placeholder="kb_id">
              <input v-model="newKbName" placeholder="名称（可选）">
              <button class="primary-btn" type="button" :disabled="!newKbId.trim()" @click="newKbId ? createKb() : undefined">
                <Plus :size="14" />
                新建知识库
              </button>
            </div>
          </div>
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

.file-workspace {
  min-height: 0;
  display: grid;
  grid-template-columns: minmax(0, 1fr);
  gap: 12px;
}

.file-workspace.has-detail {
  grid-template-columns: minmax(0, 1fr) minmax(360px, 420px);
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

.file-workspace.has-detail table {
  min-width: 900px;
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
  min-height: 0;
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

.chunk-summary {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  border-bottom: 1px solid var(--c-border);
  padding: 12px 14px;
}

.chunk-summary span {
  color: var(--c-text-muted);
  font-size: 12px;
}

.chunk-summary strong {
  color: var(--c-text);
  font-size: 24px;
  line-height: 1;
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

/* Productized knowledge-management workbench override. Scoped to this view only. */
.knowledge-page {
  --kb-canvas: #f7f4ed;
  --kb-surface: #fffefa;
  --kb-surface-soft: #f4f1ea;
  --kb-ink: #171916;
  --kb-body: #3e403b;
  --kb-muted: #73756f;
  --kb-line: rgba(42, 45, 39, 0.11);
  --kb-line-strong: rgba(44, 103, 82, 0.34);
  --kb-green: #136f5a;
  --kb-green-hover: #0f5f4c;
  --kb-green-soft: #e7f1ec;
  --kb-amber: #9b6a1b;
  --kb-amber-soft: #fff5dc;
  --kb-red: #b2463e;
  --kb-red-soft: #fbe9e6;
  --kb-shadow: 0 18px 46px rgba(44, 42, 35, 0.08);

  min-height: 100vh;
  height: 100vh;
  background:
    radial-gradient(circle at 38% -10%, rgba(255, 255, 255, 0.88), transparent 28%),
    var(--kb-canvas);
  color: var(--kb-ink);
  padding: var(--workspace-pad-y) var(--workspace-pad-x);
  overflow: hidden;
}

.kb-header {
  display: none;
}

.notice {
  margin: 0 0 12px;
  border-color: var(--kb-line);
  background: var(--kb-surface);
  color: var(--kb-body);
  box-shadow: none;
}

.knowledge-body {
  display: grid;
  grid-template-columns: var(--workspace-sidebar-w, 300px) 8px minmax(0, 1fr);
  gap: var(--workspace-gap);
  width: 100%;
  min-height: calc(100vh - (var(--workspace-pad-y) * 2));
  max-height: calc(100vh - (var(--workspace-pad-y) * 2));
  margin-top: 0;
  overflow: hidden;
}

.knowledge-resizer {
  position: relative;
  display: block;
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
  border-radius: 999px;
  background: transparent;
}

.knowledge-resizer:hover::after {
  background: rgba(47, 109, 85, 0.34);
}

.kb-sidebar,
.kb-detail-card {
  border: 1px solid var(--kb-line);
  border-radius: var(--r-lg);
  background: rgba(255, 254, 250, 0.92);
  box-shadow: var(--kb-shadow);
}

.kb-sidebar {
  width: 100%;
  max-width: none;
  flex: none;
  display: grid;
  grid-template-rows: auto auto minmax(0, 1fr) auto;
  overflow: hidden;
}

.sidebar-head {
  min-height: 70px;
  border-bottom: 0;
  padding: 18px 20px 10px;
}

.sidebar-head h2 {
  color: var(--kb-ink);
  font-size: 20px;
  font-weight: 700;
  line-height: 1.25;
}

.sidebar-head p {
  color: var(--kb-muted);
  font-size: 13px;
}

.sidebar-head > span {
  min-width: 46px;
  height: 28px;
  border: 1px solid var(--kb-line);
  border-radius: 999px;
  background: var(--kb-green-soft);
  color: var(--kb-ink);
  font-size: 13px;
  font-weight: 700;
}

.kb-search {
  display: flex;
  align-items: center;
  gap: 9px;
  height: 42px;
  margin: 6px 18px 12px;
  border: 1px solid var(--kb-line);
  border-radius: 9px;
  background: var(--kb-surface);
  color: var(--kb-muted);
  padding: 0 12px;
}

.kb-search:focus-within {
  border-color: var(--kb-line-strong);
  box-shadow: 0 0 0 3px rgba(19, 111, 90, 0.08);
}

.kb-search input {
  min-width: 0;
  width: 100%;
  border: 0;
  outline: 0;
  background: transparent;
  color: var(--kb-ink);
  font-size: 14px;
}

.kb-search input::placeholder {
  color: #9a9b95;
}

.kb-list {
  align-content: start;
  max-height: none;
  padding: 8px 18px 16px;
  gap: 10px;
}

.kb-card {
  min-height: 78px;
  border: 1px solid var(--kb-line);
  border-radius: 10px;
  background: rgba(255, 254, 250, 0.76);
  padding: 15px 14px;
  transition: transform 0.14s ease, border-color 0.14s ease, background 0.14s ease;
}

.kb-card:hover {
  transform: translateY(-1px);
  border-color: rgba(19, 111, 90, 0.26);
  background: #fbfcf8;
}

.kb-card.active {
  border-color: var(--kb-line-strong);
  background: linear-gradient(135deg, rgba(231, 241, 236, 0.92), rgba(255, 254, 250, 0.96));
  box-shadow: inset 0 0 0 1px rgba(19, 111, 90, 0.08);
}

.kb-card-header {
  align-items: center;
}

.kb-title-wrap {
  gap: 7px;
}

.kb-name {
  color: var(--kb-ink);
  font-size: 15px;
  font-weight: 750;
}

.kb-desc {
  color: var(--kb-muted);
  font-size: 13px;
}

.kb-delete-btn {
  width: auto;
  min-width: 48px;
  height: 30px;
  gap: 4px;
  border: 0;
  border-radius: 8px;
  color: var(--kb-red);
  font-size: 12px;
  opacity: 0.72;
}

.kb-delete-btn:hover {
  background: var(--kb-red-soft);
  opacity: 1;
}

.kb-create {
  grid-template-columns: 1fr;
  gap: 8px;
  border-top: 1px solid var(--kb-line);
  background: rgba(244, 241, 234, 0.42);
  padding: 14px 18px 18px;
}

.kb-create input,
.upload-meta input {
  height: 36px;
  border-color: var(--kb-line);
  border-radius: 8px;
  background: var(--kb-surface);
  color: var(--kb-ink);
  font-size: 13px;
}

.kb-create button {
  height: 36px;
  border-color: var(--kb-green);
  background: var(--kb-green);
  color: #fffefa;
  font-size: 13px;
}

.detail-panel {
  min-width: 0;
  overflow: hidden;
}

.kb-detail-card {
  height: 100%;
  min-height: 0;
  gap: 12px;
  padding: 16px 18px 14px;
}

.detail-title-row {
  min-height: 48px;
  border-bottom: 1px solid var(--kb-line);
  padding-bottom: 10px;
}

.detail-title h2 {
  color: var(--kb-ink);
  font-size: 22px;
  font-weight: 750;
  line-height: 1.18;
}

.detail-title p {
  margin-top: 5px;
  color: var(--kb-body);
  font-size: 12px;
}

.detail-actions {
  gap: 10px;
}

.primary-btn,
.ghost-btn,
.detail-actions button {
  height: 34px;
  border-radius: 9px;
  padding: 0 12px;
  font-size: 13px;
  font-weight: 650;
}

.primary-btn,
.detail-actions .primary-btn {
  border-color: var(--kb-green);
  background: var(--kb-green);
  color: #fffefa;
  box-shadow: 0 10px 18px rgba(19, 111, 90, 0.15);
}

.primary-btn:hover,
.detail-actions .primary-btn:hover {
  border-color: var(--kb-green-hover);
  background: var(--kb-green-hover);
}

.primary-btn:disabled,
.detail-actions .primary-btn:disabled {
  border-color: var(--kb-line);
  background: #d8d6ce;
  color: #74756f;
  box-shadow: none;
  cursor: not-allowed;
}

.ghost-btn,
.detail-actions .ghost-btn {
  border-color: var(--kb-line);
  background: rgba(255, 254, 250, 0.76);
  color: var(--kb-body);
}

.ghost-btn:hover,
.detail-actions .ghost-btn:hover {
  border-color: rgba(19, 111, 90, 0.26);
  background: var(--kb-green-soft);
  color: var(--kb-green);
}

.info-strip {
  min-height: 36px;
  border-color: #bfdbfe;
  border-radius: 6px;
  background: #eff6ff;
  color: #315f8f;
  padding: 8px 12px;
  font-size: 13px;
}

.info-strip p {
  color: #315f8f;
  font-size: 13px;
}

.upload-area {
  height: 128px;
  border: 1px dashed #bfdbfe;
  border-radius: 6px;
  background: #f8fbff;
  color: var(--kb-body);
}

.upload-panel.dragging .upload-area {
  border-color: var(--kb-green);
  box-shadow: 0 0 0 4px rgba(19, 111, 90, 0.1);
}

.upload-area:hover:not(:disabled) {
  border-color: rgba(19, 111, 90, 0.42);
  background: #fffefa;
}

.upload-icon {
  color: #727b75;
}

.upload-title {
  color: var(--kb-ink);
  font-size: 14px;
  font-weight: 600;
}

.upload-link {
  color: var(--kb-green);
  text-decoration: none;
}

.upload-meta {
  margin-top: 10px;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
}

.upload-meta p {
  color: var(--kb-muted);
  font-size: 13px;
  margin: 0;
}

.upload-meta input {
  flex: 0 0 260px;
}

.file-section {
  gap: 8px;
}

.file-workspace {
  min-height: 0;
}

.file-workspace.has-detail {
  grid-template-columns: minmax(0, 1fr) minmax(380px, 440px);
}

.file-head h3 {
  color: var(--kb-ink);
  font-size: 20px;
  font-weight: 750;
}

.file-head p {
  color: var(--kb-muted);
  font-size: 13px;
}

.file-head button {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  height: 36px;
  border-color: var(--kb-line);
  border-radius: 9px;
  background: var(--kb-surface);
  color: var(--kb-body);
  padding: 0 12px;
  font-size: 13px;
}

.table-wrap {
  border-color: var(--kb-line);
  border-radius: 10px;
  background: var(--kb-surface);
}

table {
  min-width: 1100px;
  font-size: 13px;
}

.file-workspace.has-detail table {
  min-width: 920px;
}

th,
td {
  height: 50px;
  border-bottom-color: var(--kb-line);
  color: var(--kb-body);
  padding: 0 12px;
}

th {
  background: #fffefa;
  color: var(--kb-ink);
  font-size: 13px;
}

tbody tr:hover,
tbody tr.active {
  background: rgba(231, 241, 236, 0.38);
}

.file-name {
  color: var(--kb-ink);
  font-size: 13px;
  font-weight: 700;
}

.file-cell small,
.type-cell small {
  display: block;
  margin-top: 4px;
  color: var(--kb-muted);
  font-size: 12px;
}

.type-cell span {
  display: block;
  color: var(--kb-body);
  font-weight: 650;
}

.enable-switch {
  width: 38px;
  height: 22px;
  background: #d4d3cc;
}

.enable-switch span {
  width: 16px;
  height: 16px;
}

.enable-switch.on {
  background: #15a089;
}

.enable-switch.on span {
  transform: translateX(16px);
}

.status {
  height: 26px;
  max-width: 128px;
  border-radius: 999px;
  font-size: 12px;
}

.status.success {
  background: #dff5e8;
  color: #14734e;
}

.status.warning {
  background: var(--kb-amber-soft);
  color: var(--kb-amber);
}

.status.danger {
  background: var(--kb-red-soft);
  color: var(--kb-red);
}

.status.neutral {
  background: #eceae3;
  color: #767871;
}

.progress-track {
  height: 5px;
  background: #eceae3;
}

.progress-track span {
  background: linear-gradient(90deg, #18a98e, #4bb69f);
}

.action-cell {
  gap: 5px;
}

.icon-action {
  width: 28px;
  height: 28px;
  border-radius: 8px;
  color: #777a74;
}

.icon-action:hover {
  background: var(--kb-green-soft);
  color: var(--kb-green);
}

.icon-action.danger:hover {
  background: var(--kb-red-soft);
  color: var(--kb-red);
}

.file-detail-inline {
  height: 100%;
  max-height: none;
  border-color: var(--kb-line);
  border-radius: 10px;
  background: rgba(255, 254, 250, 0.8);
}

.chunk-summary {
  border-bottom-color: var(--kb-line);
}

.chunk-summary strong {
  color: var(--kb-green);
}

.chunk-list li,
.quality-grid div {
  border-color: var(--kb-line);
  background: rgba(244, 241, 234, 0.56);
}

.empty-state,
.empty-detail {
  color: var(--kb-muted);
}

.empty-detail {
  display: grid;
  align-content: center;
  justify-items: center;
  min-height: 100%;
  border: 0;
  background: transparent;
  box-shadow: none;
  padding: clamp(40px, 6vh, 72px);
}

.empty-detail-card {
  display: grid;
  grid-template-columns: 72px minmax(0, 1fr);
  column-gap: 22px;
  row-gap: 10px;
  align-items: start;
  width: min(860px, 100%);
  border: 1px solid var(--kb-line);
  border-radius: 16px;
  background: rgba(255, 254, 250, 0.94);
  box-shadow: var(--kb-shadow);
  padding: 30px 32px;
  text-align: left;
}

.empty-icon {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 62px;
  height: 62px;
  border: 1px solid var(--kb-line);
  border-radius: 18px;
  background: var(--kb-green-soft);
  color: var(--kb-green);
}

.empty-detail h2 {
  margin: 2px 0 0;
  color: var(--kb-ink);
  font-size: 24px;
  line-height: 1.25;
}

.empty-detail p {
  max-width: 520px;
  margin: 10px 0 0;
  grid-column: 2;
  color: var(--kb-muted);
  font-size: 14px;
  line-height: 1.6;
}

.empty-actions {
  display: grid;
  grid-column: 2;
  grid-template-columns: minmax(180px, 240px) minmax(180px, 240px) auto;
  gap: 12px;
  width: 100%;
  margin-top: 18px;
}

.empty-actions input {
  height: 40px;
  border: 1px solid var(--kb-line);
  border-radius: 9px;
  background: var(--kb-surface);
  color: var(--kb-ink);
  padding: 0 12px;
  font-size: 14px;
}

@media (max-width: 980px) {
  .knowledge-page {
    overflow: auto;
  }

  .knowledge-body {
    grid-template-columns: 1fr;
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

  .file-workspace.has-detail {
    grid-template-columns: 1fr;
  }

  .file-detail-inline {
    min-height: 360px;
  }
}

@media (min-width: 1680px) {
  .knowledge-body {
    gap: var(--workspace-gap-lg);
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
