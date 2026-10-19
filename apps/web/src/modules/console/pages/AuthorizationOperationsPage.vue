<script setup lang="ts">
import { computed, onMounted, ref, watch } from "vue";

import {
  explainEffectiveAccess,
  getAccessReview,
  getAuthorizationCutoverReadiness,
  isConsoleApiError,
} from "@/modules/console/api";
import type {
  AccessReviewFinding,
  AccessReviewResponse,
  AuthorizationCutoverReadiness,
  AuthorizationExplainResponse,
  PageState,
} from "@/modules/console/api/types";
import ConsolePageHeader from "@/modules/console/components/ConsolePageHeader.vue";
import ConsoleRefreshButton from "@/modules/console/components/ConsoleRefreshButton.vue";
import MetricCard from "@/modules/console/components/MetricCard.vue";
import StatusBadge from "@/modules/console/components/StatusBadge.vue";
import AppSelect from "@/components/ui/AppSelect.vue";
import {
  CATEGORY_OPTIONS,
  SEVERITY_OPTIONS,
  displayProtocolValue,
  findingAction,
  findingSummary,
  findingTitle,
} from "@/modules/console/pages/authorizationDisplay";

const pageState = ref<PageState>("loading");
const errorMessage = ref("");
const review = ref<AccessReviewResponse | null>(null);
const readiness = ref<AuthorizationCutoverReadiness | null>(null);
const selectedFinding = ref<AccessReviewFinding | null>(null);

const userId = ref("");
const knowledgeBaseId = ref("");
const resourceType = ref<"KNOWLEDGE_BASE" | "DATABASE_SOURCE" | "DATA_QUERY_RULE">("KNOWLEDGE_BASE");
let explainGeneration = 0;
const explain = ref<AuthorizationExplainResponse | null>(null);
const explainState = ref<"idle" | "loading" | "error" | "permission-denied" | "ready">("idle");
const explainMessage = ref("");

const severity = ref("");
const category = ref("");
const code = ref("");
const reviewUserId = ref("");
const resourceTypeOptions = [{ label: "知识库", value: "KNOWLEDGE_BASE" }, { label: "数据库来源", value: "DATABASE_SOURCE" }, { label: "数据查询规则", value: "DATA_QUERY_RULE" }];
const fixedActionOptions = [{ label: "查询", value: "QUERY" }];

const REVIEW_PAGE_SIZE = 20;
const reviewPage = ref(1);
const findings = computed(() => review.value?.findings ?? []);
const reviewPageCount = computed(() => Math.max(1, Math.ceil(findings.value.length / REVIEW_PAGE_SIZE)));
const pagedFindings = computed(() => {
  const start = (reviewPage.value - 1) * REVIEW_PAGE_SIZE;
  return findings.value.slice(start, start + REVIEW_PAGE_SIZE);
});
const selectedSummary = computed(() =>
  selectedFinding.value
    ? findingSummary(selectedFinding.value)
    : "选择一条发现查看证据与建议操作。",
);

onMounted(() => {
  void loadPage();
});
watch([userId, knowledgeBaseId, resourceType], () => {
  explainGeneration++;
  explain.value = null;
  explainState.value = "idle";
  explainMessage.value = "";
});

async function loadPage(): Promise<void> {
  pageState.value = "loading";
  errorMessage.value = "";
  try {
    const [nextReview, nextReadiness] = await Promise.all([
      getAccessReview({
        severity: severity.value,
        category: category.value,
        code: code.value,
        user_id: reviewUserId.value,
      }),
      getAuthorizationCutoverReadiness(),
    ]);
    review.value = nextReview;
    readiness.value = nextReadiness;
    reviewPage.value = 1;
    selectedFinding.value = nextReview.findings[0] ?? null;
    pageState.value = nextReview.findings.length ? "ready" : "empty";
  } catch (error) {
    pageState.value = isConsoleApiError(error) && error.kind === "permission-denied" ? "permission-denied" : "error";
    errorMessage.value = "加载授权运营数据失败，请稍后重试。";
  }
}

