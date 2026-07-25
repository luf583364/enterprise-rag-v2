<script setup lang="ts">
import { computed, onMounted, ref } from "vue";

import {
  getAnalysisShadowComparisons,
  getAnalysisShadowDetail,
  getAnalysisShadowEvaluationDetail,
  getAnalysisShadowEvaluations,
  getAnalysisShadowEvaluationSummary,
  getAnalysisShadowSummary,
  getQueryDetail,
  isConsoleApiError,
  saveAnalysisShadowReview,
} from "@/modules/console/api";
import StatusBadge from "@/modules/console/components/StatusBadge.vue";
import type { QueryLogRecord } from "@/types/observability";
import type {
  AnalysisKind,
  AnalysisShadowComparisonPage,
  AnalysisShadowComparisonRecord,
  AnalysisShadowComparisonSummary,
  AnalysisShadowListItem,
  AnalysisShadowVerdict,
} from "@shared/analysis-shadow-comparison";
import type {
  AnalysisEvaluationLayer,
  AnalysisShadowEvaluationPage,
  AnalysisShadowEvaluationSummary,
  AnalysisShadowEvaluationView,
  AutomaticAssessmentLayer,
  HumanReviewJudgement,
  HumanReviewStatus,
} from "@shared/analysis-shadow-evaluation";

type PageState = "loading" | "ready" | "empty" | "error" | "permission-denied" | "feature-disabled";
type DisplayItem = {
  comparison_id: string;
  verdict: AnalysisShadowVerdict;
  analysis_kind: AnalysisKind | null;
  capability_id: string;
  evidence_item_count: number;
  verified_claim_count: number;
  created_at: string;
  review_status: HumanReviewStatus | null;
  automatic_outcome: "ready_for_review" | "limited" | "blocked" | null;
};

const emptySummary: AnalysisShadowComparisonSummary = {
  schema_version: "analysis-shadow-comparison-summary.v1",
  total: 0,
  verified: 0,
  limited: 0,
  routing_gaps: 0,
  evidence_gaps: 0,
  analysis_gaps: 0,
  errors: 0,
  updated_at: null,
};
const emptyPage: AnalysisShadowComparisonPage = {
  schema_version: "analysis-shadow-comparison-page.v1",
  items: [],
  page: 1,
  page_size: 20,
  total: 0,
  pages: 0,
};
const emptyEvaluationSummary: AnalysisShadowEvaluationSummary = {
  schema_version: "analysis-shadow-evaluation-summary.v1",
  total: 0,
  pending_review: 0,
  reviewed: 0,
  better: 0,
  equivalent: 0,
  worse: 0,
  not_judged: 0,
  automatic_ready: 0,
  automatic_limited: 0,
  automatic_blocked: 0,
  layer_counts: [],
  updated_at: null,
};
const emptyEvaluationPage: AnalysisShadowEvaluationPage = {
  schema_version: "analysis-shadow-evaluation-page.v1",
  items: [],
  page: 1,
  page_size: 20,
  total: 0,
  pages: 0,
};

const state = ref<PageState>("loading");
const errorMessage = ref("");
const summary = ref(emptySummary);
const resultPage = ref(emptyPage);
const evaluationSummary = ref(emptyEvaluationSummary);
const evaluationPage = ref(emptyEvaluationPage);
const evaluationView = ref<AnalysisShadowEvaluationView | null>(null);
const evaluationAvailable = ref(true);
const evaluationError = ref("");
const detail = ref<AnalysisShadowComparisonRecord | null>(null);
const legacyTrace = ref<QueryLogRecord | null>(null);
const legacyTraceUnavailable = ref(false);
const selectedId = ref<string | null>(null);
const detailBusy = ref(false);
const page = ref(1);
const pageSize = ref(20);
const verdict = ref<AnalysisShadowVerdict | "">("");
const analysisKind = ref<AnalysisKind | "">("");
const capabilityId = ref("");
const reviewStatus = ref<HumanReviewStatus | "">("");
const reviewJudgement = ref<HumanReviewJudgement | "">("");
const faultLayer = ref<AnalysisEvaluationLayer | "">("");
const reviewDraftJudgement = ref<HumanReviewJudgement>("not_judged");
const reviewDraftFaultLayers = ref<AnalysisEvaluationLayer[]>([]);
const reviewDraftNote = ref("");
const reviewBusy = ref(false);
const reviewMessage = ref("");

const totalGaps = computed(
  () => summary.value.routing_gaps + summary.value.evidence_gaps + summary.value.analysis_gaps,
);
const listItems = computed<DisplayItem[]>(() => {
  if (evaluationAvailable.value) {
    return evaluationPage.value.items.map(({ evaluation, review_status }) => ({
      comparison_id: evaluation.comparison_id,
      verdict: evaluation.shadow_verdict,
      analysis_kind: evaluation.analysis_kind,
      capability_id: evaluation.capability_id,
      evidence_item_count: evaluation.metrics.evidence_item_count,
      verified_claim_count: evaluation.metrics.verified_claim_count,
      created_at: evaluation.created_at,
      review_status,
      automatic_outcome: evaluation.automatic_outcome,
    }));
  }
  return resultPage.value.items.map((item) => ({
    ...item,
    review_status: null,
    automatic_outcome: null,
  }));
});
const activeTotal = computed(() =>
  evaluationAvailable.value ? evaluationPage.value.total : resultPage.value.total,
);
const activePages = computed(() =>
  evaluationAvailable.value ? evaluationPage.value.pages : resultPage.value.pages,
);
const snapshot = computed(() => detail.value?.shadow.snapshot ?? null);
const missingDirectiveSubjects = computed(() => {
  if (!detail.value) return [];
  const evidenceSubjects = new Set(detail.value.evidence.subject_refs);
  return detail.value.directive.subject_refs.filter((item) => !evidenceSubjects.has(item));
});
const missingDirectiveDimensions = computed(() => {
  if (!detail.value) return [];
  const evidenceDimensions = new Set(detail.value.evidence.dimension_ids);
  return detail.value.directive.dimension_ids.filter((item) => !evidenceDimensions.has(item));
});

