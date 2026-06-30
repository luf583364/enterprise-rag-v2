<script setup lang="ts">
import type { AdminFile } from "@/types/admin";

defineProps<{
  files: AdminFile[];
  selectedFileId: string | null;
  kbSelected: boolean;
}>();

const emit = defineEmits<{
  select: [fileId: string];
  toggleEnabled: [file: AdminFile];
  reprocess: [file: AdminFile];
  download: [file: AdminFile];
  remove: [file: AdminFile];
}>();
</script>

<template>
  <section class="col">
    <h2>文件</h2>
    <p v-if="!kbSelected" class="hint">先选择左侧知识库</p>
    <ul v-else class="file-list">
      <li
        v-for="file in files"
        :key="file.file_id"
        :class="{ active: file.file_id === selectedFileId, disabled: !file.enabled }"
        @click="emit('select', file.file_id)"
      >
        <div class="file-row">
          <span class="file-name">{{ file.filename }}</span>
          <span class="status" :data-status="file.status">{{ file.status }}</span>
        </div>
        <div class="file-meta">
          <span>{{ file.content_type || "unknown" }}</span>
          <span>{{ file.enabled ? "enabled" : "disabled" }}</span>
        </div>
        <div class="actions" @click.stop>
          <button type="button" @click="emit('toggleEnabled', file)">
            {{ file.enabled ? "停用" : "启用" }}
          </button>
          <button type="button" @click="emit('reprocess', file)">重跑</button>
          <button type="button" @click="emit('download', file)">下载</button>
          <button type="button" class="danger" @click="emit('remove', file)">删除</button>
        </div>
      </li>
      <li v-if="!files.length" class="empty">该知识库暂无文件</li>
    </ul>
  </section>
</template>

<style scoped>
.col {
  display: flex;
  flex-direction: column;
  min-width: 0;
  border-right: 1px solid #dfe5ee;
  background: #fbfcfe;
  padding: 0.75rem;
}
h2 {
  margin: 0 0 0.6rem;
  font-size: 0.88rem;
  color: #1d2635;
}
.hint,
.empty {
  color: #7c8798;
  font-size: 0.82rem;
}
.file-list {
  overflow-y: auto;
  list-style: none;
  margin: 0;
  padding: 0;
}
.file-list li {
  padding: 0.55rem;
  border: 1px solid transparent;
  border-radius: 6px;
  cursor: pointer;
}
.file-list li + li {
  margin-top: 0.35rem;
}
.file-list li.active {
  border-color: #91b0f8;
  background: #e9f0ff;
}
.file-list li.disabled {
  opacity: 0.62;
}
.file-list li.empty {
  cursor: default;
}
.file-row,
.file-meta {
  display: flex;
  justify-content: space-between;
  gap: 0.5rem;
}
.file-name {
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  color: #263246;
  font-size: 0.84rem;
  font-weight: 600;
}
.status,
.file-meta {
  color: #667286;
  font-size: 0.72rem;
}
.actions {
  display: grid;
  grid-template-columns: repeat(4, minmax(48px, 1fr));
  gap: 0.35rem;
  margin-top: 0.45rem;
}
.actions button {
  min-height: 28px;
  padding: 0.2rem 0.35rem;
  border: 1px solid #ccd5e2;
  border-radius: 5px;
  background: #fff;
  color: #273447;
  font-size: 0.74rem;
  cursor: pointer;
}
.actions button:hover {
  border-color: #91b0f8;
}
.actions button.danger {
  color: #a33b2f;
  border-color: #e3b5ae;
}
</style>
