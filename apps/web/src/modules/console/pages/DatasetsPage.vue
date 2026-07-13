<script setup lang="ts">
import { computed, ref, watch } from "vue";
import { useRoute, useRouter } from "vue-router";
import {
  ArrowUpRight,
  Check,
  Database,
  Diamond,
  FileText,
  MoreHorizontal,
  Play,
  Plus,
  Search,
  Sparkles,
  Upload,
} from "@lucide/vue";

import ConsolePageHeader from "@/modules/console/components/ConsolePageHeader.vue";
import StatusBadge from "@/modules/console/components/StatusBadge.vue";
import {
  evaluationDatasets,
  evaluationKpis,
  importKpis,
  importRecords,
  tabs,
  trainingCandidates,
  trainingKpis,
} from "@/modules/console/pages/datasetsMock";
import type {
  DatasetKpi,
  DatasetTab,
  EvaluationDataset,
  ImportRecord,
  Tone,
  TrainingCandidate,
} from "@/modules/console/pages/datasetsMock";

type StatusBadgeTone = "neutral" | "info" | "success" | "warning" | "danger" | "purple";

const route = useRoute();
const router = useRouter();

const activeTab = ref<DatasetTab>(parseTab(route.query.tab));
const searchTerm = ref("");
const selectedEvaluationId = ref(evaluationDatasets[0]?.id ?? "");
const selectedCandidateId = ref(trainingCandidates[0]?.id ?? "");
const selectedImportId = ref(importRecords[0]?.id ?? "");
const actionMessage = ref("");
let actionTimer: ReturnType<typeof setTimeout> | undefined;

const activeKpis = computed<DatasetKpi[]>(() => {
  if (activeTab.value === "candidates") {
    return trainingKpis;
  }
  if (activeTab.value === "imports") {
    return importKpis;
  }
  return evaluationKpis;
});

const filteredEvaluations = computed(() =>
  evaluationDatasets.filter((item) =>
    matchesSearch([item.name, item.version, item.description, item.type, item.target], searchTerm.value),
  ),
);

const filteredCandidates = computed(() =>
  trainingCandidates.filter((item) =>
    matchesSearch([item.id, item.question, item.source, item.sourceNote, item.suggestedLabel], searchTerm.value),
  ),
);

const filteredImports = computed(() =>
  importRecords.filter((item) =>
    matchesSearch([item.batch, item.fileName, item.fileType, item.dataType, item.importer], searchTerm.value),
  ),
);

const selectedEvaluation = computed(
  () =>
    evaluationDatasets.find((item) => item.id === selectedEvaluationId.value) ??
    filteredEvaluations.value[0] ??
    evaluationDatasets[0],
);

const selectedCandidate = computed(
  () =>
    trainingCandidates.find((item) => item.id === selectedCandidateId.value) ??
    filteredCandidates.value[0] ??
    trainingCandidates[0],
);

const selectedImport = computed(
  () => importRecords.find((item) => item.id === selectedImportId.value) ?? filteredImports.value[0] ?? importRecords[0],
);

const searchPlaceholder = computed(() => {
  if (activeTab.value === "candidates") {
    return "搜索问题 / 样本 ID";
  }
  if (activeTab.value === "imports") {
    return "搜索批次 / 文件名";
  }
  return "搜索数据集名称";
});

watch(
  () => route.query.tab,
  (value) => {
    const next = parseTab(value);
    if (next !== activeTab.value) {
      activeTab.value = next;
    }
  },
);

watch(activeTab, (tab) => {
  searchTerm.value = "";
  if (route.query.tab !== tab) {
    void router.replace({ query: { ...route.query, tab } });
  }
});

function parseTab(value: unknown): DatasetTab {
  return typeof value === "string" && tabs.some((tab) => tab.key === value) ? (value as DatasetTab) : "evaluation";
}

function setTab(tab: DatasetTab): void {
  activeTab.value = tab;
}

function matchesSearch(values: Array<string | number>, keyword: string): boolean {
  const text = keyword.trim().toLowerCase();
  if (!text) {
    return true;
  }
  return values.some((value) => String(value).toLowerCase().includes(text));
}

function notify(message: string): void {
  actionMessage.value = message;
  if (actionTimer) {
    clearTimeout(actionTimer);
  }
  actionTimer = setTimeout(() => {
    actionMessage.value = "";
  }, 2600);
}

