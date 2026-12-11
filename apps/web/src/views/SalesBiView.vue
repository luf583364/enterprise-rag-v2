<script setup lang="ts">
import ConsoleRefreshButton from "@/modules/console/components/ConsoleRefreshButton.vue";
import { computed, onBeforeUnmount, onMounted, ref, watch } from "vue";
import { dataPlatformApi, type DataQueryRule } from "@/api/dataPlatform";
import { IdentityApiError } from "@/api/identity";
import AnswerViewRenderer from "@/components/delivery/AnswerViewRenderer.vue";
import SalesBiDashboard from "@/components/delivery/SalesBiDashboard.vue";
import SalesPublicationControl from "@/components/business/SalesPublicationControl.vue";
import SalesBiMonthlyDetail from "@/components/delivery/SalesBiMonthlyDetail.vue";
import LogisticsBiDashboard from "@/components/delivery/LogisticsBiDashboard.vue";
import PeriodDataDashboard from "@/components/delivery/PeriodDataDashboard.vue";
import BiQueryButton from "@/components/delivery/BiQueryButton.vue";
import type { PeriodGrain } from "@shared/dataPlatform";
import SalesMonthRangePicker from "@/components/delivery/SalesMonthRangePicker.vue";
import AppSelect from "@/components/ui/AppSelect.vue";
import AppDatePicker from "@/components/ui/AppDatePicker.vue";
import { monthInRange, monthValue, parseDateValue, shiftMonth } from "@/components/ui/calendar";
import { useAuthStore } from "@/stores/auth";
import type { DataQueryRequestV1, DataQueryResponseV1, SalesDataRuleId, LogisticsDataRuleId } from "@shared/dataPlatform";

const props = defineProps<{ domain?: "sales" | "logistics" }>();
const logistics = computed(() => props.domain === "logistics");
const domainLabel = computed(() => logistics.value ? "物流" : "销售");
const auth = useAuthStore();
const entries = ref<DataQueryRule[]>([]);
const rules = computed(() => entries.value.filter(r => domainRules.value.includes(r.rule_id)));
const periodRules = computed(() => entries.value.filter(r => logistics.value ? r.rule_id === "period_logistics_overview" : r.rule_id.startsWith("period_sales_")));
const mode = ref<PeriodGrain | "legacy">("day");
const modes = [{ id: "day", label: "日" }, { id: "week", label: "周" }, { id: "month", label: "月" }, { id: "legacy", label: "原月报" }] as const;
const showPeriod = computed(() => periodRules.value.length > 0 && mode.value !== "legacy");
const periodKey = computed(() => JSON.stringify([auth.identityRevision, auth.accessContext?.authorization_revision, periodRules.value]));

const selectedId = ref("");
// Existing LF query contract bounds; the picker derives its years and shortcuts from these.
const periodMin = "2024-01", periodMax = "2025-12";
const startMonth = ref(`${periodMax.slice(0, 4)}-01`);
const endMonth = ref(periodMax);
const result = ref<DataQueryResponseV1 | null>(null);
const comparisonResult = ref<DataQueryResponseV1 | null>(null);
const comparisonError = ref("");
const comparisonStart = computed(() => {
  const month = parseDateValue(`${startMonth.value}-01`);
  const start = month ? monthValue(shiftMonth(month, -5)) : periodMin;
  return start < periodMin ? periodMin : start;
});
const logisticsResults = ref<DataQueryResponseV1[]>([]);
const error = ref("");
const loading = ref(false);
const querying = ref(false);
const checkingAccess = ref(false);
let listController: AbortController | undefined;
let queryController: AbortController | undefined;
let accessController: AbortController | undefined;
let disposed = false;
const domainRules = computed<readonly string[]>(() => logistics.value
  ? ["shipment_count", "delivery_quantity_total"]
  : ["sales_order_count", "sales_amount_total", "sales_actual_payable_total"]);
