<script setup lang="ts">
import { computed, onMounted, ref } from "vue";
import type { QueryLogRecord } from "@/types/observability";

import { getTraceQueries, isConsoleApiError } from "@/modules/console/api";
import type { PageState } from "@/modules/console/api/types";
import ConsolePageHeader from "@/modules/console/components/ConsolePageHeader.vue";
import MetricCard from "@/modules/console/components/MetricCard.vue";
import StatusBadge from "@/modules/console/components/StatusBadge.vue";

interface SpanStep {
  name: string;
  status: "ok" | "warn";
  duration: string;
  note: string;
}

interface EvidenceRow {
  title: string;
  score: string;
  preview: string;
}

const records = ref<QueryLogRecord[]>([]);
const pageState = ref<PageState>("loading");
const errorMessage = ref("");
const search = ref("");
const routeFilter = ref("all");
const selectedRequestId = ref<string | null>(null);

const selectedRecord = computed(
  () => records.value.find((record) => record.request_id === selectedRequestId.value) ?? null,
);

const filteredRecords = computed(() => {
  const keyword = search.value.trim().toLowerCase();
  return records.value.filter((record) => {
    const routeMatched = routeFilter.value === "all" || record.route === routeFilter.value;
    if (!routeMatched) {
      return false;
    }
    if (!keyword) {
      return true;
    }
    return [record.request_id, record.route, record.query_type, record.answer_preview]
      .join(" ")
      .toLowerCase()
      .includes(keyword);
  });
});

const routes = computed(() => Array.from(new Set(records.value.map((record) => record.route))).sort());

const p95Latency = computed(() => {
  const sorted = records.value.map((record) => record.latency_ms).filter(Number.isFinite).sort((a, b) => a - b);
  if (!sorted.length) {
    return "-";
  }
  const index = Math.min(sorted.length - 1, Math.ceil(sorted.length * 0.95) - 1);
  return `${sorted[index]} ms`;
});

const refusedCount = computed(() => records.value.filter((record) => record.refused).length);

const noHitCount = computed(
  () =>
    records.value.filter(
      (record) => record.table_fact_hits + record.vector_hits + record.rerank_hits === 0,
    ).length,
);

const spanSteps = computed<SpanStep[]>(() => {
  const record = selectedRecord.value;
  if (!record) {
    return [];
  }
  const routeMs = Math.max(4, Math.round(record.latency_ms * 0.08));
  const retrievalMs = Math.max(0, Math.round(record.latency_ms * 0.42));
  const answerMs = Math.max(0, record.latency_ms - routeMs - retrievalMs);
  return [
    { name: "start", status: "ok", duration: "0 ms", note: "SSE start event captured" },
    { name: "context", status: "ok", duration: `${routeMs} ms`, note: "standalone query / slots resolved" },
    { name: "route", status: "ok", duration: `${routeMs} ms`, note: `route=${record.route}` },
    {
      name: "retrieval",
      status: record.table_fact_hits + record.vector_hits > 0 ? "ok" : "warn",
      duration: `${retrievalMs} ms`,
      note: `T${record.table_fact_hits} / V${record.vector_hits} / R${record.rerank_hits}`,
    },
    {
      name: "answer",
      status: record.refused ? "warn" : "ok",
      duration: `${answerMs} ms`,
      note: record.refused ? "refused / clarify path" : "answer preview sanitized",
    },
  ];
});

const evidenceRows = computed<EvidenceRow[]>(() => {
  const record = selectedRecord.value;
  if (!record) {
    return [];
  }
  return [
    {
      title: "TableFact hits",
      score: String(record.table_fact_hits),
      preview: record.table_fact_hits
        ? "结构化表格事实命中，详情端点未就绪前仅显示聚合计数。"
        : "无 table_fact 命中。",
    },
    {
      title: "Vector hits",
      score: String(record.vector_hits),
      preview: record.vector_hits ? "向量检索命中，Evidence TopN 详情等待 span 后端。" : "无 vector 命中。",
    },
    {
      title: "Answer preview",
      score: record.refused ? "refused" : "ok",
      preview: record.answer_preview || "无 answer_preview。",
    },
  ].slice(0, 3);
});

onMounted(() => {
  void loadPage();
});

async function loadPage(): Promise<void> {
  pageState.value = "loading";
  errorMessage.value = "";
  try {
    records.value = await getTraceQueries(200);
    selectedRequestId.value = records.value[0]?.request_id ?? null;
    pageState.value = records.value.length ? "ready" : "empty";
  } catch (error) {
    pageState.value = isConsoleApiError(error) && error.kind === "permission-denied" ? "permission-denied" : "error";
    errorMessage.value = error instanceof Error ? error.message : "加载 Trace 失败。";
  }
}

function selectRecord(record: QueryLogRecord): void {
  selectedRequestId.value = record.request_id;
}