function formatNumber(value: number): string {
  return value.toLocaleString("zh-CN");
}

function statusLabel(status: EvaluationDataset["status"]): string {
  return status === "published" ? "已发布" : "草稿";
}

function candidateStatusLabel(status: TrainingCandidate["reviewStatus"]): string {
  const labels: Record<TrainingCandidate["reviewStatus"], string> = {
    pending: "待审核",
    accepted: "已采纳",
    "needs-evidence": "待补证据",
    ignored: "已忽略",
  };
  return labels[status];
}

function importStatusLabel(status: ImportRecord["status"]): string {
  const labels: Record<ImportRecord["status"], string> = {
    partial: "部分成功",
    success: "成功",
    "needs-fix": "待修复",
    archived: "已归档",
  };
  return labels[status];
}

function typeTone(type: EvaluationDataset["type"] | TrainingCandidate["source"]): Tone {
  const tones: Record<string, Tone> = {
    Router: "primary",
    Retrieval: "info",
    DB: "purple",
    Generation: "warning",
    Trace: "primary",
    "Bad Case": "purple",
    Manual: "warning",
  };
  return tones[type] ?? "neutral";
}

function evaluationStatusTone(status: EvaluationDataset["status"]): Tone {
  return status === "published" ? "success" : "neutral";
}

function candidateStatusTone(status: TrainingCandidate["reviewStatus"]): Tone {
  const tones: Record<TrainingCandidate["reviewStatus"], Tone> = {
    pending: "warning",
    accepted: "success",
    "needs-evidence": "info",
    ignored: "neutral",
  };
  return tones[status];
}

function importStatusTone(status: ImportRecord["status"]): Tone {
  const tones: Record<ImportRecord["status"], Tone> = {
    partial: "warning",
    success: "success",
    "needs-fix": "warning",
    archived: "neutral",
  };
  return tones[status];
}

function badgeTone(tone: Tone): StatusBadgeTone {
  return tone === "primary" ? "info" : tone;
}
</script>