const verdictLabel: Record<AnalysisShadowVerdict, string> = {
  shadow_verified: "验证通过",
  shadow_verified_with_limitations: "带限制通过",
  routing_gap: "路由缺口",
  evidence_gap: "证据缺口",
  analysis_gap: "分析缺口",
  budget_exceeded: "预算超限",
  not_comparable: "暂不可比较",
  shadow_error: "Shadow 异常",
};
const assessmentLayerLabel: Record<AutomaticAssessmentLayer, string> = {
  routing: "Routing",
  evidence: "Evidence",
  analysis: "Analysis",
  delivery: "Delivery",
};
const faultLayerOptions: { value: AnalysisEvaluationLayer; label: string }[] = [
  { value: "routing", label: "Routing" },
  { value: "execution", label: "Execution" },
  { value: "evidence", label: "Evidence" },
  { value: "analysis", label: "Analysis" },
  { value: "delivery", label: "Delivery" },
  { value: "ingestion", label: "Ingestion" },
];

function verdictTone(value: AnalysisShadowVerdict): "success" | "warning" | "danger" | "neutral" {
  if (value === "shadow_verified") return "success";
  if (value === "shadow_verified_with_limitations" || value === "not_comparable") return "warning";
  if (value === "shadow_error") return "danger";
  return "neutral";
}

function assessmentTone(
  value: "pass" | "limited" | "fail" | "not_evaluated",
): "success" | "warning" | "danger" | "neutral" {
  if (value === "pass") return "success";
  if (value === "limited") return "warning";
  if (value === "fail") return "danger";
  return "neutral";
}

onMounted(() => {
  void loadPage();
});

function classify(error: unknown): PageState {
  if (isConsoleApiError(error)) {
    if (error.status === 401 || error.status === 403) return "permission-denied";
    if (error.status === 503) return "feature-disabled";
  }
  return "error";
}

async function loadPage(): Promise<void> {
  state.value = "loading";
  errorMessage.value = "";
  try {
    summary.value = await getAnalysisShadowSummary();
    try {
      const [nextEvaluationSummary, nextEvaluationPage] = await Promise.all([
        getAnalysisShadowEvaluationSummary(),
        getAnalysisShadowEvaluations({
          page: page.value,
          pageSize: pageSize.value,
          reviewStatus: reviewStatus.value || undefined,
          judgement: reviewJudgement.value || undefined,
          faultLayer: faultLayer.value || undefined,
          shadowVerdict: verdict.value || undefined,
          analysisKind: analysisKind.value || undefined,
          capabilityId: capabilityId.value || undefined,
        }),
      ]);
      evaluationAvailable.value = true;
      evaluationError.value = "";
      evaluationSummary.value = nextEvaluationSummary;
      evaluationPage.value = nextEvaluationPage;
    } catch (error) {
      if (!isConsoleApiError(error) || error.status !== 503) throw error;
      evaluationAvailable.value = false;
      evaluationError.value = "FF_V2_ANALYSIS_SHADOW_REVIEW_V1 未启用；当前仅展示第五批对照记录。";
      resultPage.value = await getAnalysisShadowComparisons({
        page: page.value,
        pageSize: pageSize.value,
        verdict: verdict.value || undefined,
        analysisKind: analysisKind.value || undefined,
        capabilityId: capabilityId.value || undefined,
      });
    }
    state.value = activeTotal.value ? "ready" : "empty";
    const nextId = listItems.value.some((item) => item.comparison_id === selectedId.value)
      ? selectedId.value
      : (listItems.value[0]?.comparison_id ?? null);
    selectedId.value = nextId;
    if (nextId) await loadDetail(nextId);
    else {
      detail.value = null;
      evaluationView.value = null;
    }
  } catch (error) {
    state.value = classify(error);
    errorMessage.value = error instanceof Error ? error.message : "Analysis Shadow 接口不可用";
  }
}

