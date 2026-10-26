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
import ConsoleIcon from "@/modules/console/components/ConsoleIcon.vue";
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
const activeView = ref<"review" | "explain">("review");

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

const REVIEW_PAGE_SIZE = 10;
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
      subtitle="审查访问风险，解释用户为什么能够或不能访问资源。"
    >
      <template #actions>
        <span class="readonly-note"><ConsoleIcon name="shield-check" :size="15" />只读诊断</span>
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
      <ConsoleRefreshButton label="重试" @refresh="loadPage" />
    </section>

    <template v-else>
      <details class="readiness panel" :open="readiness?.status === 'NOT_READY'">
        <summary><span>切换就绪状态</span><StatusBadge :tone="readiness?.status === 'READY' ? 'success' : 'warning'">{{ readiness?.status === "READY" ? "可评估切换" : "尚不可切换强制模式" }}</StatusBadge><span class="runtime-mode">当前为{{ displayProtocolValue(readiness?.runtime_mode) }}</span></summary>
        <p>就绪状态由后端评估，不代表已完成切换。此页面不会创建授权、修改组织关系或切换运行模式。</p>
        <div class="blockers">
          <strong>阻断项</strong>
          <ul v-if="readiness?.blocker_codes.length">
            <li v-for="blocker in readiness.blocker_codes" :key="blocker"><code>{{ findingTitle(blocker) }}</code></li>
          </ul>
          <span v-else>当前没有阻断项。</span>
        </div>
      </details>

      <nav class="view-switcher" aria-label="权限诊断视图">
        <button type="button" :aria-pressed="activeView === 'review'" @click="activeView = 'review'"><ConsoleIcon name="shield" :size="17" />风险审查</button>
        <button type="button" :aria-pressed="activeView === 'explain'" @click="activeView = 'explain'"><ConsoleIcon name="scan-search" :size="17" />访问诊断</button>
      </nav>

      <section v-show="activeView === 'explain'" class="workbench" aria-label="访问诊断">
        <form class="panel explain-form" @submit.prevent="submitExplain">
          <header>
            <span class="eyebrow">有效访问解释</span>
            <h2>查询访问权限</h2>
            <p>指定用户和资源，查看后端的实际授权决策。</p>
          </header>
          <label>用户标识<input v-model="userId" autocomplete="off" placeholder="例如：admin 的用户标识"></label>
          <label>资源类型<AppSelect v-model="resourceType" :options="resourceTypeOptions" aria-label="诊断资源类型" /></label>
          <label>{{ resourceType === "DATA_QUERY_RULE" ? "查询规则标识" : resourceType === "DATABASE_SOURCE" ? "数据库来源标识" : "知识库标识" }}<input v-model="knowledgeBaseId" autocomplete="off" :placeholder="resourceType === 'DATA_QUERY_RULE' ? '例如：sales_amount_total' : resourceType === 'DATABASE_SOURCE' ? '例如：sales_db' : '例如：pdf'"></label>
          <label>动作<AppSelect :options="fixedActionOptions" model-value="QUERY" disabled aria-label="诊断动作" /></label>
          <button class="primary" type="submit" :disabled="explainState === 'loading'">
            {{ explainState === "loading" ? "诊断中…" : "开始诊断" }}
          </button>
          <p v-if="explainState === 'error' || explainState === 'permission-denied'" class="form-error" role="alert">{{ explainState === 'permission-denied' ? '当前账号没有查询该访问决策的权限。' : explainMessage }}</p>
        </form>

        <section class="panel explain-result" aria-live="polite">
          <header>
            <span class="eyebrow">决策层级</span>
            <h2>决策解释</h2>
          </header>
          <div v-if="explainState === 'idle'" class="diagnosis-empty"><ConsoleIcon name="scan-search" :size="30" /><strong>等待一次访问诊断</strong><p>填写用户和资源标识后，这里会显示访问结论、判定原因和授权来源。</p><span>支持知识库、数据库来源和数据查询规则</span></div>
          <p v-else-if="explainState === 'loading'" class="empty-copy">正在读取正式授权解释…</p>
          <p v-else-if="explainState === 'error' || explainState === 'permission-denied'" class="empty-copy">本次诊断未取得有效结果，请检查输入或权限后重试。</p>
          <template v-else-if="explain">
            <div class="decision-hero">
              <StatusBadge :tone="decisionTone(explain.decision)">{{ displayProtocolValue(explain.decision) }}</StatusBadge>
              <span>最终来源：{{ explain.effective_decision_source }} · {{ displayProtocolValue(explain.runtime_mode) }}</span>
              <small>授权版本 {{ explain.authorization_revision }}</small>
            </div>
            <dl class="diagnosis-target"><div><dt>用户标识</dt><dd>{{ explain.actor_id }}</dd></div><div><dt>{{ displayProtocolValue(explain.resource_type) }}</dt><dd>{{ explain.resource_id }}</dd></div></dl>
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
            <div v-if="explain.reason_codes.length" class="reason-codes"><strong>原因</strong><code v-for="reason in explain.reason_codes" :key="reason">{{ displayProtocolValue(reason) }}</code></div>
            <div v-if="explain.resource_sources.length" class="reason-codes"><strong>授权来源</strong><span v-for="source in explain.resource_sources" :key="`${source.source_kind}:${source.grant_id}:${source.membership_id ?? ''}`">{{ displayProtocolValue(source.source_kind) }} · {{ source.grant_reason || source.subject_id }}{{ source.valid_until ? ` · 有效至 ${new Date(source.valid_until).toLocaleString()}` : "" }}</span></div>
            <div v-if="explain.data_query_rule?.source_sources.length" class="reason-codes"><strong>数据来源授权依据</strong><span v-for="source in explain.data_query_rule.source_sources" :key="`${source.source_kind}:${source.grant_id}:${source.membership_id ?? ''}`">{{ displayProtocolValue(source.source_kind) }} · {{ source.grant_reason || source.subject_id }}{{ source.valid_until ? ` · 有效至 ${new Date(source.valid_until).toLocaleString()}` : '' }}</span></div>
          </template>
        </section>
      </section>

      <section v-show="activeView === 'review'" class="review-view" aria-label="风险审查">
        <section class="metric-grid" aria-label="访问审查发现汇总">
          <div class="severity-stat"><span class="severity-icon blocker"><ConsoleIcon name="shield" :size="20" /></span><div><span>阻断项</span><strong>{{ review?.summary.BLOCKER ?? 0 }}</strong><small>影响切换评估</small></div></div>
          <div class="severity-stat"><span class="severity-icon high"><ConsoleIcon name="bug" :size="20" /></span><div><span>高风险</span><strong>{{ review?.summary.HIGH ?? 0 }}</strong><small>需要人工复核</small></div></div>
          <div class="severity-stat"><span class="severity-icon warning"><ConsoleIcon name="bell" :size="20" /></span><div><span>警告</span><strong>{{ review?.summary.WARNING ?? 0 }}</strong><small>关注治理问题</small></div></div>
          <div class="severity-stat"><span class="severity-icon info"><ConsoleIcon name="file" :size="20" /></span><div><span>信息</span><strong>{{ review?.summary.INFO ?? 0 }}</strong><small>保留诊断记录</small></div></div>
        </section>
        <section class="panel review-panel">
          <header class="review-header">
            <div><span class="eyebrow">访问审查</span><h2>风险与治理发现</h2><p>选择问题查看影响范围与处理建议；上方数量对应当前已应用的筛选。</p></div>
            <small>评估版本 {{ review?.evaluated_revision ?? "—" }}</small>
          </header>
          <form class="filters" @submit.prevent="loadPage">
            <label>严重级别<AppSelect v-model="severity" :options="SEVERITY_OPTIONS" aria-label="严重级别" /></label>
            <label>问题分类<AppSelect v-model="category" :options="CATEGORY_OPTIONS" aria-label="问题分类" /></label>
            <label>问题编码<input v-model="code" placeholder="请输入英文问题编码"></label>
            <label>用户标识<input v-model="reviewUserId" placeholder="可选"></label>
            <button class="ghost" type="submit">应用筛选</button>
          </form>
          <div v-if="findings.length" class="review-layout">
            <div class="review-list">
              <div class="finding-list-heading" aria-hidden="true"><span>级别</span><span>问题与影响范围</span></div>
              <ul class="finding-list">
                <li v-for="finding in pagedFindings" :key="`${finding.code}-${finding.subject_id ?? ''}-${finding.resource_id ?? ''}`">
                  <button type="button" class="finding-row" :aria-pressed="selectedFinding === finding" @click="selectedFinding = finding">
                    <StatusBadge :tone="severityTone(finding.severity)">{{ displayProtocolValue(finding.severity) }}</StatusBadge>
                    <span class="finding-copy"><strong>{{ findingTitle(finding.code) }}</strong><span class="finding-scope"><span :title="finding.subject_id ?? undefined">对象 {{ describeReference(finding.subject_id) }}</span><span :title="finding.resource_id ?? undefined">资源 {{ describeReference(finding.resource_id) }}</span></span></span>
                    <ConsoleIcon name="chevron-right" :size="16" />
                  </button>
                </li>
              </ul>
            </div>
            <nav v-if="findings.length > REVIEW_PAGE_SIZE" class="review-pagination" aria-label="审查发现分页">
              <span>共 {{ findings.length }} 条，每页 {{ REVIEW_PAGE_SIZE }} 条，第 {{ reviewPage }} / {{ reviewPageCount }} 页</span>
              <div>
                <button type="button" :disabled="reviewPage <= 1" @click="changeReviewPage(reviewPage - 1)">上一页</button>
                <button type="button" :disabled="reviewPage >= reviewPageCount" @click="changeReviewPage(reviewPage + 1)">下一页</button>
              </div>
            </nav>
            <aside class="finding-detail" aria-label="问题详情" aria-live="polite">
              <span class="eyebrow">问题详情</span>
              <div v-if="selectedFinding" class="detail-badges"><StatusBadge :tone="severityTone(selectedFinding.severity)">{{ displayProtocolValue(selectedFinding.severity) }}</StatusBadge><StatusBadge tone="neutral">{{ displayProtocolValue(selectedFinding.category) }}</StatusBadge></div>
              <h3>{{ selectedFinding ? findingTitle(selectedFinding.code) : "选择问题" }}</h3><p>{{ selectedSummary }}</p>
              <template v-if="selectedFinding">
                <div class="recommended-action"><strong>建议操作</strong><p>{{ findingAction(selectedFinding) }}</p></div>
                <dl><div><dt>影响对象标识</dt><dd>{{ describeReference(selectedFinding.subject_id) }}</dd></div><div><dt>资源标识</dt><dd>{{ describeReference(selectedFinding.resource_id) }}</dd></div><div><dt>评估版本</dt><dd>{{ review?.evaluated_revision }}</dd></div></dl>
                <details><summary>技术证据</summary><p class="finding-code">{{ selectedFinding.code }}</p><pre>{{ displayDetails(selectedFinding.evidence) }}</pre></details>
              </template>
            </aside>
          </div>
          <p v-else class="empty-copy">当前筛选条件下没有审查发现。</p>
        </section>
      </section>
    </template>
  </div>