<template>
  <div class="datasets-page">
    <ConsolePageHeader
      crumb="工作台 / 运行观测"
      title="数据集"
      subtitle="统一管理评测基准、人工金标与训练候选数据"
    >
      <template #actions>
        <button type="button" class="ghost action-button" @click="notify('导入样本入口已预留，接入真实导入 API 后即可提交文件。')">
          <Upload :size="17" />
          导入样本
        </button>
        <button type="button" class="primary action-button" @click="notify('新建数据集入口已预留，当前页面先用于治理闭环展示。')">
          <Plus :size="18" />
          新建数据集
        </button>
      </template>
    </ConsolePageHeader>

    <div class="tab-bar" role="tablist" aria-label="数据集页签">
      <button
        v-for="tab in tabs"
        :key="tab.key"
        type="button"
        role="tab"
        :aria-selected="activeTab === tab.key"
        :class="{ active: activeTab === tab.key }"
        @click="setTab(tab.key)"
      >
        {{ tab.label }}
      </button>
    </div>

    <section v-if="actionMessage" class="feedback" role="status">{{ actionMessage }}</section>

    <section class="kpi-grid">
      <article v-for="kpi in activeKpis" :key="`${activeTab}-${kpi.label}`" class="kpi-card">
        <div class="kpi-head">
          <span>{{ kpi.label }}</span>
          <StatusBadge v-if="kpi.tag" :tone="badgeTone(kpi.tone ?? 'success')">{{ kpi.tag }}</StatusBadge>
        </div>
        <strong>{{ kpi.value }}</strong>
        <p v-if="kpi.note" :class="{ positive: kpi.note.startsWith('↑') }">{{ kpi.note }}</p>
      </article>
    </section>

    <div class="workspace-grid">
      <section v-if="activeTab === 'evaluation'" class="dataset-panel">
        <header class="panel-head">
          <div>
            <h2>评测数据集</h2>
            <p>用于路由、检索、回答质量与数据库查询的回归验证</p>
          </div>
          <label class="search-box">
            <Search :size="17" />
            <input v-model="searchTerm" type="search" :placeholder="searchPlaceholder">
          </label>
        </header>
        <div class="data-table eval-table">
          <div class="table-row table-head">
            <span>数据集名称</span>
            <span>类型 / 目标</span>
            <span>样本数</span>
            <span>最近结果</span>
            <span>状态</span>
            <span />
          </div>
          <button
            v-for="item in filteredEvaluations"
            :key="item.id"
            type="button"
            class="table-row table-item"
            :class="{ active: selectedEvaluation.id === item.id }"
            @click="selectedEvaluationId = item.id"
          >
            <span class="name-cell">
              <i class="type-icon" :class="`tone-${typeTone(item.type)}`">
                <Diamond v-if="item.type === 'Router'" :size="20" />
                <ArrowUpRight v-else-if="item.type === 'Retrieval'" :size="20" />
                <Database v-else-if="item.type === 'DB'" :size="20" />
                <Sparkles v-else :size="20" />
              </i>
              <span>
                <strong>{{ item.name }}</strong>
                <small>{{ item.version }} · {{ item.description }}</small>
              </span>
            </span>
            <span class="stack-cell">
              <StatusBadge :tone="badgeTone(typeTone(item.type))">{{ item.type }}</StatusBadge>
              <small>{{ item.target }}</small>
            </span>
            <span class="number-cell">
              <strong>{{ formatNumber(item.samples) }}</strong>
              <small>条样本</small>
            </span>
            <span class="result-cell">
              <strong>{{ item.latestResult }}</strong>
              <small>{{ item.latestNote }}</small>
            </span>
            <span><StatusBadge :tone="badgeTone(evaluationStatusTone(item.status))">{{ statusLabel(item.status) }}</StatusBadge></span>
            <span class="more-cell"><MoreHorizontal :size="18" /></span>
          </button>
          <p v-if="!filteredEvaluations.length" class="empty-row">没有匹配的数据集。</p>
        </div>
        <footer class="panel-tip">提示：数据集用于标准化验证，原始 PDF / Word / Excel 请在「知识库」中管理。</footer>
      </section>

      <aside v-if="activeTab === 'evaluation'" class="detail-card">
        <header>
          <div>
            <h3>{{ selectedEvaluation.name }}</h3>
            <p>
              <StatusBadge :tone="badgeTone(typeTone(selectedEvaluation.type))">{{ selectedEvaluation.type }}</StatusBadge>
              <span>{{ selectedEvaluation.version }}</span>
              <span>{{ statusLabel(selectedEvaluation.status) }}</span>
            </p>
          </div>
        </header>
        <section class="detail-section">
          <span>评测覆盖</span>
          <h4>{{ selectedEvaluation.coverageTitle }}</h4>
          <p>{{ selectedEvaluation.coverageRoutes }}</p>
        </section>
        <section class="detail-section">
          <div class="detail-line strong">
            <span>样本组成</span>
            <b>{{ selectedEvaluation.samples }} 条</b>
          </div>
          <div class="segment-bar">
            <i
              v-for="part in selectedEvaluation.composition"
              :key="part.label"
              :class="`tone-${part.tone}`"
              :style="{ width: `${(part.value / selectedEvaluation.samples) * 100}%` }"
            />
          </div>
          <div class="legend">
            <span v-for="part in selectedEvaluation.composition" :key="part.label">
              <i :class="`tone-${part.tone}`" />
              {{ part.label }} {{ part.value }}
            </span>
          </div>
        </section>
        <section class="metric-box">
          <span>{{ selectedEvaluation.recentMetric.label }}</span>
          <strong>{{ selectedEvaluation.recentMetric.value }}</strong>
          <p>{{ selectedEvaluation.recentMetric.note }}</p>
        </section>
        <section class="detail-actions">
          <button type="button" class="primary action-button" @click="notify(`已触发 ${selectedEvaluation.name} 的评测任务。`)">
            <Play :size="16" />
            运行评测
          </button>
          <button type="button" class="ghost action-button" @click="notify(`正在打开 ${selectedEvaluation.name} 的样本列表。`)">
            查看样本
          </button>
        </section>
        <p class="warning-note">{{ selectedEvaluation.warning }}</p>
      </aside>

      <section v-if="activeTab === 'candidates'" class="dataset-panel">
        <header class="panel-head">
          <div>
            <h2>训练候选样本</h2>
            <p>从 Bad Case、线上 Trace 与人工导入中筛选可用于训练或规则优化的样本</p>
          </div>
          <label class="search-box">
            <Search :size="17" />
            <input v-model="searchTerm" type="search" :placeholder="searchPlaceholder">
          </label>
        </header>
        <div class="data-table candidate-table">
          <div class="table-row table-head">
            <span>候选问题</span>
            <span>来源 / 类型</span>
            <span>建议标签</span>
            <span>审核状态</span>
            <span>去向</span>
          </div>
          <button
            v-for="item in filteredCandidates"
            :key="item.id"
            type="button"
            class="table-row table-item"
            :class="{ active: selectedCandidate.id === item.id }"
            @click="selectedCandidateId = item.id"
          >
            <span class="check-name">
              <i :class="{ checked: selectedCandidate.id === item.id }"><Check :size="14" /></i>
              <span>
                <strong>{{ item.question }}</strong>
                <small>{{ item.id }} · {{ item.sourceNote }}</small>
              </span>
            </span>
            <span><StatusBadge :tone="badgeTone(typeTone(item.source))">{{ item.source }}</StatusBadge></span>
            <span class="multi-line">
              <small v-for="line in item.suggestedLabel.split('\n')" :key="line">{{ line }}</small>
            </span>
            <span><StatusBadge :tone="badgeTone(candidateStatusTone(item.reviewStatus))">{{ candidateStatusLabel(item.reviewStatus) }}</StatusBadge></span>
            <span>{{ item.destination }}</span>
          </button>
          <p v-if="!filteredCandidates.length" class="empty-row">没有匹配的候选样本。</p>
        </div>
        <footer class="panel-tip">提示：训练候选需经人工审核、脱敏与去重后，方可进入正式训练集或规则集。</footer>
      </section>

      <aside v-if="activeTab === 'candidates'" class="detail-card">
        <header>
          <div>
            <h3>样本详情</h3>
            <p>
              <span>样本 ID</span>
              <strong>{{ selectedCandidate.id }}</strong>
            </p>
          </div>
          <StatusBadge :tone="badgeTone(candidateStatusTone(selectedCandidate.reviewStatus))">
            {{ candidateStatusLabel(selectedCandidate.reviewStatus) }}
          </StatusBadge>
        </header>
        <section class="detail-section">
          <span>原始问题</span>
          <h4>{{ selectedCandidate.originalQuestion }}</h4>
        </section>
        <section class="detail-section">
          <span>模型预测</span>
          <pre>{{ selectedCandidate.modelPrediction }}</pre>
        </section>
        <section class="detail-section">
          <span>人工建议</span>
          <pre>{{ selectedCandidate.humanSuggestion }}</pre>
        </section>
        <section class="detail-section">
          <span>推荐原因</span>
          <p>{{ selectedCandidate.reason }}</p>
        </section>
        <section class="detail-actions two">
          <button type="button" class="primary action-button" @click="notify(`${selectedCandidate.id} 已标记为采纳。`)">
            <Check :size="16" />
            采纳为训练样本
          </button>
          <button type="button" class="ghost action-button" @click="notify(`${selectedCandidate.id} 已退回候选池。`)">
            退回 / 忽略
          </button>
        </section>
        <p class="warning-note">{{ selectedCandidate.warning }}</p>
      </aside>

      <section v-if="activeTab === 'imports'" class="dataset-panel">
        <header class="panel-head">
          <div>
            <h2>导入批次记录</h2>
            <p>记录每次样本导入的来源文件、字段映射、校验结果与入库状态</p>
          </div>
          <label class="search-box">
            <Search :size="17" />
            <input v-model="searchTerm" type="search" :placeholder="searchPlaceholder">
          </label>
        </header>
        <div class="data-table import-table">
          <div class="table-row table-head">
            <span>导入批次</span>
            <span>来源文件 / 类型</span>
            <span>样本数</span>
            <span>校验结果</span>
            <span>状态</span>
            <span />
          </div>
          <button
            v-for="item in filteredImports"
            :key="item.id"
            type="button"
            class="table-row table-item"
            :class="{ active: selectedImport.id === item.id }"
            @click="selectedImportId = item.id"
          >
            <span class="name-cell">
              <i class="type-icon" :class="item.status === 'partial' || item.status === 'success' ? 'tone-primary' : 'tone-info'">
                <Check v-if="item.status === 'partial' || item.status === 'success'" :size="19" />
                <FileText v-else :size="19" />
              </i>
              <span>
                <strong>{{ item.batch }}</strong>
                <small>{{ item.fileName }} · {{ item.fileType }}</small>
              </span>
            </span>
            <span>{{ item.fileName }} · {{ item.fileType }}</span>
            <span class="number-cell"><strong>{{ item.samples }}</strong></span>
            <span class="validation">
              <b>通过 {{ item.passed }}</b>
              <em>/ 失败 {{ item.failed }}</em>
            </span>
            <span><StatusBadge :tone="badgeTone(importStatusTone(item.status))">{{ importStatusLabel(item.status) }}</StatusBadge></span>
            <span class="more-cell"><MoreHorizontal :size="18" /></span>
          </button>
          <p v-if="!filteredImports.length" class="empty-row">没有匹配的导入记录。</p>
        </div>
        <footer class="panel-tip">提示：导入记录用于追踪数据来源与质量问题，失败样本需修复后重新导入。</footer>
      </section>

      <aside v-if="activeTab === 'imports'" class="detail-card">
        <header>
          <div>
            <h3>导入批次详情</h3>
          </div>
          <StatusBadge :tone="badgeTone(importStatusTone(selectedImport.status))">
            {{ importStatusLabel(selectedImport.status) }}
          </StatusBadge>
        </header>
        <dl class="detail-list">
          <div>
            <dt>文件名</dt>
            <dd>{{ selectedImport.fileName }}</dd>
          </div>
          <div>
            <dt>导入时间</dt>
            <dd>{{ selectedImport.importedAt }}</dd>
          </div>
          <div>
            <dt>导入人</dt>
            <dd>{{ selectedImport.importer }}</dd>
          </div>
          <div>
            <dt>数据类型</dt>
            <dd>{{ selectedImport.dataType }}</dd>
          </div>
        </dl>
        <section class="detail-section">
          <span>字段映射摘要</span>
          <div class="mapping-list">
            <div v-for="mapping in selectedImport.mappings" :key="mapping.from">
              <code>{{ mapping.from }}</code>
              <span>→</span>
              <b>{{ mapping.to }}</b>
            </div>
          </div>
        </section>
        <section class="detail-section">
          <div class="detail-line strong">
            <span>校验统计</span>
          </div>
          <div class="segment-bar import">
            <i class="tone-primary" :style="{ width: `${(selectedImport.passed / selectedImport.samples) * 100}%` }" />
            <i class="tone-danger" :style="{ width: `${(selectedImport.failed / selectedImport.samples) * 100}%` }" />
          </div>
          <div class="detail-line">
            <span>总数 {{ selectedImport.samples }}</span>
            <span>成功 <b class="success">{{ selectedImport.passed }}</b></span>
            <span>失败 <b class="danger">{{ selectedImport.failed }}</b></span>
          </div>
        </section>
        <section class="detail-section">
          <span>常见失败原因</span>
          <ul class="failure-reasons">
            <li v-for="reason in selectedImport.failureReasons" :key="reason.reason">
              <span>{{ reason.reason }}</span>
              <b>{{ reason.count }} 条</b>
            </li>
            <li v-if="!selectedImport.failureReasons.length" class="success-row">无失败样本</li>
          </ul>
        </section>
        <section class="detail-actions two">
          <button type="button" class="ghost action-button" @click="notify(`正在查看 ${selectedImport.batch} 的失败明细。`)">
            查看失败明细
          </button>
          <button type="button" class="primary action-button" @click="notify(`已创建 ${selectedImport.batch} 的重新导入任务。`)">
            重新导入
          </button>
        </section>
        <p class="warning-note">{{ selectedImport.warning }}</p>
      </aside>
    </div>
  </div>
