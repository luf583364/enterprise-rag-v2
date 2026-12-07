<script setup lang="ts">
import { computed, nextTick, onMounted, ref, watch } from "vue";
import type { BadCaseRecord, BadCaseStatus, JsonValue } from "@/types/observability";

import {
  captureBadCandidate,
  getBadCandidates,
  getBadCases,
  isConsoleApiError,
  promoteBadCase,
  rejectBadCase,
  updateBadCaseReview,
} from "@/modules/console/api";
import type { BadCandidate, PageState } from "@/modules/console/api/types";
import ConsolePageHeader from "@/modules/console/components/ConsolePageHeader.vue";
import ConsoleRefreshButton from "@/modules/console/components/ConsoleRefreshButton.vue";
import StatusBadge from "@/modules/console/components/StatusBadge.vue";
import { formatDateTime24 } from "@/utils/dateTime";

const records = ref<BadCaseRecord[]>([]);
const props = defineProps<{ linkedId?: string }>();
watch(() => props.linkedId, () => void loadPage());
const pageState = ref<PageState>("loading");
const errorMessage = ref("");
const selectedCaseId = ref<string | null>(null);
const statusFilter = ref<BadCaseStatus | "all">("pending");
const categoryFilter = ref<string>("all");
const promoting = ref(false);
const promoteMessage = ref("");
const rejecting = ref(false);
const savingReview = ref(false);

const activeTab = ref<"queue" | "candidates">("queue");
const candidates = ref<BadCandidate[]>([]);
const candidatesState = ref<PageState>("loading");
const candidatesLoaded = ref(false);
const captureCandidate = ref<BadCandidate | null>(null);
const captureError = ref("");
const capturingCandidate = ref(false);
const CASE_PAGE_SIZE = 5;
const queuePage = ref(1);
const candidatePage = ref(1);

const reviewForm = ref({
  label: "",
  disposition: "promote",
  rootCause: "context_resolution",
  expectedAnswer: "",
  note: "",
});

const captureForm = ref({
  label: "",
  targetModule: "context_resolution",
  expectedAnswer: "",
  note: "",
});

const rootCauseOptions = [
  { value: "routing", label: "路由判断" },
  { value: "authorization", label: "授权范围" },
  { value: "context_resolution", label: "上下文解析" },
  { value: "retrieval", label: "检索召回" },
  { value: "evidence_mapping", label: "证据治理与映射" },
  { value: "execution", label: "执行编排" },
  { value: "analysis", label: "分析生成" },
  { value: "slot_extraction", label: "业务槽位解析" },
  { value: "ingestion_ocr", label: "文档解析与 OCR" },
  { value: "performance", label: "性能与超时" },
  { value: "db", label: "业务数据查询" },
  { value: "other", label: "其他" },
] as const;

const statusOptions = [
  { value: "pending", label: "待复核" },
  { value: "promoted", label: "已进入候选" },
  { value: "rejected", label: "已驳回" },
  { value: "all", label: "全部状态" },
] as const;

const knownLabelOptions = [
  { value: "governed_route_terminal_failure", label: "受治理路由终态异常" },
  { value: "evidence_answer_conflict", label: "证据与回答冲突" },
  { value: "context_resolution", label: "上下文解析异常" },
  { value: "retrieval_no_hits", label: "检索无命中" },
  { value: "latency", label: "响应超时" },
] as const;

const reviewLabelOptions = computed(() => labelOptionsWithCurrent(reviewForm.value.label));
const captureLabelOptions = computed(() => labelOptionsWithCurrent(captureForm.value.label));

const categoryOptions = computed(() => [
  { value: "all", label: "全部分类" },
  ...rootCauseOptions.map((option) => ({
    value: option.value,
    label: `${option.label}（${records.value.filter((record) => caseCategory(record) === option.value).length}）`,
  })),
]);

const visibleRecords = computed(() => {
  return records.value.filter(
    (record) =>
      (statusFilter.value === "all" || record.status === statusFilter.value) &&
      (categoryFilter.value === "all" || caseCategory(record) === categoryFilter.value),
  );
});

const queueTotalPages = computed(() =>
  Math.max(1, Math.ceil(visibleRecords.value.length / CASE_PAGE_SIZE)),
);
const candidateTotalPages = computed(() =>
  Math.max(1, Math.ceil(candidates.value.length / CASE_PAGE_SIZE)),
);
const paginatedRecords = computed(() => {
  const start = (queuePage.value - 1) * CASE_PAGE_SIZE;
  return visibleRecords.value.slice(start, start + CASE_PAGE_SIZE);
});
const paginatedCandidates = computed(() => {
  const start = (candidatePage.value - 1) * CASE_PAGE_SIZE;
  return candidates.value.slice(start, start + CASE_PAGE_SIZE);
});

const selectedCase = computed(
  () =>
    records.value.find((record) => record.case_id === selectedCaseId.value) ??
    visibleRecords.value[0] ??
    null,
);

const pendingCount = computed(
  () => records.value.filter((record) => record.status === "pending").length,
);
const promotedCount = computed(
  () => records.value.filter((record) => record.status === "promoted").length,
);
const capturedRequestIds = computed(
  () =>
    new Set(
      records.value
        .map((record) => metadataString(record.metadata.source_request_id))
        .filter((value): value is string => Boolean(value)),
    ),
);
const canPromoteSelected = computed(() => {
  const record = selectedCase.value;
  return Boolean(record && record.status === "pending" && reviewForm.value.expectedAnswer.trim());
});

