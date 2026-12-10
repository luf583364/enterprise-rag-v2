<script setup lang="ts">
import { AlertCircle, Ban, DatabaseZap, Info } from "@lucide/vue";
import { computed } from "vue";

import type { BusinessExecutionStatus } from "@shared/business";
import { accessRecovery, messageRecovery } from "@/utils/messageRecovery";

const props = defineProps<{
  status: BusinessExecutionStatus;
  message: string;
  reasonCode?: string | null;
  reasonCodes?: string[];
}>();
const codes = computed(() => props.reasonCodes ?? (props.reasonCode ? [props.reasonCode] : []));
const recovery = computed(() => accessRecovery(props.status, codes.value) ?? {
  title: presentation.value.title, hint: messageRecovery(props.status, codes.value).hint,
});

const presentation = computed(() => {
  if (props.status === "permission_denied") {
    return { title: "权限不足", icon: Ban, tone: "danger" };
  }
  if (props.status === "source_binding_not_ready") {
    return { title: "数据源尚未绑定", icon: DatabaseZap, tone: "warning" };
  }
  if (props.status === "source_unavailable") {
    return { title: "数据源暂不可用", icon: DatabaseZap, tone: "danger" };
  }
  if (props.status === "capability_not_ready") {
    return { title: "能力尚未开放", icon: Info, tone: "warning" };
  }
  if (props.status === "no_data") {
    return { title: "未查询到数据", icon: Info, tone: "neutral" };
  }
  return { title: "请求未完成", icon: AlertCircle, tone: "danger" };
});
</script>

<template>
  <section class="status-card" :class="`status-card--${presentation.tone}`" role="status">
    <component :is="presentation.icon" :size="18" aria-hidden="true" />
    <div>
      <strong>{{ recovery.title }}</strong>
      <p>{{ message }}</p>
      <p>{{ recovery.hint }}</p>
    </div>
  </section>
</template>

<style scoped>
.status-card {
  display: flex;
  align-items: flex-start;
  gap: 10px;
  border: var(--border-width) solid var(--c-border);
  border-radius: 12px;
  background: var(--c-surface-2);
  color: var(--c-text-sub);
  padding: 13px 14px;
  animation: status-card-enter 120ms ease-out both;
}

.status-card strong,
.status-card p {
  margin: 0;
}

.status-card strong {
  color: var(--c-text);
}

.status-card p {
  margin-top: 3px;
  line-height: 1.6;
}

.status-card--warning {
  border-color: color-mix(in srgb, var(--c-warning) 22%, transparent);
  background: var(--c-warning-soft);
  color: var(--c-warning);
}

.status-card--danger {
  border-color: color-mix(in srgb, var(--c-danger) 20%, transparent);
  background: var(--c-danger-soft);
  color: var(--c-danger);
}

@keyframes status-card-enter {
  from {
    opacity: 0;
  }
  to {
    opacity: 1;
  }
}

@media (prefers-reduced-motion: reduce) {
  .status-card {
    animation: none;
  }
}
</style>
