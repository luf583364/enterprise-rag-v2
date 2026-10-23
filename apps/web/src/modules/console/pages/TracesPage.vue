<script setup lang="ts">
import { computed, onMounted, ref, watch } from "vue";
import type { AuditRecord, QueryActor, QueryLogRecord } from "@/types/observability";

import {
  getOperationReview,
  downloadOperationDiagnostic,
  getOperationSnapshot,
  getQueryDetail,
  getQueryActors,
  getTraceQueries,
  isConsoleApiError,
} from "@/modules/console/api";
import type { OperationReviewV1 } from "@shared/operation-review";
import type { OperationSnapshotDto, PageState, QueryDetail } from "@/modules/console/api/types";
import ConsolePageHeader from "@/modules/console/components/ConsolePageHeader.vue";
import ConsoleRefreshButton from "@/modules/console/components/ConsoleRefreshButton.vue";
import MetricCard from "@/modules/console/components/MetricCard.vue";
import StatusBadge from "@/modules/console/components/StatusBadge.vue";
import ContextBudgetTracePanel from "@/modules/console/components/ContextBudgetTracePanel.vue";
import OperationSnapshotPanel from "@/modules/console/components/operations/OperationSnapshotPanel.vue";
import ExecutionComparisonPanel from "@/modules/console/components/operations/ExecutionComparisonPanel.vue";
import AnswerQualityReviewPanel from "@/modules/console/components/operations/AnswerQualityReviewPanel.vue";

const exportingDiagnostic = ref(false);
const diagnosticExportMessage = ref("");
async function exportDiagnostic(): Promise<void> {
  if (!selectedRecord.value || exportingDiagnostic.value) return;
  exportingDiagnostic.value = true;
  diagnosticExportMessage.value = "";
  try {
    await downloadOperationDiagnostic(selectedRecord.value.request_id);
    diagnosticExportMessage.value = "已导出诊断元数据，不包含问题、答案或资料正文。";
  } catch {
    diagnosticExportMessage.value = "诊断导出未完成，请确认功能已启用、权限与审计服务可用。";
  } finally { exportingDiagnostic.value = false; }
}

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
const actorFilter = ref("");
const actors = ref<QueryActor[]>([]);
const actorsMessage = ref("");
let loadVersion = 0;
const selectedRequestId = ref<string | null>(null);
const conversationExpanded = ref(false);
watch(selectedRequestId, () => { conversationExpanded.value = false; });
const activeView = ref<"diagnostics" | "comparison" | "quality">("diagnostics");
// P2-1: detail endpoint join — the audit rows sharing this request_id.
// Client-side aggregates above stay as-is; this is additive real evidence.
const relatedAudit = ref<AuditRecord[]>([]);
const detailLoading = ref(false);
const conversation = ref<QueryDetail["conversation"]>(null);
const operationSnapshot = ref<OperationSnapshotDto | null>(null);
const snapshotState = ref<"idle" | "loading" | "ready" | "legacy" | "permission-denied">(
  "idle",
);
const snapshotMessage = ref("");
const operationReview = ref<OperationReviewV1 | null>(null);
const reviewState = ref<"idle" | "loading" | "ready" | "error" | "permission-denied">("idle");
const reviewMessage = ref("");
const requestScope = ref<"anomalies" | "all">("anomalies");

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
    return [record.request_id, record.route, record.query_type, record.answer_preview,
      record.standalone_query, record.actor_id, record.actor_username,
      record.actor_display_name, record.actor_department]
      .join(" ")
      .toLowerCase()
      .includes(keyword);
  });
});

const routes = computed(() => Array.from(new Set(records.value.map((record) => record.route))).sort());
const runtimeRecords = computed(() => records.value.filter((record) => record.record_source !== "session_history"));

function actorLabel(record: Pick<QueryLogRecord, "actor_id" | "actor_username" | "actor_display_name" | "actor_department">): string {
  const name = record.actor_display_name || record.actor_username || record.actor_id || "历史记录未记录账号";
  const username = record.actor_username && record.actor_username !== name ? `（${record.actor_username}）` : "";
  return `${name}${username}${record.actor_department ? ` · ${record.actor_department}` : ""}`;
}

function latencyLabel(record: QueryLogRecord): string {
  return record.record_source === "session_history" ? "历史补录 · 耗时未知" : `${record.latency_ms} ms`;
}

const p95Latency = computed(() => {
  const sorted = runtimeRecords.value.map((record) => record.latency_ms).filter(Number.isFinite).sort((a, b) => a - b);
  if (!sorted.length) {
    return "-";
  }
  const index = Math.min(sorted.length - 1, Math.ceil(sorted.length * 0.95) - 1);
  return `${sorted[index]} ms`;
});

const refusedCount = computed(() => runtimeRecords.value.filter((record) => record.refused).length);

const noHitCount = computed(
  () =>
    runtimeRecords.value.filter(
      (record) => record.table_fact_hits + record.vector_hits + record.rerank_hits === 0,
    ).length,
);

const anomalyRecords = computed(() => {
  const latencies = runtimeRecords.value.map((record) => record.latency_ms).filter(Number.isFinite).sort((a, b) => a - b);
  const p75 = latencies.length ? latencies[Math.min(latencies.length - 1, Math.ceil(latencies.length * 0.75) - 1)] : 0;
  return filteredRecords.value.filter((record) => record.record_source !== "session_history")
    .filter(
      (record) =>
        record.refused ||
        record.table_fact_hits + record.vector_hits + record.rerank_hits === 0 ||
        record.latency_ms >= p75,
    );
});

