<script setup lang="ts">
import type { AdminFile } from "@/types/admin";

defineProps<{
  files: AdminFile[];
  selectedFileId: string | null;
  kbSelected: boolean;
}>();

const emit = defineEmits<{
  select: [fileId: string];
  // Lifecycle actions are wired to the API; backend returns 501 until Codex lands P4-C.
  toggleEnabled: [file: AdminFile];
  reprocess: [file: AdminFile];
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
        :class="{ active: file.file_id === selectedFileId }"
        @click="emit('select', file.file_id)"
      >
        <div class="file-row">
          <span class="file-name">{{ file.filename }}</span>
          <span class="status" :data-status="file.status">{{ file.status }}</span>
        </div>
        <div class="actions" @click.stop>
          <button type="button" @click="emit('toggleEnabled', file)">
            {{ file.enabled ? "停用" : "启用" }}
          </button>
          <button type="button" @click="emit('reprocess', file)">重处理</button>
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
  border-right: 1px solid #e1e5ec;
  padding: 0.75rem;
}
h2 {
  margin: 0 0 0.6rem;
  font-size: 0.9rem;
}
.hint,
.empty {
  color: #8a93a3;
  font-size: 0.82rem;
}
.file-list {
  list-style: none;
  margin: 0;
  padding: 0;
  overflow-y: auto;
}
.file-list li {
  padding: 0.45rem 0.5rem;
  border-radius: 6px;
  cursor: pointer;
}
.file-list li.active {
  background: #e8eefc;
}
.file-row {
  display: flex;
  justify-content: space-between;
  gap: 0.5rem;
  font-size: 0.85rem;
}
.status {
  color: #6b7585;
  font-size: 0.72rem;
}
.actions {
  display: flex;
  gap: 0.35rem;
  margin-top: 0.35rem;
}
.actions button {
  padding: 0.2rem 0.5rem;
  border: 1px solid #d4dae3;
  border-radius: 5px;
  background: #fff;
  font-size: 0.74rem;
  cursor: pointer;
}
.actions button.danger {
  color: #a33b2f;
  border-color: #e3b5ae;
}
</style>