const metadataRows = computed(() => {
  const record = selectedCase.value;
  if (!record) {
    return [];
  }
  return Object.entries(record.metadata).map(([key, value]) => ({
    key,
    label: metadataLabel(key),
    value: displayMetadataValue(key, value),
  }));
});

const decisionText = computed(() => {
  if (reviewForm.value.disposition === "promote") {
    return "通过隔离门后进入 train 候选";
  }
  if (reviewForm.value.disposition === "hold") {
    return "暂缓，等待更多同类样本";
  }
  return "不进入训练集，仅保留审计记录";
});

const nextActionText = computed(() => {
  const record = selectedCase.value;
  if (!record) {
    return "选择一个 Bad Case 后进行复核。";
  }
  if (record.status === "promoted") {
    return "该样本已经提升，下一步应在离线评测中观察同类 Query 的回归结果。";
  }
  return "先确认根因与人工判断，再执行提升。线上路径不会读取问题样本队列。";
});

watch(
  selectedCase,
  (record, previous) => {
    if (!record) {
      return;
    }
    reviewForm.value.label = record.label;
    reviewForm.value.rootCause =
      metadataString(record.metadata.target_module) || inferRootCause(record);
    reviewForm.value.expectedAnswer = metadataString(record.metadata.expected_answer);
    reviewForm.value.note = metadataString(record.metadata.review_note);
    if (record.case_id !== previous?.case_id) promoteMessage.value = "";
  },
  { immediate: true },
);

watch([statusFilter, categoryFilter], () => {
  queuePage.value = 1;
  selectedCaseId.value = paginatedRecords.value[0]?.case_id ?? null;
});

watch(
  () => visibleRecords.value.length,
  () => {
    if (queuePage.value > queueTotalPages.value) {
      setQueuePage(queueTotalPages.value);
    }
  },
);

watch(
  () => candidates.value.length,
  () => {
    if (candidatePage.value > candidateTotalPages.value) {
      setCandidatePage(candidateTotalPages.value);
    }
  },
);

onMounted(() => {
  void loadPage();
});

async function loadPage(): Promise<void> {
  pageState.value = "loading";
  errorMessage.value = "";
  try {
    records.value = await getBadCases();
    selectedCaseId.value = visibleRecords.value[0]?.case_id ?? records.value[0]?.case_id ?? null;
    if (props.linkedId) {
      const index = records.value.findIndex(record => record.case_id === props.linkedId);
      if (index < 0) throw new Error("关联案例已不可用。");
      activeTab.value = "queue";
      statusFilter.value = "all";
      categoryFilter.value = "all";
      await nextTick();
      queuePage.value = Math.floor(index / CASE_PAGE_SIZE) + 1;
      selectedCaseId.value = props.linkedId;
    }
    pageState.value = "ready";
  } catch (error) {
    pageState.value =
      isConsoleApiError(error) && error.kind === "permission-denied"
        ? "permission-denied"
        : "error";
    errorMessage.value = error instanceof Error ? error.message : "加载 Bad Case 失败。";
  }
}

function selectCase(record: BadCaseRecord): void {
  selectedCaseId.value = record.case_id;
}

function setQueuePage(page: number): void {
  queuePage.value = Math.min(Math.max(page, 1), queueTotalPages.value);
  selectedCaseId.value = paginatedRecords.value[0]?.case_id ?? null;
}

function setCandidatePage(page: number): void {
  candidatePage.value = Math.min(Math.max(page, 1), candidateTotalPages.value);
}

async function promoteSelected(): Promise<void> {
  const record = selectedCase.value;
  if (!record || record.status !== "pending" || promoting.value) {
    return;
  }
  if (!reviewForm.value.expectedAnswer.trim()) {
    promoteMessage.value = "提升前必须先填写并保存正确结果。";
    return;
  }
  promoting.value = true;
  promoteMessage.value = "";
  try {
    await saveReview({ silent: true });
    const promoted = await promoteBadCase(record.case_id);
    upsertRecord(promoted);
    selectedCaseId.value = promoted.case_id;
    promoteMessage.value = "已通过后端隔离门并提升为训练候选。";
  } catch (error) {
    promoteMessage.value = error instanceof Error ? error.message : "提升失败。";
  } finally {
    promoting.value = false;
  }
}

async function rejectSelected(): Promise<void> {
  const record = selectedCase.value;
  if (!record || record.status !== "pending" || rejecting.value) {
    return;
  }
  rejecting.value = true;
  promoteMessage.value = "";
  try {
    await saveReview({ silent: true });
    const rejected = await rejectBadCase(record.case_id);
    upsertRecord(rejected);
    selectedCaseId.value = rejected.case_id;
    promoteMessage.value = "已驳回，不进入训练集。";
  } catch (error) {
    promoteMessage.value = error instanceof Error ? error.message : "驳回失败。";
  } finally {
    rejecting.value = false;
  }
}

async function saveReview(options: { silent?: boolean } = {}): Promise<BadCaseRecord | null> {
  const record = selectedCase.value;
  if (!record || record.status !== "pending" || savingReview.value) {
    return record;
  }
  savingReview.value = true;
  if (!options.silent) {
    promoteMessage.value = "";
  }
  try {
    const reviewed = await updateBadCaseReview(record.case_id, {
      label: reviewForm.value.label,
      target_module: reviewForm.value.rootCause,
      expected_answer: reviewForm.value.expectedAnswer,
      note: reviewForm.value.note,
    });
    upsertRecord(reviewed);
    selectedCaseId.value = reviewed.case_id;
    if (!options.silent) {
      promoteMessage.value = "人工标注已保存。";
    }
    return reviewed;
  } catch (error) {
    const message = error instanceof Error ? error.message : "保存人工标注失败。";
    if (!options.silent) {
      promoteMessage.value = message;
    }
    throw error;
  } finally {
    savingReview.value = false;
  }
}

