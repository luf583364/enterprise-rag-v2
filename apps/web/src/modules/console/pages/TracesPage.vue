<script setup lang="ts">
import { computed, onMounted, ref, watch } from "vue";
import { formatElapsedTime } from "@/utils/dateTime";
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
import { CircleAlert, Search } from "@lucide/vue";
import StatusBadge from "@/modules/console/components/StatusBadge.vue";
import ContextBudgetTracePanel from "@/modules/console/components/ContextBudgetTracePanel.vue";
import OperationSnapshotPanel from "@/modules/console/components/operations/OperationSnapshotPanel.vue";
import OperationStageRail from "@/modules/console/components/operations/OperationStageRail.vue";
import OperationSteps from "@/modules/console/components/operations/OperationSteps.vue";
import { hasEmptyRetrieval, retrievalSummary, requestFailure } from "@/modules/console/components/operations/requestDiagnostics";
import ExecutionComparisonPanel from "@/modules/console/components/operations/ExecutionComparisonPanel.vue";
import AnswerQualityReviewPanel from "@/modules/console/components/operations/AnswerQualityReviewPanel.vue";

const exportingDiagnostic = ref(false);
const diagnosticExportMessage = ref("");
async function exportDiagnostic(): Promise<void> {
  if (!selectedRecord.value || exportingDiagnostic.value) return;
  const requestId = selectedRecord.value.request_id;
  exportingDiagnostic.value = true;
  diagnosticExportMessage.value = "";
  try {
    await downloadOperationDiagnostic(requestId);
    if (selectedRequestId.value === requestId) diagnosticExportMessage.value = "已导出诊断元数据，不包含问题、答案或资料正文。";
  } catch {
    if (selectedRequestId.value === requestId) diagnosticExportMessage.value = "诊断导出未完成，请确认功能已启用、权限与审计服务可用。";
  } finally { exportingDiagnostic.value = false; }
}

interface EvidenceRow {
  title: string;
  score: string;
  preview: string;
}

const records = ref<QueryLogRecord[]>([]);
const props = defineProps<{ linkedId?: string }>();
watch(() => props.linkedId, () => void loadPage());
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
const activeView = ref<"conversation" | "execution" | "quality">("execution");
const technicalOpen = ref(false);
const requestDetail = ref<HTMLElement | null>(null);
const requestList = ref<HTMLElement | null>(null);
watch(selectedRequestId, () => {
  technicalOpen.value = false;
  diagnosticExportMessage.value = "";
  requestDetail.value?.scrollTo({ top: 0 });
}, { flush: "post" });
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
const runtimeRecords = computed(() => records.value.filter((record) => record.record_source !== "session_history" && !record.reason_codes.includes("REQUEST_OUTCOME_PENDING")));

function actorLabel(record: Pick<QueryLogRecord, "actor_id" | "actor_username" | "actor_display_name" | "actor_department">): string {
  const name = record.actor_display_name || record.actor_username || record.actor_id || "历史记录未记录账号";
  const username = record.actor_username && record.actor_username !== name ? `（${record.actor_username}）` : "";
  return `${name}${username}${record.actor_department ? ` · ${record.actor_department}` : ""}`;
}

function latencyLabel(record: QueryLogRecord): string {
  if (record.reason_codes.includes("REQUEST_OUTCOME_PENDING")) return "终态待确认";
  return record.record_source === "session_history" ? "历史补录 · 耗时未知" : formatElapsedTime(record.latency_ms);
}

const anomalyRecords = computed(() => {
  const latencies = runtimeRecords.value.map((record) => record.latency_ms).filter(Number.isFinite).sort((a, b) => a - b);
  const p75 = latencies.length ? latencies[Math.min(latencies.length - 1, Math.ceil(latencies.length * 0.75) - 1)] : 0;
  return filteredRecords.value.filter((record) => record.record_source !== "session_history")
    .filter(
      (record) =>
        record.refused ||
        hasEmptyRetrieval(record) ||
        (p75 > 0 && record.latency_ms > p75),
    );
});