const canRead = computed(() => auth.isAuthenticated && auth.hasCapability("business.analytics.execute"));
const selected = computed(() => rules.value.find(rule => rule.rule_id === selectedId.value));
const options = computed(() => rules.value.map(rule => ({
  value: rule.rule_id, label: `${rule.display_name}${rule.can_execute ? "" : " · 暂不可查询"}`,
  disabled: !rule.can_execute,
})));
const validPeriod = computed(() => monthInRange(startMonth.value, periodMin, periodMax)
  && monthInRange(endMonth.value, periodMin, periodMax) && startMonth.value <= endMonth.value);
const canQuery = computed(() => canRead.value && selected.value?.can_execute && validPeriod.value && !loading.value && !querying.value && !checkingAccess.value);
const hasMonthlySummary = computed(() => result.value?.answer_view.blocks.some(block => block.kind === "metric_grid" && block.items.some(item => item.metric_id === "monthly_summary.mean")));

function applyPeriod(start: string, end: string): void {
  if (!monthInRange(start, periodMin, periodMax) || !monthInRange(end, periodMin, periodMax) || start > end) return;
  startMonth.value = start; endMonth.value = end;
  void queryData();
}

function selectPeriod(start: string, end: string): void {
  startMonth.value = start; endMonth.value = end;
  void queryData();
}

function clearResult(): void {
  queryController?.abort();
  result.value = null;
  comparisonResult.value = null;
  comparisonError.value = "";
  logisticsResults.value = [];
  querying.value = false;
  error.value = "";
}

function message(caught: unknown): string {
  if (caught instanceof IdentityApiError && /^(?:SALES_PROVIDER_|LF_RUNTIME_|LF_ANALYTICS_|GOVERNED_ANALYTICS_)/.test(caught.code ?? "")) {
    return caught.message;
  }
  if (caught instanceof IdentityApiError && [401, 403].includes(caught.status)) {
    return "登录已失效或当前账号没有此规则的查询权限，请重新登录或联系管理员。";
  }
  if (caught instanceof IdentityApiError && caught.status === 409) return "规则已更新，请刷新规则列表后重新查询。";
  if (caught instanceof IdentityApiError && caught.status === 503) return "数据服务暂不可用，请联系管理员核对服务启用状态和数据来源后重试。";
  if (caught instanceof IdentityApiError && caught.message === "data_query_rule_disabled") return "此查询规则已停用，请刷新规则列表后重新选择。";
  if (caught instanceof IdentityApiError && caught.message === "data_query_rule_not_ready") return "此查询规则的数据来源尚未就绪，请联系管理员核对后重试。";
  return caught instanceof Error ? caught.message : `${domainLabel.value}数据查询失败，请稍后重试。`;
}

async function loadRules(): Promise<void> {
  accessController?.abort(); accessController = undefined; checkingAccess.value = false;
  listController?.abort();
  clearResult();
  entries.value = [];
  selectedId.value = "";
  loading.value = false;
  if (!canRead.value) return;
  const controller = listController = new AbortController();
  loading.value = true;
  try {
    const freshRules = await dataPlatformApi.rules(controller.signal);
    if (controller.signal.aborted) return;
    entries.value = freshRules;
    if (!periodRules.value.some(rule => rule.can_execute)) mode.value = "legacy";
    else if (mode.value === "legacy" && !rules.value.some(rule => rule.can_execute)) mode.value = "day";
    selectedId.value = rules.value.find(rule => rule.rule_id === (logistics.value ? "delivery_quantity_total" : "sales_amount_total") && rule.can_execute)?.rule_id
      ?? rules.value.find(rule => rule.can_execute)?.rule_id ?? "";
  } catch (caught) {
    if (!controller.signal.aborted) error.value = message(caught);
  } finally {
    if (!controller.signal.aborted) loading.value = false;
  }
}