const requestQueue = computed(() => requestScope.value === "all" ? filteredRecords.value : anomalyRecords.value);

const selectedSeverity = computed(() => {
  const record = selectedRecord.value;
  if (!record) {
    return { tone: "neutral" as const, label: "未选择", reason: "选择请求后查看诊断。" };
  }
  if (record.record_source === "session_history") {
    return { tone: "neutral" as const, label: "历史补录", reason: "来自已保存会话；未保存的耗时与检索指标不可追溯。" };
  }
  if (record.refused) {
    return { tone: "warning" as const, label: "需要复核", reason: "该请求进入 refused / clarify 路径。" };
  }
  if (record.table_fact_hits + record.vector_hits + record.rerank_hits === 0) {
    return { tone: "danger" as const, label: "无检索命中", reason: "TableFact、Vector 与 Rerank 命中数均为 0。" };
  }
  return { tone: "success" as const, label: "链路完成", reason: "请求链路具备可诊断的检索和回答摘要。" };
});

const spanSteps = computed<SpanStep[]>(() => {
  const record = selectedRecord.value;
  if (!record || record.record_source === "session_history") {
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
  if (!record || record.record_source === "session_history") {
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
  const version = ++loadVersion;
  pageState.value = "loading";
  errorMessage.value = "";
  try {
    const [queries, actorResult] = await Promise.allSettled([
      getTraceQueries(200, actorFilter.value || undefined),
      getQueryActors(),
    ]);
    if (version !== loadVersion) return;
    if (queries.status === "rejected") throw queries.reason;
    records.value = queries.value.sort((left, right) => right.ts.localeCompare(left.ts));
    actorsMessage.value = actorResult.status === "rejected" ? "账号列表暂不可用，仅列出已加载记录中的账号。" : "";
    if (actorResult.status === "fulfilled") actors.value = actorResult.value;
    else {
      const available = new Map(actors.value.map((actor) => [actor.actor_id, actor]));
      for (const record of records.value) {
        if (record.actor_id) available.set(record.actor_id, {
          actor_id: record.actor_id,
          actor_username: record.actor_username ?? null,
          actor_display_name: record.actor_display_name ?? null,
          actor_department: record.actor_department ?? null,
        });
      }
      actors.value = [...available.values()];
    }
    selectedRequestId.value = records.value[0]?.request_id ?? null;
    pageState.value = records.value.length ? "ready" : "empty";
    if (selectedRequestId.value) {
      void loadDetail(selectedRequestId.value);
    }
  } catch (error) {
    if (version !== loadVersion) return;
    pageState.value = isConsoleApiError(error) && error.kind === "permission-denied" ? "permission-denied" : "error";
    errorMessage.value = error instanceof Error ? error.message : "加载 Trace 失败。";
  }
}

function selectRecord(record: QueryLogRecord): void {
  selectedRequestId.value = record.request_id;
  void loadDetail(record.request_id);
}

async function loadDetail(requestId: string): Promise<void> {
  detailLoading.value = true;
  conversation.value = null;
  relatedAudit.value = [];
  operationSnapshot.value = null;
  snapshotState.value = "loading";
  snapshotMessage.value = "";
  void loadOperationSnapshot(requestId);
  void loadOperationReview(requestId);
  try {
    const detail = await getQueryDetail(requestId);
    if (selectedRequestId.value === requestId) {
      relatedAudit.value = detail.audit;
      conversation.value = detail.conversation ?? null;
    }
  } catch {
    if (selectedRequestId.value === requestId) relatedAudit.value = [];
  } finally {
    if (selectedRequestId.value === requestId) detailLoading.value = false;
  }
}

async function loadOperationReview(requestId: string): Promise<void> {
  operationReview.value = null;
  reviewState.value = "loading";
  reviewMessage.value = "";
  try {
    const review = await getOperationReview(requestId);
    if (selectedRequestId.value !== requestId) return;
    operationReview.value = review;
    reviewState.value = "ready";
  } catch (error) {
    if (selectedRequestId.value !== requestId) return;
    operationReview.value = null;
    if (isConsoleApiError(error) && error.kind === "permission-denied") {
      reviewState.value = "permission-denied";
      reviewMessage.value = "当前账号无权读取管理员复核视图。";
      return;
    }
    reviewState.value = "error";
    if (isConsoleApiError(error) && error.code === "operation_review_not_found") {
      reviewMessage.value = "该历史请求没有可用的执行对比与质量复核记录。";
    } else if (isConsoleApiError(error) && error.code === "operation_review_unavailable") {
      reviewMessage.value = "执行对比与质量复核服务当前暂不可用。";
    } else {
      reviewMessage.value = "该请求的执行对比与质量复核暂不可用。";
    }
  }
}

async function loadOperationSnapshot(requestId: string): Promise<void> {
  try {
    const snapshot = await getOperationSnapshot(requestId);
    if (selectedRequestId.value !== requestId) return;
    operationSnapshot.value = snapshot;
    snapshotState.value = "ready";
  } catch (error) {
    if (selectedRequestId.value !== requestId) return;
    operationSnapshot.value = null;
    if (isConsoleApiError(error) && error.kind === "permission-denied") {
      snapshotState.value = "permission-denied";
      snapshotMessage.value =
        error.status === 401
          ? "管理员登录会话已失效，请重新登录后查看运行快照。"
          : "当前账号无权读取管理员运行快照。";
      return;
    }
    if (isConsoleApiError(error) && error.code === "operation_snapshot_not_found") {
      snapshotMessage.value = "该历史请求没有可用的 Operation Snapshot。";
    } else if (isConsoleApiError(error) && error.code === "operation_snapshot_unavailable") {
      snapshotMessage.value = "Operation Snapshot 服务当前未启用或暂不可用。";
    } else {
      snapshotMessage.value = "Operation Snapshot 暂时无法读取。";
    }
    snapshotState.value = "legacy";
  }
}

function formatTime(value: string): string {
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) {
    return value.slice(0, 19).replace("T", " ");
  }
  return `${date.toLocaleString("zh-CN", {
    timeZone: "Asia/Shanghai",
    hour12: false,
  })}（北京时间）`;
}
</script>

<template>
  <div class="traces-page">
    <ConsolePageHeader
      crumb="工作台"
      title="线上 Trace 诊断"
      subtitle="查看各账号的提问与回答记录，按账号筛选并追踪请求链路。"
    >
      <template #actions>
        <StatusBadge tone="info">Track A</StatusBadge>
        <ConsoleRefreshButton :loading="pageState === 'loading'" @refresh="loadPage" />
      </template>
    </ConsolePageHeader>

    <nav class="trace-view-tabs" aria-label="Trace 诊断能力">
      <button type="button" :class="{ active: activeView === 'diagnostics' }" @click="activeView = 'diagnostics'">
        <span class="tab-index">01</span><span><strong>请求诊断</strong><small>定位请求与运行快照</small></span>
      </button>
      <button type="button" :class="{ active: activeView === 'comparison' }" @click="activeView = 'comparison'">
        <span class="tab-index">02</span><span><strong>执行链路对比</strong><small>按五层核对实际记录</small></span>
      </button>
      <button type="button" :class="{ active: activeView === 'quality' }" @click="activeView = 'quality'">
        <span class="tab-index">03</span><span><strong>答案质量复核</strong><small>检查证据、引用与审计</small></span>
      </button>
    </nav>

    <template v-if="activeView === 'diagnostics'">
      <section class="filters panel">
        <label>
          搜索请求
          <input v-model="search" type="search" placeholder="账号 / 部门 / 问题 / 回答 / 请求 ID">
        </label>
        <label>
          提问账号
          <AppSelect
            v-model="actorFilter"
            :options="[
              { value: '', label: '全部账号' },
              ...actors.map((actor) => ({ value: actor.actor_id, label: actorLabel(actor) })),
            ]"
            size="small"
            aria-label="提问账号"
            @update:model-value="loadPage"
          />
        </label>
        <label>
          Route
          <AppSelect
            v-model="routeFilter"
            :options="[
              { value: 'all', label: '全部' },
              ...routes.map((route) => ({ value: route, label: route })),
            ]"
            size="small"
            aria-label="Route"
          />
        </label>
        <p v-if="actorsMessage" class="filter-note" role="status">{{ actorsMessage }}</p>
      </section>
      <section v-if="pageState === 'loading'" class="state-panel">加载线上 Trace...</section>
      <section v-else-if="pageState === 'permission-denied'" class="state-panel">
        登录会话已失效，请重新登录。
      </section>
      <section v-else-if="pageState === 'error'" class="state-panel error">
        <strong>Trace 接口不可用</strong>
        <span>{{ errorMessage }}</span>
        <ConsoleRefreshButton label="重试" @refresh="loadPage" />
      </section>
      <section v-else-if="pageState === 'empty'" class="state-panel">暂无 Query Log。</section>

      <template v-else>
        <section class="kpis">
          <MetricCard icon="route" label="Requests" :value="records.length" tone="blue" />
          <MetricCard icon="gauge" label="P95 latency" :value="p95Latency" tone="purple" />
          <MetricCard icon="shield" label="Refused" :value="refusedCount" tone="warning" />
          <MetricCard icon="search" label="No retrieval hits" :value="noHitCount" tone="danger" />
        </section>

        <section class="diagnostic-hero panel">
          <div class="hero-main">
            <StatusBadge :tone="selectedSeverity.tone">{{ selectedSeverity.label }}</StatusBadge>
            <h2>{{ selectedRecord?.standalone_query || selectedRecord?.answer_preview || "选择请求查看诊断摘要" }}</h2>
            <p v-if="selectedRecord">提问账号：{{ actorLabel(selectedRecord) }}</p>
            <p v-if="selectedRecord?.answer_preview">回答摘要：{{ selectedRecord.answer_preview }}</p>
            <p>{{ selectedSeverity.reason }}</p>
          </div>
          <div v-if="selectedRecord" class="hero-facts">
            <div>
              <span>Route</span>
              <strong>{{ selectedRecord.route }}</strong>
            </div>
            <div>
              <span>Query Type</span>
              <strong>{{ selectedRecord.query_type }}</strong>
            </div>
            <div>
              <span>Latency</span>
              <strong>{{ latencyLabel(selectedRecord) }}</strong>
            </div>
            <div>
              <span>Hits</span>
              <strong v-if="selectedRecord.record_source === 'session_history'">未记录</strong>
              <strong v-else>T{{ selectedRecord.table_fact_hits }} / V{{ selectedRecord.vector_hits }} / R{{ selectedRecord.rerank_hits }}</strong>
            </div>
          </div>
        </section>

        <section v-if="selectedRecord" class="panel conversation-panel" :class="{ 'is-expanded': conversationExpanded }" aria-label="问答记录">
          <h3>问答记录 · {{ actorLabel(selectedRecord) }}</h3>
          <div id="trace-conversation-content" class="conversation-content" tabindex="0" aria-label="问题与回答内容">
          <p v-if="detailLoading" role="status">正在加载完整问答...</p>
          <template v-else>
            <h4>问题</h4>
            <p class="conversation-question">{{ conversation?.question || selectedRecord.standalone_query || "未保存问题" }}</p>
            <h4>{{ conversation ? "回答" : "回答摘要" }}</h4>
            <p class="conversation-answer">{{ conversation?.answer || selectedRecord.answer_preview || "未保存回答" }}</p>
            <small v-if="!conversation">此记录未关联可读取的完整会话，当前仅展示日志摘要。</small>
          </template>
          </div>
          <footer class="conversation-actions">
            <button type="button" :aria-expanded="conversationExpanded" aria-controls="trace-conversation-content" @click="conversationExpanded = !conversationExpanded">
              {{ conversationExpanded ? "收起" : "展开全部信息" }}
            </button>
          </footer>
        </section>

        <div class="trace-workbench">
          <section class="panel request-panel">
            <div class="panel-title">
              <div>
                <h3>{{ requestScope === 'anomalies' ? '异常请求队列' : '全部请求队列' }}</h3>
                <p role="status">共 {{ requestQueue.length }} 条，可滚动查看</p>
              </div>
            </div>
            <div class="request-scope" role="group" aria-label="请求队列范围">
              <button type="button" :aria-pressed="requestScope === 'anomalies'" @click="requestScope = 'anomalies'">异常请求 <span>{{ anomalyRecords.length }}</span></button>
              <button type="button" :aria-pressed="requestScope === 'all'" @click="requestScope = 'all'">全部请求 <span>{{ filteredRecords.length }}</span></button>
            </div>
            <div class="request-list" :key="requestScope">
              <button
                v-for="record in requestQueue"
                :key="record.request_id"
                type="button"
                class="request-row"
                :class="{ active: selectedRecord?.request_id === record.request_id }"
                @click="selectRecord(record)"
              >
                <div>
                  <strong :title="record.standalone_query || record.answer_preview || record.request_id">{{ record.standalone_query || record.answer_preview || record.request_id }}</strong>
                  <span :title="actorLabel(record)">{{ actorLabel(record) }}</span>
                  <span :title="`${formatTime(record.ts)} · ${record.route} · ${record.query_type}`">{{ formatTime(record.ts) }} · {{ record.route }} · {{ record.query_type }}</span>
                </div>
                <b :title="latencyLabel(record)">{{ record.record_source === 'session_history' ? '耗时未知' : latencyLabel(record) }}</b>
              </button>
              <p v-if="!requestQueue.length" class="request-empty" role="status">{{ requestScope === 'anomalies' ? '当前筛选下没有异常请求，可切换全部请求查看。' : '没有符合筛选条件的请求。' }}</p>
            </div>
          </section>

          <section class="panel span-panel">
            <div class="panel-title">
              <div>
                <h3>请求链路</h3>
                <p v-if="selectedRecord" class="mono">{{ selectedRecord.request_id }}</p>
              </div>
              <StatusBadge v-if="snapshotState === 'ready'" tone="success">
                {{ operationSnapshot?.schemaVersion }}
              </StatusBadge>
              <StatusBadge v-else-if="selectedRecord" tone="warning">Legacy</StatusBadge>
            </div>

            <div v-if="snapshotState === 'loading'" class="snapshot-state" aria-live="polite">
              正在加载五层运行快照...
            </div>

            <button v-if="snapshotState === 'ready' && operationSnapshot" type="button" class="btn" :disabled="exportingDiagnostic" @click="exportDiagnostic">{{ exportingDiagnostic ? '正在导出…' : '导出诊断元数据' }}</button>
            <p v-if="diagnosticExportMessage" role="status">{{ diagnosticExportMessage }}</p>
            <OperationSnapshotPanel
              v-if="snapshotState === 'ready' && operationSnapshot"
              :snapshot="operationSnapshot"
            />

            <div
              v-else-if="snapshotState === 'permission-denied'"
              class="snapshot-state permission"
              role="status"
            >
              <strong>运行快照权限不足</strong>
              <span>{{ snapshotMessage }}</span>
            </div>

            <div v-else-if="snapshotState === 'legacy'" class="legacy-chain" aria-live="polite">
              <div class="legacy-note">
                <StatusBadge tone="warning">Legacy QueryLog 推导视图</StatusBadge>
                <span>{{ snapshotMessage }} 以下时间分配仅用于兼容查看，不代表真实五层状态。</span>
              </div>
              <ol class="timeline" aria-label="Legacy QueryLog 推导链路">
                <li v-for="span in spanSteps" :key="span.name" :class="span.status">
                  <div>
                    <b>{{ span.name }}</b>
                    <span>{{ span.note }}</span>
                  </div>
                  <strong>{{ span.duration }}</strong>
                </li>
              </ol>
            </div>


          </section>

          <aside class="panel evidence-panel">
            <div class="panel-title">
              <div>
                <h3>Evidence 与模型摘要</h3>
                <p>来自 Query Log 的可用字段</p>
              </div>
            </div>

            <dl v-if="selectedRecord" class="summary">
              <div><dt>提问账号</dt><dd>{{ actorLabel(selectedRecord) }}</dd></div>
              <div><dt>账号 ID</dt><dd>{{ selectedRecord.actor_id || "未记录" }}</dd></div>
              <div><dt>问题</dt><dd>{{ selectedRecord.standalone_query || "未记录" }}</dd></div>
              <div><dt>回答摘要</dt><dd>{{ selectedRecord.answer_preview || "未记录" }}</dd></div>
              <div>
                <dt>reason_codes</dt>
                <dd class="reason-codes">
                  <code
                    :title="selectedRecord.reason_codes.join(', ') || '无 reason code'"
                    :aria-label="selectedRecord.reason_codes.join(', ') || '无 reason code'"
                  >
                    {{ selectedRecord.reason_codes[0] || "-" }}
                  </code>
                  <details v-if="selectedRecord.reason_codes.length > 1" class="reason-code-more">
                    <summary :aria-label="`查看其余 ${selectedRecord.reason_codes.length - 1} 个 reason codes`">
                      +{{ selectedRecord.reason_codes.length - 1 }}
                    </summary>
                    <div class="reason-code-popover">
                      <strong>其他 reason codes</strong>
                      <ul>
                        <li v-for="code in selectedRecord.reason_codes.slice(1)" :key="code">
                          <code :title="code">{{ code }}</code>
                        </li>
                      </ul>
                      <small>再次点击 +N 收起</small>
                    </div>
                  </details>
                </dd>
              </div>
              <div>
                <dt>refused</dt>
                <dd>{{ selectedRecord.refused ? "yes" : "no" }}</dd>
              </div>
              <div>
                <dt>schema</dt>
                <dd>v{{ selectedRecord.schema_version }}</dd>
              </div>
            </dl>

            <ContextBudgetTracePanel
              v-if="selectedRecord?.context_rollout_mode"
              :record="selectedRecord"
            />

            <div class="evidence-list">
              <article v-for="item in evidenceRows" :key="item.title">
                <div>
                  <strong>{{ item.title }}</strong>
                  <span>{{ item.score }}</span>
                </div>
                <p>{{ item.preview }}</p>
              </article>
            </div>

            <div class="panel-title">
              <div>
                <h3>关联 DB 审计</h3>
                <p>{{ detailLoading ? "加载中..." : `${relatedAudit.length} 条同 request_id 审计记录` }}</p>
              </div>
            </div>
            <div class="evidence-list">
              <article v-for="row in relatedAudit" :key="`${row.db_slot}-${row.query_id}-${row.ts}`">
                <div>
                  <strong>{{ row.db_slot }} · {{ row.query_id }}</strong>
                  <span>{{ row.outcome }}</span>
                </div>
                <p>{{ row.reason }} · {{ row.row_count }} 行 · {{ row.latency_ms }} ms</p>
              </article>
              <p v-if="!detailLoading && !relatedAudit.length" class="mono">无关联审计记录。</p>
            </div>
          </aside>
        </div>
      </template>
    </template>

    <template v-else>
      <section v-if="pageState === 'loading' || reviewState === 'loading'" class="state-panel">加载请求复核视图...</section>
      <section v-else-if="pageState === 'permission-denied' || reviewState === 'permission-denied'" class="state-panel">
        {{ reviewMessage || "登录会话已失效，请重新登录。" }}
      </section>
      <section v-else-if="pageState === 'empty'" class="state-panel">暂无可复核的 Query Log。</section>
      <section v-else-if="reviewState === 'error' || !operationReview" class="state-panel error">
        <strong>复核视图不可用</strong><span>{{ reviewMessage }}</span>
        <ConsoleRefreshButton v-if="selectedRequestId" label="重试" @refresh="loadOperationReview(selectedRequestId)" />
      </section>
      <ExecutionComparisonPanel
        v-else-if="activeView === 'comparison'"
        :review="operationReview"
      />
      <AnswerQualityReviewPanel v-else :review="operationReview" />
    </template>
  </div>