</template>

<style scoped>
.datasets-page {
  min-width: 1120px;
}

.action-button {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  gap: 8px;
  height: 42px;
  padding: 0 18px;
  border-radius: 9px;
  font-size: 14px;
  font-weight: 700;
  white-space: nowrap;
}

.primary,
.ghost {
  border: 1px solid var(--console-border-strong);
}

.primary {
  color: #fff;
  background: var(--console-primary);
  border-color: var(--console-primary);
  box-shadow: 0 12px 24px rgba(47, 109, 85, 0.18);
}

.primary:hover {
  background: var(--console-primary-active);
}

.ghost {
  color: var(--console-primary);
  background: #fff;
}

.ghost:hover {
  border-color: rgba(47, 109, 85, 0.36);
  background: var(--console-primary-soft);
}

.tab-bar {
  display: grid;
  grid-template-columns: repeat(3, 1fr);
  width: 440px;
  padding: 5px;
  margin-bottom: 22px;
  background: #eef1ed;
  border-radius: 11px;
}

.tab-bar button {
  height: 38px;
  color: var(--console-text-secondary);
  background: transparent;
  border: 0;
  border-radius: 9px;
  font-size: 14px;
  font-weight: 700;
}

.tab-bar button.active {
  color: var(--console-primary);
  background: #fff;
  box-shadow: 0 5px 14px rgba(31, 31, 26, 0.07);
}