async function submitExplain(): Promise<void> {
  if (!userId.value.trim() || !knowledgeBaseId.value.trim()) {
    explainState.value = "error";
    explainMessage.value = "请输入用户标识和资源标识。";
    return;
  }
  explainState.value = "loading";
  explain.value = null;
  explainMessage.value = "";
  const generation = ++explainGeneration;
  try {
    const response = await explainEffectiveAccess({
      user_id: userId.value.trim(),
      resource_type: resourceType.value,
      resource_id: knowledgeBaseId.value.trim(),
      action: "QUERY",
    });
    if (generation !== explainGeneration) return;
    explain.value = response;
    explainState.value = "ready";
  } catch (error) {
    if (generation !== explainGeneration) return;
    explainState.value = isConsoleApiError(error) && error.kind === "permission-denied" ? "permission-denied" : "error";
    explainMessage.value = "权限诊断失败，请稍后重试。";
  }
}

function severityTone(value: string): "danger" | "warning" | "info" | "neutral" {
  if (value === "BLOCKER" || value === "HIGH") return "danger";
  if (value === "WARNING") return "warning";
  if (value === "INFO") return "info";
  return "neutral";
}

function decisionTone(value: string | null | undefined): "success" | "danger" | "neutral" {
  if (value === "ALLOW") return "success";
  if (value === "DENY") return "danger";
  return "neutral";
}

function describeReference(value: string | null): string {
  if (value === null) return "-";
  return value;
}

function displayDetails(value: string[]): string {
  return JSON.stringify(value, null, 2);
}

function changeReviewPage(nextPage: number): void {
  const safePage = Math.min(Math.max(1, nextPage), reviewPageCount.value);
  if (safePage === reviewPage.value) return;
  reviewPage.value = safePage;
  selectedFinding.value = pagedFindings.value[0] ?? null;
}
</script>

