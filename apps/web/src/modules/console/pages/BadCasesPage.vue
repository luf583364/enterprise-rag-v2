<script setup lang="ts">
import { computed, onMounted, ref, watch } from "vue";
import type { BadCaseRecord, BadCaseStatus, JsonValue } from "@/types/observability";

import { getBadCases, isConsoleApiError, promoteBadCase } from "@/modules/console/api";
import type { PageState } from "@/modules/console/api/types";
import ConsolePageHeader from "@/modules/console/components/ConsolePageHeader.vue";
import StatusBadge from "@/modules/console/components/StatusBadge.vue";

const records = ref<BadCaseRecord[]>([]);
const pageState = ref<PageState>("loading");
const errorMessage = ref("");
const selectedCaseId = ref<string | null>(null);
const statusFilter = ref<BadCaseStatus | "all">("pending");
const promoting = ref(false);
const promoteMessage = ref("");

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
    <ConsolePageHeader crumb="工作台" title="Bad Case">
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
      <section class="summary-row">
        <article class="summary-card">
          <span>Pending</span>
          <strong>{{ pendingCount }}</strong>
          <small>等待人工复核</small>
        </article>
        <article class="summary-card">
          <span>Promoted</span>
          <strong>{{ promotedCount }}</strong>
          <small>已过隔离门</small>
        </article>
        <article class="summary-card stub">
          <span>Track B</span>
          <strong>待后端</strong>
          <small>归因分类 / split / 权重先占位</small>
        </article>
      </section>

      <div class="badcase-grid">
        <section class="panel queue-panel">
          <div class="panel-title">
            <h3>队列</h3>
            <select v-model="statusFilter">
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
              <div>
                <strong>{{ record.query }}</strong>
                <span>{{ record.label || "unlabeled" }}</span>
              </div>
              <StatusBadge :tone="statusTone(record.status)">{{ record.status }}</StatusBadge>
            </button>
            <div v-if="!visibleRecords.length" class="empty-inline">当前筛选下没有记录。</div>
          </div>
        </section>

        <section class="panel review-panel">
          <div class="panel-title">
            <h3>人工复核</h3>
            <span>promote 走后端隔离门</span>
          </div>
          <template v-if="selectedCase">
            <div class="case-head">
              <StatusBadge :tone="statusTone(selectedCase.status)">{{ selectedCase.status }}</StatusBadge>
              <h2>{{ selectedCase.query }}</h2>
              <p>{{ selectedCase.case_id }}</p>
            </div>

            <label>
              标签
              <input v-model="reviewForm.label" type="text">
            </label>
            <label>
              处理方式
              <select v-model="reviewForm.disposition">
                <option value="promote">通过隔离门后提升</option>
                <option value="hold">暂缓，等待更多同类样本</option>
                <option value="reject">不进入训练</option>
              </select>
            </label>
            <label>
              根因
              <select v-model="reviewForm.rootCause">
                <option value="context_resolution">Context Resolution</option>
                <option value="evidence_mapping">Evidence / Company mapping</option>
                <option value="slot_extraction">Slot extraction</option>
                <option value="ingestion_ocr">Ingestion / OCR</option>
                <option value="other">Other</option>
              </select>
            </label>
            <label>
              复核备注
              <textarea v-model="reviewForm.note" rows="4" placeholder="人工判断、复现方式、期望修复路径" />
            </label>

            <div class="track-b-form">
              <label>
                split
                <select disabled>
                  <option>Track B 后端未就绪</option>
                </select>
              </label>
              <label>
                sample_weight
                <input type="text" value="backend pending" disabled>
              </label>
            </div>

            <button
              type="button"
              class="primary"
              :disabled="selectedCase.status !== 'pending' || promoting"
              @click="promoteSelected"
            >
              {{ promoting ? "Promoting..." : "Promote with isolation gate" }}
            </button>
            <p v-if="promoteMessage" class="promote-message">{{ promoteMessage }}</p>
          </template>
        </section>

        <section class="panel diagnosis-panel">
          <div class="panel-title">
            <h3>根因诊断</h3>
            <span>Track A 可用字段</span>
          </div>
          <template v-if="selectedCase">
            <dl class="metadata">
              <div>
                <dt>created_at</dt>
                <dd>{{ formatTime(selectedCase.created_at) }}</dd>
              </div>
              <div>
                <dt>promoted_at</dt>
                <dd>{{ formatTime(selectedCase.promoted_at) }}</dd>
              </div>
              <div>
                <dt>schema</dt>
                <dd>v{{ selectedCase.schema_version }}</dd>
              </div>
              <div v-for="row in metadataRows" :key="row.key">
                <dt>{{ row.key }}</dt>
                <dd>{{ row.value }}</dd>
              </div>
            </dl>

            <div class="diagnosis-card">
              <h4>当前判断</h4>
              <p>
                {{ reviewForm.rootCause }}。此处仅记录人工复核意见，线上路径不会读取 Bad Case 队列。
              </p>
            </div>

            <div class="disabled-block">
              <h4>Track B 占位</h4>
              <p>归因分类法、split、sample_weight、多飞轮转移与 KPI 汇总依赖后端 DTO，当前不可点亮。</p>
            </div>
          </template>
        </section>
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