.feedback {
  margin-bottom: var(--console-section-gap);
  padding: 10px 14px;
  color: var(--console-primary);
  background: var(--console-primary-soft);
  border: 1px solid rgba(47, 109, 85, 0.18);
  border-radius: 9px;
  font-size: 13px;
}

.kpi-grid {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: var(--console-section-gap);
  margin-bottom: 20px;
}

.kpi-card,
.dataset-panel,
.detail-card {
  background: var(--console-card-bg);
  border: 1px solid var(--console-border);
  border-radius: var(--console-card-radius);
  box-shadow: var(--console-card-shadow-soft);
}

.kpi-card {
  min-height: 128px;
  padding: 22px 26px;
}

.kpi-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  min-height: 22px;
  color: var(--console-text-secondary);
  font-size: 14px;
}

.kpi-card strong {
  display: block;
  margin-top: 16px;
  color: var(--console-text-primary);
  font-size: 34px;
  font-weight: 780;
  line-height: 1.05;
  font-variant-numeric: tabular-nums;
}

.kpi-card p {
  margin: 8px 0 0;
  color: var(--console-text-secondary);
  font-size: 13px;
}

.kpi-card p.positive {
  color: var(--console-primary);
}

.workspace-grid {
  display: grid;
  grid-template-columns: minmax(720px, 1fr) minmax(330px, 410px);
  gap: 20px;
  align-items: start;
}