async function queryData(): Promise<void> {
  if (!canQuery.value || !selected.value) return;
  clearResult();
  const queryRules = logistics.value ? rules.value.filter(rule => rule.can_execute) : [selected.value];
  const [endYear, endNumber] = endMonth.value.split("-").map(Number);
  const fields = {
    period_start: `${startMonth.value}-01`,
    period_end_exclusive: `${endNumber === 12 ? endYear + 1 : endYear}-${String(endNumber === 12 ? 1 : endNumber + 1).padStart(2, "0")}-01`,
    granularity: "month" as const,
  };
  const responseSchema = logistics.value ? "logistics-data-result.v1" : "sales-data-result.v1";
  const controller = queryController = new AbortController();
  querying.value = true;
  const queryRule = async (rule: DataQueryRule, periodStart = fields.period_start) => {
    const binding = { ...fields, period_start: periodStart, rule_version: rule.rule_version, definition_hash: rule.definition_hash };
    const input: DataQueryRequestV1 = logistics.value
      ? { ...binding, schema_version: "logistics-data-query.v1", rule_id: rule.rule_id as LogisticsDataRuleId }
      : { ...binding, schema_version: "sales-data-query.v1", rule_id: rule.rule_id as SalesDataRuleId };
    const response = await dataPlatformApi.query(input, controller.signal);
    if (response.schema_version !== responseSchema || response.rule_id !== input.rule_id
      || response.rule_version !== input.rule_version || response.period_start !== input.period_start
      || response.definition_hash !== input.definition_hash
      || response.period_end_exclusive !== input.period_end_exclusive || response.source_id !== rule.source_id
      || response.granularity !== input.granularity || response.answer_view.schema_version !== "answer-view-model.v2") {
      throw new Error("查询结果与当前规则或期间不一致，已停止展示，请刷新后重试。");
    }
    return response;
  };
  try {
    const responses = await Promise.all(queryRules.map(rule => queryRule(rule)));
    if (controller.signal.aborted) return;
    result.value = responses[0] ?? null;
    if (logistics.value) logisticsResults.value = responses;
    if (!logistics.value && startMonth.value === endMonth.value && hasMonthlySummary.value && comparisonStart.value < startMonth.value) {
      try {
        const comparison = await queryRule(queryRules[0]!, `${comparisonStart.value}-01`);
        if (controller.signal.aborted) return;
        if (comparison.answer_view.data_as_of !== result.value?.answer_view.data_as_of) {
          throw new Error("对比数据截止时间与本月不一致，请重新查询。");
        }
        comparisonResult.value = comparison;
      } catch (caught) {
        if (controller.signal.aborted) return;
        if (caught instanceof IdentityApiError && ([401, 403, 409].includes(caught.status)
          || ["data_query_rule_disabled", "data_query_rule_not_ready"].includes(caught.message))) throw caught;
        comparisonError.value = message(caught);
      }
    }
  } catch (caught) {
    if (!controller.signal.aborted) {
      result.value = null;
      comparisonResult.value = null;
      error.value = message(caught);
      controller.abort();
      querying.value = false;
    }
  } finally {
    if (!controller.signal.aborted) querying.value = false;
  }
}

async function recheckAccess(): Promise<void> {
  if (disposed || checkingAccess.value || loading.value || !auth.isAuthenticated) return;
  const controller = accessController = new AbortController();
  const identity = auth.identityRevision;
  const authority = auth.accessContext?.authorization_revision;
  const previousRule = selected.value;
  const previousRules = logistics.value ? rules.value.filter(rule => rule.can_execute) : previousRule ? [previousRule] : [];
  checkingAccess.value = true;
  let timedOut = false;
  const timeout = setTimeout(() => { timedOut = true; controller.abort(); }, 10_000);
  try {
    await auth.loadAccessContext({ signal: controller.signal, silent: true });
    if (controller.signal.aborted || disposed) return;
    if (identity !== auth.identityRevision || !canRead.value) {
      clearResult(); entries.value = []; selectedId.value = "";
      error.value = "当前登录身份或查询权限已变化，请重新登录或联系管理员。";
      return;
    }
    const freshRules = await dataPlatformApi.rules(controller.signal);
    if (controller.signal.aborted || disposed) return;
    const fresh = freshRules.find(rule => rule.rule_id === selectedId.value);
    const unchanged = previousRules.length > 0 && previousRules.every(previous => {
      const current = freshRules.find(rule => rule.rule_id === previous.rule_id);
      return current?.can_execute && previous.definition_hash === current.definition_hash
        && previous.rule_version === current.rule_version && previous.revision === current.revision
        && previous.source_id === current.source_id && previous.source_version === current.source_version;
    })
      && authority === auth.accessContext?.authorization_revision;
    entries.value = freshRules;
    if (!unchanged) {
      clearResult();
      if (!fresh) selectedId.value = "";
      if (previousRule) error.value = "规则或查询权限已更新，原结果已清除，请核对规则后重新查询。";
    }
  } catch (caught) {
    if (!controller.signal.aborted && !disposed) {
      clearResult(); entries.value = []; selectedId.value = ""; error.value = message(caught);
    }
  } finally {
    clearTimeout(timeout);
    if (accessController === controller) {
      checkingAccess.value = false;
      if (timedOut && !disposed) {
        clearResult(); entries.value = []; selectedId.value = "";
        error.value = "查询权限复核超时，原结果已清除，请刷新规则列表后重试。";
      }
    }
  }
}