function switchTab(tab: "queue" | "candidates"): void {
  activeTab.value = tab;
  if (tab === "queue") {
    setQueuePage(1);
  } else {
    setCandidatePage(1);
  }
  if (tab === "candidates" && !candidatesLoaded.value) {
    void loadCandidates();
  }
}

function openCaptureCandidate(candidate: BadCandidate): void {
  captureCandidate.value = candidate;
  captureError.value = "";
  captureForm.value = {
    label: defaultCandidateLabel(candidate),
    targetModule: defaultCandidateTargetModule(candidate),
    expectedAnswer: "",
    note: candidateReasonLabel(candidate.candidate_reason),
  };
}

function closeCaptureDialog(): void {
  if (capturingCandidate.value) {
    return;
  }
  captureCandidate.value = null;
  captureError.value = "";
}

async function submitCandidateCapture(): Promise<void> {
  const candidate = captureCandidate.value;
  if (!candidate || capturingCandidate.value || isCandidateCaptured(candidate)) {
    return;
  }
  capturingCandidate.value = true;
  captureError.value = "";
  try {
    const captured = await captureBadCandidate(candidate.request_id, {
      label: captureForm.value.label,
      target_module: captureForm.value.targetModule,
      expected_answer: captureForm.value.expectedAnswer,
      note: captureForm.value.note,
    });
    upsertRecord(captured);
    selectedCaseId.value = captured.case_id;
    activeTab.value = "queue";
    queuePage.value = 1;
    pageState.value = "ready";
    promoteMessage.value = "已收入问题样本队列，补充正确结果后可继续提升或驳回。";
    captureCandidate.value = null;
  } catch (error) {
    captureError.value = error instanceof Error ? error.message : "收入队列失败。";
  } finally {
    capturingCandidate.value = false;
  }
}

function isCandidateCaptured(candidate: BadCandidate): boolean {
  return capturedRequestIds.value.has(candidate.request_id);
}

function candidateTitle(candidate: BadCandidate): string {
  return candidate.standalone_query || candidate.answer_preview || candidate.request_id;
}

function defaultCandidateLabel(candidate: BadCandidate): string {
  if (candidate.candidate_reason === "evidence_answer_conflict") return "evidence_answer_conflict";
  if (candidate.candidate_reason === "refused") return "context_resolution";
  if (candidate.candidate_reason === "no_hits") return "retrieval_no_hits";
  return "latency";
}

function defaultCandidateTargetModule(candidate: BadCandidate): string {
  if (candidate.candidate_reason === "evidence_answer_conflict") return "evidence_mapping";
  if (candidate.candidate_reason === "no_hits") return "retrieval";
  if (candidate.candidate_reason === "slow") return "performance";
  if (candidate.route === "db") return "db";
  return "context_resolution";
}

async function loadCandidates(): Promise<void> {
  candidatesLoaded.value = true;
  candidatesState.value = "loading";
  try {
    candidates.value = await getBadCandidates();
    candidatePage.value = 1;
    candidatesState.value = candidates.value.length ? "ready" : "empty";
  } catch (error) {
    candidatesState.value =
      isConsoleApiError(error) && error.kind === "permission-denied"
        ? "permission-denied"
        : "error";
  }
}

function candidateReasonLabel(reason: string): string {
  if (reason === "governed_route_terminal_failure") return "受治理路由终态异常";
  if (reason === "refused") return "回答拒绝或需要澄清";
  if (reason === "no_hits") return "无检索命中";
  if (reason === "evidence_answer_conflict") return "证据与回答冲突";
  return "响应超过 5 秒";
}

function statusTone(status: BadCaseStatus): "success" | "warning" | "danger" {
  if (status === "promoted") return "success";
  if (status === "rejected") return "danger";
  return "warning";
}

function statusLabel(status: BadCaseStatus): string {
  return statusOptions.find((option) => option.value === status)?.label ?? status;
}

function rootCauseLabel(value: string): string {
  return rootCauseOptions.find((option) => option.value === value)?.label ?? value;
}

function labelOptionsWithCurrent(current: string): Array<{ value: string; label: string }> {
  const options: Array<{ value: string; label: string }> = knownLabelOptions.map((option) => ({
    ...option,
  }));
  if (current && !options.some((option) => option.value === current)) {
    options.push({ value: current, label: "现有问题类型" });
  }
  return options;
}

function formatTime(value: string | null): string {
  return formatDateTime24(value);
}

function stringifyJson(value: JsonValue): string {
  if (typeof value === "string") {
    return value;
  }
  return JSON.stringify(value);
}

function metadataString(value: JsonValue | undefined): string {
  return typeof value === "string" ? value : "";
}

function metadataLabel(key: string): string {
  const labels: Record<string, string> = {
    source_request_id: "来源请求 ID",
    candidate_reason: "候选原因",
    target_module: "目标模块",
    terminal_stage: "终止阶段",
    disposition: "处理结论",
    authorization_outcome: "授权结果",
    route: "路由",
    query_type: "查询类型",
    kb_id: "知识库 ID",
    db_query_id: "业务查询 ID",
    latency_ms: "耗时（毫秒）",
    retrieval_invoked: "是否发生检索",
    execution_invoked: "是否进入执行",
    table_fact_hits: "表事实命中",
    vector_hits: "向量命中",
    rerank_hits: "重排命中",
    reason_codes: "原因代码",
    expected_answer: "正确结果",
    review_note: "复核备注",
  };
  return labels[key] ?? key;
}