.dataset-panel {
  min-width: 0;
  overflow: hidden;
}

.panel-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 20px;
  padding: 19px 24px;
  border-bottom: 1px solid var(--console-border);
}

.panel-head h2,
.detail-card h3,
.detail-section h4 {
  margin: 0;
  color: var(--console-text-primary);
}

.panel-head h2 {
  font-size: 20px;
  font-weight: 760;
}

.panel-head p {
  margin: 6px 0 0;
  color: var(--console-text-secondary);
  font-size: 13px;
}

.search-box {
  display: flex;
  align-items: center;
  flex: 0 0 230px;
  gap: 8px;
  height: 36px;
  padding: 0 12px;
  color: var(--console-text-muted);
  background: #fff;
  border: 1px solid var(--console-border-strong);
  border-radius: 9px;
}

.search-box input {
  min-width: 0;
  width: 100%;
  color: var(--console-text-primary);
  background: transparent;
  border: 0;
  outline: 0;
  font-size: 13px;
}

.data-table {
  padding: 0 12px;
}

.table-row {
  display: grid;
  align-items: center;
  width: 100%;
  min-height: 72px;
  gap: 16px;
  padding: 0 12px;
  border: 0;
  border-bottom: 1px solid var(--console-border);
  background: transparent;
  text-align: left;
}

.eval-table .table-row {
  grid-template-columns: minmax(300px, 1.6fr) minmax(140px, 0.75fr) minmax(90px, 0.42fr) minmax(130px, 0.55fr) minmax(90px, 0.4fr) 28px;
}

.candidate-table .table-row {
  grid-template-columns: minmax(320px, 1.45fr) minmax(90px, 0.35fr) minmax(170px, 0.75fr) minmax(90px, 0.38fr) minmax(110px, 0.45fr);
}

.import-table .table-row {
  grid-template-columns: minmax(215px, 1.2fr) minmax(130px, 0.76fr) minmax(56px, 0.28fr) minmax(104px, 0.5fr) minmax(74px, 0.34fr) 22px;
  gap: 10px;
}

.table-head {
  min-height: 48px;
  color: var(--console-text-secondary);
  font-size: 13px;
  font-weight: 700;
}

.table-item {
  cursor: pointer;
  color: var(--console-text-primary);
  border-radius: 0;
  transition: background 0.16s ease, border-color 0.16s ease, box-shadow 0.16s ease;
}

.table-item:hover {
  background: #fbfaf5;
}