<template>
  <div class="authorization-operations-page">
    <ConsolePageHeader
      crumb="系统治理"
      title="权限诊断"
      subtitle="只读解释当前授权决策、审查控制面风险，并展示后端计算的切换就绪状态。此页面不会创建授权、修改组织关系或切换运行模式。"
    >
      <template #actions>
        <StatusBadge :tone="readiness?.status === 'READY' ? 'success' : 'danger'">
          {{ displayProtocolValue(readiness?.status ?? "LOADING") }}
        </StatusBadge>
        <ConsoleRefreshButton :loading="pageState === 'loading'" @refresh="loadPage" />
      </template>
    </ConsolePageHeader>

    <section v-if="pageState === 'loading'" class="state-panel">正在读取授权运营视图…</section>
    <section v-else-if="pageState === 'permission-denied'" class="state-panel">
      当前账号没有读取授权诊断的权限。
    </section>
    <section v-else-if="pageState === 'error'" class="state-panel error">
      <strong>授权运营接口不可用</strong>
      <span>{{ errorMessage }}</span>
      <button type="button" class="ghost" @click="loadPage">重试</button>
    </section>

    <template v-else>
      <section class="metric-grid" aria-label="访问审查发现汇总">
        <MetricCard icon="shield" label="阻断项" :value="String(review?.summary.BLOCKER ?? 0)" delta="后端正式审查" tone="danger" />
        <MetricCard icon="bug" label="高风险" :value="String(review?.summary.HIGH ?? 0)" delta="需要人工复核" tone="warning" />
        <MetricCard icon="route" label="警告" :value="String(review?.summary.WARNING ?? 0)" delta="治理提醒" tone="blue" />
        <MetricCard icon="file" label="信息" :value="String(review?.summary.INFO ?? 0)" delta="只读诊断记录" tone="success" />
      </section>

      <section class="readiness panel" aria-labelledby="readiness-heading">
        <div>
          <span class="eyebrow">切换就绪状态</span>
          <h2 id="readiness-heading">{{ readiness?.status === "READY" ? "可评估切换" : "尚不可切换强制模式" }}</h2>
          <p>运行模式由后端控制面与当前部署配置共同决定；此页面不会修改运行模式。</p>
        </div>
        <div class="blockers">
          <strong>阻断项</strong>
          <ul v-if="readiness?.blocker_codes.length">
            <li v-for="blocker in readiness.blocker_codes" :key="blocker"><code>{{ findingTitle(blocker) }}</code></li>
          </ul>
          <span v-else>当前没有阻断项。</span>
        </div>
      </section>

      <section class="workbench">
        <form class="panel explain-form" @submit.prevent="submitExplain">
          <header>
            <span class="eyebrow">有效访问解释</span>
            <h2>查询一项实际访问决策</h2>
            <p>管理员输入对象后，由后端复用正式授权服务进行只读解释。</p>
          </header>
          <label>用户标识<input v-model="userId" autocomplete="off" placeholder="例如：admin 的用户标识"></label>
          <label>资源类型<AppSelect v-model="resourceType" :options="resourceTypeOptions" /></label>
          <label>{{ resourceType === "DATA_QUERY_RULE" ? "查询规则标识" : resourceType === "DATABASE_SOURCE" ? "数据库来源标识" : "知识库标识" }}<input v-model="knowledgeBaseId" autocomplete="off" :placeholder="resourceType === 'DATA_QUERY_RULE' ? '例如：sales_amount_total' : resourceType === 'DATABASE_SOURCE' ? '例如：sales_db' : '例如：pdf'"></label>
          <label>动作<AppSelect :options="fixedActionOptions" model-value="QUERY" disabled /></label>
          <button class="primary" type="submit" :disabled="explainState === 'loading'">
            {{ explainState === "loading" ? "诊断中…" : "开始诊断" }}
          </button>
          <p v-if="explainState === 'error' || explainState === 'permission-denied'" class="form-error">{{ explainMessage }}</p>
        </form>

        <section class="panel explain-result" aria-live="polite">
          <header>
            <span class="eyebrow">决策层级</span>
            <h2>决策解释</h2>
          </header>
          <p v-if="explainState === 'idle'" class="empty-copy">提交用户与知识库、数据库来源或查询规则后，显示当前有效决策及授权来源。</p>
          <p v-else-if="explainState === 'loading'" class="empty-copy">正在读取正式授权解释…</p>
          <template v-else-if="explain">
            <div class="decision-hero">
              <StatusBadge :tone="decisionTone(explain.decision)">{{ displayProtocolValue(explain.decision) }}</StatusBadge>
              <span>最终来源：{{ explain.effective_decision_source }} · {{ displayProtocolValue(explain.runtime_mode) }}</span>
              <small>授权版本 {{ explain.authorization_revision }}</small>
            </div>
            <dl class="layer-list">
              <div><dt>账户</dt><dd>{{ displayProtocolValue(explain.account_status) }}</dd></div>
              <div><dt>功能权限</dt><dd><StatusBadge :tone="explain.functional_capability_allowed ? 'success' : 'danger'">{{ displayProtocolValue(explain.functional_capability_allowed ? "ALLOW" : "DENY") }}</StatusBadge></dd></div>
              <div><dt>组织关系</dt><dd>{{ explain.memberships.length }} 项成员关系</dd></div>
              <div v-if="explain.resource_type === 'KNOWLEDGE_BASE'"><dt>资源授权 / V1</dt><dd><StatusBadge :tone="explain.v1_allowed ? 'success' : 'danger'">{{ displayProtocolValue(explain.v1_allowed ? "ALLOW" : "DENY") }}</StatusBadge></dd></div>
              <div><dt>资源授权 / V2</dt><dd><StatusBadge :tone="explain.v2_allowed ? 'success' : 'danger'">{{ displayProtocolValue(explain.v2_allowed ? "ALLOW" : "DENY") }}</StatusBadge></dd></div>
              <div><dt>资源可用性</dt><dd><StatusBadge :tone="explain.resource_available ? 'success' : 'danger'">{{ displayProtocolValue(explain.resource_available ? "AVAILABLE" : "UNAVAILABLE") }}</StatusBadge></dd></div>
              <template v-if="explain.data_query_rule">
                <div><dt>来源授权</dt><dd>{{ explain.data_query_rule.source_id }} · {{ explain.data_query_rule.source_authorized ? '已授权' : '未授权' }}</dd></div>
                <div><dt>规则授权</dt><dd>{{ explain.data_query_rule.rule_authorized ? '已授权' : '未授权' }} · {{ explain.data_query_rule.enabled ? '已启用' : '已停用' }}</dd></div>
              </template>
            </dl>
            <div class="reason-codes"><strong>原因</strong><code v-for="reason in explain.reason_codes" :key="reason">{{ displayProtocolValue(reason) }}</code></div>
            <div v-if="explain.resource_sources.length" class="reason-codes"><strong>授权来源</strong><span v-for="source in explain.resource_sources" :key="`${source.source_kind}:${source.grant_id}:${source.membership_id ?? ''}`">{{ displayProtocolValue(source.source_kind) }} · {{ source.grant_reason || source.subject_id }}{{ source.valid_until ? ` · 有效至 ${new Date(source.valid_until).toLocaleString()}` : "" }}</span></div>
            <div v-if="explain.data_query_rule?.source_sources.length" class="reason-codes"><strong>数据来源授权依据</strong><span v-for="source in explain.data_query_rule.source_sources" :key="`${source.source_kind}:${source.grant_id}:${source.membership_id ?? ''}`">{{ displayProtocolValue(source.source_kind) }} · {{ source.grant_reason || source.subject_id }}{{ source.valid_until ? ` · 有效至 ${new Date(source.valid_until).toLocaleString()}` : '' }}</span></div>
          </template>
        </section>
      </section>

      <section class="panel review-panel">
        <header class="review-header">
          <div><span class="eyebrow">访问审查</span><h2>控制面发现</h2><p>筛选条件传给后端；列表与严重度汇总均为后端只读审查结果。</p></div>
          <small>评估版本 {{ review?.evaluated_revision ?? "—" }}</small>
        </header>
        <form class="filters" @submit.prevent="loadPage">
          <label>严重级别<AppSelect v-model="severity" :options="SEVERITY_OPTIONS" /></label>
          <label>问题分类<AppSelect v-model="category" :options="CATEGORY_OPTIONS" /></label>
          <label>问题编码<input v-model="code" placeholder="请输入英文问题编码"></label>
          <label>用户标识<input v-model="reviewUserId" placeholder="可选"></label>
          <button class="ghost" type="submit">应用筛选</button>
        </form>
        <div v-if="findings.length" class="review-layout">
          <div class="review-list">
            <div class="table-wrap"><table><thead><tr><th>严重级别</th><th>问题</th><th>影响对象</th><th>资源</th></tr></thead><tbody><tr v-for="finding in pagedFindings" :key="`${finding.code}-${finding.subject_id ?? ''}-${finding.resource_id ?? ''}`" :class="{ selected: selectedFinding === finding }" @click="selectedFinding = finding"><td><StatusBadge :tone="severityTone(finding.severity)">{{ displayProtocolValue(finding.severity) }}</StatusBadge></td><td><strong>{{ findingTitle(finding.code) }}</strong><small>{{ findingSummary(finding) }}</small></td><td>{{ describeReference(finding.subject_id) }}</td><td>{{ describeReference(finding.resource_id) }}</td></tr></tbody></table></div>
            <nav v-if="findings.length > REVIEW_PAGE_SIZE" class="review-pagination" aria-label="审查发现分页">
              <span>共 {{ findings.length }} 条，每页 {{ REVIEW_PAGE_SIZE }} 条，第 {{ reviewPage }} / {{ reviewPageCount }} 页</span>
              <div>
                <button type="button" :disabled="reviewPage <= 1" @click="changeReviewPage(reviewPage - 1)">上一页</button>
                <button type="button" :disabled="reviewPage >= reviewPageCount" @click="changeReviewPage(reviewPage + 1)">下一页</button>
              </div>
            </nav>
          </div>
          <aside class="finding-detail"><StatusBadge v-if="selectedFinding" :tone="severityTone(selectedFinding.severity)">{{ displayProtocolValue(selectedFinding.category) }}</StatusBadge><h3>{{ selectedFinding ? findingTitle(selectedFinding.code) : "选择问题" }}</h3><p>{{ selectedSummary }}</p><template v-if="selectedFinding"><dl><div><dt>建议操作</dt><dd>{{ findingAction(selectedFinding) }}</dd></div><div><dt>评估版本</dt><dd>{{ review?.evaluated_revision }}</dd></div></dl><details><summary>技术证据</summary><pre>{{ displayDetails(selectedFinding.evidence) }}</pre></details></template></aside>
        </div>
        <p v-else class="empty-copy">当前筛选条件下没有审查发现。</p>
      </section>
    </template>
  </div>
