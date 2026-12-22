<script setup lang="ts">
import { computed } from "vue";

import type {
  ActionsBlockV1,
  AnswerBlockV1,
  ArtifactBlockV1,
  DeliveryActionV1,
} from "@shared/answer-view-model";

const props = defineProps<{ block: AnswerBlockV1; interrupted?: boolean }>();
const emit = defineEmits<{ action: [action: DeliveryActionV1] }>();
const artifact = computed(() =>
  props.block.kind === "artifact" ? (props.block as ArtifactBlockV1) : null,
);
const actions = computed(() =>
  props.block.kind === "actions" ? (props.block as ActionsBlockV1) : null,
);

</script>

<template>
  <section v-if="artifact" class="artifact-block" :aria-labelledby="`${block.block_id}-title`">
    <div>
      <p>{{ artifact.status === "ready" ? "报告已就绪" : artifact.status === "failed" ? "报告生成失败" : "报告正在准备" }}</p>
      <h2 :id="`${block.block_id}-title`">{{ artifact.title }}</h2>
    </div>
  </section>

  <section v-else-if="actions" class="actions-block" :aria-labelledby="`${block.block_id}-title`">
    <h2 :id="`${block.block_id}-title`" class="sr-only">{{ block.label || "可用操作" }}</h2>
    <button
      v-for="action in actions.actions"
      :key="action.action_id"
      type="button"
      :class="{ preview: action.action_type === 'open_artifact' }"
      :disabled="interrupted || !action.enabled"
      :title="interrupted ? '回答尚未完整接收，暂不可导出' : !action.enabled ? action.disabled_reason || '当前操作不可用' : action.label"
      @click="emit('action', action)"
    >
      {{ action.action_type === "open_artifact" && action.label === "打开 HTML 预览" ? "预览报告" : action.label }}
    </button>
  </section>
</template>

<style scoped>
.artifact-block { min-width: 0; }

.artifact-block p,
.artifact-block h2 {
  margin: 0;
}

.artifact-block p,
.artifact-block small {
  color: var(--c-text-sub);
  font-size: var(--text-caption);
}

.artifact-block h2 {
  margin: 3px 0;
  font-size: 15px;
  overflow-wrap: anywhere;
}

.actions-block {
  display: flex;
  flex-wrap: wrap;
  gap: 9px;
}

.actions-block button {
  display: inline-flex;
  min-height: 36px;
  align-items: center;
  gap: 7px;
  border: var(--border-width) solid var(--c-border-strong);
  border-radius: 9px;
  background: var(--c-surface);
  padding: 0 12px;
  color: var(--c-text);
  font-size: var(--text-label);
  font-weight: var(--weight-medium);
  cursor: pointer;
}

.actions-block .preview:not(:disabled) {
  background: var(--c-brand-soft);
  border-color: transparent;
  color: var(--c-brand-deep);
}

.actions-block button:hover:not(:disabled) {
  border-color: var(--c-brand);
  color: var(--c-brand-deep);
}

.actions-block button:disabled {
  color: var(--c-text-muted);
  opacity: 0.72;
}
</style>
