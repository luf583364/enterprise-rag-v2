<script setup lang="ts">
import { computed, onMounted, ref, watch } from "vue";
import type { BadCaseRecord, BadCaseStatus, JsonValue } from "@/types/observability";

import { getBadCandidates, getBadCases, isConsoleApiError, promoteBadCase, rejectBadCase } from "@/modules/console/api";
import type { BadCandidate, PageState } from "@/modules/console/api/types";
import ConsolePageHeader from "@/modules/console/components/ConsolePageHeader.vue";
import StatusBadge from "@/modules/console/components/StatusBadge.vue";

const records = ref<BadCaseRecord[]>([]);
const pageState = ref<PageState>("loading");
const errorMessage = ref("");
const selectedCaseId = ref<string | null>(null);
const statusFilter = ref<BadCaseStatus | "all">("pending");
const promoting = ref(false);
const promoteMessage = ref("");
const rejecting = ref(false);

// P2-2: "候选" tab — auto-screened candidates, read-only, separate from the
// human-curated queue above (capturing a candidate into the queue is a
// manual/offline action, out of scope for this endpoint).
const activeTab = ref<"queue" | "candidates">("queue");
const candidates = ref<BadCandidate[]>([]);
const candidatesState = ref<PageState>("loading");
const candidatesLoaded = ref(false);

const reviewForm = ref({
  label: "",
  disposition: "promote",
  rootCause: "context_resolution",
  note: "",
});

const visibleRecords = computed(() => {
  if (statusFilter.value === "all") {
    return records.value;
  }
  return records.value.filter((record) => record.status === statusFilter.value);
});

const selectedCase = computed(
  () => records.value.find((record) => record.case_id === selectedCaseId.value) ?? visibleRecords.value[0] ?? null,
);

const pendingCount = computed(() => records.value.filter((record) => record.status === "pending").length);
const promotedCount = computed(() => records.value.filter((record) => record.status === "promoted").length);