function displayMetadataValue(key: string, value: JsonValue): string {
  if (typeof value !== "string") return stringifyJson(value);
  if (key === "target_module") return rootCauseLabel(value);
  if (key === "candidate_reason") {
    return candidateReasonLabel(value);
  }
  const mapped: Record<string, string> = {
    proceed: "继续执行",
    clarify: "需要澄清",
    reject: "拒绝执行",
    full: "完整授权",
    partial: "受限授权",
    denied: "拒绝授权",
    unavailable: "授权不可用",
    routing: "路由阶段",
    authorization: "授权阶段",
    execution: "执行阶段",
    evidence: "证据阶段",
    analysis: "分析阶段",
    delivery: "交付阶段",
  };
  return mapped[value] ?? value;
}

function caseCategory(record: BadCaseRecord): string {
  const explicit = metadataString(record.metadata.target_module);
  if (explicit) return explicit;
  const terminalStage = metadataString(record.metadata.terminal_stage);
  if (
    terminalStage === "routing" ||
    terminalStage === "authorization" ||
    terminalStage === "execution"
  ) {
    return terminalStage;
  }
  return inferRootCause(record);
}

function upsertRecord(record: BadCaseRecord): void {
  const index = records.value.findIndex((item) => item.case_id === record.case_id);
  if (index === -1) {
    records.value = [record, ...records.value];
    return;
  }
  records.value = records.value.map((item) => (item.case_id === record.case_id ? record : item));
}

function inferRootCause(record: BadCaseRecord): string {
  const reason = `${record.label} ${String(record.metadata.top_reason ?? "")} ${String(record.metadata.target_module ?? "")}`;
  if (reason.includes("context")) {
    return "context_resolution";
  }
  if (reason.includes("routing") || reason.includes("route")) {
    return "routing";
  }
  if (reason.includes("authorization") || reason.includes("scope")) {
    return "authorization";
  }
  if (reason.includes("execution")) {
    return "execution";
  }
  if (reason.includes("company") || reason.includes("evidence")) {
    return "evidence_mapping";
  }
  if (reason.includes("ocr")) {
    return "ingestion_ocr";
  }
  if (reason.includes("slot")) {
    return "slot_extraction";
  }
  return "other";
}
</script>

