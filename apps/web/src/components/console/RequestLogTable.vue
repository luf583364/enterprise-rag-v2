<script setup lang="ts">
import type { QueryLogRecord } from "@/types/observability";

defineProps<{
  records: QueryLogRecord[];
}>();
</script>

<template>
  <section class="table-card">
    <header>
      <h2>Query Log</h2>
      <span>{{ records.length }} records</span>
    </header>
    <div class="table-wrap">
      <table>
        <thead>
          <tr>
            <th>Time</th>
            <th>Request</th>
            <th>Route</th>
            <th>Query type</th>
            <th>Hits</th>
            <th>Latency</th>
            <th>Preview</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="record in records" :key="record.request_id">
            <td>{{ record.ts.slice(0, 19).replace("T", " ") }}</td>
            <td class="mono">{{ record.request_id }}</td>
            <td><span class="pill">{{ record.route }}</span></td>
            <td>{{ record.query_type }}</td>
            <td>T{{ record.table_fact_hits }} / V{{ record.vector_hits }} / R{{ record.rerank_hits }}</td>
            <td>{{ record.latency_ms }}ms</td>
            <td class="preview">{{ record.answer_preview || "-" }}</td>
          </tr>
          <tr v-if="!records.length">
            <td colspan="7" class="empty">No query logs.</td>
          </tr>
        </tbody>
      </table>
    </div>
  </section>
</template>

<style scoped>
.table-card {
  border: 1px solid var(--c-border);
  border-radius: var(--r-md);
  background: var(--c-surface);
  box-shadow: var(--shadow-card);
  overflow: hidden;
}

header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: var(--sp-3);
  min-height: 52px;
  border-bottom: 1px solid var(--c-border);
  padding: 0 var(--sp-4);
}

h2 {
  margin: 0;
  font-size: 16px;
}

header span {
  color: var(--c-text-subtle);
  font-size: 12px;
}

.table-wrap {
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
  background: var(--c-surface-soft);
  color: var(--c-text-muted);
  font-size: 12px;
}

td {
  color: var(--c-text);
}

.mono {
  max-width: 170px;
  overflow: hidden;
  text-overflow: ellipsis;
  font-family: "Cascadia Mono", Consolas, monospace;
  white-space: nowrap;
}

.pill {
  display: inline-flex;
  border-radius: 999px;
  background: var(--c-brand-soft);
  color: var(--c-brand);
  padding: 2px 8px;
  font-size: 12px;
  font-weight: 700;
}

.preview {
  max-width: 360px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.empty {
  color: var(--c-text-subtle);
  text-align: center;
}
</style>