function recheckVisibleAccess(): void {
  if (document.visibilityState !== "hidden") void recheckAccess();
}

watch([selectedId, startMonth, endMonth], clearResult, { flush: "sync" });
watch([() => auth.identityRevision, () => auth.accessContext?.authorization_revision, canRead, () => props.domain],
  () => { if (!checkingAccess.value) void loadRules(); }, { immediate: true, flush: "sync" });
onMounted(() => {
  if (typeof window === "undefined") return;
  window.addEventListener("focus", recheckVisibleAccess);
  document.addEventListener("visibilitychange", recheckVisibleAccess);
});
onBeforeUnmount(() => {
  disposed = true; accessController?.abort(); listController?.abort(); clearResult();
  if (typeof window !== "undefined") {
    window.removeEventListener("focus", recheckVisibleAccess);
    document.removeEventListener("visibilitychange", recheckVisibleAccess);
  }
});
</script>

<template>
  <main class="sales-bi" :class="{ 'sales-bi--logistics': logistics }" aria-labelledby="sales-bi-title">
    <header class="sales-bi__header">
      <div>
        <p class="eyebrow">知识与数据 / {{ domainLabel }}数据库</p><h1 id="sales-bi-title">{{ logistics ? '物流运营总览' : '销售分析' }}</h1>
        <p>{{ showPeriod ? (logistics ? '按实际出库日查看发货票数和配送量。' : '按订单日期查看销售规模与牌号分布。') : (logistics ? '按实际出库月份查看发货票数与配送量（吨）。' : '查看销售规模、阶段变化与值得关注的月份。') }}</p>
      </div>
      <ConsoleRefreshButton :disabled="!canRead || loading" :loading="loading" label="刷新规则列表" @refresh="loadRules" />
    </header>
    <nav v-if="canRead && periodRules.length" aria-label="分析期间" class="period-modes">
      <button v-for="item in modes" :key="item.id" type="button" :aria-pressed="mode === item.id"
        @click="mode = item.id; clearResult()">{{ item.label }}</button>
    </nav>
    <PeriodDataDashboard v-if="showPeriod && canRead && mode !== 'legacy'" :key="periodKey"
      :rules="periodRules" :grain="mode" :checking="checkingAccess" />
    <template v-else>
    <form v-if="canRead" class="sales-bi__controls" :aria-label="`${domainLabel}数据筛选`" @submit.prevent="queryData">
      <label v-if="!logistics" class="sales-bi__rule">查询规则<AppSelect v-model="selectedId" :options="options" aria-label="查询规则" placeholder="暂无可查询规则" :disabled="loading || !rules.length" /></label>
      <SalesMonthRangePicker
        v-if="!logistics" class="sales-bi__range" :start-month="startMonth" :end-month="endMonth"
        :min="periodMin" :max="periodMax" :disabled="loading || querying || checkingAccess || !selected?.can_execute" @confirm="applyPeriod"
      />
      <template v-else>
        <label class="sales-bi__month">开始月份<AppDatePicker v-model="startMonth" month-only :min="periodMin" :max="periodMax" aria-label="开始月份" /></label>
        <label class="sales-bi__month">结束月份（含当月）<AppDatePicker v-model="endMonth" month-only :min="periodMin" :max="periodMax" aria-label="结束月份（含当月）" /></label>
      </template>
      <BiQueryButton :disabled="!canQuery">{{ querying ? "查询中…" : logistics ? "查询总览" : "查询数据" }}</BiQueryButton>
      <div v-if="logistics" class="sales-bi__shortcuts" aria-label="快捷期间"><button type="button" :disabled="querying || !selected?.can_execute" @click="selectPeriod(`${startMonth.slice(0, 4)}-01`, `${startMonth.slice(0, 4)}-12`)">全年</button><button type="button" :disabled="querying || !selected?.can_execute" @click="selectPeriod(`${startMonth.slice(0, 4)}-01`, `${startMonth.slice(0, 4)}-06`)">上半年</button><button type="button" :disabled="querying || !selected?.can_execute" @click="selectPeriod(`${startMonth.slice(0, 4)}-07`, `${startMonth.slice(0, 4)}-12`)">下半年</button></div>
    </form>
    <p v-if="!canRead" class="sales-bi__state" role="alert">当前账号无权查询{{ domainLabel }}数据，请联系管理员。</p>
    <p v-else-if="error" class="sales-bi__state is-error" role="alert">{{ error }}</p>
    <p v-else-if="loading || querying" class="sales-bi__state" role="status">{{ loading ? '正在读取获准查询规则…' : `正在查询受控${domainLabel}数据…` }}</p>
    <p v-else-if="checkingAccess && !result" class="sales-bi__state" role="status">正在复核查询权限…</p>
    <p v-else-if="!rules.length" class="sales-bi__state" role="status">暂无获准的{{ domainLabel }}查询规则，请联系管理员检查来源和规则授权。</p>
    <p v-else-if="!selected" class="sales-bi__state" role="status">{{ domainLabel }}规则暂未就绪或未启用，请联系管理员核对来源和规则状态。</p>
    <p v-else-if="!validPeriod" class="sales-bi__state is-error" role="alert">请选择 2024 年至 2025 年内的有效月份范围，开始月份不能晚于结束月份。</p>
    <p v-else-if="!result" class="sales-bi__state" role="status">请选择查询条件，点击“{{ logistics ? '查询总览' : '查询数据' }}”后显示结果。</p>
    <SalesPublicationControl v-if="!logistics && !showPeriod && canRead && auth.hasCapability('system.platform.manage') && selected?.rule_id === 'sales_amount_total' && selected.can_execute"
      :key="periodKey" @updated="clearResult(); queryData()" />
    <LogisticsBiDashboard
      v-if="logistics && canRead" :results="logisticsResults" :rules="rules"
      :start-month="startMonth" :end-month="endMonth" :loading="loading || querying" :error="error"
    />
    <details v-if="selected && !logistics" class="sales-bi__context" aria-label="数据范围">
      <summary>{{ selected.display_name }} · {{ startMonth }} 至 {{ endMonth }}<span>查看数据范围与来源</span></summary>
      <strong>{{ selected.display_name }} · 规则 v{{ selected.rule_version }}</strong>
      <span>来源：{{ selected.source_id }} · 查询范围：{{ startMonth }} 至 {{ endMonth }}（含当月） · 按月汇总</span>
      <span>来源版本：{{ selected.source_version || '来源未提供' }} · 来源数据截止：{{ selected.data_as_of || '来源未提供' }}</span>
      <span v-if="result">数据截止：{{ result.answer_view.data_as_of || '来源未提供' }} · 请求编号：{{ result.request_id }}</span>
      <span v-if="comparisonResult">趋势对比范围：{{ comparisonStart }} 至 {{ endMonth }} · 对比请求编号：{{ comparisonResult.request_id }}</span>
      <p>展示口径、单位与限制以服务返回的已验证结果为准。</p>
    </details>
    <section v-if="result && !logistics" class="sales-bi__data" :aria-busy="checkingAccess" :aria-label="`${domainLabel}数据结果`">
      <SalesBiMonthlyDetail v-if="hasMonthlySummary && startMonth === endMonth"
        :view="result.answer_view" :comparison="comparisonResult?.answer_view" :comparison-start="comparisonStart"
        :comparison-loading="querying" :comparison-error="comparisonError" :month="startMonth" :metric-id="selectedId" />
      <SalesBiDashboard v-else-if="hasMonthlySummary" :view="result.answer_view" :metric-id="selectedId" :start-month="startMonth" :end-month="endMonth" @select-period="selectPeriod" />
      <AnswerViewRenderer v-else :view-model="result.answer_view" />
    </section>
    </template>
  </main>