<template>
  <div class="bad-cases-page">
    <ConsolePageHeader
      crumb="工作台"
      title="问题样本处理工作台"
      subtitle="面向离线飞轮的人审队列：聚焦当前问题、根因判断和进入训练集前的下一步动作。"
    >
      <template #actions>
        <StatusBadge tone="info">离线飞轮</StatusBadge>
        <ConsoleRefreshButton :loading="pageState === 'loading'" @refresh="loadPage" />
      </template>
    </ConsolePageHeader>

    <section v-if="pageState === 'loading'" class="state-panel">加载问题样本队列...</section>
    <section v-else-if="pageState === 'permission-denied'" class="state-panel">
      登录会话已失效，请重新登录。
    </section>
    <section v-else-if="pageState === 'error'" class="state-panel error">
      <strong>问题样本接口不可用</strong>
      <span>{{ errorMessage }}</span>
      <ConsoleRefreshButton label="重试" @refresh="loadPage" />
    </section>
    <section v-else-if="pageState === 'empty'" class="state-panel">暂无待处理问题样本。</section>

    <template v-else>
      <section class="case-hero">
        <article>
          <span>待人工复核</span>
          <strong>{{ pendingCount }}</strong>
          <small>等待人工确认根因与正确结果</small>
        </article>
        <article>
          <span>已进入候选</span>
          <strong>{{ promotedCount }}</strong>
          <small>已通过隔离门，等待离线评测</small>
        </article>
        <article class="wide">
          <span>当前处理建议</span>
          <strong>{{ decisionText }}</strong>
          <small>{{ nextActionText }}</small>
        </article>
      </section>

      <div class="workbench">
        <section class="panel queue-panel">
          <div class="tab-switch" role="tablist" aria-label="问题样本视图切换">
            <button
              type="button"
              :class="{ active: activeTab === 'queue' }"
              :aria-pressed="activeTab === 'queue'"
              @click="switchTab('queue')"
            >
              队列
            </button>
            <button
              type="button"
              :class="{ active: activeTab === 'candidates' }"
              :aria-pressed="activeTab === 'candidates'"
              @click="switchTab('candidates')"
            >
              候选
            </button>
          </div>

          <div v-if="activeTab === 'queue'" class="queue-tab-panel">
            <div class="panel-title queue-panel-title">
              <div class="queue-heading">
                <h3>问题队列</h3>
                <p>{{ visibleRecords.length }} 条记录</p>
              </div>
              <div class="queue-filters">
                <AppSelect
                  v-model="categoryFilter"
                  :options="categoryOptions"
                  size="small"
                  aria-label="问题分类筛选"
                />
                <AppSelect
                  v-model="statusFilter"
                  :options="statusOptions"
                  size="small"
                  aria-label="问题状态筛选"
                />
              </div>
            </div>

            <div class="case-list">
              <button
                v-for="record in paginatedRecords"
                :key="record.case_id"
                type="button"
                class="case-row"
                :class="{ active: selectedCase?.case_id === record.case_id }"
                :aria-pressed="selectedCase?.case_id === record.case_id"
                @click="selectCase(record)"
              >
                <span class="case-status-dot" :class="record.status" />
                <div>
                  <strong>{{ record.metadata.query_missing_from_log === true ? "原始问题未记录" : record.query }}</strong>
                  <small>{{ rootCauseLabel(caseCategory(record)) }} ·
                    {{ formatTime(record.created_at) }}</small>
                </div>
                <StatusBadge :tone="statusTone(record.status)">
                  {{
                    statusLabel(record.status)
                  }}
                </StatusBadge>
              </button>
              <div v-if="!visibleRecords.length" class="empty-inline">当前筛选下没有记录。</div>
            </div>
            <nav v-if="visibleRecords.length" class="list-pagination" aria-label="问题队列分页">
              <button
                type="button"
                class="ghost compact"
                :disabled="queuePage === 1"
                @click="setQueuePage(queuePage - 1)"
              >
                上一页
              </button>
              <span>第 {{ queuePage }} / {{ queueTotalPages }} 页</span>
              <button
                type="button"
                class="ghost compact"
                :disabled="queuePage === queueTotalPages"
                @click="setQueuePage(queuePage + 1)"
              >
                下一页
              </button>
            </nav>
          </div>

          <div v-else class="queue-tab-panel">
            <div class="panel-title">
              <div>
                <h3>候选（自动筛选）</h3>
                <p>{{ candidates.length }} 条候选，尚未进入队列</p>
              </div>
            </div>

            <div class="case-list">
              <div v-if="candidatesState === 'loading'" class="empty-inline">加载候选中...</div>
              <div v-else-if="candidatesState === 'error'" class="empty-inline">
                候选接口不可用。
              </div>
              <template v-else>
                <article
                  v-for="item in paginatedCandidates"
                  :key="item.request_id"
                  class="case-row"
                >
                  <span class="case-status-dot" />
                  <div>
                    <strong>{{ candidateTitle(item) }}</strong>
                    <small>{{ candidateReasonLabel(item.candidate_reason) }} ·
                      {{ formatTime(item.ts) }}</small>
                  </div>
                  <div class="candidate-actions">
                    <StatusBadge tone="warning">
                      {{
                        candidateReasonLabel(item.candidate_reason)
                      }}
                    </StatusBadge>
                    <button
                      type="button"
                      class="ghost compact"
                      :disabled="isCandidateCaptured(item)"
                      @click="openCaptureCandidate(item)"
                    >
                      {{ isCandidateCaptured(item) ? "已收入" : "收入队列" }}
                    </button>
                  </div>
                </article>
                <div v-if="!candidates.length" class="empty-inline">当前没有自动筛选出的候选。</div>
              </template>
            </div>
            <nav
              v-if="candidatesState === 'ready' && candidates.length"
              class="list-pagination"
              aria-label="自动候选分页"
            >
              <button
                type="button"
                class="ghost compact"
                :disabled="candidatePage === 1"
                @click="setCandidatePage(candidatePage - 1)"
              >
                上一页
              </button>
              <span>第 {{ candidatePage }} / {{ candidateTotalPages }} 页</span>
              <button
                type="button"
                class="ghost compact"
                :disabled="candidatePage === candidateTotalPages"
                @click="setCandidatePage(candidatePage + 1)"
              >
                下一页
              </button>
            </nav>
          </div>
        </section>

        <div class="case-detail">
          <section class="panel current-case">
            <template v-if="selectedCase">
              <div class="case-head">
                <div>
                  <StatusBadge :tone="statusTone(selectedCase.status)">
                    {{
                      statusLabel(selectedCase.status)
                    }}
                  </StatusBadge>
                  <h2>{{ selectedCase.metadata.query_missing_from_log === true ? "原始问题未记录" : selectedCase.query }}</h2>
                  <p :title="selectedCase.case_id">样本 ID：{{ selectedCase.case_id }}</p>
                  <p v-if="selectedCase.metadata.message_feedback">员工反馈状态与纠错说明见下方“根因与证据字段”；撤销反馈不撤销已完成的人工审核。</p>
                </div>
                <dl>
                  <div>
                    <dt>创建时间</dt>
                    <dd>{{ formatTime(selectedCase.created_at) }}</dd>
                  </div>
                  <div>
                    <dt>数据结构版本</dt>
                    <dd>v{{ selectedCase.schema_version }}</dd>
                  </div>
                  <div>
                    <dt>提升时间</dt>
                    <dd>{{ formatTime(selectedCase.promoted_at) }}</dd>
                  </div>
                </dl>
              </div>

              <div class="review-grid">
                <label>
                  问题类型
                  <AppSelect
                    v-model="reviewForm.label"
                    :options="reviewLabelOptions"
                    aria-label="问题类型"
                  />
                </label>
                <label>
                  处理方式
                  <AppSelect
                    v-model="reviewForm.disposition"
                    :options="[
                      { value: 'promote', label: '通过隔离门后提升' },
                      { value: 'hold', label: '暂缓，等待更多同类样本' },
                      { value: 'reject', label: '不进入训练集' },
                    ]"
                    aria-label="处理方式"
                  />
                </label>
                <label>
                  根因分类
                  <AppSelect
                    v-model="reviewForm.rootCause"
                    :options="rootCauseOptions"
                    aria-label="根因分类"
                  />
                </label>
                <label class="span-2">
                  正确结果
                  <textarea
                    v-model="reviewForm.expectedAnswer"
                    rows="4"
                    placeholder="写下希望系统给出的正确回答或关键判定。提升前必须填写。"
                  />
                </label>
                <label class="span-2">
                  复核备注
                  <textarea
                    v-model="reviewForm.note"
                    rows="4"
                    placeholder="记录人工判断、复现方式、期望修复路径"
                  />
                </label>
              </div>

              <div class="action-strip">
                <div>
                  <strong>下一步动作</strong>
                  <span>{{ nextActionText }}</span>
                </div>
                <div class="action-buttons">
                  <button
                    type="button"
                    class="ghost"
                    :disabled="
                      selectedCase.status !== 'pending' || savingReview || rejecting || promoting
                    "
                    @click="saveReview()"
                  >
                    {{ savingReview ? "保存中..." : "保存标注" }}
                  </button>
                  <button
                    type="button"
                    class="ghost"
                    :disabled="
                      selectedCase.status !== 'pending' || savingReview || rejecting || promoting
                    "
                    @click="rejectSelected"
                  >
                    {{ rejecting ? "驳回中..." : "驳回" }}
                  </button>
                  <button
                    type="button"
                    class="primary"
                    :disabled="!canPromoteSelected || savingReview || promoting || rejecting"
                    @click="promoteSelected"
                  >
                    {{ promoting ? "提升中..." : "通过隔离门并提升" }}
                  </button>
                </div>
              </div>
              <p v-if="promoteMessage" class="promote-message">{{ promoteMessage }}</p>
            </template>
          </section>

          <details class="panel diagnosis-panel">
            <summary>根因与证据字段</summary>
            <div class="panel-title">
              <div>
                <h3>根因与证据字段</h3>
                <p>来自后端问题样本记录的真实元数据</p>
              </div>
            </div>

            <template v-if="selectedCase">
              <div class="diagnosis-card">
                <span>当前判断</span>
                <strong>{{ rootCauseLabel(reviewForm.rootCause) }}</strong>
                <p>这里只记录人审意见，线上查询路径不会读取问题样本队列。</p>
              </div>

              <dl class="metadata">
                <div v-for="row in metadataRows" :key="row.key">
                  <dt :title="row.key">{{ row.label }}</dt>
                  <dd>{{ row.value }}</dd>
                </div>
              </dl>

              <div class="backend-gap">
                <strong>后续治理字段</strong>
                <p>
                  训练集分区、样本权重、多轮迁移和指标汇总仍由后端契约提供；当前页面不会在前端伪造这些数据。
                </p>
              </div>
            </template>
          </details>
        </div>
      </div>

      <div v-if="captureCandidate" class="capture-backdrop" role="dialog" aria-modal="true">
        <section class="capture-modal">
          <div class="panel-title">
            <div>
              <h3>收入问题样本队列</h3>
              <p>{{ candidateTitle(captureCandidate) }}</p>
            </div>
            <button type="button" class="ghost compact" @click="closeCaptureDialog">关闭</button>
          </div>

          <div class="capture-grid">
            <label>
              问题类型
              <AppSelect
                v-model="captureForm.label"
                :options="captureLabelOptions"
                aria-label="问题类型"
              />
            </label>
            <label>
              目标模块
              <AppSelect
                v-model="captureForm.targetModule"
                :options="rootCauseOptions"
                aria-label="目标模块"
              />
            </label>
            <label class="span-2">
              正确结果
              <textarea
                v-model="captureForm.expectedAnswer"
                rows="4"
                placeholder="可先留空，进入队列后在提升前补齐。"
              />
            </label>
            <label class="span-2">
              备注
              <textarea v-model="captureForm.note" rows="3" />
            </label>
          </div>

          <p v-if="captureError" class="form-error">{{ captureError }}</p>
          <div class="modal-actions">
            <button type="button" class="ghost" @click="closeCaptureDialog">取消</button>
            <button
              type="button"
              class="primary"
              :disabled="
                capturingCandidate || !captureForm.label.trim() || !captureForm.targetModule.trim()
              "
              @click="submitCandidateCapture"
            >
              {{ capturingCandidate ? "收入中..." : "收入队列" }}
            </button>
          </div>
        </section>
      </div>
    </template>
  </div>