const metadataRows = computed(() => {
  const record = selectedCase.value;
  if (!record) {
    return [];
  }
  return Object.entries(record.metadata).map(([key, value]) => ({
    key,
    value: stringifyJson(value),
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
  return "先确认根因与人工判断，再执行 promote。线上路径不会读取 Bad Case 队列。";
});

watch(
  selectedCase,
  (record) => {
    if (!record) {
      return;
    }
    reviewForm.value.label = record.label;
    reviewForm.value.rootCause = inferRootCause(record);
    promoteMessage.value = "";
  },
  { immediate: true },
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
    pageState.value = records.value.length ? "ready" : "empty";
  } catch (error) {
    pageState.value = isConsoleApiError(error) && error.kind === "permission-denied" ? "permission-denied" : "error";
    errorMessage.value = error instanceof Error ? error.message : "加载 Bad Case 失败。";
  }
}

function selectCase(record: BadCaseRecord): void {
  selectedCaseId.value = record.case_id;
}

async function promoteSelected(): Promise<void> {
  const record = selectedCase.value;
  if (!record || record.status !== "pending" || promoting.value) {
    return;
  }
  promoting.value = true;
  promoteMessage.value = "";
  try {
    const promoted = await promoteBadCase(record.case_id);
    records.value = records.value.map((item) => (item.case_id === promoted.case_id ? promoted : item));
    selectedCaseId.value = promoted.case_id;
    promoteMessage.value = "已通过后端隔离门并提升为 train 候选。";
  } catch (error) {
    promoteMessage.value = error instanceof Error ? error.message : "promote 失败。";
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
    const rejected = await rejectBadCase(record.case_id);
    records.value = records.value.map((item) => (item.case_id === rejected.case_id ? rejected : item));
    selectedCaseId.value = rejected.case_id;
    promoteMessage.value = "已标记为 rejected，不进入训练集。";
  } catch (error) {
    promoteMessage.value = error instanceof Error ? error.message : "reject 失败。";
  } finally {
    rejecting.value = false;
  }
}

function switchTab(tab: "queue" | "candidates"): void {
  activeTab.value = tab;
  if (tab === "candidates" && !candidatesLoaded.value) {
    void loadCandidates();
  }
}

async function loadCandidates(): Promise<void> {
  candidatesLoaded.value = true;
  candidatesState.value = "loading";
  try {
    candidates.value = await getBadCandidates();
    candidatesState.value = candidates.value.length ? "ready" : "empty";
  } catch (error) {
    candidatesState.value =
      isConsoleApiError(error) && error.kind === "permission-denied" ? "permission-denied" : "error";
  }
}

function candidateReasonLabel(reason: BadCandidate["candidate_reason"]): string {
  if (reason === "refused") return "refused / clarify";
  if (reason === "no_hits") return "无检索命中";
  return "响应延迟 > 5s";
}

function statusTone(status: BadCaseStatus): "success" | "warning" {
  return status === "promoted" ? "success" : "warning";
}

function formatTime(value: string | null): string {
  return value ? value.slice(0, 19).replace("T", " ") : "-";
}

function stringifyJson(value: JsonValue): string {
  if (typeof value === "string") {
    return value;
  }
  return JSON.stringify(value);
}

function inferRootCause(record: BadCaseRecord): string {
  const reason = `${record.label} ${String(record.metadata.top_reason ?? "")}`;
  if (reason.includes("context")) {
    return "context_resolution";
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
  <div>
    <ConsolePageHeader
      crumb="工作台"
      title="Bad Case 处理工作台"
      subtitle="面向离线飞轮的人审队列：聚焦当前问题、根因判断和进入训练集前的下一步动作。"
    >
      <template #actions>
        <StatusBadge tone="info">Track A</StatusBadge>
        <button type="button" class="ghost" @click="loadPage">刷新</button>
      </template>
    </ConsolePageHeader>

    <section v-if="pageState === 'loading'" class="state-panel">加载 Bad Case 队列...</section>
    <section v-else-if="pageState === 'permission-denied'" class="state-panel">
      API key 已失效，请重新输入。
    </section>
    <section v-else-if="pageState === 'error'" class="state-panel error">
      <strong>Bad Case 接口不可用</strong>
      <span>{{ errorMessage }}</span>
      <button type="button" class="ghost" @click="loadPage">重试</button>
    </section>
    <section v-else-if="pageState === 'empty'" class="state-panel">
      暂无待处理 Bad Case。
    </section>

    <template v-else>
      <section class="case-hero">
        <article>
          <span>待人工复核</span>
          <strong>{{ pendingCount }}</strong>
          <small>pending cases</small>
        </article>
        <article>
          <span>已进入候选</span>
          <strong>{{ promotedCount }}</strong>
          <small>promoted cases</small>
        </article>
        <article class="wide">
          <span>当前处理建议</span>
          <strong>{{ decisionText }}</strong>
          <small>{{ nextActionText }}</small>
        </article>
      </section>

      <div class="workbench">
        <section class="panel queue-panel">
          <div class="tab-switch" role="tablist" aria-label="Bad Case 视图切换">
            <button type="button" :class="{ active: activeTab === 'queue' }" @click="switchTab('queue')">
              队列
            </button>
            <button type="button" :class="{ active: activeTab === 'candidates' }" @click="switchTab('candidates')">
              候选
            </button>
          </div>

          <div v-if="activeTab === 'queue'">
            <div class="panel-title">
              <div>
                <h3>问题队列</h3>
                <p>{{ visibleRecords.length }} 条记录</p>
              </div>
              <select v-model="statusFilter" aria-label="Bad Case 状态筛选">
                <option value="pending">pending</option>
                <option value="promoted">promoted</option>
                <option value="all">all</option>
              </select>
            </div>

            <div class="case-list">
              <button
                v-for="record in visibleRecords"
                :key="record.case_id"
                type="button"
                class="case-row"
                :class="{ active: selectedCase?.case_id === record.case_id }"
                @click="selectCase(record)"
              >
                <span class="case-status-dot" :class="record.status" />
                <div>
                  <strong>{{ record.query }}</strong>
                  <small>{{ record.label || "unlabeled" }} · {{ formatTime(record.created_at) }}</small>
                </div>
                <StatusBadge :tone="statusTone(record.status)">{{ record.status }}</StatusBadge>
              </button>
              <div v-if="!visibleRecords.length" class="empty-inline">当前筛选下没有记录。</div>
            </div>
          </div>

          <div v-else>
            <div class="panel-title">
              <div>
                <h3>候选（自动筛选）</h3>
                <p>{{ candidates.length }} 条候选，尚未进入队列</p>
              </div>
            </div>

            <div class="case-list">
              <div v-if="candidatesState === 'loading'" class="empty-inline">加载候选中...</div>
              <div v-else-if="candidatesState === 'error'" class="empty-inline">候选接口不可用。</div>
              <template v-else>
                <article v-for="item in candidates" :key="item.request_id" class="case-row">
                  <span class="case-status-dot" />
                  <div>
                    <strong>{{ item.answer_preview || item.request_id }}</strong>
                    <small>{{ candidateReasonLabel(item.candidate_reason) }} · {{ formatTime(item.ts) }}</small>
                  </div>
                  <StatusBadge tone="warning">{{ item.candidate_reason }}</StatusBadge>
                </article>
                <div v-if="!candidates.length" class="empty-inline">当前没有自动筛选出的候选。</div>
              </template>
            </div>
          </div>
        </section>

        <section class="panel current-case">
          <template v-if="selectedCase">
            <div class="case-head">
              <div>
                <StatusBadge :tone="statusTone(selectedCase.status)">{{ selectedCase.status }}</StatusBadge>
                <h2>{{ selectedCase.query }}</h2>
                <p>{{ selectedCase.case_id }}</p>
              </div>
              <dl>
                <div>
                  <dt>创建时间</dt>
                  <dd>{{ formatTime(selectedCase.created_at) }}</dd>
                </div>
                <div>
                  <dt>Schema</dt>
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
                人工标签
                <input v-model="reviewForm.label" type="text">
              </label>
              <label>
                处理方式
                <select v-model="reviewForm.disposition">
                  <option value="promote">通过隔离门后提升</option>
                  <option value="hold">暂缓，等待更多同类样本</option>
                  <option value="reject">不进入训练集</option>
                </select>
              </label>
              <label>
                根因分类
                <select v-model="reviewForm.rootCause">
                  <option value="context_resolution">Context Resolution</option>
                  <option value="evidence_mapping">Evidence / Company mapping</option>
                  <option value="slot_extraction">Slot extraction</option>
                  <option value="ingestion_ocr">Ingestion / OCR</option>
                  <option value="other">Other</option>
                </select>
              </label>
              <label class="span-2">
                复核备注
                <textarea v-model="reviewForm.note" rows="4" placeholder="记录人工判断、复现方式、期望修复路径" />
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
                  :disabled="selectedCase.status !== 'pending' || rejecting || promoting"
                  @click="rejectSelected"
                >
                  {{ rejecting ? "Rejecting..." : "Reject" }}
                </button>
                <button
                  type="button"
                  class="primary"
                  :disabled="selectedCase.status !== 'pending' || promoting || rejecting"
                  @click="promoteSelected"
                >
                  {{ promoting ? "Promoting..." : "Promote with isolation gate" }}
                </button>
              </div>
            </div>
            <p v-if="promoteMessage" class="promote-message">{{ promoteMessage }}</p>
          </template>
        </section>

        <aside class="panel diagnosis-panel">
          <div class="panel-title">
            <div>
              <h3>根因与证据字段</h3>
              <p>来自 Bad Case 记录的真实 metadata</p>
            </div>
          </div>

          <template v-if="selectedCase">
            <div class="diagnosis-card">
              <span>当前判断</span>
              <strong>{{ reviewForm.rootCause }}</strong>
              <p>这里只记录人审意见，线上查询路径不会读取 Bad Case 队列。</p>
            </div>

            <dl class="metadata">
              <div v-for="row in metadataRows" :key="row.key">
                <dt>{{ row.key }}</dt>
                <dd>{{ row.value }}</dd>
              </div>
            </dl>

            <div class="backend-gap">
              <strong>Track B 字段</strong>
              <p>归因分类法、split、sample_weight、多轮迁移与 KPI 汇总仍依赖后端 DTO，当前前端不伪造数据。</p>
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

.case-hero {
  display: grid;
  grid-template-columns: minmax(150px, 180px) minmax(150px, 180px) minmax(0, 1fr);
  gap: var(--console-section-gap);
  margin-bottom: var(--console-section-gap);
}

.case-hero article,
.panel {
  background: var(--console-card-bg);
  border: 1px solid var(--console-border);
  border-radius: var(--console-card-radius);
  box-shadow: var(--console-card-shadow-soft);
}

.case-hero article {
  min-height: 112px;
  padding: 17px 18px;
}

.case-hero span,
.case-hero small {
  color: var(--console-text-secondary);
  font-size: 13px;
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
  grid-template-columns: minmax(260px, 310px) minmax(0, 1fr) minmax(280px, 340px);
  gap: var(--console-section-gap);
  align-items: start;
}

.panel {
  min-width: 0;
  padding: 17px 18px;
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
  font-weight: 700;
}

.panel-title p {
  margin: 3px 0 0;
  color: var(--console-text-muted);
  font-size: 13px;
}

select,
input,
textarea {
  width: 100%;
  color: var(--console-text-primary);
  background: #fff;
  border: 1px solid var(--console-border-strong);
  border-radius: 9px;
}

select,
input {
  height: 36px;
  padding: 0 10px;
}

textarea {
  padding: 10px;
  resize: vertical;
}

label {
  display: grid;
  gap: 7px;
  color: var(--console-text-secondary);
  font-size: 13px;
}

.case-list {
  display: grid;
  gap: 10px;
  max-height: calc(100vh - 280px);
  overflow: auto;
  padding-right: 2px;
}

.case-row {
  display: grid;
  grid-template-columns: auto minmax(0, 1fr) auto;
  gap: 10px;
  align-items: start;
  width: 100%;
  padding: 13px;
  text-align: left;
  background: #fff;
  border: 1px solid var(--console-border);
  border-radius: 11px;
  transition: transform 0.15s ease, border-color 0.15s ease, background 0.15s ease;
}

.case-row:hover {
  transform: translateY(-1px);
  border-color: var(--console-border-strong);
  background: #fbfaf5;
}

.case-row.active {
  background: var(--console-primary-soft);
  border-color: rgba(47, 109, 85, 0.48);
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
  font-size: 14px;
  line-height: 1.45;
}

.case-row small {
  display: block;
  margin-top: 5px;
  color: var(--console-text-muted);
  font-size: 12px;
}

.case-head {
  display: grid;
  grid-template-columns: minmax(0, 1fr) 220px;
  gap: 18px;
  padding-bottom: 18px;
  border-bottom: 1px solid var(--console-border);
}

.case-head h2 {
  margin: 12px 0 8px;
  font-size: 22px;
  line-height: 1.45;
}

.case-head p {
  margin: 0;
  overflow: hidden;
  color: var(--console-text-muted);
  font-family: "Cascadia Mono", Consolas, monospace;
  font-size: 12px;
  text-overflow: ellipsis;
  white-space: nowrap;
}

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
  background: #fbfaf5;
  border: 1px solid var(--console-border);
  border-radius: 10px;
}

dt {
  color: var(--console-text-muted);
  font-size: 12px;
}

dd {
  min-width: 0;
  margin: 0;
  overflow-wrap: anywhere;
  color: var(--console-text-primary);
  font-size: 13px;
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
  align-items: center;
  justify-content: space-between;
  gap: 18px;
  margin-top: 16px;
  padding: 14px;
  background: #f3f7f4;
  border: 1px solid #d8e8df;
  border-radius: 12px;
}

.action-strip strong,
.action-strip span {
  display: block;
}

.action-strip strong {
  font-size: 14px;
}

.action-strip span {
  margin-top: 4px;
  color: var(--console-text-secondary);
  font-size: 13px;
  line-height: 1.45;
}

.action-buttons {
  display: flex;
  flex: none;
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
  background: #fff;
  border: 1px solid var(--console-border);
  border-radius: 8px;
  font-size: 12px;
  font-weight: 600;
}

.tab-switch button.active {
  color: var(--console-primary);
  background: var(--console-primary-soft);
  border-color: rgba(47, 109, 85, 0.48);
}

.primary,
.ghost {
  height: 36px;
  padding: 0 15px;
  border-radius: 9px;
  font-size: 13px;
}

.primary {
  flex: none;
  color: #fff;
  background: var(--console-primary);
  border: 0;
}

.primary:disabled {
  cursor: not-allowed;
  opacity: 0.62;
}

.ghost {
  color: var(--console-text-secondary);
  background: #fff;
  border: 1px solid var(--console-border-strong);
}

.promote-message {
  margin: 10px 0 0;
  color: var(--console-text-secondary);
  font-size: 13px;
  line-height: 1.5;
}

.diagnosis-panel {
  position: sticky;
  top: 12px;
}

.diagnosis-card,
.backend-gap {
  padding: 14px;
  border-radius: 12px;
}

.diagnosis-card {
  margin-bottom: 14px;
  background: #f3f7f4;
  border: 1px solid #d8e8df;
}

.diagnosis-card span {
  color: var(--console-text-secondary);
  font-size: 13px;
}

.diagnosis-card strong {
  display: block;
  margin-top: 5px;
  font-size: 18px;
}

.diagnosis-card p,
.backend-gap p {
  margin: 8px 0 0;
  color: var(--console-text-secondary);
  font-size: 13px;
  line-height: 1.55;
}

.metadata div {
  display: grid;
  grid-template-columns: 112px minmax(0, 1fr);
  gap: 10px;
  padding: 10px 0;
  border-bottom: 1px solid var(--console-border);
}

.backend-gap {
  margin-top: 14px;
  background: #fffaf1;
  border: 1px dashed #e3c989;
}

.backend-gap strong {
  font-size: 14px;
}

.empty-inline {
  display: grid;
  place-items: center;
  min-height: 140px;
  color: var(--console-text-muted);
  border: 1px dashed var(--console-border-strong);
  border-radius: 10px;
  font-size: 13px;
}

@media (max-width: 1280px) {
  .case-hero,
  .workbench,
  .case-head,
  .review-grid {
    grid-template-columns: 1fr;
  }

  .diagnosis-panel {
    position: static;
  }
}

@media (max-width: 1500px) {
  .case-hero {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }

  .case-hero .wide {
    grid-column: 1 / -1;
  }

  .workbench {
    grid-template-columns: minmax(250px, 300px) minmax(0, 1fr);
  }

  .case-head {
    grid-template-columns: 1fr;
  }

  .case-list {
    max-height: 420px;
  }

  .diagnosis-panel {
    grid-column: 1 / -1;
    position: static;
  }
}

@media (max-width: 1280px) {
  .case-hero,
  .workbench,
  .case-head,
  .review-grid {
    grid-template-columns: 1fr;
  }

  .diagnosis-panel {
    grid-column: auto;
    position: static;
  }
}

@media (min-width: 1680px) {
  .workbench {
    grid-template-columns: minmax(290px, 340px) minmax(0, 1fr) minmax(320px, 380px);
  }
}
</style>