function formatTime(value: string): string {
  return value.slice(0, 19).replace("T", " ");
}
</script>

<template>
  <div>
    <ConsolePageHeader crumb="工作台" title="线上 Trace">
      <template #actions>
        <StatusBadge tone="info">Track A</StatusBadge>
        <button type="button" class="ghost" @click="loadPage">刷新</button>
      </template>
    </ConsolePageHeader>

    <section v-if="pageState === 'loading'" class="state-panel">加载线上 Trace...</section>
    <section v-else-if="pageState === 'permission-denied'" class="state-panel">
      API key 已失效，请重新输入。
    </section>
    <section v-else-if="pageState === 'error'" class="state-panel error">
      <strong>Trace 接口不可用</strong>
      <span>{{ errorMessage }}</span>
      <button type="button" class="ghost" @click="loadPage">重试</button>
    </section>
    <section v-else-if="pageState === 'empty'" class="state-panel">暂无 Query Log。</section>

    <template v-else>
      <section class="kpis">
        <MetricCard icon="route" label="Requests" :value="records.length" tone="blue" />
        <MetricCard icon="gauge" label="P95 latency" :value="p95Latency" tone="purple" />
        <MetricCard icon="shield" label="Refused" :value="refusedCount" tone="warning" />
        <MetricCard icon="search" label="No retrieval hits" :value="noHitCount" tone="danger" />
      </section>

      <section class="filters panel">
        <label>
          搜索
          <input v-model="search" type="search" placeholder="request_id / route / answer preview">
        </label>
        <label>
          Route
          <select v-model="routeFilter">
            <option value="all">全部</option>
            <option v-for="route in routes" :key="route" :value="route">{{ route }}</option>
          </select>
        </label>
      </section>

      <div class="trace-layout">
        <section class="panel table-panel">
          <div class="panel-title">
            <h3>请求日志</h3>
            <span>{{ filteredRecords.length }} records</span>
          </div>
          <div class="table-wrap">
            <table>
              <thead>
                <tr>
                  <th>Time</th>
                  <th>Request</th>
                  <th>Route</th>
                  <th>Type</th>
                  <th>Hits</th>
                  <th>Latency</th>
                  <th>Preview</th>
                </tr>
              </thead>
              <tbody>
                <tr
                  v-for="record in filteredRecords"
                  :key="record.request_id"
                  :class="{ active: selectedRecord?.request_id === record.request_id }"
                  @click="selectRecord(record)"
                >
                  <td>{{ formatTime(record.ts) }}</td>
                  <td class="mono">{{ record.request_id }}</td>
                  <td><span class="route-pill">{{ record.route }}</span></td>
                  <td>{{ record.query_type }}</td>
                  <td>T{{ record.table_fact_hits }} / V{{ record.vector_hits }} / R{{ record.rerank_hits }}</td>
                  <td>{{ record.latency_ms }} ms</td>
                  <td class="preview">{{ record.answer_preview || "-" }}</td>
                </tr>
              </tbody>
            </table>
          </div>
        </section>

        <aside class="panel detail-panel">
          <div class="panel-title">
            <h3>Trace 详情</h3>
            <span>Span 时间线占位</span>
          </div>
          <template v-if="selectedRecord">
            <dl class="summary">
              <div>
                <dt>request_id</dt>
                <dd class="mono">{{ selectedRecord.request_id }}</dd>
              </div>
              <div>
                <dt>reason_codes</dt>
                <dd>{{ selectedRecord.reason_codes.join(", ") || "-" }}</dd>
              </div>
              <div>
                <dt>schema</dt>
                <dd>v{{ selectedRecord.schema_version }}</dd>
              </div>
            </dl>

            <ol class="timeline">
              <li v-for="span in spanSteps" :key="span.name" :class="span.status">
                <b>{{ span.name }}</b>
                <span>{{ span.duration }}</span>
                <p>{{ span.note }}</p>
              </li>
            </ol>

            <div class="panel-title nested">
              <h3>Evidence Top 3</h3>
              <span>当前由日志字段派生</span>
            </div>
            <div class="evidence-list">
              <article v-for="item in evidenceRows" :key="item.title">
                <div>
                  <strong>{{ item.title }}</strong>
                  <span>{{ item.score }}</span>
                </div>
                <p>{{ item.preview }}</p>
              </article>
            </div>
          </template>
        </aside>
      </div>
    </template>
  </div>
</template>

<style scoped>
.state-panel {
  display: grid;
  gap: 10px;
  place-items: center;
  min-height: 360px;
  padding: 28px;
  color: var(--console-text-secondary);
  background: var(--console-card-bg);
  border: 1px solid var(--console-border);
  border-radius: var(--console-card-radius);
}

.state-panel.error {
  color: var(--console-danger);
}

.kpis {
  display: grid;
  grid-template-columns: repeat(4, 1fr);
  gap: 12px;
  margin-bottom: var(--console-section-gap);
}