</template>

<style scoped>
.period-modes { display: flex; gap: var(--sp-2); }
.period-modes button[aria-pressed="true"] { background: var(--c-brand-link); color: white; }
.sales-bi { display: flex; flex-direction: column; gap: var(--sp-5); min-height: 100%; padding: var(--workspace-pad-y) var(--workspace-pad-x); background: transparent; }
.sales-bi__header, .sales-bi__controls { display: flex; align-items: center; justify-content: space-between; gap: var(--sp-4); }
.sales-bi__header h1 { margin: var(--sp-1) 0 var(--sp-2); font-size: var(--text-title); }
p { margin: 0; }.eyebrow { color: var(--c-brand-link); font-weight: var(--weight-semibold); }
.sales-bi__header > div > p:last-child, .sales-bi__context > span, .sales-bi__context > p { color: var(--c-text-sub); font-size: var(--text-label); }
button { min-height: 40px; padding: var(--sp-2) var(--sp-4); border: var(--border-width) solid var(--c-border-strong); border-radius: var(--r-md); background: var(--c-surface); color: var(--c-text); font: inherit; }
input { min-height: 40px; }
button { display: inline-flex; align-items: center; justify-content: center; gap: var(--sp-2); cursor: pointer; white-space: nowrap; } button:disabled { opacity: .55; cursor: default; }
button:focus-visible { outline: var(--focus-outline); outline-offset: 3px; }
.sales-bi__controls { flex-wrap: wrap; align-items: end; justify-content: flex-start; border: var(--panel-border); border-radius: var(--r-lg); background: var(--panel-bg); padding: var(--sp-4) var(--sp-5); }.sales-bi__controls label { display: grid; gap: var(--sp-2); font-size: var(--text-label); color: var(--c-text-sub); }.sales-bi__rule { flex: 1 1 240px; max-width: 420px; }
.sales-bi__shortcuts { display: flex; gap: var(--sp-1); margin-left: auto; }.sales-bi__shortcuts button { border-color: transparent; background: transparent; padding-inline: var(--sp-3); font-size: var(--text-label); }.sales-bi__shortcuts button:hover:not(:disabled) { color: var(--c-brand-link); background: var(--c-brand-soft); }
.sales-bi__range { flex: 0 1 360px; }
.sales-bi__month { flex: 0 0 164px; }
.sales-bi__month :deep(.date-picker__trigger) { min-height: 40px; }
.sales-bi__context { color: var(--c-text-sub); font-size: var(--text-caption); }.sales-bi__context > summary { cursor: pointer; }.sales-bi__context > summary span { margin-left: var(--sp-4); color: var(--c-brand-link); }.sales-bi__context > span, .sales-bi__context > strong { display: block; margin-top: var(--sp-2); }.sales-bi__context > summary:focus-visible { outline: var(--focus-outline); outline-offset: 4px; }
.sales-bi__state { padding: var(--sp-5); border: var(--border-width) solid var(--c-border); border-radius: var(--r-md); background: var(--c-surface); }.is-error { color: var(--c-danger); }
.sales-bi__data { min-width: 0; }
</style>
