<script setup lang="ts">
import { computed, onMounted, ref } from "vue";

import {
  getAnalysisShadowComparisons,
  getAnalysisShadowDetail,
  getAnalysisShadowSummary,
  getQueryDetail,
  isConsoleApiError,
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

type PageState = "loading" | "ready" | "empty" | "error" | "permission-denied" | "feature-disabled";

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

const state = ref<PageState>("loading");
const errorMessage = ref("");
const summary = ref(emptySummary);
const resultPage = ref(emptyPage);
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

const totalGaps = computed(
  () => summary.value.routing_gaps + summary.value.evidence_gaps + summary.value.analysis_gaps,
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

function verdictTone(value: AnalysisShadowVerdict): "success" | "warning" | "danger" | "neutral" {
  if (value === "shadow_verified") return "success";
  if (value === "shadow_verified_with_limitations" || value === "not_comparable") return "warning";
  if (value === "shadow_error") return "danger";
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
    const [nextSummary, nextPage] = await Promise.all([
      getAnalysisShadowSummary(),
      getAnalysisShadowComparisons({
        page: page.value,
        pageSize: pageSize.value,
        verdict: verdict.value || undefined,
        analysisKind: analysisKind.value || undefined,
        capabilityId: capabilityId.value || undefined,
      }),
    ]);
    summary.value = nextSummary;
    resultPage.value = nextPage;
    state.value = nextPage.total ? "ready" : "empty";
    const nextId = nextPage.items.some((item) => item.comparison_id === selectedId.value)
      ? selectedId.value
      : (nextPage.items[0]?.comparison_id ?? null);
    selectedId.value = nextId;
    if (nextId) await loadDetail(nextId);
    else detail.value = null;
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
  try {
    const nextDetail = await getAnalysisShadowDetail(id);
    detail.value = nextDetail;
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

function selectRecord(item: AnalysisShadowListItem): void {
  void loadDetail(item.comparison_id);
}

function applyFilters(): void {
  page.value = 1;
  void loadPage();
}

function changePage(offset: number): void {
  const next = page.value + offset;
  if (next < 1 || next > resultPage.value.pages) return;
  page.value = next;
  void loadPage();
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
        <label>能力 ID<input v-model="capabilityId" placeholder="knowledge_search"></label>
        <button type="submit" class="primary">应用</button>
      </form>

      <section v-if="state === 'empty'" class="state-panel">
        <strong>暂无 Analysis Shadow 记录</strong>
        <span>新请求进入 EE-13 并形成 Governed Evidence 后会出现在这里。</span>
      </section>

      <div v-else class="workbench">
        <aside class="request-list">
          <header><strong>请求记录</strong><span>{{ resultPage.total }} 条</span></header>
          <button
            v-for="item in resultPage.items"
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
            <small>{{ formatTime(item.created_at) }}</small>
          </button>
          <footer>
            <button type="button" :disabled="page <= 1" @click="changePage(-1)">上一页</button>
            <span>{{ page }} / {{ resultPage.pages }}</span>
            <button type="button" :disabled="page >= resultPage.pages" @click="changePage(1)">下一页</button>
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
.runtime-strip,.filters,.metric-grid article,.request-list,.detail-panel { border: 1px solid var(--console-border); border-radius: var(--console-card-radius); background: var(--console-card-bg); box-shadow: var(--console-card-shadow-soft); }
.runtime-strip { display:flex; justify-content:space-between; align-items:center; gap:16px; padding:12px 15px; margin-bottom:var(--console-section-gap); }
.runtime-strip>div { display:flex; align-items:center; gap:10px; }.runtime-strip span,.request-list span,.request-list small { color:var(--console-text-secondary); font-size:12px; }
.metric-grid { display:grid; grid-template-columns:repeat(5,minmax(0,1fr)); gap:12px; margin-bottom:12px; }
.metric-grid article { display:grid; gap:7px; padding:14px 16px; }.metric-grid span { color:var(--console-text-secondary); font-size:12px; }.metric-grid strong { font-size:24px; }
.filters { display:grid; grid-template-columns:1fr 1fr 1.3fr auto; gap:12px; align-items:end; padding:12px; margin-bottom:12px; }
.filters label { display:grid; gap:6px; color:var(--console-text-secondary); font-size:12px; }.filters input { box-sizing:border-box; min-height:38px; padding:0 10px; border:1px solid var(--console-border-strong); border-radius:8px; background:#fff; }
.primary,.ghost,.request-list footer button { min-height:36px; padding:0 12px; border-radius:8px; border:1px solid var(--console-border-strong); background:#fff; }.primary { color:#fff; background:var(--console-primary); border-color:var(--console-primary); }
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
@media (max-width:1280px) { .metric-grid { grid-template-columns:repeat(3,1fr); }.filters { grid-template-columns:1fr 1fr; }.workbench { grid-template-columns:1fr; }.request-list,.detail-panel { height:auto; min-height:560px; }.pipeline,.three-way,.delivery-compare { grid-template-columns:1fr; }.directive-audit dl { grid-template-columns:repeat(2,minmax(0,1fr)); } }
</style>
