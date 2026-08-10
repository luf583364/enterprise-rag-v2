<script setup lang="ts">
import type { ExecutionEvidenceComparisonRecord } from "@shared/execution-evidence-comparison";

defineProps<{
  items: ExecutionEvidenceComparisonRecord[];
  selectedId: string | null;
  page: number;
  pages: number;
  total: number;
  busy?: boolean;
  error?: string;
}>();
const emit = defineEmits<{
  select: [record: ExecutionEvidenceComparisonRecord];
  page: [page: number];
}>();

const labels = {
  match: "一致",
  expected_governance_delta: "预期治理差异",
  mismatch: "真实不一致",
  incomplete: "不完整/不可比",
  comparison_error: "对比错误",
} as const;
const symbols = {
  match: "✓",
  expected_governance_delta: "△",
  mismatch: "!",
  incomplete: "…",
  comparison_error: "×",
} as const;
function time(value: string): string {
  const d = new Date(value);
  return Number.isNaN(d.getTime()) ? value : d.toLocaleString("zh-CN", { hour12: false });
}
</script>

<template>
  <section class="request-list-panel" aria-label="能力对比请求列表" :aria-busy="busy">
    <header>
      <div>
        <h3>真实对比请求</h3>
        <p>共 {{ total }} 条，服务端分页</p>
      </div>
      <span v-if="busy" role="status">更新中…</span>
    </header>
    <p v-if="error" class="list-error" role="alert">{{ error }}</p>
    <div class="rows">
      <button
        v-for="record in items"
        :key="record.comparison_id"
        type="button"
        class="row"
        :class="{ active: selectedId === record.comparison_id }"
        :aria-pressed="selectedId === record.comparison_id"
        @click="emit('select', record)"
      >
        <span class="verdict" :class="`v-${record.verdict}`">
          <b aria-hidden="true">{{ symbols[record.verdict] }}</b>{{ labels[record.verdict] }}
        </span>

        <span class="request-identity">
          <span class="meta-label">请求 ID</span>
          <strong class="request-id" :title="record.request_ref.request_id">
            {{ record.request_ref.request_id }}
          </strong>
        </span>

        <span class="record-meta">
          <span class="meta-item">
            <span class="meta-label">时间</span>
            <small>{{ time(record.created_at) }}</small>
          </span>
          <span class="meta-item">
            <span class="meta-label">能力</span>
            <small>{{ record.capability_ids.join(" · ") || "—" }}</small>
          </span>
          <span class="meta-item">
            <span class="meta-label">延迟差</span>
            <span class="delta">
              {{ record.latency_delta_ms >= 0 ? "+" : "" }}{{ record.latency_delta_ms }} ms
            </span>
          </span>
        </span>
      </button>
      <p v-if="!items.length && !busy" class="empty">当前筛选没有真实记录。</p>
    </div>
    <footer>
      <button
        type="button"
        class="ghost"
        :disabled="busy || page <= 1"
        @click="emit('page', page - 1)"
      >
        上一页
      </button>
      <span>第 {{ page }} / {{ Math.max(pages, 1) }} 页</span>
      <button
        type="button"
        class="ghost"
        :disabled="busy || page >= pages"
        @click="emit('page', page + 1)"
      >
        下一页
      </button>
    </footer>
  </section>
</template>

<style scoped>
.request-list-panel {
  display: flex;
  flex-direction: column;
  box-sizing: border-box;
  height: var(--comparison-workbench-height);
  min-height: 0;
  padding: 16px;
  background: var(--console-card-bg);
  border: 1px solid var(--console-border);
  border-radius: var(--console-card-radius);
  box-shadow: var(--console-card-shadow-soft);
}
header {
  display: flex;
  justify-content: space-between;
  gap: 10px;
  margin-bottom: 12px;
}
h3,
p {
  margin: 0;
}
h3 {
  font-size: 17px;
}
header p {
  margin-top: 4px;
  color: var(--console-text-muted);
  font-size: 12px;
}
.rows {
  display: grid;
  align-content: start;
  flex: 1;
  min-height: 0;
  gap: 9px;
  overflow: auto;
  scrollbar-gutter: stable;
}
.list-error {
  margin: 0 0 10px;
  padding: 8px 10px;
  color: var(--console-danger);
  background: var(--console-danger-soft, #fff1ef);
  border: 1px solid var(--console-danger);
  border-radius: 8px;
  font-size: 11px;
  line-height: 1.45;
}
.row {
  display: flex;
  flex-direction: column;
  align-items: stretch;
  gap: 9px;
  min-width: 0;
  padding: 12px;
  text-align: left;
  background: #fff;
  border: 1px solid var(--console-border);
  border-radius: 9px;
}
.row:hover,
.row.active {
  border-color: var(--console-primary);
  background: var(--console-primary-soft);
}
.row:focus-visible {
  outline: 3px solid rgba(47, 109, 85, 0.18);
}
.request-identity,
.record-meta {
  display: grid;
  min-width: 0;
}
.request-identity {
  gap: 4px;
}
.request-id {
  min-width: 0;
  font-family: var(--font-mono);
  font-size: 12px;
  line-height: 1.45;
  overflow-wrap: anywhere;
  word-break: break-word;
  white-space: normal;
}
.record-meta {
  gap: 5px;
  padding-top: 8px;
  border-top: 1px solid var(--console-border);
}
.meta-item {
  display: grid;
  grid-template-columns: 46px minmax(0, 1fr);
  gap: 8px;
  align-items: start;
  min-width: 0;
}
.meta-label {
  color: var(--console-text-muted);
  font-size: 10px;
  font-weight: 650;
  line-height: 1.5;
  white-space: nowrap;
}
.meta-item small {
  min-width: 0;
  color: var(--console-text-muted);
  font-size: 11px;
  line-height: 1.45;
  overflow-wrap: anywhere;
  white-space: normal;
}
.verdict {
  display: inline-flex;
  gap: 5px;
  align-items: center;
  width: max-content;
  max-width: 100%;
  padding: 3px 7px;
  border-radius: 999px;
  background: var(--console-page-bg);
  font-size: 12px;
  font-weight: 700;
  line-height: 1.4;
  white-space: normal;
}
.v-match {
  color: var(--console-success);
}
.v-expected_governance_delta,
.v-incomplete {
  color: var(--console-warning);
}
.v-mismatch,
.v-comparison_error {
  color: var(--console-danger);
}
.delta {
  color: var(--console-text-secondary);
  font-size: 12px;
  line-height: 1.4;
  font-variant-numeric: tabular-nums;
}
footer {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  padding-top: 12px;
  color: var(--console-text-secondary);
  font-size: 12px;
}
.ghost {
  min-height: 32px;
  padding: 0 10px;
  background: #fff;
  border: 1px solid var(--console-border-strong);
}
.empty {
  padding: 30px 10px;
  color: var(--console-text-muted);
  text-align: center;
}
@media (max-width: 1280px) {
  .request-list-panel {
    height: auto;
    max-height: 520px;
  }
}
</style>
