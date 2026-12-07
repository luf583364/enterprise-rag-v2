<script setup lang="ts">
import ConsoleRefreshButton from "@/modules/console/components/ConsoleRefreshButton.vue";
import type { PendingTaskSummaryV1 } from "@shared/pending-task";
import { formatDateTime24 } from "@/utils/dateTime";
import { goalLabels } from "./dialogueActivity";

defineProps<{ task: PendingTaskSummaryV1 | null; error: string; busy: boolean; ready: boolean; disabled: boolean }>();
const emit = defineEmits<{ resume: []; refresh: []; focus: [] }>();
const slotLabels: Record<string, string> = {
  business_identifier: "业务编号", order_identifier: "订单号", entity: "查询对象",
  subject_identity: "主体名称", document_identity: "文档名称", time_scope: "时间范围",
  time_range: "时间范围", timezone: "时区", comparison_basis: "比较基准", report_scope: "报告范围",
};
</script>

<template>
  <section v-if="task || error" class="pending-task-notice" :class="{ 'pending-task-notice--inline': error && !task }" role="status" aria-live="polite" :aria-busy="busy">
    <div>
      <strong v-if="task">有一个问题可以继续</strong>
      <span v-for="goal in task?.goals ?? []" :key="goal.ordinal" class="task-label">
        第 {{ goal.ordinal }} 项 · {{ goalLabels[goal.goal_type] ?? '当前任务' }}
        <span v-if="goal.missing_requirements.length">（{{ [...new Set(goal.missing_requirements.map(slot => slotLabels[slot] ?? '补充说明'))].join('、') }}）</span>
      </span>
      <p>{{ error || task?.question }}</p>
      <small v-if="task">有效至 {{ formatDateTime24(task.expires_at) }} · 已确认的条件继续保留</small>
    </div>
    <div class="pending-task-actions">
      <button v-if="task && !error" type="button" :disabled="busy || disabled" @click="ready ? emit('focus') : emit('resume')">
        {{ busy ? '正在恢复…' : ready ? '填写补充条件' : '继续补充' }}
      </button>
      <ConsoleRefreshButton v-if="error" :disabled="busy || disabled" :loading="busy" label="刷新状态" @refresh="emit('refresh')" />
    </div>
  </section>
</template>

<style scoped>
.pending-task-notice { display: flex; align-items: center; justify-content: space-between; gap: 24px; margin: 12px auto; padding: 14px 18px; width: min(calc(100% - 40px), var(--chat-reading-width, 980px)); box-sizing: border-box; border: var(--border-width) solid var(--c-border); border-radius: 10px; background: var(--c-surface); color: var(--c-text); font-size: var(--text-body); }
.task-label { margin-left: 16px; color: var(--c-text-sub); }
.pending-task-notice p { margin: 6px 0; line-height: 1.6; }
.pending-task-notice small { color: var(--c-text-muted); }
.pending-task-actions { flex-shrink: 0; }
.pending-task-notice--inline { width: min(calc(100% - 2 * var(--workspace-pad-x)), var(--chat-content-width)); margin: 6px auto 0; padding: 2px 0; border: 0; color: var(--c-text-sub); font-size: var(--text-label); }
.pending-task-notice--inline p { margin: 0; }
button { padding: 8px 12px; border: var(--border-width) solid var(--c-border); border-radius: 7px; background: var(--c-surface-2); color: var(--c-text); font: inherit; cursor: pointer; }
button:disabled { opacity: .5; cursor: not-allowed; }
button:focus-visible { outline: var(--focus-outline); outline-offset: 3px; }
</style>