async function loadDetail(id: string): Promise<void> {
  selectedId.value = id;
  detailBusy.value = true;
  legacyTrace.value = null;
  legacyTraceUnavailable.value = false;
  evaluationView.value = null;
  reviewMessage.value = "";
  try {
    const nextDetail = await getAnalysisShadowDetail(id);
    detail.value = nextDetail;
    if (evaluationAvailable.value) {
      try {
        evaluationView.value = await getAnalysisShadowEvaluationDetail(id);
        syncReviewDraft();
      } catch (error) {
        if (!isConsoleApiError(error) || error.status !== 503) throw error;
        evaluationAvailable.value = false;
        evaluationError.value = "人工评估接口已关闭；第五批 Shadow 对照仍可查看。";
      }
    }
    try {
      const queryDetail = await getQueryDetail(nextDetail.request_ref.request_id);
      legacyTrace.value = queryDetail.query;
    } catch {
      // Analysis Shadow and the legacy query log have independent retention.
      // A missing legacy preview must not hide the governed shadow record.
      legacyTraceUnavailable.value = true;
    }
  } catch (error) {
    detail.value = null;
    errorMessage.value = error instanceof Error ? error.message : "Analysis Shadow 详情加载失败";
  } finally {
    detailBusy.value = false;
  }
}

function selectRecord(item: AnalysisShadowListItem | DisplayItem): void {
  void loadDetail(item.comparison_id);
}

function applyFilters(): void {
  page.value = 1;
  void loadPage();
}

function changePage(offset: number): void {
  const next = page.value + offset;
  if (next < 1 || next > activePages.value) return;
  page.value = next;
  void loadPage();
}

function syncReviewDraft(): void {
  const review = evaluationView.value?.review;
  reviewDraftJudgement.value = review?.judgement ?? "not_judged";
  reviewDraftFaultLayers.value = [...(review?.fault_layers ?? [])];
  reviewDraftNote.value = review?.note ?? "";
}

function toggleFaultLayer(layer: AnalysisEvaluationLayer): void {
  reviewDraftFaultLayers.value = reviewDraftFaultLayers.value.includes(layer)
    ? reviewDraftFaultLayers.value.filter((item) => item !== layer)
    : [...reviewDraftFaultLayers.value, layer];
}

async function saveReview(): Promise<void> {
  if (!selectedId.value || !evaluationView.value) return;
  reviewBusy.value = true;
  reviewMessage.value = "";
  try {
    await saveAnalysisShadowReview(selectedId.value, {
      judgement: reviewDraftJudgement.value,
      fault_layers: reviewDraftFaultLayers.value,
      note: reviewDraftNote.value,
      expected_revision: evaluationView.value.review?.revision ?? null,
    });
    evaluationView.value = await getAnalysisShadowEvaluationDetail(selectedId.value);
    evaluationSummary.value = await getAnalysisShadowEvaluationSummary();
    syncReviewDraft();
    reviewMessage.value = "复核已保存；数据仅进入控制库，不会自动进入训练集或切换主链路。";
  } catch (error) {
    reviewMessage.value = error instanceof Error ? error.message : "复核保存失败";
  } finally {
    reviewBusy.value = false;
  }
}

function formatTime(value: string | null): string {
  if (!value) return "暂无";
  const date = new Date(value);
  return Number.isNaN(date.getTime())
    ? value
    : date.toLocaleString("zh-CN", { timeZone: "Asia/Shanghai", hour12: false });
}
</script>

