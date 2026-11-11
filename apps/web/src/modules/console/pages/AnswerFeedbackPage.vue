<script setup lang="ts">
import { computed, ref, watch } from "vue";
import { MessageSquareText } from "@lucide/vue";
import type { FeedbackReviewPage, FeedbackReviewItem, FeedbackValue } from "@shared/message-feedback";
import ConsolePageHeader from "../components/ConsolePageHeader.vue";
import ConsoleRefreshButton from "../components/ConsoleRefreshButton.vue";
import StatusBadge from "../components/StatusBadge.vue";
import AppSelect from "@/components/ui/AppSelect.vue";
import { consoleFetchJson } from "../api/client";
import { getQueryDetail } from "../api";
import type { QueryDetail } from "../api/types";
import { formatDateTime24 } from "@/utils/dateTime";
import { feedbackReasons } from "@/utils/feedbackReasons";
import { useAuthStore } from "@/stores/auth";

const auth = useAuthStore();
const days = ref(7);
const filter = ref<FeedbackValue | "">("");
const options = [
  { value: "", label: "有效评价" }, { value: "like", label: "赞" },
  { value: "dislike", label: "踩" }, { value: "withdrawn", label: "已撤销" },
] as const;
const labels = { like: "赞", dislike: "踩", withdrawn: "已撤销" };
const page = ref(1);
const pageSize = 20;
const result = ref<FeedbackReviewPage>();
const error = ref("");
const revision = ref(0);
const selected = ref<FeedbackReviewItem>();
const conversation = ref<QueryDetail["conversation"]>();
const detailError = ref("");
const canReadTrace = computed(() => auth.hasCapability("system.audit.read"));
const valid = computed(() => (result.value?.likes ?? 0) + (result.value?.dislikes ?? 0));
const reasons = computed(() => Object.entries(result.value?.reasons ?? {})
  .map(([key, count]) => ({ label: feedbackReasons[key as keyof typeof feedbackReasons], count }))
  .sort((a, b) => b.count - a.count));
watch([days, filter], () => { page.value = 1; }, { flush: "sync" });
watch([days, filter, page, revision, () => auth.identityRevision], async (_, __, cleanup) => {
  const controller = new AbortController();
  cleanup(() => controller.abort());
  selected.value = undefined;
  result.value = undefined;
  error.value = "";
  const params = new URLSearchParams({ days: String(days.value), offset: String((page.value - 1) * pageSize), limit: String(pageSize) });
  if (filter.value) params.set("value", filter.value);
  try {
    const data = await consoleFetchJson<FeedbackReviewPage>(`/api/observability/answer-feedback?${params}`,
      { signal: controller.signal }, { credentialMode: "session-only" });
    if (!controller.signal.aborted) {
      const last = Math.max(1, Math.ceil(data.total / pageSize));
      if (page.value > last) page.value = last;
      else result.value = data;
    }
  } catch (e) {
    if (!controller.signal.aborted) error.value = e instanceof Error ? e.message : "加载反馈失败。";
  }
}, { immediate: true });

watch([selected, canReadTrace], async ([item, allowed], _, cleanup) => {
  let current = true;
  cleanup(() => { current = false; });
  conversation.value = undefined;
  detailError.value = "";
  if (!item || !allowed) return;
  try {
    const detail = await getQueryDetail(item.request_id);
    if (current) conversation.value = detail.conversation ?? null;
  } catch {
    if (current) detailError.value = "暂时无法读取这条回答。";
  }
});
</script>