</template>

<style scoped>
.authorization-operations-page { display: grid; gap: var(--console-section-gap); }
.metric-grid { display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: var(--console-section-gap); }
.panel,.state-panel { min-width: 0; padding: 18px; background: var(--console-card-bg); border: 1px solid var(--console-border); border-radius: var(--console-card-radius); box-shadow: var(--console-card-shadow-soft); }
.state-panel { display: grid; min-height: 240px; place-content: center; gap: 10px; color: var(--console-text-secondary); text-align: center; }.state-panel.error { color: var(--console-danger); }
.ghost,.primary { min-height: 36px; padding: 0 13px; border-radius: 8px; font-size: var(--text-caption); font-weight: var(--weight-semibold); }.ghost { border: 1px solid var(--console-border-strong); color: var(--console-text-secondary); background: #fff; }.primary { border: 0; color: var(--c-on-brand); background: var(--console-primary); }.primary:disabled { opacity: .55; }
.eyebrow { display: block; color: var(--console-primary-ink); font-size: var(--text-caption); font-weight: var(--weight-semibold); letter-spacing: .1em; }.readiness { display: grid; grid-template-columns: minmax(0, 1fr) minmax(300px, .8fr); gap: 24px; background: linear-gradient(110deg, var(--console-card-bg), var(--console-primary-soft)); }.readiness h2,.explain-form h2,.explain-result h2,.review-panel h2,.finding-detail h3 { margin: 6px 0; color: var(--console-text-primary); }.readiness p,.explain-form p,.review-header p { margin: 0; color: var(--console-text-secondary); font-size: var(--text-caption); line-height: 1.65; }.blockers { padding: 12px; background: rgba(255,255,255,.64); border: 1px solid var(--console-border); border-radius: 10px; }.blockers ul { display: grid; gap: 6px; margin: 8px 0 0; padding: 0; list-style: none; }.blockers code,.reason-codes code { padding: 3px 6px; color: var(--console-danger); background: var(--console-danger-soft); border-radius: 5px; font-size: var(--text-caption); overflow-wrap: anywhere; }
.workbench { display: grid; grid-template-columns: minmax(280px, .78fr) minmax(0, 1.22fr); gap: var(--console-section-gap); }.explain-form { display: grid; align-content: start; gap: 12px; }.explain-form label,.filters label { display: grid; gap: 6px; color: var(--console-text-secondary); font-size: var(--text-caption); font-weight: var(--weight-semibold); }.explain-form input,.explain-form select,.filters input,.filters select { height: 36px; padding: 0 10px; color: var(--console-text-primary); border: 1px solid var(--console-border-strong); border-radius: 8px; background: #fff; }.explain-form select:disabled { color: var(--console-text-muted); background: var(--console-surface-subtle); }.form-error { padding: 9px; color: var(--console-danger) !important; background: var(--console-danger-soft); border-radius: 8px; }.explain-result { display: grid; align-content: start; gap: 14px; }.empty-copy { margin: 18px 0; color: var(--console-text-muted); font-size: var(--text-label); line-height: 1.65; }.decision-hero { display: flex; align-items: center; flex-wrap: wrap; gap: 9px; padding: 12px; background: var(--console-surface-subtle); border: 1px solid var(--console-border); border-radius: 10px; color: var(--console-text-secondary); font-size: var(--text-caption); }.decision-hero small { margin-left: auto; color: var(--console-text-muted); }.layer-list { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 8px; margin: 0; }.layer-list div,.finding-detail dl div { padding: 9px 10px; background: var(--console-surface-subtle); border-radius: 8px; }.layer-list dt,.finding-detail dt { color: var(--console-text-muted); font-size: var(--text-caption); }.layer-list dd,.finding-detail dd { margin: 6px 0 0; color: var(--console-text-primary); font-size: var(--text-caption); }.reason-codes { display: flex; align-items: center; flex-wrap: wrap; gap: 6px; }.reason-codes strong { margin-right: 3px; color: var(--console-text-secondary); font-size: var(--text-caption); }
.review-header { display: flex; align-items: flex-start; justify-content: space-between; gap: 14px; }.review-header small { color: var(--console-text-muted); font-family: var(--font-mono); font-size: var(--text-caption); }.filters { display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)) auto; gap: 10px; align-items: end; margin: 16px 0; padding: 12px; background: var(--console-surface-subtle); border-radius: 10px; }.review-layout { display: grid; grid-template-columns: minmax(0, 1fr) minmax(250px, .48fr); gap: 14px; }.review-list { min-width: 0; }.table-wrap { overflow: auto; border: 1px solid var(--console-border); border-radius: 10px; } table { width: 100%; border-collapse: collapse; font-size: var(--text-caption); } th,td { padding: 11px; text-align: left; vertical-align: top; border-bottom: 1px solid var(--console-border); } th { color: var(--console-text-muted); background: var(--console-surface-subtle); font-size: var(--text-caption); } tbody tr { cursor: pointer; } tbody tr:hover,tbody tr.selected { background: var(--console-primary-soft); } td strong,td small { display: block; } td strong { color: var(--console-text-primary); font-size: var(--text-caption); } td small { margin-top: 4px; color: var(--console-text-muted); line-height: 1.45; }.review-pagination { display: flex; align-items: center; justify-content: space-between; flex-wrap: wrap; gap: 10px; margin-top: 12px; color: var(--console-text-secondary); font-size: var(--text-caption); }.review-pagination > div { display: flex; gap: 6px; }.review-pagination button { min-height: 30px; padding: 0 10px; color: var(--console-text-secondary); border: 1px solid var(--console-border-strong); border-radius: 7px; background: #fff; font-size: var(--text-caption); font-weight: var(--weight-semibold); }.review-pagination button:hover:not(:disabled) { color: var(--console-primary-ink); border-color: var(--console-primary); }.review-pagination button:focus-visible { outline: 2px solid var(--console-primary); outline-offset: 2px; }.review-pagination button:disabled { cursor: not-allowed; opacity: .5; }.finding-detail { align-self: start; padding: 14px; border: 1px solid var(--console-border); border-radius: 10px; background: var(--console-surface-subtle); }.finding-detail h3 { font-size: var(--text-body); }.finding-detail p { color: var(--console-text-secondary); font-size: var(--text-caption); line-height: 1.6; }.finding-detail dl { display: grid; gap: 8px; }.finding-detail details { margin-top: 12px; }.finding-detail summary { color: var(--console-primary-ink); cursor: pointer; font-size: var(--text-caption); font-weight: var(--weight-semibold); }.finding-detail pre { max-height: 190px; overflow: auto; padding: 9px; color: var(--console-text-secondary); background: #fff; border-radius: 7px; font-family: var(--font-mono); font-size: var(--text-caption); line-height: 1.5; white-space: pre-wrap; }
@media (max-width: 1200px) { .workbench,.review-layout,.readiness { grid-template-columns: 1fr; }.filters { grid-template-columns: repeat(2, minmax(0, 1fr)); }.filters .ghost { width: max-content; } }
@media (max-width: 760px) { .metric-grid,.layer-list,.filters { grid-template-columns: 1fr; }.decision-hero small { width: 100%; margin-left: 0; }.review-header { display: grid; } }
</style>