<template>
  <div class="analysis-shadow-page">
    <section class="runtime-strip">
      <div>
        <strong>Analysis Shadow v1</strong>
        <span>同一次授权结果 · 只消费 Governed Evidence · 不替换现网答案</span>
      </div>
      <div>
        <span>更新：{{ formatTime(summary.updated_at) }}</span>
        <button type="button" class="ghost" :disabled="state === 'loading'" @click="loadPage">刷新</button>
      </div>
    </section>

    <section v-if="state === 'loading'" class="state-panel" role="status">正在读取 Analysis Shadow 对照…</section>
    <section v-else-if="state === 'permission-denied'" class="state-panel">
      <strong>无权访问 Analysis Shadow</strong><span>该页面只向管理员开放。</span>
    </section>
    <section v-else-if="state === 'feature-disabled'" class="state-panel">
      <strong>Analysis Shadow 未启用</strong><span>请检查 FF_V2_ANALYSIS_SHADOW_V1 并重启 API。</span>
    </section>
    <section v-else-if="state === 'error'" class="state-panel error">
      <strong>Analysis Shadow 接口不可用</strong><span>{{ errorMessage }}</span>
      <button type="button" class="ghost" @click="loadPage">重试</button>
    </section>

    <template v-else>
      <section class="metric-grid" aria-label="Analysis Shadow 总览">
        <article><span>总运行</span><strong>{{ summary.total }}</strong></article>
        <article><span>完整验证</span><strong>{{ summary.verified }}</strong></article>
        <article><span>带限制</span><strong>{{ summary.limited }}</strong></article>
        <article><span>链路缺口</span><strong>{{ totalGaps }}</strong></article>
        <article><span>异常</span><strong>{{ summary.errors }}</strong></article>
        <article v-if="evaluationAvailable"><span>待人工复核</span><strong>{{ evaluationSummary.pending_review }}</strong></article>
        <article v-if="evaluationAvailable"><span>已复核</span><strong>{{ evaluationSummary.reviewed }}</strong></article>
        <article v-if="evaluationAvailable"><span>人工判定更差</span><strong>{{ evaluationSummary.worse }}</strong></article>
      </section>

      <form class="filters" aria-label="Analysis Shadow 筛选" @submit.prevent="applyFilters">
        <label>结论
          <AppSelect
            :model-value="verdict"
            :options="[
              { value: '', label: '全部' },
              ...Object.entries(verdictLabel).map(([value, label]) => ({ value, label })),
            ]"
            size="small"
            aria-label="Analysis Shadow 结论"
            @update:model-value="verdict = $event as AnalysisShadowVerdict | ''"
          />
        </label>
        <label>分析类型
          <AppSelect
            :model-value="analysisKind"
            :options="[
              { value: '', label: '全部' },
              { value: 'grounded_answer', label: '事实回答' },
              { value: 'comparison', label: '对比分析' },
              { value: 'document_analysis', label: '文档分析' },
              { value: 'descriptive_analysis', label: '描述分析' },
              { value: 'report', label: '报告' },
            ]"
            size="small"
            aria-label="Analysis Shadow 分析类型"
            @update:model-value="analysisKind = $event as AnalysisKind | ''"
          />
        </label>
        <label>复核状态
          <AppSelect
            :model-value="reviewStatus"
            :disabled="!evaluationAvailable"
            :options="[
              { value: '', label: '全部' },
              { value: 'pending', label: '待复核' },
              { value: 'reviewed', label: '已复核' },
            ]"
            size="small"
            aria-label="Analysis Shadow 复核状态"
            @update:model-value="reviewStatus = $event as HumanReviewStatus | ''"
          />
        </label>
        <label>人工结论
          <AppSelect
            :model-value="reviewJudgement"
            :disabled="!evaluationAvailable"
            :options="[
              { value: '', label: '全部' },
              { value: 'better', label: 'Shadow 更好' },
              { value: 'equivalent', label: '基本相当' },
              { value: 'worse', label: 'Shadow 更差' },
              { value: 'not_judged', label: '未判定' },
            ]"
            size="small"
            aria-label="Analysis Shadow 人工结论"
            @update:model-value="reviewJudgement = $event as HumanReviewJudgement | ''"
          />
        </label>
        <label>问题归属层
          <AppSelect
            :model-value="faultLayer"
            :disabled="!evaluationAvailable"
            :options="[
              { value: '', label: '全部' },
              ...faultLayerOptions,
            ]"
            size="small"
            aria-label="Analysis Shadow 问题归属层"
            @update:model-value="faultLayer = $event as AnalysisEvaluationLayer | ''"
          />
        </label>
        <label>能力 ID<input v-model="capabilityId" placeholder="knowledge_search"></label>
        <button type="submit" class="primary">应用</button>
      </form>

      <aside v-if="!evaluationAvailable" class="evaluation-disabled">
        <strong>第六批评估与人工复核未启用</strong>
        <span>{{ evaluationError }}</span>
      </aside>

      <section v-if="state === 'empty'" class="state-panel">
        <strong>暂无 Analysis Shadow 记录</strong>
        <span>新请求进入 EE-13 并形成 Governed Evidence 后会出现在这里。</span>
      </section>

      <div v-else class="workbench">
        <aside class="request-list">
          <header><strong>请求记录</strong><span>{{ activeTotal }} 条</span></header>
          <button
            v-for="item in listItems"
            :key="item.comparison_id"
            type="button"
            :class="{ active: selectedId === item.comparison_id }"
            @click="selectRecord(item)"
          >
            <span class="request-head">
              <StatusBadge :tone="verdictTone(item.verdict)">{{ verdictLabel[item.verdict] }}</StatusBadge>
              <small>{{ item.analysis_kind ?? "未解析" }}</small>
            </span>
            <strong>{{ item.capability_id }}</strong>
            <span>Evidence {{ item.evidence_item_count }} · Claims {{ item.verified_claim_count }}</span>
            <small v-if="item.review_status">
              {{ item.automatic_outcome }} · {{ item.review_status === "reviewed" ? "已复核" : "待复核" }}
            </small>
            <small>{{ formatTime(item.created_at) }}</small>
          </button>
          <footer>
            <button type="button" :disabled="page <= 1" @click="changePage(-1)">上一页</button>
            <span>{{ page }} / {{ activePages }}</span>
            <button type="button" :disabled="page >= activePages" @click="changePage(1)">下一页</button>
          </footer>
        </aside>

        <main class="detail-panel" :aria-busy="detailBusy">
          <p v-if="detailBusy" class="detail-state">正在加载完整对照…</p>
          <template v-else-if="detail">
            <header class="detail-head">
              <div>
                <h3>{{ detail.analysis_kind ?? "Analysis Directive 未形成" }}</h3>
                <p class="mono">{{ detail.request_ref.request_id }}</p>
              </div>
              <StatusBadge :tone="verdictTone(detail.verdict)">{{ verdictLabel[detail.verdict] }}</StatusBadge>
            </header>

            <section class="pipeline" aria-label="Evidence 到 Analysis 阶段">
              <article v-for="stage in detail.stages" :key="stage.stage" :class="`s-${stage.status}`">
                <span>{{ stage.stage }}</span><strong>{{ stage.status }}</strong>
                <small>{{ stage.duration_ms }} ms · {{ stage.item_count }} 项</small>
                <code>{{ stage.reason_codes.join(" / ") }}</code>
              </article>
            </section>

            <section class="directive-audit" aria-label="Routing AnalysisDirective 审计">
              <header>
                <div>
                  <h4>Routing → AnalysisDirective</h4>
                  <p>正式意图来自 Routing；Evidence 只负责证明覆盖，不反向改写意图。</p>
                </div>
                <StatusBadge :tone="detail.directive.source === 'routing' ? 'success' : 'warning'">
                  {{ detail.directive.source }}
                </StatusBadge>
              </header>
              <dl>
                <div><dt>分析类型</dt><dd>{{ detail.directive.analysis_kind ?? "未形成" }}</dd></div>
                <div><dt>主体要求</dt><dd>{{ detail.directive.subject_refs.join("、") || "无" }}</dd></div>
                <div><dt>维度策略</dt><dd>{{ detail.directive.dimension_selectors.join("、") || "无" }}</dd></div>
                <div><dt>显式维度</dt><dd>{{ detail.directive.dimension_ids.join("、") || "无" }}</dd></div>
                <div><dt>Evidence 维度</dt><dd>{{ detail.evidence.dimension_ids.join("、") || "无" }}</dd></div>
                <div><dt>时间范围</dt><dd>{{ detail.directive.time_scope ?? "未限定" }}</dd></div>
                <div><dt>缺失主体</dt><dd :class="{ gap: missingDirectiveSubjects.length }">{{ missingDirectiveSubjects.join("、") || "无" }}</dd></div>
                <div><dt>缺失显式维度</dt><dd :class="{ gap: missingDirectiveDimensions.length }">{{ missingDirectiveDimensions.join("、") || "无" }}</dd></div>
              </dl>
              <code>{{ detail.directive.directive_hash ?? detail.directive.reason_codes.join(" / ") }}</code>
            </section>

            <section v-if="evaluationView" class="evaluation-panel" aria-label="Analysis Shadow 自动评估与人工复核">
              <header>
                <div>
                  <h4>AN-06 自动诊断与人工复核</h4>
                  <p>自动诊断只检查契约、覆盖和引用绑定；Delivery 质量必须由人判断。</p>
                </div>
                <StatusBadge
                  :tone="evaluationView.evaluation.automatic_outcome === 'ready_for_review' ? 'success' : evaluationView.evaluation.automatic_outcome === 'limited' ? 'warning' : 'danger'"
                >
                  {{ evaluationView.evaluation.automatic_outcome }}
                </StatusBadge>
              </header>
              <div class="assessment-grid">
                <article
                  v-for="assessment in evaluationView.evaluation.assessments"
                  :key="assessment.layer"
                >
                  <div>
                    <strong>{{ assessmentLayerLabel[assessment.layer] }}</strong>
                    <StatusBadge :tone="assessmentTone(assessment.status)">{{ assessment.status }}</StatusBadge>
                  </div>
                  <code>{{ assessment.reason_codes.join(" / ") }}</code>
                </article>
              </div>
              <dl class="evaluation-metrics">
                <div>
                  <dt>主体覆盖</dt>
                  <dd>{{ evaluationView.evaluation.metrics.requested_subject_coverage.numerator }} / {{ evaluationView.evaluation.metrics.requested_subject_coverage.denominator }}</dd>
                </div>
                <div>
                  <dt>显式维度覆盖</dt>
                  <dd>{{ evaluationView.evaluation.metrics.explicit_dimension_coverage.numerator }} / {{ evaluationView.evaluation.metrics.explicit_dimension_coverage.denominator }}</dd>
                </div>
                <div><dt>共同维度</dt><dd>{{ evaluationView.evaluation.metrics.shared_dimension_count }}</dd></div>
                <div><dt>无证据 Claim</dt><dd>{{ evaluationView.evaluation.metrics.verified_claims_without_evidence_count }}</dd></div>
                <div><dt>支持 / 缺失单元格</dt><dd>{{ evaluationView.evaluation.metrics.supported_cell_count }} / {{ evaluationView.evaluation.metrics.missing_cell_count }}</dd></div>
                <div><dt>分析耗时</dt><dd>{{ evaluationView.evaluation.metrics.total_analysis_duration_ms }} ms</dd></div>
              </dl>
              <form class="review-form" @submit.prevent="saveReview">
                <label>人工结论
                  <AppSelect
                    :model-value="reviewDraftJudgement"
                    :options="[
                      { value: 'better', label: 'Shadow 更好' },
                      { value: 'equivalent', label: '基本相当' },
                      { value: 'worse', label: 'Shadow 更差' },
                      { value: 'not_judged', label: '未判定' },
                    ]"
                    size="small"
                    aria-label="人工复核结论"
                    @update:model-value="reviewDraftJudgement = $event as HumanReviewJudgement"
                  />
                </label>
                <fieldset>
                  <legend>问题归属层（可多选）</legend>
                  <button
                    v-for="option in faultLayerOptions"
                    :key="option.value"
                    type="button"
                    :class="{ selected: reviewDraftFaultLayers.includes(option.value) }"
                    @click="toggleFaultLayer(option.value)"
                  >
                    {{ option.label }}
                  </button>
                </fieldset>
                <label class="review-note">复核备注
                  <textarea
                    v-model="reviewDraftNote"
                    maxlength="2000"
                    placeholder="记录为什么更好、相当或更差；不要粘贴原始数据库行或敏感数据。"
                  />
                </label>
                <div class="review-actions">
                  <span>{{ reviewMessage }}</span>
                  <button type="submit" class="primary" :disabled="reviewBusy">
                    {{ reviewBusy ? "保存中…" : "保存复核" }}
                  </button>
                </div>
              </form>
            </section>

            <section class="three-way">
              <article>
                <h4>现网能力结果</h4>
                <dl>
                  <div><dt>能力</dt><dd>{{ detail.legacy.capability_id }}</dd></div>
                  <div><dt>状态</dt><dd>{{ detail.legacy.result_status }}</dd></div>
                  <div><dt>结果项</dt><dd>{{ detail.legacy.item_count }}</dd></div>
                  <div><dt>数据访问</dt><dd>{{ detail.legacy.data_access_count }}</dd></div>
                  <div><dt>安全指纹</dt><dd class="mono">{{ detail.legacy.result_fingerprint }}</dd></div>
                </dl>
              </article>
              <article>
                <h4>Evidence 输入</h4>
                <dl>
                  <div><dt>充分性</dt><dd>{{ detail.evidence.sufficiency_outcome }}</dd></div>
                  <div><dt>需求 / 证据</dt><dd>{{ detail.evidence.requirement_count }} / {{ detail.evidence.evidence_item_count }}</dd></div>
                  <div><dt>覆盖 / 限制 / 缺失</dt><dd>{{ detail.evidence.covered_requirement_count }} / {{ detail.evidence.limited_requirement_count }} / {{ detail.evidence.missing_requirement_count }}</dd></div>
                  <div><dt>主体 / 维度</dt><dd>{{ detail.evidence.subject_count }} / {{ detail.evidence.dimension_count }}</dd></div>
                  <div><dt>冲突 / 重复组</dt><dd>{{ detail.evidence.conflict_count }} / {{ detail.evidence.duplicate_group_count }}</dd></div>
                </dl>
              </article>
              <article>
                <h4>Analysis Shadow</h4>
                <dl>
                  <div><dt>结果</dt><dd>{{ detail.shadow.outcome }}</dd></div>
                  <div><dt>策略</dt><dd>{{ detail.shadow.strategy_id ?? "未运行" }}</dd></div>
                  <div><dt>验证 / 拒绝</dt><dd>{{ detail.shadow.verified_claim_count }} / {{ detail.shadow.rejected_claim_count }}</dd></div>
                  <div><dt>矩阵 / 计算</dt><dd>{{ detail.shadow.comparison_matrix_count }} / {{ detail.shadow.calculation_count }}</dd></div>
                  <div><dt>限制</dt><dd>{{ detail.shadow.limitation_count }}</dd></div>
                </dl>
              </article>
            </section>

            <section class="delivery-compare" aria-label="现网答案与 Analysis Shadow 对照">
              <article>
                <header>
                  <h4>现网答案预览</h4>
                  <span v-if="legacyTrace">{{ legacyTrace.refused ? "已拒绝" : "已交付" }}</span>
                </header>
                <p v-if="legacyTrace" class="answer-preview">{{ legacyTrace.answer_preview || "现网未保存答案预览。" }}</p>
                <p v-else-if="legacyTraceUnavailable" class="empty-copy">
                  对应 Query Log 已过期或不可用；Shadow 记录仍可独立审计。
                </p>
                <p v-else class="empty-copy">正在读取现网答案预览…</p>
                <small v-if="legacyTrace">
                  route={{ legacyTrace.route }} · T/V/R={{ legacyTrace.table_fact_hits }}/{{ legacyTrace.vector_hits }}/{{ legacyTrace.rerank_hits }}
                </small>
              </article>
              <article>
                <header>
                  <h4>Shadow 验证输出</h4>
                  <span>{{ snapshot?.verified_claims.length ?? 0 }} 条已验证陈述</span>
                </header>
                <div v-if="snapshot?.verified_claims.length" class="shadow-preview">
                  <p v-for="claim in snapshot.verified_claims" :key="claim.claim_id">{{ claim.text }}</p>
                </div>
                <p v-else class="empty-copy">{{ detail.shadow.reason_codes.join(" / ") || "没有可交付的验证结果。" }}</p>
                <small>仅由本次 Governed Evidence 生成；不调用检索、数据库或模型。</small>
              </article>
            </section>

            <section class="snapshot-panel">
              <header><h4>Verified Snapshot（Shadow 调试视图，不是最终交付答案）</h4></header>
              <p v-if="!snapshot" class="empty-copy">{{ detail.shadow.reason_codes.join(" / ") }}</p>
              <template v-else>
                <div v-if="snapshot.verified_claims.length" class="claim-list">
                  <article v-for="claim in snapshot.verified_claims" :key="claim.claim_id">
                    <span>{{ claim.statement_kind }}</span>
                    <p>{{ claim.text }}</p>
                    <small>Evidence：{{ claim.evidence_refs.map((item) => item.evidence_id).join(", ") }}</small>
                  </article>
                </div>
                <div v-for="matrix in snapshot.comparison_matrices" :key="matrix.matrix_id" class="matrix-wrap">
                  <table>
                    <thead><tr><th>主体</th><th>维度</th><th>值</th><th>状态</th><th>Evidence</th></tr></thead>
                    <tbody>
                      <tr v-for="cell in matrix.cells" :key="`${cell.subject_ref}:${cell.dimension_id}`">
                        <td>{{ cell.subject_ref }}</td><td>{{ cell.dimension_id }}</td>
                        <td>{{ cell.value ?? "—" }} {{ cell.unit ?? "" }}</td><td>{{ cell.status }}</td>
                        <td>{{ cell.evidence_ids.join(", ") || "—" }}</td>
                      </tr>
                    </tbody>
                  </table>
                </div>
                <aside v-if="snapshot.limitations.length" class="limitations">
                  <strong>限制</strong><span>{{ snapshot.limitations.join(" / ") }}</span>
                </aside>
              </template>
            </section>
          </template>
        </main>
      </div>
    </template>
  </div>