const requestQueue = computed(() => requestScope.value === "all" ? filteredRecords.value : anomalyRecords.value);
watch(requestQueue, (queue) => {
  if (pageState.value !== "ready") return;
  if (!queue.some(row => row.request_id === selectedRequestId.value)) {
    selectedRequestId.value = queue[0]?.request_id ?? null;
    if (selectedRequestId.value) void loadDetail(selectedRequestId.value);
  }
});
watch(requestQueue, () => {
  const list = requestList.value;
  const selected = list?.querySelector<HTMLElement>('.request-row[aria-pressed="true"]');
  if (!list || !selected) return;
  const top = selected.offsetTop;
  const bottom = top + selected.offsetHeight;
  if (top < list.scrollTop) list.scrollTop = top;
  else if (bottom > list.scrollTop + list.clientHeight) list.scrollTop = bottom - list.clientHeight;
}, { flush: "post" });

function queueStatus(record: QueryLogRecord): string {
  if (record.reason_codes.includes("REQUEST_OUTCOME_PENDING")) return "终态待确认";
  return requestFailure(record)?.label ?? (record.record_source === "session_history" ? "历史补录" : hasEmptyRetrieval(record) ? "检索为空" : "已记录");
}

const failure = computed(() => selectedRecord.value ? requestFailure(selectedRecord.value, operationSnapshot.value) : null);

const selectedSeverity = computed(() => {
  const record = selectedRecord.value;
  if (!record) {
    return { tone: "neutral" as const, label: "未选择", reason: "选择请求后查看诊断。" };
  }
  if (record.record_source === "session_history") {
    return { tone: "neutral" as const, label: "历史补录", reason: "来自已保存会话；未保存的耗时与检索指标不可追溯。" };
  }
  if (failure.value) return failure.value;
  if (hasEmptyRetrieval(record)) {
    return { tone: "warning" as const, label: "检索结果为空", reason: "已执行检索，但记录中的结果数量为 0；需结合请求用途判断。" };
  }
  return { tone: "neutral" as const, label: "请求已记录", reason: "具体阶段结果以运行记录为准；普通聊天不要求检索命中。" };
});

const evidenceRows = computed<EvidenceRow[]>(() => {
  const record = selectedRecord.value;
  if (!record || record.record_source === "session_history") {
    return [];
  }
  return [
    { title: "检索计数", score: retrievalSummary(record), preview: "来自请求日志的已记录计数；计数不代表证据内容或验证结果。" },
    { title: "回答摘要", score: record.answer_preview ? "已记录" : "未记录", preview: record.answer_preview || "未保存回答摘要。" },
  ];
});

onMounted(() => {
  void loadPage();
});