</template>

<style scoped>
.authorization-operations-page, .review-view { display: grid; gap: var(--console-section-gap); min-width: 0; }
.authorization-operations-page { width: 100%; max-width: 1440px; margin: 0 auto; }
.authorization-operations-page :deep(.page-header) { margin-bottom: 4px; }
.panel, .state-panel { min-width: 0; padding: 22px; background: var(--console-card-bg); border: 1px solid var(--console-border); border-radius: var(--console-card-radius); }
.state-panel { display: grid; min-height: 240px; place-content: center; gap: 10px; color: var(--console-text-secondary); text-align: center; }
.state-panel.error, .form-error { color: var(--console-danger); }
.readonly-note { display: inline-flex; align-items: center; gap: 6px; color: var(--console-text-secondary); font-size: var(--text-label); }
button { cursor: pointer; font: inherit; }
.ghost, .primary, .review-pagination button { min-height: 36px; padding: 0 13px; border: 1px solid var(--console-border-strong); border-radius: 8px; background: var(--c-surface); color: var(--console-text-primary); font-size: var(--text-label); font-weight: var(--weight-semibold); }
.primary { color: var(--c-on-brand); background: var(--console-primary); border-color: var(--console-primary); }
button:disabled { opacity: .55; cursor: not-allowed; }
.authorization-operations-page :is(button, input, summary):focus-visible { outline: 2px solid var(--console-primary); outline-offset: 3px; }
.ghost:hover, .review-pagination button:hover:not(:disabled) { background: var(--c-surface-2); }
.eyebrow { display: block; color: var(--console-primary-ink); font-size: var(--text-caption); font-weight: var(--weight-semibold); }
h2, h3 { color: var(--console-text-primary); }
h2 { margin: 6px 0; font-size: var(--text-section); }
.readiness { padding: 16px 20px; }
.readiness summary { color: var(--console-text-primary); cursor: pointer; font-size: var(--text-label); }
.readiness summary > * { margin-right: 14px; vertical-align: middle; }
.runtime-mode { color: var(--console-text-secondary); font-size: var(--text-caption); }
.readiness p, .explain-form header p, .review-header p { margin: 6px 0 0; color: var(--console-text-secondary); font-size: var(--text-label); line-height: 1.65; }
.readiness > p { margin-top: 16px; }
.blockers { margin-top: 12px; display: flex; align-items: baseline; flex-wrap: wrap; gap: 10px; color: var(--console-text-secondary); font-size: var(--text-label); }
.blockers ul { display: flex; flex-wrap: wrap; gap: 8px; margin: 0; padding: 0; list-style: none; }
.blockers code, .reason-codes code { padding: 4px 8px; color: var(--console-danger); background: var(--console-danger-soft); border-radius: 6px; font-family: inherit; font-size: var(--text-label); overflow-wrap: anywhere; }
.view-switcher { display: flex; gap: 24px; border-bottom: 1px solid var(--console-border); }
.view-switcher button { display: inline-flex; align-items: center; gap: 8px; padding: 14px 4px; border: 0; border-bottom: 2px solid transparent; background: transparent; color: var(--console-text-secondary); font-size: var(--text-body); }
.view-switcher button[aria-pressed="true"] { color: var(--console-primary-ink); border-bottom-color: var(--console-primary); font-weight: var(--weight-semibold); }
.metric-grid { display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 14px; }
.severity-stat { display: flex; align-items: flex-start; gap: 14px; padding: 18px; background: var(--console-card-bg); border: 1px solid var(--console-border); border-radius: 12px; }
.severity-icon { display: grid; place-items: center; width: 38px; height: 38px; flex: none; border-radius: 10px; }
.severity-icon.blocker, .severity-icon.high { color: var(--console-danger); background: var(--console-danger-soft); }
.severity-icon.warning { color: var(--console-warning); background: var(--console-warning-soft); }
.severity-icon.info { color: var(--console-primary-ink); background: var(--console-primary-soft); }
.severity-stat > div { display: grid; gap: 4px; }
.severity-stat span:not(.severity-icon) { color: var(--console-text-secondary); font-size: var(--text-label); }
.severity-stat strong { font-size: 28px; font-weight: var(--weight-semibold); font-variant-numeric: tabular-nums; line-height: 1.15; }
.severity-stat small { color: var(--console-text-muted); font-size: var(--text-caption); }
.review-header { display: flex; align-items: flex-start; justify-content: space-between; gap: 14px; }
.review-header > small { flex: none; color: var(--console-text-muted); font-size: var(--text-caption); }
.filters { display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)) auto; gap: 12px; align-items: end; margin: 22px 0; }
.filters label, .explain-form label { display: grid; gap: 8px; color: var(--console-text-secondary); font-size: var(--text-label); }
.filters input, .explain-form input { box-sizing: border-box; width: 100%; min-width: 0; height: 38px; padding: 0 10px; border: 1px solid var(--console-border-strong); border-radius: 8px; color: var(--console-text-primary); background: var(--c-surface); font: inherit; }
.review-layout { display: grid; grid-template-columns: minmax(0, 1.4fr) minmax(290px, .8fr); gap: 16px 22px; align-items: stretch; }
.review-list { display: flex; flex-direction: column; grid-column: 1; grid-row: 1; min-width: 0; }
.finding-list-heading { display: grid; grid-template-columns: 70px minmax(0, 1fr); gap: 12px; padding: 10px 14px; background: var(--c-surface-2); border-radius: 8px 8px 0 0; color: var(--console-text-secondary); font-size: var(--text-caption); }
.finding-list { flex: 1; margin: 0; padding: 0; list-style: none; border: 1px solid var(--console-border); border-top: 0; border-radius: 0 0 8px 8px; overflow: hidden; }
.finding-list li + li { border-top: 1px solid var(--console-border); }
.finding-row { display: grid; grid-template-columns: 70px minmax(0, 1fr) auto; align-items: start; gap: 12px; width: 100%; padding: 14px; border: 0; background: transparent; text-align: left; color: var(--console-text-primary); }
.finding-row > :deep(.badge) { justify-self: start; }
.finding-row > svg { align-self: center; color: var(--console-text-muted); }
.finding-row[aria-pressed="true"] { background: var(--console-primary-soft); box-shadow: inset 3px 0 var(--console-primary); }
.finding-row:hover { background: var(--c-surface-2); }
.finding-row:focus-visible { outline-offset: -3px; }
.finding-copy { display: grid; gap: 7px; min-width: 0; }
.finding-copy strong { font-size: var(--text-label); font-weight: var(--weight-semibold); line-height: 1.5; }
.finding-scope { display: grid; grid-template-columns: minmax(0, 1fr) minmax(0, .7fr); gap: 12px; }
.finding-scope > span { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; color: var(--console-text-muted); font-size: var(--text-caption); }
.review-pagination { display: flex; grid-column: 1; grid-row: 2; align-items: center; justify-content: space-between; flex-wrap: wrap; gap: 12px; color: var(--console-text-secondary); font-size: var(--text-caption); }
.review-pagination > div { display: flex; gap: 8px; }
.finding-detail { grid-column: 2; grid-row: 1; min-width: 0; padding: 20px; border: 1px solid var(--console-border); border-radius: 12px; background: var(--c-surface-2); }
.detail-badges { display: flex; flex-wrap: wrap; gap: 6px; margin-top: 16px; }
.finding-detail h3 { margin: 12px 0 8px; font-size: var(--text-chat); line-height: 1.5; }
.finding-detail p { color: var(--console-text-secondary); font-size: var(--text-label); line-height: 1.7; overflow-wrap: anywhere; }
.recommended-action { margin: 20px 0; padding: 14px; background: var(--console-card-bg); border-radius: 8px; }
.recommended-action strong { color: var(--console-primary-ink); font-size: var(--text-label); }
.recommended-action p { margin: 6px 0 0; }
.finding-detail dl { display: grid; gap: 16px; margin: 0; }
dt { color: var(--console-text-muted); font-size: var(--text-caption); }
dd { margin: 6px 0 0; color: var(--console-text-primary); font-size: var(--text-label); overflow-wrap: anywhere; }
.finding-detail details { margin-top: 20px; padding-top: 16px; border-top: 1px solid var(--console-border); }
.finding-detail summary { color: var(--console-primary-ink); cursor: pointer; font-size: var(--text-label); }
.finding-detail pre { max-height: 220px; overflow: auto; padding: 12px; color: var(--console-text-secondary); background: var(--c-surface); border-radius: 8px; font-family: var(--font-mono); font-size: var(--text-caption); white-space: pre-wrap; overflow-wrap: anywhere; }
.finding-code { font-family: var(--font-mono); }
.workbench { display: grid; grid-template-columns: minmax(280px, .75fr) minmax(0, 1.25fr); align-items: start; gap: 20px; }
.explain-form { display: grid; gap: 18px; }
.explain-form header { margin-bottom: 4px; }
.explain-result { display: grid; gap: 18px; }
.diagnosis-empty { display: grid; place-items: center; align-content: center; gap: 12px; min-height: 320px; color: var(--console-text-secondary); text-align: center; }
.diagnosis-empty > svg { color: var(--console-primary-ink); }
.diagnosis-empty p { max-width: 30em; margin: 0; font-size: var(--text-label); line-height: 1.8; }
.diagnosis-empty > span { font-size: var(--text-caption); color: var(--console-text-muted); }
.empty-copy { margin: 16px 0; color: var(--console-text-secondary); font-size: var(--text-label); line-height: 1.7; }
.form-error { margin: 0; padding: 12px; background: var(--console-danger-soft); border-radius: 8px; }
.decision-hero { display: flex; align-items: center; flex-wrap: wrap; gap: 12px; padding: 14px; background: var(--console-primary-soft); border-radius: 10px; color: var(--console-text-secondary); font-size: var(--text-label); }
.decision-hero small { color: var(--console-text-muted); font-size: var(--text-caption); }
.layer-list, .diagnosis-target { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 12px; margin: 0; }
.layer-list > div { padding: 12px; border: 1px solid var(--console-border); border-radius: 8px; }
.reason-codes { display: flex; align-items: center; flex-wrap: wrap; gap: 8px; overflow-wrap: anywhere; font-size: var(--text-label); }
.reason-codes strong { width: 100%; color: var(--console-text-secondary); }
@media (max-width: 1100px) {
  .filters { grid-template-columns: repeat(2, minmax(0, 1fr)); }
  .filters .ghost { justify-self: start; }
  .review-layout { grid-template-columns: minmax(0, 1fr); }
  .review-list, .review-pagination, .finding-detail { grid-column: auto; grid-row: auto; }
  .workbench { grid-template-columns: minmax(0, 1fr); }
  .metric-grid { grid-template-columns: repeat(2, minmax(0, 1fr)); }
}
@media (max-width: 600px) {
  .panel { padding: 16px; }
  .readiness summary > * { margin-right: 6px; }
  .runtime-mode { display: block; margin-top: 10px; }
  .metric-grid { gap: 10px; }
  .severity-stat { padding: 14px; gap: 8px; }
  .severity-icon { width: 28px; height: 28px; }
  .severity-stat strong { font-size: 24px; }
  .severity-stat small { display: none; }
  .review-header { flex-wrap: wrap; }
  .filters, .layer-list, .diagnosis-target { grid-template-columns: minmax(0, 1fr); }
  .finding-row { grid-template-columns: 55px minmax(0, 1fr) auto; padding: 12px 8px; gap: 8px; }
  .finding-list-heading { grid-template-columns: 55px minmax(0, 1fr); padding-inline: 8px; gap: 8px; }
  .finding-scope { grid-template-columns: minmax(0, 1fr); gap: 4px; }
  .finding-detail { padding: 16px; }
  .view-switcher { gap: 18px; }
}
</style>