</template>

<style scoped>
.traces-page {
  min-width: 0;
}

.trace-view-tabs {
  display: grid;
  grid-template-columns: repeat(3, minmax(220px, 1fr));
  gap: 8px;
  width: 100%;
  padding: 6px;
  margin-bottom: var(--console-section-gap);
  background: var(--console-card-bg);
  border: 1px solid var(--console-border);
  border-radius: var(--console-card-radius);
  box-shadow: var(--console-card-shadow-soft);
}

.trace-view-tabs button {
  display: flex;
  align-items: center;
  gap: 10px;
  min-height: 58px;
  padding: 8px 12px;
  color: var(--console-text-secondary);
  background: transparent;
  border: 1px solid transparent;
  border-radius: 9px;
  text-align: left;
}

.trace-view-tabs button > span:last-child {
  display: grid;
  gap: 3px;
}

.trace-view-tabs strong,
.trace-view-tabs small {
  display: block;
}

.trace-view-tabs strong {
  color: var(--console-text-primary);
  font-size: var(--text-label);
}

.trace-view-tabs small {
  color: var(--console-text-secondary);
  font-size: var(--text-caption);
}

.tab-index {
  display: grid;
  flex: 0 0 30px;
  height: 30px;
  place-items: center;
  color: var(--console-text-muted);
  background: var(--console-neutral-soft);
  border-radius: 8px;
  font-size: var(--text-caption);
  font-weight: var(--weight-semibold);
  font-variant-numeric: tabular-nums;
}