</template>

<style scoped>
.bad-cases-page { container-type: inline-size; min-width: 0; }
.case-detail { display: grid; gap: var(--console-section-gap); min-width: 0; }
.diagnosis-panel > summary { cursor: pointer; font-weight: var(--weight-semibold); }
.diagnosis-panel[open] > summary { margin-bottom: 18px; }
button:focus-visible, summary:focus-visible { outline: 2px solid var(--console-primary); outline-offset: 2px; }
.state-panel {
  display: grid;
  gap: 10px;
  place-items: center;
  min-height: 360px;
  padding: 28px;
  color: var(--console-text-secondary);
  background: var(--console-card-bg);
  border: var(--border-width) solid var(--console-border);
  border-radius: var(--console-card-radius);
}

.state-panel.error {
  color: var(--console-danger);
}

.case-hero {
  display: grid;
  grid-template-columns: minmax(150px, 180px) minmax(150px, 180px) minmax(0, 1fr);
  gap: var(--console-section-gap);
  margin-bottom: var(--console-section-gap);
}

.case-hero article,
.panel {
  background: var(--console-card-bg);
  border: var(--border-width) solid var(--console-border);
  border-radius: var(--console-card-radius);
  box-shadow: var(--console-card-shadow-soft);
}

.case-hero article {
  position: relative;
  min-height: 0;
  padding: 17px 18px;
  overflow: hidden;
  transition:
    transform 0.2s ease,
    border-color 0.2s ease,
    box-shadow 0.2s ease,
    background 0.2s ease;
}

