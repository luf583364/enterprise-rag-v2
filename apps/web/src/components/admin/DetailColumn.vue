<script setup lang="ts">
import { computed } from "vue";

import type {
  AdminFile,
  AuditRecord,
  CollectionStat,
  FileChunksResponse,
  QueryLogRecord,
} from "@/types/admin";

const props = defineProps<{
  file: AdminFile | null;
  chunks: FileChunksResponse | null;
  queryLogs: QueryLogRecord[];
  auditLogs: AuditRecord[];
  collections: CollectionStat[];
  loading: boolean;
}>();

const emit = defineEmits<{
  refresh: [];
  clearVectors: [];
}>();

const qualityRows = computed(() => Object.entries(props.chunks?.quality_stats ?? {}));
</script>

<template>
  <section class="col">
    <div class="head">
      <h2>详情</h2>
      <div class="head-actions">
        <button type="button" @click="emit('refresh')">刷新</button>
        <button type="button" class="danger" @click="emit('clearVectors')">清向量</button>
      </div>
    </div>

    <p v-if="!file" class="hint">选择文件查看详情、chunks 和 trace</p>

    <template v-else>
      <dl class="meta">
        <div><dt>file_id</dt><dd>{{ file.file_id }}</dd></div>
        <div><dt>文件名</dt><dd>{{ file.filename }}</dd></div>
        <div><dt>类型</dt><dd>{{ file.content_type || "-" }}</dd></div>
        <div><dt>状态</dt><dd>{{ file.status }}</dd></div>
        <div><dt>启用</dt><dd>{{ file.enabled ? "是" : "否" }}</dd></div>
        <div v-if="file.error"><dt>错误</dt><dd class="err">{{ file.error }}</dd></div>
      </dl>

      <section class="panel">
        <div class="panel-title">
          <h3>质量闸</h3>
          <span v-if="loading">加载中</span>
        </div>
        <div v-if="qualityRows.length" class="stats">
          <div v-for="[key, value] in qualityRows" :key="key">
            <span>{{ key }}</span>
            <strong>{{ value }}</strong>
          </div>
        </div>
        <p v-else class="hint">暂无质量统计</p>
      </section>

      <section class="panel">
        <div class="panel-title">
          <h3>Chunks</h3>
          <span>{{ chunks?.chunks.length ?? 0 }}</span>
        </div>
        <ol v-if="chunks?.chunks.length" class="chunk-list">
          <li v-for="chunk in chunks.chunks.slice(0, 8)" :key="chunk.chunk_id">
            <div class="chunk-meta">
              <span>{{ chunk.chunk_type || "chunk" }}</span>
              <span>{{ chunk.source_span || "-" }}</span>
            </div>
            <p>{{ chunk.text_preview }}</p>
          </li>
        </ol>
        <p v-else class="hint">暂无可检索 chunk</p>
      </section>
    </template>

    <section class="panel">
      <div class="panel-title">
        <h3>向量集合</h3>
        <span>{{ collections.length }}</span>
      </div>
      <div v-if="collections.length" class="collection-list">
        <div v-for="item in collections" :key="item.collection">
          <span>{{ item.collection }}</span>
          <strong>{{ item.vector_count }}</strong>
        </div>
      </div>
      <p v-else class="hint">暂无向量统计</p>
    </section>

    <section class="panel">
      <div class="panel-title">
        <h3>Query Log</h3>
        <span>{{ queryLogs.length }}</span>
      </div>
      <ol v-if="queryLogs.length" class="trace-list">
        <li v-for="record in queryLogs.slice(0, 6)" :key="record.request_id">
          <div class="trace-row">
            <span>{{ record.route }} / {{ record.query_type }}</span>
            <span>{{ record.latency_ms }}ms</span>
          </div>
          <p>{{ record.answer_preview || record.request_id }}</p>
        </li>
      </ol>
      <p v-else class="hint">暂无查询日志</p>
    </section>

    <section class="panel">
      <div class="panel-title">
        <h3>Audit</h3>
        <span>{{ auditLogs.length }}</span>
      </div>
      <ol v-if="auditLogs.length" class="trace-list">
        <li v-for="record in auditLogs.slice(0, 6)" :key="`${record.request_id}-${record.ts}`">
          <div class="trace-row">
            <span>{{ record.query_id || record.query_type }}</span>
            <span :class="['outcome', record.outcome]">{{ record.outcome }}</span>
          </div>
          <p>{{ record.db_slot }} · rows {{ record.row_count }} · {{ record.reason }}</p>
        </li>
      </ol>
      <p v-else class="hint">暂无审计记录</p>
    </section>
  </section>
</template>

<style scoped>
.col {
  display: flex;
  flex-direction: column;
  min-width: 0;
  overflow-y: auto;
  background: #fff;
  padding: 0.75rem;
}
.head,
.panel-title,
.trace-row,
.collection-list div,
.stats div {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 0.5rem;
}
h2,
h3 {
  margin: 0;
  color: #1d2635;
}
h2 {
  font-size: 0.88rem;
}
h3 {
  font-size: 0.78rem;
}
.head-actions {
  display: flex;
  gap: 0.35rem;
}
button {
  min-height: 28px;
  padding: 0.2rem 0.5rem;
  border: 1px solid #ccd5e2;
  border-radius: 5px;
  background: #fff;
  color: #273447;
  font-size: 0.74rem;
  cursor: pointer;
}
button.danger {
  color: #a33b2f;
  border-color: #e3b5ae;
}
.hint {
  color: #7c8798;
  font-size: 0.8rem;
}
.meta {
  display: grid;
  gap: 0.45rem;
  margin: 0.65rem 0 0;
}
dt {
  color: #667286;
  font-size: 0.7rem;
}
dd {
  margin: 0.1rem 0 0;
  color: #273447;
  font-size: 0.82rem;
  overflow-wrap: anywhere;
}
dd.err {
  color: #a33b2f;
}
.panel {
  margin-top: 0.9rem;
  padding-top: 0.75rem;
  border-top: 1px solid #e5eaf2;
}
.panel-title span,
.chunk-meta,
.trace-row span:last-child {
  color: #667286;
  font-size: 0.72rem;
}
.stats,
.collection-list {
  display: grid;
  gap: 0.35rem;
  margin-top: 0.5rem;
}
.stats div,
.collection-list div {
  min-height: 28px;
  padding: 0 0.45rem;
  border-radius: 5px;
  background: #f6f8fb;
  color: #596579;
  font-size: 0.76rem;
}
.stats strong,
.collection-list strong {
  color: #1d2635;
}
.chunk-list,
.trace-list {
  display: grid;
  gap: 0.45rem;
  margin: 0.55rem 0 0;
  padding: 0;
  list-style: none;
}
.chunk-list li,
.trace-list li {
  padding: 0.55rem;
  border: 1px solid #e5eaf2;
  border-radius: 6px;
  background: #fbfcfe;
}
.chunk-meta {
  display: flex;
  justify-content: space-between;
  gap: 0.5rem;
}
.chunk-list p,
.trace-list p {
  margin: 0.35rem 0 0;
  color: #273447;
  font-size: 0.76rem;
  line-height: 1.45;
  overflow-wrap: anywhere;
}
.outcome.ok {
  color: #176b41;
}
.outcome.denied,
.outcome.error {
  color: #a33b2f;
}
</style>