async function loadPage(): Promise<void> {
  const version = ++loadVersion;
  const previousRequestId = selectedRequestId.value;
  pageState.value = "loading";
  selectedRequestId.value = null;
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
    if (props.linkedId && !records.value.some(row => row.request_id === props.linkedId)) {
      const detail = await getQueryDetail(props.linkedId);
      if (version !== loadVersion) return;
      records.value.unshift(detail.query);
    }
    if (props.linkedId) requestScope.value = "all";
    if (!props.linkedId && requestScope.value === "anomalies" && !anomalyRecords.value.length) requestScope.value = "all";
    selectedRequestId.value = props.linkedId ?? requestQueue.value.find(row => row.request_id === previousRequestId)?.request_id ?? requestQueue.value[0]?.request_id ?? null;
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
      reviewMessage.value = "该历史请求没有可用的执行检查与质量复核记录。";
    } else if (isConsoleApiError(error) && error.code === "operation_review_unavailable") {
      reviewMessage.value = "执行检查与质量复核服务当前暂不可用。";
    } else {
      reviewMessage.value = "该请求的执行检查与质量复核暂不可用。";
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
    <ConsolePageHeader crumb="运行与质量" title="请求诊断" subtitle="查看请求结果，定位异常原因。">
      <template #actions><ConsoleRefreshButton :loading="pageState === 'loading'" @refresh="loadPage" /></template>
    </ConsolePageHeader>
    <section class="filters panel" aria-label="请求筛选">
      <label class="search-field field-shell"><Search :size="17" aria-hidden="true" /><input v-model="search" aria-label="搜索请求" type="search" placeholder="搜索问题、账号或请求编号"></label>
      <AppSelect v-model="actorFilter" :options="[{ value: '', label: '全部账号' }, ...actors.map(actor => ({ value: actor.actor_id, label: actorLabel(actor) }))]" size="small" aria-label="提问账号" @update:model-value="loadPage" />
      <AppSelect v-model="routeFilter" :options="[{ value: 'all', label: '全部路由' }, ...routes.map(route => ({ value: route, label: route }))]" size="small" aria-label="请求路由" />
      <p v-if="actorsMessage" class="filter-note" role="status">{{ actorsMessage }}</p>
    </section>
    <section v-if="pageState === 'loading'" class="state-panel" role="status">加载线上 Trace...</section>
    <section v-else-if="pageState === 'permission-denied'" class="state-panel">登录会话已失效或无权查看请求诊断，请检查登录与权限。</section>
    <section v-else-if="pageState === 'error'" class="state-panel error"><strong>请求记录暂不可用</strong><span>{{ errorMessage }}</span><ConsoleRefreshButton label="重试" @refresh="loadPage" /></section>
    <section v-else-if="pageState === 'empty'" class="state-panel">暂无请求记录。</section>
    <div v-else class="trace-workbench">
      <section class="panel request-panel" aria-label="请求列表">
        <h3>请求列表</h3>
        <div class="request-scope" role="group" aria-label="请求队列范围">
          <button type="button" :aria-pressed="requestScope === 'anomalies'" @click="requestScope = 'anomalies'">异常请求 <span>{{ anomalyRecords.length }}</span></button>
          <button type="button" :aria-pressed="requestScope === 'all'" @click="requestScope = 'all'">全部请求 <span>{{ filteredRecords.length }}</span></button>
        </div>
        <div ref="requestList" class="request-list" :key="requestScope" tabindex="0" aria-label="请求记录，可滚动查看">
          <button v-for="record in requestQueue" :key="record.request_id" type="button" class="request-row" :class="{ active: selectedRecord?.request_id === record.request_id }" :aria-pressed="selectedRecord?.request_id === record.request_id" @click="selectRecord(record)">
            <div class="request-copy"><strong :title="record.standalone_query || record.answer_preview || record.request_id">{{ record.standalone_query || record.answer_preview || record.request_id }}</strong><span :title="actorLabel(record)">{{ actorLabel(record) }}</span></div>
            <div class="request-outcome"><span>{{ queueStatus(record) }}</span><small>{{ latencyLabel(record) }}</small></div>
            <span class="request-date">{{ formatTime(record.ts) }}</span>
          </button>
          <p v-if="!requestQueue.length" class="request-empty" role="status">{{ requestScope === 'anomalies' ? '当前筛选下没有异常请求，可切换全部请求查看。' : '没有符合筛选条件的请求。' }}</p>
        </div>
      </section>
      <article v-if="selectedRecord" ref="requestDetail" class="request-detail panel">
        <header class="diagnostic-hero">
          <StatusBadge :tone="selectedSeverity.tone">{{ selectedSeverity.label }}</StatusBadge>
          <h2>{{ selectedRecord.standalone_query || selectedRecord.answer_preview || '原始问题未记录' }}</h2>
          <p class="request-meta">{{ actorLabel(selectedRecord) }} <span>·</span> {{ formatTime(selectedRecord.ts) }} <span>·</span> {{ latencyLabel(selectedRecord) }}</p>
          <section class="result-summary" :class="selectedSeverity.tone" aria-label="处理结果">
            <CircleAlert v-if="failure" :size="20" aria-hidden="true" />
            <div><strong>{{ failure ? `${failure.layer} · ${failure.label}` : selectedSeverity.label }}</strong><p>{{ selectedSeverity.reason }}</p><p v-for="detail in failure?.details.slice(1)" :key="detail">{{ detail }}</p>
              <dl v-if="failure" class="invocation-facts"><div><dt>授权</dt><dd>{{ failure.authorization }}</dd></div><div><dt>执行</dt><dd>{{ failure.execution }}</dd></div><div><dt>检索</dt><dd>{{ failure.retrieval }}</dd></div></dl>
            </div>
          </section>
        </header>
        <nav class="detail-tabs" aria-label="请求详情视图">
          <button type="button" :aria-pressed="activeView === 'conversation'" @click="activeView = 'conversation'">问答内容</button>
          <button type="button" :aria-pressed="activeView === 'execution'" @click="activeView = 'execution'">执行过程</button>
          <button type="button" :aria-pressed="activeView === 'quality'" @click="activeView = 'quality'">证据与核验</button>
        </nav>
        <div class="detail-content">
          <section v-if="activeView === 'conversation'" class="conversation-panel" :class="{ 'is-expanded': conversationExpanded }" aria-label="问答记录">
            <div id="trace-conversation-content" class="conversation-content" tabindex="0" aria-label="问题与回答内容">
              <p v-if="detailLoading" role="status">正在加载完整问答...</p>
              <template v-else><h3>问题</h3><p class="conversation-question">{{ conversation?.question || selectedRecord.standalone_query || '未保存问题' }}</p><h3>{{ conversation ? '回答' : '回答摘要' }}</h3><p class="conversation-answer">{{ conversation?.answer || selectedRecord.answer_preview || '未保存回答' }}</p><small v-if="!conversation">此记录未关联可读取的完整会话，当前仅展示日志摘要。</small></template>
            </div>
            <button type="button" class="ghost" :aria-expanded="conversationExpanded" aria-controls="trace-conversation-content" @click="conversationExpanded = !conversationExpanded">{{ conversationExpanded ? '收起' : '展开全部信息' }}</button>
          </section>
          <section v-else-if="activeView === 'execution'" class="execution-panel" aria-label="执行过程">
            <p v-if="snapshotState === 'loading'" class="snapshot-state" role="status">正在加载五层运行快照...</p>
            <div v-if="snapshotState === 'ready' && operationSnapshot"><h3>执行记录</h3><p class="execution-hint">按已保存的记录展示，不补推缺失阶段。</p><OperationStageRail :key="selectedRecord.request_id" :stages="operationSnapshot.stages" /></div>
            <div v-else-if="snapshotState === 'permission-denied'" class="snapshot-state permission" role="status"><strong>运行快照权限不足</strong><p>{{ snapshotMessage }}</p></div>
            <div v-else-if="snapshotState === 'legacy'" class="legacy-chain" role="status"><h3>历史请求日志</h3><p>{{ snapshotMessage }} 仅保留请求日志，不估算缺失阶段的状态或耗时。</p><p v-if="selectedRecord.record_source !== 'session_history'">已记录请求总耗时：{{ formatElapsedTime(selectedRecord.latency_ms) }}</p></div>
          </section>
          <section v-else aria-label="证据与核验">
            <p v-if="reviewState === 'loading'" class="snapshot-state" role="status">正在加载证据与核验记录...</p>
            <AnswerQualityReviewPanel v-else-if="reviewState === 'ready' && operationReview" :review="operationReview" />
            <div v-else class="snapshot-state" role="status"><p>{{ reviewMessage || '暂无可读取的核验记录。' }}</p><ConsoleRefreshButton label="重试" @refresh="loadOperationReview(selectedRecord.request_id)" /></div>
          </section>
        </div>
        <footer class="technical-footer">
          <details :key="selectedRecord.request_id" class="technical-details" :open="technicalOpen" @toggle="technicalOpen = ($event.target as HTMLDetailsElement).open">
            <summary>技术详情 <span>原因码、请求编号与审计记录</span></summary>
            <div class="technical-body">
              <OperationSnapshotPanel v-if="snapshotState === 'ready' && operationSnapshot" :snapshot="operationSnapshot" />
              <OperationSteps :request-id="selectedRecord.request_id" />
              <dl class="summary"><div><dt>请求编号</dt><dd class="mono">{{ selectedRecord.request_id }}</dd></div><div><dt>请求路由</dt><dd>{{ selectedRecord.route }}</dd></div><div><dt>查询类型</dt><dd>{{ selectedRecord.query_type }}</dd></div><div><dt>检索记录</dt><dd>{{ retrievalSummary(selectedRecord) }}</dd></div><div v-if="operationSnapshot"><dt>快照版本</dt><dd>{{ operationSnapshot.schemaVersion }}</dd></div></dl>
              <div v-if="failure" class="failure-codes"><code v-for="code in failure.codes" :key="code">{{ code }}</code></div>
              <details class="record-check"><summary>执行记录检查</summary><p>检查结果反映记录完整性，不作为所有请求必须经过五层的成功标准。</p><ExecutionComparisonPanel v-if="reviewState === 'ready' && operationReview" :review="operationReview" /><p v-else>{{ reviewMessage || '正在读取执行记录检查…' }}</p></details>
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
                  <p>{{ row.reason }} · {{ row.row_count }} 行 · {{ formatElapsedTime(row.latency_ms) }}</p>
                </article>
                <p v-if="!detailLoading && !relatedAudit.length" class="mono">无关联审计记录。</p>
              </div>

            </div>
          </details>
          <button v-if="snapshotState === 'ready' && operationSnapshot" type="button" class="ghost export-diagnostic" :disabled="exportingDiagnostic" @click="exportDiagnostic">{{ exportingDiagnostic ? '正在导出…' : '导出诊断信息' }}</button>
        </footer>
        <p v-if="diagnosticExportMessage" role="status" class="export-message">{{ diagnosticExportMessage }}</p>
      </article>
      <section v-else class="panel no-selection" role="status">{{ requestQueue.length ? '选择左侧请求查看详情。' : '当前筛选下没有请求。' }}</section>
    </div>
  </div>
</template>
<style scoped>
.traces-page { min-width: 0; container-type: inline-size; display: flex; flex-direction: column; }
.panel { min-width: 0; background: var(--console-card-bg); border: var(--border-width) solid var(--console-border); border-radius: var(--console-card-radius); }
.filters { display: grid; grid-template-columns: minmax(0, 1fr) 190px 170px; align-items: center; gap: 12px; padding: 16px 18px; margin-bottom: 18px; }
.search-field { display: flex; align-items: center; gap: 8px; min-width: 0; height: var(--console-control-height); padding: 0 12px; color: var(--console-text-muted); }
.search-field svg { flex: none; }
.search-field input { flex: 1; align-self: stretch; min-width: 0; }
.filter-note { grid-column: 1 / -1; margin: 0; font-size: 12px; color: var(--console-text-muted); }
.trace-workbench { flex: 1; min-height: 320px; display: grid; grid-template-columns: 330px minmax(0, 1fr); align-items: stretch; gap: 18px; }
.request-panel { min-height: 0; display: flex; flex-direction: column; padding: 18px 12px; }
.request-panel h3 { margin: 0 6px 16px; font-size: 18px; }
.request-scope { display: flex; flex: none; gap: 4px; margin: 0 6px 16px; border: var(--border-width) solid var(--console-border); border-radius: var(--r-md); padding: 3px; }
.request-scope button { flex: 1; border: 0; border-radius: var(--r-sm); padding: 9px 4px; background: transparent; color: var(--console-text-secondary); cursor: pointer; font: inherit; font-size: 13px; }
.request-scope button[aria-pressed=true] { background: var(--console-primary-soft); color: var(--console-primary-ink); font-weight: 600; }
.request-list { position: relative; flex: 1 1 0px; contain: size; min-height: 0; overflow-y: auto; overscroll-behavior: contain; scrollbar-gutter: stable; scrollbar-width: thin; scrollbar-color: var(--console-border-strong) transparent; }
.request-row { display: grid; grid-template-columns: minmax(0, 1fr) auto; align-items: start; align-content: start; gap: 4px 12px; width: 100%; padding: 12px; border: 0; border-bottom: var(--border-width) solid var(--console-border); background: transparent; text-align: left; color: var(--console-text-primary); cursor: pointer; }
.request-row.active { background: var(--console-primary-soft); border-color: transparent; border-radius: var(--r-md); }
@media (hover: hover) { .request-row:hover:not(.active) { background: var(--c-surface-2); } }
.request-copy { min-width: 0; }
.request-copy strong { display: -webkit-box; -webkit-line-clamp: 2; -webkit-box-orient: vertical; overflow: hidden; overflow-wrap: anywhere; font-size: 13px; line-height: 1.6; font-weight: 600; }
.request-copy > span { display: block; margin-top: 5px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; font-size: 12px; color: var(--console-text-muted); }
.request-date { grid-column: 1 / -1; font-size: var(--text-caption); color: var(--console-text-muted); font-variant-numeric: tabular-nums; }
.request-outcome { display: grid; justify-items: end; gap: 4px; max-width: 90px; text-align: right; }
.request-outcome span { font-size: 12px; color: var(--console-text-secondary); }
.request-outcome small { font-size: 12px; color: var(--console-text-muted); font-variant-numeric: tabular-nums; }
.request-detail { padding: 24px; min-height: 0; overflow-y: auto; overscroll-behavior: contain; scrollbar-gutter: stable; }
.diagnostic-hero h2 { margin: 12px 0 8px; font-size: 22px; line-height: 1.5; overflow-wrap: anywhere; }
.request-meta { display: flex; flex-wrap: wrap; gap: 8px; margin: 0; font-size: 13px; color: var(--console-text-muted); }
.result-summary { display: flex; gap: 12px; margin: 20px 0; padding: 14px 16px; border-radius: var(--r-md); background: var(--console-surface-subtle); }
.result-summary.warning { background: var(--console-warning-soft); }
.result-summary.danger { background: var(--console-danger-soft); }
.result-summary > svg { flex: none; margin-top: 2px; color: var(--console-warning); }
.result-summary.danger > svg { color: var(--console-danger); }
.result-summary strong { font-size: 14px; }
.result-summary p { margin: 5px 0 0; font-size: 13px; line-height: 1.7; color: var(--console-text-secondary); }
.invocation-facts { display: flex; flex-wrap: wrap; gap: 8px 20px; margin: 10px 0 0; font-size: 12px; }
.invocation-facts div { display: flex; gap: 6px; }
dt { color: var(--console-text-muted); } dd { margin: 0; }
.detail-tabs { display: flex; gap: 28px; border-bottom: var(--border-width) solid var(--console-border); }
.detail-tabs button { border: 0; border-bottom: 2px solid transparent; background: transparent; padding: 13px 2px; font: inherit; font-size: 14px; color: var(--console-text-secondary); cursor: pointer; }
.detail-tabs button[aria-pressed=true] { border-bottom-color: var(--console-primary-ink); color: var(--console-text-primary); font-weight: 600; }
.detail-content { min-height: 200px; padding: 16px 0; }
.execution-panel h3 { font-size: 18px; margin: 0 0 6px; }
.execution-hint { font-size: 12px; margin: 0 0 10px; color: var(--console-text-muted); }
.state-panel, .no-selection { display: grid; align-content: center; justify-items: center; gap: 12px; min-height: 360px; padding: 28px; background: var(--console-card-bg); border-radius: 12px; color: var(--console-text-secondary); }
.snapshot-state, .legacy-chain { padding: 18px 0; line-height: 1.7; color: var(--console-text-secondary); font-size: 13px; }
.permission, .error { color: var(--console-danger); }
.request-empty { padding: 16px; font-size: 13px; line-height: 1.7; color: var(--console-text-muted); }
.conversation-panel h3 { font-size: 14px; margin: 0 0 8px; }
.conversation-content { min-width: 0; }
.conversation-content p { white-space: pre-wrap; overflow-wrap: anywhere; font-size: 14px; line-height: 1.8; margin: 0 0 24px; }
.conversation-content small { display: block; margin-bottom: 16px; color: var(--console-text-muted); }
.conversation-panel:not(.is-expanded) .conversation-answer { display: -webkit-box; -webkit-line-clamp: 12; -webkit-box-orient: vertical; overflow: hidden; }
.technical-footer { position: relative; display: flex; align-items: start; gap: 16px; border-top: var(--border-width) solid var(--console-border); padding-top: 14px; }
.technical-details { flex: 1; min-width: 0; }
.technical-details > summary { cursor: pointer; padding: 8px 0; font-size: 14px; font-weight: 600; }
.technical-details > summary span { font-weight: 400; margin-left: 12px; font-size: 12px; color: var(--console-text-muted); }
.technical-footer:has(.technical-details[open]) { display: block; }
.technical-footer:has(.technical-details[open]) > button { margin-top: 14px; }
.technical-body { padding-top: 18px; font-size: 13px; overflow-wrap: anywhere; }
.technical-body .summary { display: grid; gap: 10px; padding: 14px 0; margin: 0; border-bottom: var(--border-width) solid var(--console-border); }
.summary > div { display: grid; grid-template-columns: 82px minmax(0, 1fr); gap: 12px; }
.record-check { margin-top: 18px; }
.record-check > summary { cursor: pointer; }
.record-check > p { color: var(--console-text-muted); line-height: 1.6; }
.failure-codes, .reason-codes { display: flex; flex-wrap: wrap; gap: 8px; align-items: start; }
.failure-codes { margin-top: 12px; }
.reason-codes > code { flex: 1; min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.reason-code-more { min-width: 0; max-width: 100%; }
.reason-code-more summary { cursor: pointer; }
.reason-code-popover { padding: 12px; background: var(--console-surface-subtle); border-radius: var(--r-md); }
.reason-code-popover ul { padding-left: 16px; }
code, .mono { font-family: var(--font-mono); font-size: 12px; overflow-wrap: anywhere; }
.technical-body .panel-title { margin: 22px 0 12px; }
.panel-title h3 { font-size: 14px; margin: 0; } .panel-title p { color: var(--console-text-muted); }
.evidence-list article { padding: 14px 0; border-bottom: var(--border-width) solid var(--console-border); }
.evidence-list article > div { display: flex; justify-content: space-between; gap: 12px; }
.evidence-list p { color: var(--console-text-secondary); line-height: 1.7; }
.ghost { flex: none; cursor: pointer; padding: 8px 12px; border: var(--border-width) solid var(--console-border-strong); border-radius: var(--r-md); background: var(--c-surface); color: var(--console-text-primary); font: inherit; font-size: 12px; }
.ghost:disabled { opacity: .6; cursor: wait; }
.export-message { font-size: 12px; color: var(--console-text-secondary); }
button:focus-visible, summary:focus-visible, [tabindex]:focus-visible { outline: 2px solid var(--console-primary); outline-offset: -2px; }
@container (max-width: 1100px) { .filters { grid-template-columns: minmax(0, 1fr) 160px 150px; } .trace-workbench { grid-template-columns: 290px minmax(0, 1fr); } .request-detail { padding: 20px; } .technical-details > summary span { display: block; margin: 8px 0; } }
@media (min-width: 900px) and (min-height: 600px) {
  .traces-page { height: calc(100dvh - var(--app-topbar-h, 60px) - var(--workspace-pad-y) * 2); }
  .traces-page > :not(.trace-workbench) { flex-shrink: 0; }
}
@container (max-width: 760px) {
  .filters { grid-template-columns: repeat(2, minmax(0, 1fr)); padding: 16px; gap: 12px; }
  .search-field { grid-column: 1 / -1; }
  .trace-workbench { flex: none; grid-template-columns: minmax(0, 1fr); }
  .request-panel { max-height: 340px; }
  .request-list { flex-basis: auto; contain: none; }
  .request-detail { overflow: visible; padding: 20px; }
  .detail-tabs { gap: 8px; }
  .detail-tabs button { flex: 1; min-width: 0; font-size: var(--text-label); }
  .technical-footer { flex-wrap: wrap; }
  .technical-details { flex-basis: 100%; }
}
</style>