.trace-view-tabs button.active {
  color: var(--console-primary-ink);
  background: var(--console-primary-soft);
  border-color: var(--console-primary);
  font-weight: var(--weight-semibold);
}

.trace-view-tabs button.active .tab-index {
  color: var(--c-on-brand);
  background: var(--console-primary);
}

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
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: var(--console-section-gap);
  margin-bottom: var(--console-section-gap);
}

.panel {
  min-width: 0;
  padding: 17px 18px;
  background: var(--console-card-bg);
  border: 1px solid var(--console-border);
  border-radius: var(--console-card-radius);
  box-shadow: var(--console-card-shadow-soft);
}

.diagnostic-hero {
  display: grid;
  grid-template-columns: minmax(0, 1fr) minmax(360px, 440px);
  gap: var(--console-section-gap-lg);
  align-items: center;
  margin-bottom: var(--console-section-gap);
}

.hero-main h2 {
  margin: 12px 0 8px;
  font-size: var(--text-title);
  line-height: 1.45;
}

.hero-main p {
  margin: 0;
  color: var(--console-text-secondary);
  font-size: var(--text-body);
}

.hero-facts {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 10px;
}

.hero-facts div {
  padding: 12px;
  background: var(--c-surface-2);
  border: 1px solid var(--console-border);
  border-radius: 11px;
}