.table-item.active {
  margin: -1px 0;
  min-height: 74px;
  background: linear-gradient(90deg, #e9f5f0 0%, #f6fbf8 100%);
  border: 1px solid rgba(47, 109, 85, 0.3);
  border-left: 3px solid var(--console-primary);
  border-radius: 9px;
  box-shadow: 0 6px 16px rgba(47, 109, 85, 0.08);
}

.name-cell,
.check-name {
  display: flex;
  align-items: center;
  min-width: 0;
  gap: 12px;
}

.name-cell strong,
.check-name strong,
.result-cell strong,
.number-cell strong {
  display: block;
  overflow: hidden;
  color: var(--console-text-primary);
  text-overflow: ellipsis;
  white-space: nowrap;
}

.name-cell strong,
.check-name strong {
  font-size: 14px;
}

.name-cell small,
.check-name small,
.stack-cell small,
.result-cell small,
.number-cell small,
.multi-line small {
  display: block;
  margin-top: 5px;
  color: var(--console-text-secondary);
  font-size: 12px;
  line-height: 1.35;
}

.type-icon {
  display: inline-flex;
  flex: 0 0 42px;
  align-items: center;
  justify-content: center;
  width: 42px;
  height: 42px;
  border-radius: 10px;
}

.type-icon.tone-primary,
.check-name i.checked {
  color: var(--console-primary);
  background: var(--console-primary-soft);
}

.type-icon.tone-info {
  color: #3574c8;
  background: #eaf1ff;
}

.type-icon.tone-purple {
  color: #7b55d9;
  background: #f1ebff;
}

.type-icon.tone-warning {
  color: var(--console-warning);
  background: var(--console-warning-soft);
}

.stack-cell {
  display: grid;
  gap: 4px;
  justify-items: start;
}

.number-cell strong,
.result-cell strong {
  font-size: 17px;
  font-variant-numeric: tabular-nums;
}

.more-cell {
  display: flex;
  justify-content: flex-end;
  color: var(--console-text-muted);
}

.check-name i {
  display: inline-flex;
  flex: 0 0 20px;
  align-items: center;
  justify-content: center;
  width: 20px;
  height: 20px;
  color: transparent;
  border: 1px solid var(--console-border-strong);
  border-radius: 5px;
}

.multi-line {
  display: grid;
  gap: 2px;
}

.validation b {
  color: var(--console-primary);
  font-weight: 760;
}

.validation {
  white-space: nowrap;
}

.validation em {
  margin-left: 4px;
  color: var(--console-danger);
  font-style: normal;
  font-weight: 700;
}

.empty-row,
.panel-tip {
  margin: 0;
  color: var(--console-text-secondary);
  font-size: 13px;
}

.empty-row {
  padding: 26px 12px;
}

.panel-tip {
  margin: 14px 22px 20px;
  padding: 12px 16px;
  background: #fbfaf5;
  border: 1px solid var(--console-border);
  border-radius: 9px;
}

.detail-card {
  position: sticky;
  top: 0;
  padding: 20px 22px;
}

.detail-card header {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 12px;
  padding-bottom: 16px;
  border-bottom: 1px solid var(--console-border);
}

.detail-card h3 {
  font-size: 20px;
  font-weight: 760;
  line-height: 1.25;
}

.detail-card header p {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 9px;
  margin: 8px 0 0;
  color: var(--console-text-secondary);
  font-size: 13px;
}

.detail-section {
  padding: 14px 0;
  border-bottom: 1px solid var(--console-border);
}

.detail-section > span,
.metric-box span {
  display: block;
  margin-bottom: 8px;
  color: var(--console-text-secondary);
  font-size: 13px;
  font-weight: 700;
}

.detail-section h4 {
  font-size: 16px;
  line-height: 1.35;
}

.detail-section p {
  margin: 6px 0 0;
  color: var(--console-text-secondary);
  font-size: 13px;
  line-height: 1.55;
}

.detail-section pre {
  margin: 0;
  padding: 10px 12px;
  color: var(--console-text-primary);
  background: #fbfaf5;
  border: 1px solid var(--console-border);
  border-radius: 8px;
  font-family: var(--font-mono, ui-monospace, SFMono-Regular, Consolas, monospace);
  font-size: 12px;
  line-height: 1.55;
  white-space: pre-wrap;
}

.detail-line {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  color: var(--console-text-secondary);
  font-size: 13px;
}

.detail-line.strong b,
.detail-line .success {
  color: var(--console-primary);
}

.detail-line .danger {
  color: var(--console-danger);
}

.segment-bar {
  display: flex;
  height: 8px;
  margin-top: 12px;
  overflow: hidden;
  background: #ece7dc;
  border-radius: 999px;
}

.segment-bar i {
  display: block;
  min-width: 4px;
  height: 100%;
}

.segment-bar .tone-primary,
.legend .tone-primary {
  background: var(--console-primary);
}

.segment-bar .tone-info,
.legend .tone-info {
  background: #86a98e;
}

.segment-bar .tone-neutral,
.legend .tone-neutral {
  background: #cfd7e8;
}

.segment-bar .tone-warning,
.legend .tone-warning {
  background: var(--console-warning);
}

.segment-bar .tone-danger {
  background: #e34b4b;
}

.legend {
  display: flex;
  flex-wrap: wrap;
  gap: 11px 18px;
  margin-top: 10px;
  color: var(--console-text-secondary);
  font-size: 12px;
}

.legend span {
  display: inline-flex;
  align-items: center;
  gap: 7px;
}

.legend i {
  width: 7px;
  height: 7px;
  border-radius: 999px;
}

.metric-box {
  display: grid;
  gap: 4px;
  margin: 14px 0;
  padding: 14px 16px;
  background: #fbfaf5;
  border: 1px solid var(--console-border);
  border-radius: 10px;
}

.metric-box strong {
  color: var(--console-primary);
  font-size: 25px;
  font-weight: 780;
  line-height: 1.1;
  text-align: right;
}

.metric-box p {
  margin: 0;
  color: var(--console-text-secondary);
  font-size: 12px;
}

.detail-actions {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 10px;
  margin-top: 14px;
}

.detail-actions.two {
  grid-template-columns: minmax(0, 1.2fr) minmax(0, 0.9fr);
}

.warning-note {
  margin: 14px 0 0;
  padding: 12px 13px;
  color: #a76705;
  background: #fff8ea;
  border: 1px solid #f0cf98;
  border-radius: 9px;
  font-size: 13px;
  line-height: 1.55;
}

.detail-list {
  display: grid;
  gap: 8px;
  margin: 14px 0 0;
  padding: 0 0 14px;
  border-bottom: 1px solid var(--console-border);
}

.detail-list div {
  display: grid;
  grid-template-columns: 92px minmax(0, 1fr);
  gap: 10px;
}

.detail-list dt {
  color: var(--console-text-secondary);
  font-size: 13px;
}

.detail-list dd {
  min-width: 0;
  margin: 0;
  color: var(--console-text-primary);
  font-size: 13px;
  font-weight: 650;
  word-break: break-word;
}

.mapping-list {
  display: grid;
  gap: 7px;
}

.mapping-list div {
  display: grid;
  grid-template-columns: minmax(68px, 0.8fr) 20px minmax(0, 1fr);
  align-items: center;
  gap: 8px;
}

.mapping-list code,
.mapping-list b {
  min-width: 0;
  padding: 5px 9px;
  overflow: hidden;
  background: #fbfaf5;
  border: 1px solid var(--console-border);
  border-radius: 6px;
  color: var(--console-text-primary);
  font-size: 12px;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.mapping-list span {
  color: var(--console-text-muted);
}

.failure-reasons {
  display: grid;
  gap: 8px;
  margin: 0;
  padding: 0;
  list-style: none;
}

.failure-reasons li {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  color: var(--console-text-secondary);
  font-size: 13px;
}

.failure-reasons li::before {
  content: "";
  flex: 0 0 6px;
  width: 6px;
  height: 6px;
  background: var(--console-danger);
  border-radius: 999px;
}

.failure-reasons span {
  flex: 1;
}

.failure-reasons b {
  color: var(--console-text-primary);
}

.failure-reasons .success-row {
  color: var(--console-primary);
}

.failure-reasons .success-row::before {
  background: var(--console-primary);
}

@media (max-width: 1500px) {
  .datasets-page {
    min-width: 980px;
  }

  .workspace-grid {
    grid-template-columns: minmax(680px, 1fr) minmax(300px, 360px);
  }

  .kpi-card {
    padding: 18px 20px;
  }

  .kpi-card strong {
    font-size: 30px;
  }
}
</style>