.panel {
  min-width: 0;
  padding: 15px 16px;
  background: var(--console-card-bg);
  border: 1px solid var(--console-border);
  border-radius: var(--console-card-radius);
}

.filters {
  display: grid;
  grid-template-columns: minmax(260px, 1fr) 180px;
  gap: 12px;
  margin-bottom: var(--console-section-gap);
}

label {
  display: grid;
  gap: 5px;
  color: var(--console-text-secondary);
  font-size: 12px;
}

input,
select {
  height: 32px;
  padding: 0 9px;
  color: var(--console-text-primary);
  background: #fff;
  border: 1px solid var(--console-border-strong);
  border-radius: 7px;
}

.trace-layout {
  display: grid;
  grid-template-columns: minmax(640px, 1fr) 380px;
  gap: 12px;
}

.panel-title {
  display: flex;
  align-items: baseline;
  justify-content: space-between;
  gap: 10px;
  margin-bottom: 12px;
}

.panel-title h3 {
  margin: 0;
  font-size: 14px;
  font-weight: 600;
}

.panel-title span {
  color: var(--console-text-muted);
  font-size: 12px;
}

.table-wrap {
  overflow: auto;
}

table {
  width: 100%;
  border-collapse: collapse;
  font-size: 12px;
  table-layout: fixed;
}

th:nth-child(1) {
  width: 70px;
}

th:nth-child(2) {
  width: 170px;
}

th:nth-child(3) {
  width: 74px;
}

th:nth-child(4) {
  width: 108px;
}

th:nth-child(5) {
  width: 78px;
}

th:nth-child(6) {
  width: 76px;
}

th,
td {
  padding: 10px 11px;
  text-align: left;
  border-bottom: 1px solid var(--console-border);
  vertical-align: top;
}

th {
  color: var(--console-text-secondary);
  background: #f6f8fc;
}

tbody tr {
  cursor: pointer;
}

tbody tr:hover,
tbody tr.active {
  background: #f8fbff;
}

.mono {
  max-width: 170px;
  overflow: hidden;
  font-family: "Cascadia Mono", Consolas, monospace;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.preview {
  max-width: 320px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.route-pill {
  display: inline-flex;
  padding: 2px 8px;
  color: var(--console-primary);
  background: var(--console-primary-soft);
  border-radius: 999px;
  font-size: 11px;
  font-weight: 700;
}

.detail-panel {
  align-self: start;
  position: sticky;
  top: 12px;
}

.summary {
  display: grid;
  gap: 8px;
  margin: 0 0 14px;
  padding: 12px;
  background: #f8fbff;
  border: 1px solid var(--console-border);
  border-radius: 9px;
}

.summary div {
  display: grid;
  grid-template-columns: 92px minmax(0, 1fr);
  gap: 10px;
}

dt {
  color: var(--console-text-muted);
  font-size: 12px;
}

dd {
  margin: 0;
  color: var(--console-text-primary);
  font-size: 12px;
}

.timeline {
  display: grid;
  gap: 10px;
  margin: 0;
  padding: 0;
  list-style: none;
}

.timeline li {
  position: relative;
  display: grid;
  grid-template-columns: 86px 68px;
  gap: 4px 10px;
  padding: 10px 10px 10px 16px;
  border: 1px solid var(--console-border);
  border-radius: 9px;
}

.timeline li::before {
  content: "";
  position: absolute;
  top: 12px;
  bottom: 12px;
  left: 7px;
  width: 3px;
  border-radius: 999px;
  background: var(--console-success);
}

.timeline li.warn::before {
  background: var(--console-warning);
}

.timeline b {
  font-size: 12px;
}

.timeline span {
  color: var(--console-text-secondary);
  font-size: 12px;
  text-align: right;
}

.timeline p {
  grid-column: 1 / -1;
  margin: 0;
  color: var(--console-text-muted);
  font-size: 12px;
}

.nested {
  margin-top: 16px;
}

.evidence-list {
  display: grid;
  gap: 9px;
}

.evidence-list article {
  padding: 10px;
  border: 1px solid var(--console-border);
  border-radius: 9px;
}

.evidence-list div {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
}

.evidence-list strong {
  font-size: 12px;
}

.evidence-list span {
  color: var(--console-primary);
  font-size: 12px;
  font-weight: 700;
}

.evidence-list p {
  margin: 6px 0 0;
  color: var(--console-text-secondary);
  font-size: 12px;
  line-height: 1.45;
}

.ghost {
  height: 34px;
  padding: 0 14px;
  color: var(--console-text-secondary);
  background: #fff;
  border: 1px solid var(--console-border-strong);
  border-radius: 8px;
  font-size: 13px;
}

@media (max-width: 1280px) {
  .kpis {
    grid-template-columns: repeat(2, 1fr);
  }

  .trace-layout {
    grid-template-columns: 1fr;
  }
}
</style>