.summary-row {
  display: grid;
  grid-template-columns: repeat(3, 1fr);
  gap: 12px;
  margin-bottom: var(--console-section-gap);
}

.summary-card {
  padding: 15px 16px;
  background: var(--console-card-bg);
  border: 1px solid var(--console-border);
  border-radius: var(--console-card-radius);
}

.summary-card span {
  color: var(--console-text-secondary);
  font-size: 12px;
}

.summary-card strong {
  display: block;
  margin-top: 4px;
  font-size: 24px;
}

.summary-card small {
  color: var(--console-text-muted);
  font-size: 12px;
}

.summary-card.stub {
  background: #fffaf1;
}

.badcase-grid {
  display: grid;
  grid-template-columns: 330px minmax(420px, 1fr) 380px;
  gap: 12px;
}

.panel {
  min-width: 0;
  padding: 15px 16px;
  background: var(--console-card-bg);
  border: 1px solid var(--console-border);
  border-radius: var(--console-card-radius);
}

.panel-title {
  display: flex;
  align-items: center;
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

select,
input,
textarea {
  width: 100%;
  padding: 0 9px;
  color: var(--console-text-primary);
  background: #fff;
  border: 1px solid var(--console-border-strong);
  border-radius: 7px;
}

select,
input {
  height: 32px;
}

textarea {
  padding-top: 8px;
  resize: vertical;
}

label {
  display: grid;
  gap: 5px;
  margin-bottom: 10px;
  color: var(--console-text-secondary);
  font-size: 12px;
}

.case-list {
  display: grid;
  gap: 9px;
}

.case-row {
  display: grid;
  grid-template-columns: minmax(0, 1fr) auto;
  gap: 10px;
  align-items: start;
  width: 100%;
  padding: 11px;
  text-align: left;
  background: #fff;
  border: 1px solid var(--console-border);
  border-radius: 9px;
}

.case-row.active {
  border-color: var(--console-primary);
  box-shadow: inset 3px 0 0 var(--console-primary);
}

.case-row strong {
  display: block;
  color: var(--console-text-primary);
  font-size: 13px;
  line-height: 1.45;
}

.case-row span {
  color: var(--console-text-muted);
  font-size: 11px;
}

.case-head {
  display: grid;
  gap: 6px;
  padding: 12px;
  margin-bottom: 12px;
  background: #f8fbff;
  border: 1px solid var(--console-border);
  border-radius: 9px;
}

.case-head h2 {
  margin: 0;
  font-size: 16px;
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

.track-b-form {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 10px;
}

.track-b-form input,
.track-b-form select {
  color: var(--console-text-muted);
  background: #f6f8fc;
}

.primary,
.ghost {
  height: 34px;
  padding: 0 14px;
  border-radius: 8px;
  font-size: 13px;
}

.primary {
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
  margin: 9px 0 0;
  color: var(--console-text-secondary);
  font-size: 12px;
  line-height: 1.5;
}

.metadata {
  display: grid;
  gap: 8px;
  margin: 0 0 14px;
}

.metadata div {
  display: grid;
  grid-template-columns: 108px minmax(0, 1fr);
  gap: 10px;
  padding-bottom: 8px;
  border-bottom: 1px solid var(--console-border);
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
  font-size: 12px;
}

.diagnosis-card,
.disabled-block {
  padding: 12px;
  border-radius: 9px;
}

.diagnosis-card {
  background: #f8fbff;
  border: 1px solid var(--console-border);
}

.disabled-block {
  margin-top: 10px;
  background: #fffaf1;
  border: 1px dashed #f8d99c;
}

h4 {
  margin: 0 0 6px;
  font-size: 13px;
}

.diagnosis-card p,
.disabled-block p {
  margin: 0;
  color: var(--console-text-secondary);
  font-size: 12px;
  line-height: 1.5;
}

.empty-inline {
  display: grid;
  place-items: center;
  min-height: 140px;
  color: var(--console-text-muted);
  border: 1px dashed var(--console-border-strong);
  border-radius: 8px;
  font-size: 12px;
}

@media (max-width: 1280px) {
  .summary-row,
  .badcase-grid {
    grid-template-columns: 1fr;
  }
}
</style>
