<script setup lang="ts">
import type { AuditRecord } from "@/types/observability";

defineProps<{
  records: AuditRecord[];
}>();
</script>

<template>
  <section class="table-card">
    <header>
      <h2>DB Audit</h2>
      <span>{{ records.length }} records</span>
    </header>
    <div class="table-wrap">
      <table>
        <thead>
          <tr>
            <th>Time</th>
            <th>Request</th>
            <th>Query</th>
            <th>Slot names</th>
            <th>Outcome</th>
            <th>Rows</th>
            <th>Reason</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="record in records" :key="`${record.request_id}-${record.ts}`">
            <td>{{ record.ts.slice(0, 19).replace("T", " ") }}</td>
            <td class="mono">{{ record.request_id }}</td>
            <td>{{ record.query_id || record.query_type }}</td>
            <td>{{ record.slot_keys.join(", ") || record.db_slot }}</td>
            <td><span class="outcome" :class="record.outcome">{{ record.outcome }}</span></td>
            <td>{{ record.row_count }}</td>
            <td>{{ record.reason }}</td>
          </tr>
          <tr v-if="!records.length">
            <td colspan="7" class="empty">No audit records.</td>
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
}

th {
  background: var(--c-surface-soft);
  color: var(--c-text-muted);
  font-size: 12px;
}

.mono {
  max-width: 170px;
  overflow: hidden;
  text-overflow: ellipsis;
  font-family: "Cascadia Mono", Consolas, monospace;
  white-space: nowrap;
}

.outcome {
  display: inline-flex;
  border-radius: 999px;
  padding: 2px 8px;
  font-size: 12px;
  font-weight: 800;
}

.outcome.ok {
  background: var(--c-success-soft);
  color: var(--c-success);
}

.outcome.denied {
  background: var(--c-warning-soft);
  color: var(--c-warning);
}

.outcome.error {
  background: var(--c-danger-soft);
  color: var(--c-danger);
}

.empty {
  color: var(--c-text-subtle);
  text-align: center;
}
</style>