<template>
  <div class="feedback-page">
    <ConsolePageHeader crumb="运行与质量 / 质量" title="回答反馈">
      <template #actions>
        <AppSelect v-model="days" aria-label="反馈统计周期" size="small" fit
          :options="[7, 30, 90].map(value => ({ value, label: '最近 ' + value + ' 天' }))" />
        <ConsoleRefreshButton :loading="!result && !error" @refresh="revision++" />
      </template>
    </ConsolePageHeader>
    <div v-if="error" role="alert" class="panel state">{{ error }}</div>
    <div v-else-if="!result" role="status" class="panel state">正在读取回答反馈…</div>
    <template v-else>
      <dl class="metrics panel">
        <div><dt>有效评价</dt><dd>{{ valid }}</dd></div>
        <div><dt>赞</dt><dd>{{ result.likes }}</dd></div>
        <div><dt>踩</dt><dd>{{ result.dislikes }}</dd></div>
        <div><dt>好评率</dt><dd>{{ valid ? (result.likes * 100 / valid).toFixed(1) + '%' : '—' }}</dd></div>
      </dl>
      <p v-if="reasons.length" class="reasons"><strong>点踩原因</strong>
        <span v-for="reason in reasons" :key="reason.label">{{ reason.label }} · {{ reason.count }}</span>
      </p>
      <section class="panel">
        <header class="list-head"><h2>反馈明细</h2>
          <AppSelect v-model="filter" aria-label="评价类型" :options="options" size="small" fit />
        </header>
        <div v-if="!result.items.length" class="empty">
          <MessageSquareText :size="26" aria-hidden="true" />
          <p>最近 {{ days }} 天暂无{{ options.find(o => o.value === filter)?.label }}记录</p>
        </div>
        <div v-else class="scroll">
          <table>
            <thead><tr><th>反馈时间</th><th>评价</th><th>原问题</th><th>原因与说明</th><th><span class="sr-only">详情</span></th></tr></thead>
            <tbody>
              <template v-for="item in result.items" :key="item.feedback_id">
                <tr>
                  <td class="date">{{ formatDateTime24(item.updated_at) }}</td>
                  <td><StatusBadge :tone="item.value === 'like' ? 'success' : item.value === 'dislike' ? 'warning' : 'neutral'">{{ labels[item.value] }}</StatusBadge></td>
                  <td>{{ item.question_preview || (canReadTrace ? '原问题不可用' : '受权限限制') }}</td>
                  <td><span v-if="item.reason">{{ feedbackReasons[item.reason] }}</span><span v-if="item.correction" class="correction">{{ item.correction }}</span><span v-if="!item.reason && !item.correction">—</span></td>
                  <td><button type="button" class="link" :aria-expanded="selected?.feedback_id === item.feedback_id"
                    @click="selected = selected?.feedback_id === item.feedback_id ? undefined : item">{{ selected?.feedback_id === item.feedback_id ? '收起' : '查看' }}</button></td>
                </tr>
                <tr v-if="selected?.feedback_id === item.feedback_id"><td colspan="5" class="detail">
                  <template v-if="conversation"><h3>原问题</h3><p>{{ conversation.question }}</p><h3>当时的回答</h3><p>{{ conversation.answer }}</p></template>
                  <p v-else role="status">{{ !canReadTrace ? '查看原对话需要请求诊断权限。' : detailError || (conversation === null ? '没有可回看的原对话。' : '正在读取原对话…') }}</p>
                  <div class="links">
                    <RouterLink v-if="canReadTrace" :to="{ path: '/admin/traces', query: { record: item.request_id } }">查看请求诊断</RouterLink>
                    <RouterLink v-if="item.case_id" :to="{ path: '/admin/bad-cases', query: { record: item.case_id } }">查看问题案例</RouterLink>
                  </div>
                </td></tr>
              </template>
            </tbody>
          </table>
        </div>
        <footer v-if="result.total" class="pager"><span>共 {{ result.total }} 条</span>
          <button type="button" :disabled="page === 1" @click="page--">上一页</button><span>{{ page }} / {{ Math.ceil(result.total / pageSize) }}</span>
          <button type="button" :disabled="page * pageSize >= result.total" @click="page++">下一页</button>
        </footer>
      </section>
    </template>
  </div>
</template>

<style scoped>
.feedback-page { min-width: 0; color: var(--console-text-primary); }
.panel { background: var(--console-card-bg); border: var(--border-width) solid var(--console-border); border-radius: var(--r-lg); }
.metrics { display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); padding: 18px 0; margin: 0 0 16px; }
.metrics div { padding: 0 20px; border-inline-start: var(--border-width) solid var(--console-border); }
.metrics div:first-child { border: 0; }
dt, .date, .reasons, .pager, .empty { color: var(--console-text-muted); font-size: var(--text-caption); }
dd { margin: 6px 0 0; font-size: var(--text-title); font-weight: 600; font-variant-numeric: tabular-nums; }
.reasons, .list-head, .links, .pager { display: flex; align-items: center; gap: 14px; flex-wrap: wrap; }
.reasons { margin: 0 0 18px; }
.list-head { padding: 14px 18px; justify-content: space-between; }
h2 { margin: 0; font-size: var(--text-body); }
.state, .empty { padding: 32px; }
.empty { border-top: var(--border-width) solid var(--console-border); text-align: center; }
.scroll { overflow-x: auto; }
table { width: 100%; border-collapse: collapse; font-size: var(--text-label); }
td, th { text-align: start; padding: 12px 16px; border-top: var(--border-width) solid var(--console-border); vertical-align: top; }
th { color: var(--console-text-secondary); font-weight: 500; }
td { overflow-wrap: anywhere; }
.date, .link { white-space: nowrap; }
.link, .links a { color: var(--console-primary-ink); }
.link { background: transparent; border: 0; padding: 0; cursor: pointer; font: inherit; }
.correction { display: block; white-space: pre-wrap; color: var(--console-text-secondary); }
.detail { background: var(--c-surface-soft); }
.detail p { white-space: pre-wrap; line-height: 1.7; }
h3 { font-size: var(--text-label); margin: 8px 0; }
.pager { padding: 12px 16px; border-top: var(--border-width) solid var(--console-border); justify-content: flex-end; }
.pager button { border: var(--border-width) solid var(--console-border); color: inherit; background: var(--console-card-bg); border-radius: var(--r-sm); padding: 4px 8px; cursor: pointer; }
.pager button:disabled { opacity: .5; cursor: default; }
@media (max-width: 700px) { .metrics { grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 16px 0; } .metrics div:nth-child(3) { border: 0; } table { min-width: 640px; } }
</style>
