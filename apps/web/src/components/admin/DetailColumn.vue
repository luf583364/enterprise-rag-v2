<script setup lang="ts">
import type { AdminFile } from "@/types/admin";

defineProps<{
  file: AdminFile | null;
}>();
</script>

<template>
  <section class="col">
    <h2>详情</h2>
    <p v-if="!file" class="hint">选择文件查看详情</p>
    <dl v-else>
      <div><dt>file_id</dt><dd>{{ file.file_id }}</dd></div>
      <div><dt>文件名</dt><dd>{{ file.filename }}</dd></div>
      <div><dt>类型</dt><dd>{{ file.content_type || "-" }}</dd></div>
      <div><dt>状态</dt><dd>{{ file.status }}</dd></div>
      <div><dt>启用</dt><dd>{{ file.enabled ? "是" : "否" }}</dd></div>
      <div v-if="file.error"><dt>错误</dt><dd class="err">{{ file.error }}</dd></div>
    </dl>
    <!-- TODO(codex): chunks / quality preview + query-log & audit trace inspector
         (read from /api/admin/files/{id}/chunks + /api/observability). -->
    <div class="placeholder">chunks / quality / trace — P4-C TODO</div>
  </section>
</template>

<style scoped>
.col {
  display: flex;
  flex-direction: column;
  min-width: 0;
  padding: 0.75rem;
}
h2 {
  margin: 0 0 0.6rem;
  font-size: 0.9rem;
}
.hint {
  color: #8a93a3;
  font-size: 0.82rem;
}
dl {
  display: grid;
  gap: 0.5rem;
  margin: 0;
}
dt {
  color: #596579;
  font-size: 0.72rem;
}
dd {
  margin: 0.1rem 0 0;
  font-size: 0.82rem;
  overflow-wrap: anywhere;
}
dd.err {
  color: #a33b2f;
}
.placeholder {
  margin-top: 1rem;
  padding: 0.75rem;
  border: 1px dashed #cbd2dd;
  border-radius: 8px;
  color: #8a93a3;
  font-size: 0.78rem;
  text-align: center;
}
</style>