.case-hero article::before {
  content: "";
  position: absolute;
  inset: 0;
  background: var(--c-surface-soft);
  opacity: 0;
  pointer-events: none;
  transition: opacity 0.2s ease;
}

.case-hero article:hover {

  border-color: rgba(var(--c-brand-rgb), 0.42);
  background: var(--c-surface-soft);
  box-shadow: 0 16px 34px rgba(31, 31, 26, 0.12);
}

.case-hero article:hover::before {
  opacity: 1;
}

.case-hero article:hover strong {
  color: var(--console-primary-ink);
}

.case-hero span,
.case-hero small {
  color: var(--console-text-secondary);
  font-size: var(--text-label);
}

.case-hero strong {
  display: block;
  margin: 7px 0 4px;
  color: var(--console-text-primary);
  font-size: 28px;
  line-height: 1.1;
}

.case-hero .wide strong {
  font-size: 20px;
}

.case-hero small {
  line-height: 1.45;
}

.workbench {
  display: grid;
  grid-template-columns: 300px minmax(0, 1fr);
  gap: var(--console-section-gap);
  align-items: stretch;
}

.panel {
  min-width: 0;
  padding: 17px 18px;
}

.queue-panel {
  display: flex;
  flex-direction: column;
  overflow: hidden;
}

.queue-tab-panel {
  display: flex;
  flex: 1;
  min-height: 0;
  flex-direction: column;
}

.current-case,
.diagnosis-panel {
  overflow-wrap: anywhere;
}

.panel-title {
  display: flex;
  align-items: center;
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
  margin: 3px 0 0;
  color: var(--console-text-muted);
  font-size: var(--text-label);
}

.queue-filters {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 8px;
  width: 100%;
  min-width: 0;
}

.queue-panel-title {
  display: grid;
  align-items: stretch;
  gap: 10px;
}

.queue-heading {
  display: flex;
  align-items: baseline;
  justify-content: space-between;
  gap: 12px;
  min-width: 0;
}

.queue-heading h3 {
  flex: none;
  white-space: nowrap;
}

.queue-heading p {
  flex: none;
  margin: 0;
}

select {
  width: 100%;
  color: var(--console-text-primary);
  background: var(--c-surface);
  border: var(--border-width) solid var(--console-border-strong);
  border-radius: 9px;
}

input,
textarea {
  width: 100%;
}

select {
  height: 36px;
  padding: 0 10px;
}

input {
  height: 36px;
}

textarea {
  resize: vertical;
}

label {
  display: grid;
  gap: 7px;
  color: var(--console-text-secondary);
  font-size: var(--text-label);
}

.case-list {
  display: grid;
  gap: 10px;
  align-content: start;
  min-height: 0;
  padding-right: 2px;
}

.list-pagination {
  display: flex;
  flex: none;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  margin-top: auto;
  padding-top: 12px;
  border-top: var(--border-width) solid var(--console-border);
}

.list-pagination span {
  color: var(--console-text-secondary);
  font-size: var(--text-caption);
  white-space: nowrap;
}

.case-row {
  display: grid;
  grid-template-columns: auto minmax(0, 1fr);
  gap: 10px;
  align-items: start;
  width: 100%;
  padding: 13px;
  text-align: left;
  background: var(--c-surface);
  border: var(--border-width) solid var(--console-border);
  border-radius: 11px;
  transition:
    transform 0.2s ease,
    border-color 0.2s ease,
    background 0.2s ease,
    box-shadow 0.2s ease;
}

.case-row:hover {

  border-color: rgba(var(--c-brand-rgb), 0.38);
  background: var(--c-surface-soft);
  box-shadow: 0 12px 26px rgba(31, 31, 26, 0.1);
}

.case-row.active {
  background: var(--console-primary-soft);
  border-color: rgba(var(--c-brand-rgb), 0.48);
}

.case-status-dot {
  width: 8px;
  height: 8px;
  margin-top: 6px;
  border-radius: 999px;
  background: var(--console-warning);
}

.case-status-dot.promoted {
  background: var(--console-success);
}

.case-row strong {
  display: block;
  color: var(--console-text-primary);
  font-size: var(--text-body);
  line-height: 1.45;
}

.case-row small {
  display: block;
  margin-top: 5px;
  color: var(--console-text-muted);
  font-size: var(--text-caption);
}

.case-row > .badge, .case-row > .candidate-actions { grid-column: 2; justify-self: start; }
.case-row strong, .case-row small { overflow-wrap: anywhere; }
.case-row strong { display: -webkit-box; -webkit-box-orient: vertical; -webkit-line-clamp: 2; overflow: hidden; }
.candidate-actions {
  display: grid;
  justify-items: end;
  gap: 8px;
}

.case-head {
  display: grid;
  grid-template-columns: 1fr;
  gap: 18px;
  padding-bottom: 18px;
  border-bottom: var(--border-width) solid var(--console-border);
}

.case-head h2 {
  margin: 12px 0 8px;
  font-size: 22px;
  line-height: 1.45;
}

.case-head > div { min-width: 0; }

.case-head p {
  margin: 0;
  overflow: hidden;
  color: var(--console-text-muted);
  font-family: var(--font-mono);
  font-size: var(--text-caption);
  text-overflow: ellipsis;
  white-space: nowrap;
}

.case-head dl { grid-template-columns: repeat(3, minmax(0, 1fr)); }
.case-head dl,
.metadata {
  display: grid;
  gap: 8px;
  margin: 0;
}