.hero-facts span {
  display: block;
  color: var(--console-text-muted);
  font-size: var(--text-caption);
}

.hero-facts strong {
  display: block;
  margin-top: 6px;
  overflow: hidden;
  color: var(--console-text-primary);
  font-size: 15px;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.filters {
  display: grid;
  grid-template-columns: minmax(0, 1fr) minmax(200px, 260px) minmax(160px, 200px);
  gap: 12px;
  margin-bottom: var(--console-section-gap);
  box-shadow: none;
}

label {
  display: grid;
  gap: 7px;
  color: var(--console-text-secondary);
  font-size: var(--text-label);
}

input,
select {
  height: 36px;
  padding: 0 10px;
  color: var(--console-text-primary);
  background: var(--c-surface);
  border: 1px solid var(--console-border-strong);
  border-radius: 9px;
}

.trace-workbench {
  --trace-request-card-height: 74px;
  --trace-request-card-gap: 10px;
  --trace-request-list-height: 662px;
  --trace-panel-height: clamp(680px, 78dvh, 1080px);
  display: grid;
  grid-template-columns: clamp(280px, 22%, 480px) minmax(0, 1.7fr) minmax(320px, 1fr);
  gap: var(--console-section-gap);
  align-items: start;
  min-height: 0;
}

.request-panel,
.span-panel,
.evidence-panel {
  box-sizing: border-box;
  height: var(--trace-panel-height);
  min-width: 0;
  min-height: 0;
}

.request-panel,
.span-panel {
  display: flex;
  flex-direction: column;
}

.span-panel {
  overflow-y: auto;
  overflow-x: hidden;
}

.span-panel,
.evidence-panel { scrollbar-gutter: stable; overscroll-behavior: contain; }

.span-panel > * {
  flex-shrink: 0;
}

.panel-title {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 12px;
  margin-bottom: 14px;
}

.panel-title h3 {
  margin: 0;
  font-size: 17px;
  font-weight: var(--weight-semibold);
}

.panel-title p {
  margin: 4px 0 0;
  color: var(--console-text-muted);
  font-size: var(--text-label);
}

.request-list {
  display: grid;
  grid-auto-rows: var(--trace-request-card-height);
  flex: 1 1 auto;
  gap: var(--trace-request-card-gap);
  height: var(--trace-request-list-height);
  min-height: 0;
  overflow-y: auto;
  overflow-x: hidden;
  scrollbar-gutter: stable;
}

.request-scope { display: flex; flex: none; gap: 4px; padding: 4px; margin-bottom: 12px; border-radius: 9px; background: var(--console-surface-subtle); }
.request-scope button { flex: 1; min-width: 0; border: 1px solid transparent; border-radius: 7px; padding: 7px 4px; background: transparent; color: var(--console-text-secondary); font-size: var(--text-caption); cursor: pointer; white-space: nowrap; }
.request-scope button[aria-pressed="true"] { background: var(--console-primary-soft); border-color: var(--console-primary); color: var(--console-primary-ink); font-weight: var(--weight-semibold); }
.request-scope button:focus-visible { outline: 2px solid var(--console-primary); outline-offset: 2px; }
.request-scope span { margin-left: 3px; font-variant-numeric: tabular-nums; }
.request-empty { margin: 0; padding: 14px 6px; font-size: var(--text-label); line-height: 1.6; color: var(--console-text-muted); }

.request-row {
  display: grid;
  grid-template-columns: minmax(0, 1fr) auto;
  gap: 8px;
  box-sizing: border-box;
  height: var(--trace-request-card-height);
  min-height: 0;
  min-width: 0;
  overflow: hidden;
  width: 100%;
  padding: 8px 10px;
  text-align: left;
  background: var(--c-surface);
  border: 1px solid var(--console-border);
  border-radius: 11px;
  transition: border-color 0.15s ease, background 0.15s ease;
}
.request-row > div { min-width: 0; overflow: hidden; }
.request-row:focus-visible { outline: 2px solid var(--console-primary); outline-offset: -2px; }

.request-row:hover {
  background: var(--c-surface-2);
  border-color: var(--console-border-strong);
}

.request-row.active {
  background: var(--console-primary-soft);
  border-color: rgba(var(--c-brand-rgb), 0.48);
}

.request-row strong {
  display: block;
  overflow: hidden;
  color: var(--console-text-primary);
  font-size: var(--text-body);
  font-weight: var(--weight-medium);
  line-height: var(--leading-ui);
  text-overflow: ellipsis;
  white-space: nowrap;
}

.request-row span {
  display: block;
  margin-top: 3px;
  color: var(--console-text-muted);
  font-size: var(--text-caption);
  line-height: var(--leading-ui);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.request-row b {
  color: var(--console-primary-ink);
  font-size: var(--text-label);
  max-width: 80px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.timeline {
  display: grid;
  grid-template-columns: repeat(5, minmax(0, 1fr));
  gap: 10px;
  margin: 0 0 16px;
  padding: 0;
  list-style: none;
}

.snapshot-state {
  display: grid;
  gap: 5px;
  min-height: 126px;
  margin-bottom: 14px;
  padding: 18px;
  place-content: center;
  color: var(--console-text-secondary);
  background: var(--console-surface-subtle);
  border: 1px dashed var(--console-border-strong);
  border-radius: 10px;
  text-align: center;
}

.snapshot-state.permission {
  color: var(--console-danger);
  background: var(--console-danger-soft);
  border-color: var(--console-danger);
}

.snapshot-state span {
  font-size: var(--text-caption);
}

.legacy-chain {
  margin-bottom: 14px;
  padding: 11px;
  background: var(--console-warning-soft);
  border: 1px solid rgba(213, 155, 42, 0.38);
  border-radius: 10px;
}

.legacy-note {
  display: flex;
  align-items: center;
  gap: 9px;
  margin-bottom: 10px;
}

.legacy-note > span {
  color: var(--console-text-secondary);
  font-size: var(--text-caption);
  line-height: 1.45;
}

.legacy-chain .timeline {
  margin-bottom: 0;
}

.legacy-chain .timeline li {
  background: var(--console-card-bg);
}

.timeline li {
  min-height: 98px;
  padding: 10px;
  border: 1px solid var(--console-border);
  border-top: 4px solid var(--console-success);
  border-radius: 12px;
}

.timeline li.warn {
  border-top-color: var(--console-warning);
  background: var(--c-warning-soft);
}

.timeline b,
.timeline strong {
  display: block;
}

.timeline b {
  font-size: var(--text-body);
}

.timeline span {
  display: block;
  margin-top: 5px;
  color: var(--console-text-secondary);
  font-size: var(--text-caption);
  line-height: 1.45;
}

.timeline strong {
  margin-top: 8px;
  color: var(--console-primary-ink);
  font-size: 15px;
}

.filter-note {
  grid-column: 1 / -1;
  color: var(--console-text-secondary);
  font-size: var(--text-caption);
}

.conversation-panel {
  margin-bottom: var(--console-section-gap);
  display: flex;
  flex-direction: column;
  box-sizing: border-box;
  height: 300px;
  overflow: hidden;
}
.conversation-panel > h3 { flex: none; margin: 0 0 14px; font-size: 17px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.conversation-content { flex: 1; min-height: 0; overflow: hidden; }
.conversation-content h4 { margin: 0 0 6px; font-size: var(--text-label); }
.conversation-content p { margin: 0 0 12px; font-size: var(--text-label); line-height: 1.6; }
.conversation-panel:not(.is-expanded) .conversation-question { display: -webkit-box; -webkit-box-orient: vertical; -webkit-line-clamp: 2; overflow: hidden; }
.conversation-panel:not(.is-expanded) .conversation-answer { display: -webkit-box; -webkit-box-orient: vertical; -webkit-line-clamp: 4; overflow: hidden; }
.conversation-panel.is-expanded { height: auto; }
.conversation-panel.is-expanded .conversation-content { flex: none; max-height: min(60vh, 640px); overflow-y: auto; overscroll-behavior: contain; scrollbar-gutter: stable; }
.conversation-actions { display: flex; flex: none; justify-content: flex-end; padding-top: 10px; margin-top: 8px; border-top: 1px solid var(--console-border); }
.conversation-actions button { cursor: pointer; padding: 6px 12px; border: 1px solid var(--console-border-strong); border-radius: 8px; background: var(--console-primary-soft); color: var(--console-primary-ink); font-size: var(--text-caption); }
.conversation-actions button:focus-visible, .conversation-content:focus-visible { outline: 2px solid var(--console-primary); outline-offset: 2px; }

.conversation-panel p {
  white-space: pre-wrap;
  overflow-wrap: anywhere;
}

.mono {
  overflow: hidden;
  font-family: var(--font-mono);
  text-overflow: ellipsis;
  white-space: nowrap;
}

.evidence-panel {
  overflow-y: auto;
  overflow-x: hidden;
}

.summary {
  display: grid;
  gap: 8px;
  margin: 0 0 14px;
  padding: 12px;
  background: var(--c-surface-2);
  border: 1px solid var(--console-border);
  border-radius: 11px;
}

.summary > div {
  display: grid;
  grid-template-columns: 82px minmax(0, 1fr);
  gap: 10px;
  min-width: 0;
}

dt {
  color: var(--console-text-muted);
  font-size: var(--text-caption);
}

dd {
  min-width: 0;
  margin: 0;
  color: var(--console-text-primary);
  font-size: var(--text-label);
}

.reason-codes {
  display: flex;
  align-items: center;
  gap: 6px;
  overflow: visible;
}

.reason-codes code {
  flex: 1 1 auto;
  min-width: 0;
  overflow: hidden;
  color: var(--console-text-secondary);
  font-family: var(--font-mono);
  font-size: var(--text-caption);
  text-overflow: ellipsis;
  white-space: nowrap;
}

.reason-code-more {
  position: relative;
  flex: 0 0 auto;
}

.reason-code-more summary {
  padding: 2px 6px;
  color: var(--console-primary-ink);
  background: var(--console-primary-soft);
  border: 1px solid transparent;
  border-radius: 999px;
  cursor: pointer;
  font-size: var(--text-caption);
  font-weight: var(--weight-semibold);
  list-style: none;
  user-select: none;
}

.reason-code-more summary::-webkit-details-marker {
  display: none;
}

.reason-code-more summary:focus-visible {
  outline: 2px solid var(--console-primary);
  outline-offset: 2px;
}

.reason-code-more[open] summary {
  color: var(--c-on-brand);
  background: var(--console-primary);
}

.reason-code-popover {
  position: absolute;
  top: calc(100% + 7px);
  right: 0;
  z-index: 8;
  width: min(280px, calc(100vw - 56px));
  padding: 11px 12px;
  background: var(--console-card-bg);
  border: 1px solid var(--console-border-strong);
  border-radius: 9px;
  box-shadow: var(--console-card-shadow);
}

.reason-code-popover > strong {
  display: block;
  margin-bottom: 8px;
  font-size: var(--text-caption);
}

.reason-code-popover ul {
  display: grid;
  gap: 6px;
  max-height: 180px;
  margin: 0;
  padding: 0;
  overflow-y: auto;
  list-style: none;
}

.reason-code-popover li {
  min-width: 0;
  padding: 7px 8px;
  background: var(--console-surface-subtle);
  border-radius: 6px;
}

.reason-code-popover li code {
  color: var(--console-text-primary);
  font-family: var(--font-mono);
  font-size: var(--text-caption);
  line-height: 1.45;
  overflow-wrap: anywhere;
  white-space: normal;
}

.reason-code-popover small {
  display: block;
  margin-top: 8px;
  color: var(--console-text-muted);
  font-size: var(--text-caption);
}

.evidence-list {
  display: grid;
  gap: 10px;
}

.evidence-list article {
  padding: 13px;
  border: 1px solid var(--console-border);
  border-radius: 11px;
}

.evidence-list div {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
}

.evidence-list strong {
  font-size: var(--text-body);
}

.evidence-list span {
  color: var(--console-primary-ink);
  font-size: var(--text-label);
  font-weight: var(--weight-semibold);
}

.evidence-list p {
  margin: 7px 0 0;
  color: var(--console-text-secondary);
  font-size: var(--text-label);
  line-height: 1.5;
}

.ghost {
  height: 36px;
  padding: 0 15px;
  color: var(--console-text-secondary);
  background: var(--c-surface);
  border: 1px solid var(--console-border-strong);
  border-radius: 9px;
  font-size: var(--text-label);
}

@media (max-width: 1280px) {
  .trace-view-tabs {
    grid-template-columns: 1fr;
  }

  .kpis {
    grid-template-columns: repeat(2, 1fr);
  }

  .diagnostic-hero,
  .trace-workbench,
  .timeline {
    grid-template-columns: 1fr;
  }

  .evidence-panel {
    position: static;
  }

  .request-panel,
  .span-panel,
  .evidence-panel {
    height: auto;
    min-height: 0;
  }

  .request-list {
    overflow-y: auto;
    overflow-x: hidden;
  }


}

@media (max-width: 1500px) {
  .diagnostic-hero {
    grid-template-columns: 1fr;
  }

  .trace-workbench {
    grid-template-columns: minmax(250px, 300px) minmax(0, 1fr);
  }

  .timeline {
    grid-template-columns: repeat(5, minmax(132px, 1fr));
    overflow-x: auto;
  }

  .request-list {
    max-height: none;
  }

  .evidence-panel {
    grid-column: 1 / -1;
    position: static;
  }
}

@media (max-width: 1280px) {
  .diagnostic-hero,
  .trace-workbench,
  .timeline {
    grid-template-columns: 1fr;
  }

  .evidence-panel {
    grid-column: auto;
    position: static;
  }
}


</style>