</template>

<style scoped>
.analysis-shadow-page { --workbench-h: 760px; min-width: 0; color: var(--console-text-primary); }
.runtime-strip,.filters,.metric-grid article,.request-list,.detail-panel,.evaluation-disabled { border: 1px solid var(--console-border); border-radius: var(--console-card-radius); background: var(--console-card-bg); box-shadow: var(--console-card-shadow-soft); }
.runtime-strip { display:flex; justify-content:space-between; align-items:center; gap:16px; padding:12px 15px; margin-bottom:var(--console-section-gap); }
.runtime-strip>div { display:flex; align-items:center; gap:10px; }.runtime-strip span,.request-list span,.request-list small { color:var(--console-text-secondary); font-size:12px; }
.metric-grid { display:grid; grid-template-columns:repeat(4,minmax(0,1fr)); gap:12px; margin-bottom:12px; }
.metric-grid article { display:grid; gap:7px; padding:14px 16px; }.metric-grid span { color:var(--console-text-secondary); font-size:12px; }.metric-grid strong { font-size:24px; }
.filters { display:grid; grid-template-columns:repeat(3,minmax(150px,1fr)) 1.2fr auto; gap:12px; align-items:end; padding:12px; margin-bottom:12px; }
.filters label { display:grid; gap:6px; color:var(--console-text-secondary); font-size:12px; }.filters input { box-sizing:border-box; min-height:38px; padding:0 10px; border:1px solid var(--console-border-strong); border-radius:8px; background:#fff; }
.primary,.ghost,.request-list footer button { min-height:36px; padding:0 12px; border-radius:8px; border:1px solid var(--console-border-strong); background:#fff; }.primary { color:#fff; background:var(--console-primary); border-color:var(--console-primary); }
.evaluation-disabled { display:flex; gap:10px; align-items:center; margin-bottom:12px; padding:11px 13px; color:var(--console-text-secondary); font-size:12px; }
.workbench { display:grid; grid-template-columns:320px minmax(0,1fr); gap:var(--console-section-gap); min-height:0; }
.request-list,.detail-panel { box-sizing:border-box; height:var(--workbench-h); min-height:0; overflow:hidden; }
.request-list { display:flex; flex-direction:column; padding:12px; }.request-list header,.request-list footer,.request-head,.detail-head { display:flex; justify-content:space-between; align-items:center; gap:8px; }
.request-list>button { display:grid; gap:6px; padding:12px; text-align:left; border:1px solid transparent; border-bottom-color:var(--console-border); background:transparent; }.request-list>button.active { border-color:var(--console-primary); border-radius:10px; background:var(--console-primary-soft); }.request-list footer { margin-top:auto; padding-top:10px; }
.detail-panel { display:flex; flex-direction:column; padding:16px 18px; overflow:auto; }.detail-head h3,.detail-head p,h4 { margin:0; }.detail-head p { margin-top:4px; font-size:11px; color:var(--console-text-muted); }
.mono { max-width:460px; overflow:hidden; font-family:var(--font-mono); text-overflow:ellipsis; white-space:nowrap; }
.pipeline { display:grid; grid-template-columns:repeat(5,minmax(0,1fr)); gap:8px; margin:14px 0; }.pipeline article { display:grid; gap:5px; min-width:0; padding:10px; border:1px solid var(--console-border); border-top:3px solid var(--console-primary); border-radius:9px; }.pipeline .s-blocked,.pipeline .s-failed { border-top-color:var(--console-danger); }.pipeline .s-limited,.pipeline .s-unsupported { border-top-color:var(--console-warning); }.pipeline span,.pipeline small { color:var(--console-text-secondary); font-size:11px; }.pipeline code { overflow:hidden; color:var(--console-text-muted); font-size:10px; text-overflow:ellipsis; white-space:nowrap; }
.directive-audit { margin-bottom:12px; padding:13px; border:1px solid var(--console-border); border-radius:10px; background:var(--console-surface-subtle); }
.directive-audit header { display:flex; justify-content:space-between; align-items:flex-start; gap:12px; margin-bottom:10px; }.directive-audit header p { margin:4px 0 0; color:var(--console-text-secondary); font-size:11px; }
.directive-audit dl { display:grid; grid-template-columns:repeat(4,minmax(0,1fr)); gap:8px 12px; margin:0 0 9px; }.directive-audit dl div { min-width:0; }.directive-audit dt { color:var(--console-text-secondary); font-size:11px; }.directive-audit dd { margin:4px 0 0; overflow-wrap:anywhere; font-size:12px; }.directive-audit .gap { color:var(--console-danger); }.directive-audit code { display:block; overflow:hidden; color:var(--console-text-muted); font-size:10px; text-overflow:ellipsis; white-space:nowrap; }
.evaluation-panel { margin-bottom:12px; padding:14px; border:1px solid var(--console-primary); border-radius:10px; background:var(--console-primary-soft); }
.evaluation-panel>header { display:flex; justify-content:space-between; align-items:flex-start; gap:12px; }.evaluation-panel header p { margin:4px 0 0; color:var(--console-text-secondary); font-size:11px; }
.assessment-grid { display:grid; grid-template-columns:repeat(4,minmax(0,1fr)); gap:8px; margin-top:12px; }.assessment-grid article { min-width:0; padding:10px; border:1px solid var(--console-border); border-radius:8px; background:var(--console-card-bg); }.assessment-grid article>div { display:flex; justify-content:space-between; gap:8px; align-items:center; }.assessment-grid code { display:block; margin-top:8px; overflow-wrap:anywhere; color:var(--console-text-muted); font-size:10px; }
.evaluation-metrics { display:grid; grid-template-columns:repeat(3,minmax(0,1fr)); gap:8px 14px; margin:12px 0; padding:11px; border-radius:8px; background:var(--console-card-bg); }.evaluation-metrics div { display:flex; justify-content:space-between; gap:8px; font-size:12px; }.evaluation-metrics dt { color:var(--console-text-secondary); }.evaluation-metrics dd { margin:0; font-weight:600; }
.review-form { display:grid; grid-template-columns:220px minmax(0,1fr); gap:10px 14px; }.review-form>label { display:grid; gap:6px; color:var(--console-text-secondary); font-size:12px; }.review-form fieldset { display:flex; flex-wrap:wrap; gap:6px; margin:0; padding:8px 10px; border:1px solid var(--console-border); border-radius:8px; }.review-form legend { padding:0 5px; color:var(--console-text-secondary); font-size:11px; }.review-form fieldset button { padding:6px 9px; border:1px solid var(--console-border-strong); border-radius:999px; background:#fff; }.review-form fieldset button.selected { color:#fff; border-color:var(--console-primary); background:var(--console-primary); }.review-note { grid-column:1/-1; }.review-note textarea { box-sizing:border-box; min-height:84px; padding:9px 10px; resize:vertical; border:1px solid var(--console-border-strong); border-radius:8px; background:#fff; font:inherit; }.review-actions { grid-column:1/-1; display:flex; justify-content:flex-end; align-items:center; gap:12px; min-height:36px; }.review-actions span { color:var(--console-text-secondary); font-size:11px; }
.three-way { display:grid; grid-template-columns:repeat(3,minmax(0,1fr)); gap:10px; }.three-way>article { padding:13px; border:1px solid var(--console-border); border-radius:10px; background:var(--console-surface-subtle); }.three-way h4 { margin-bottom:9px; }.three-way dl { display:grid; gap:7px; margin:0; }.three-way dl div { display:grid; grid-template-columns:92px minmax(0,1fr); gap:8px; font-size:12px; }.three-way dt { color:var(--console-text-secondary); }.three-way dd { min-width:0; margin:0; }
.delivery-compare { display:grid; grid-template-columns:repeat(2,minmax(0,1fr)); gap:10px; margin-top:12px; }
.delivery-compare>article { min-width:0; padding:14px; border:1px solid var(--console-border); border-radius:10px; background:var(--console-surface-subtle); }
.delivery-compare header { display:flex; justify-content:space-between; align-items:center; gap:12px; margin-bottom:9px; }
.delivery-compare header span,.delivery-compare small { color:var(--console-text-secondary); font-size:11px; }
.answer-preview,.shadow-preview { max-height:220px; overflow:auto; white-space:pre-wrap; }
.answer-preview,.shadow-preview p { margin:0 0 8px; line-height:1.65; }
.snapshot-panel { margin-top:12px; padding:14px; border:1px solid var(--console-border); border-radius:10px; }.snapshot-panel header { margin-bottom:10px; }.claim-list { display:grid; gap:8px; }.claim-list article { padding:10px; border-left:3px solid var(--console-primary); background:var(--console-surface-subtle); }.claim-list p { margin:5px 0; line-height:1.65; }.claim-list span,.claim-list small { color:var(--console-text-secondary); font-size:11px; }
.matrix-wrap { margin-top:10px; overflow:auto; }table { width:100%; border-collapse:collapse; font-size:12px; }th,td { padding:8px 9px; border-bottom:1px solid var(--console-border); text-align:left; white-space:nowrap; }
.limitations { display:grid; gap:5px; margin-top:10px; padding:10px; border:1px solid var(--console-warning); border-radius:8px; color:var(--console-text-secondary); font-size:12px; }
.state-panel,.detail-state { display:grid; place-items:center; gap:8px; min-height:320px; padding:30px; text-align:center; border:1px solid var(--console-border); border-radius:var(--console-card-radius); background:var(--console-card-bg); }.error { color:var(--console-danger); }.empty-copy { color:var(--console-text-secondary); }
@media (max-width:1280px) { .metric-grid { grid-template-columns:repeat(3,1fr); }.filters { grid-template-columns:1fr 1fr; }.workbench { grid-template-columns:1fr; }.request-list,.detail-panel { height:auto; min-height:560px; }.pipeline,.three-way,.delivery-compare,.assessment-grid { grid-template-columns:1fr; }.directive-audit dl,.evaluation-metrics { grid-template-columns:repeat(2,minmax(0,1fr)); }.review-form { grid-template-columns:1fr; }.review-form>* { grid-column:1!important; } }
</style>