.case-head dl div {
  display: grid;
  gap: 3px;
  padding: 8px 10px;
  background: var(--c-surface-2);
  border: var(--border-width) solid var(--console-border);
  border-radius: 10px;
}

dt {
  color: var(--console-text-muted);
  font-size: var(--text-caption);
}

dd {
  min-width: 0;
  margin: 0;
  overflow-wrap: anywhere;
  color: var(--console-text-primary);
  font-size: var(--text-label);
}

.review-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 14px;
  margin-top: 18px;
}

.span-2 {
  grid-column: 1 / -1;
}

.action-strip {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: 18px;
  margin-top: 16px;
  padding: 14px;
  background: var(--c-brand-soft);
  border: var(--border-width) solid var(--c-border);
  border-radius: 12px;
}

.action-strip > :first-child {
  flex: 1 1 220px;
  min-width: 0;
}

.action-strip strong,
.action-strip span {
  display: block;
}

.action-strip strong {
  font-size: var(--text-body);
}

.action-strip span {
  margin-top: 4px;
  color: var(--console-text-secondary);
  font-size: var(--text-label);
  line-height: 1.45;
}

.action-buttons {
  display: flex;
  flex: 0 1 auto;
  flex-wrap: wrap;
  justify-content: flex-end;
  max-width: 100%;
  gap: 10px;
}

.tab-switch {
  display: flex;
  gap: 6px;
  margin-bottom: 14px;
}

.tab-switch button {
  height: 30px;
  padding: 0 12px;
  color: var(--console-text-secondary);
  background: var(--c-surface);
  border: var(--border-width) solid var(--console-border);
  border-radius: 8px;
  font-size: var(--text-caption);
  font-weight: var(--weight-semibold);
}

.tab-switch button.active {
  color: var(--console-primary-ink);
  background: var(--console-primary-soft);
  border-color: rgba(var(--c-brand-rgb), 0.48);
}

.primary,
.ghost {
  height: 36px;
  padding: 0 15px;
  border-radius: 9px;
  font-size: var(--text-label);
}

.primary {
  flex: none;
  color: var(--c-on-brand);
  background: var(--console-primary);
  border: 0;
}

.primary:disabled {
  cursor: not-allowed;
  opacity: 0.62;
}

.ghost {
  color: var(--console-text-secondary);
  background: var(--c-surface);
  border: var(--border-width) solid var(--console-border-strong);
}

.ghost.compact {
  height: 30px;
  padding: 0 11px;
  font-size: var(--text-caption);
}

.ghost:disabled {
  cursor: not-allowed;
  opacity: 0.58;
}

.capture-backdrop {
  position: fixed;
  inset: 0;
  z-index: 40;
  display: grid;
  place-items: center;
  padding: 24px;
  background: rgba(26, 29, 27, 0.32);
}

.capture-modal {
  width: min(680px, calc(100vw - 48px));
  max-height: calc(100vh - 64px);
  overflow: auto;
  padding: 20px;
  background: var(--console-card-bg);
  border: var(--border-width) solid var(--console-border);
  border-radius: var(--console-card-radius);
  box-shadow: 0 24px 60px rgba(31, 31, 26, 0.22);
}

.capture-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 14px;
}

.modal-actions {
  display: flex;
  justify-content: flex-end;
  gap: 10px;
  margin-top: 16px;
}

.form-error {
  margin: 12px 0 0;
  color: var(--console-danger);
  font-size: var(--text-label);
}

.promote-message {
  margin: 10px 0 0;
  color: var(--console-text-secondary);
  font-size: var(--text-label);
  line-height: 1.5;
}

.diagnosis-panel { min-width: 0; }

.diagnosis-card,
.backend-gap {
  padding: 14px;
  border-radius: 12px;
}

.diagnosis-card {
  margin-bottom: 14px;
  background: var(--c-brand-soft);
  border: var(--border-width) solid var(--c-border);
}

.diagnosis-card span {
  color: var(--console-text-secondary);
  font-size: var(--text-label);
}

.diagnosis-card strong {
  display: block;
  margin-top: 5px;
  font-size: var(--text-section);
}

.diagnosis-card p,
.backend-gap p {
  margin: 8px 0 0;
  color: var(--console-text-secondary);
  font-size: var(--text-label);
  line-height: 1.55;
}

.metadata div {
  display: grid;
  grid-template-columns: 112px minmax(0, 1fr);
  gap: 10px;
  padding: 10px 0;
  border-bottom: var(--border-width) solid var(--console-border);
}

.backend-gap {
  margin-top: 14px;
  background: var(--c-warning-soft);
  border: 1px dashed var(--c-warning);
}

.backend-gap strong {
  font-size: var(--text-body);
}

.empty-inline {
  display: grid;
  place-items: center;
  min-height: 140px;
  color: var(--console-text-muted);
  border: 1px dashed var(--console-border-strong);
  border-radius: 10px;
  font-size: var(--text-label);
}

@container (max-width: 900px) {
  .workbench { grid-template-columns: 260px minmax(0, 1fr); }
  .case-hero { grid-template-columns: repeat(2, minmax(0, 1fr)); }
  .case-hero .wide { grid-column: 1 / -1; }
  .case-head dl { grid-template-columns: 1fr; }
}
@container (max-width: 680px) {
  .workbench, .review-grid, .capture-grid { grid-template-columns: 1fr; }
  .case-list { max-height: 360px; overflow-y: auto; }
  .action-buttons { justify-content: flex-start; }
}
</style>
