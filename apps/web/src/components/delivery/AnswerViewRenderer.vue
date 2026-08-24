<script setup lang="ts">
import { computed } from "vue";
import { AlertCircle, Clock3, LoaderCircle, ShieldAlert } from "@lucide/vue";

import { resolveDeliveryBlockComponent } from "./blockRegistry";
import type {
  AnswerBlockV1,
  AnswerBlockV2,
  AnswerViewModel,
  DeliveryActionV1,
} from "@shared/answer-view-model";

type RendererState = "ready" | "loading" | "empty" | "error";

const props = withDefaults(
  defineProps<{
    viewModel?: AnswerViewModel | null;
    state?: RendererState;
    errorMessage?: string;
  }>(),
  {
    viewModel: null,
    state: "ready",
    errorMessage: "",
  },
);
const emit = defineEmits<{ action: [action: DeliveryActionV1] }>();

const orderedBlocks = computed(() =>
  [...(props.viewModel?.blocks ?? [])].sort((left, right) => left.order - right.order),
);
const statusLabel = computed(() => {
  if (props.viewModel?.status === "partial") return "部分交付";
  if (props.viewModel?.status === "refused") return "已拒绝";
  if (props.viewModel?.status === "failed") return "交付失败";
  return "已验证交付";
});
const dataAsOf = computed(() => props.viewModel?.data_as_of || null);

function renderableBlockKind(block: AnswerBlockV1 | AnswerBlockV2): unknown {
  const kind = (block as { kind?: unknown }).kind;
  if (
    props.viewModel?.schema_version === "answer-view-model.v2" &&
    kind === "chart" &&
    (block as { chart_type?: unknown }).chart_type !== "line"
  ) {
    return "unsupported_v2_chart";
  }
  return kind;
}
</script>

<template>
  <section class="answer-view" aria-label="结构化交付结果">
    <div v-if="state === 'loading'" class="renderer-state" role="status" aria-live="polite">
      <LoaderCircle class="spinner" :size="28" />
      <strong>正在整理交付视图</strong>
      <p>仅格式化已批准的分析结果，不会重新检索或查询数据库。</p>
    </div>

    <div v-else-if="state === 'error'" class="renderer-state is-error" role="alert">
      <AlertCircle :size="28" />
      <strong>交付视图加载失败</strong>
      <p>{{ errorMessage || "请稍后重试。" }}</p>
    </div>

    <div v-else-if="state === 'empty' || !viewModel" class="renderer-state">
      <Clock3 :size="28" />
      <strong>暂无交付内容</strong>
      <p>当前请求尚未生成可展示的 AnswerViewModel。</p>
    </div>

    <template v-else>
      <header class="view-meta">
        <div>
          <span :class="`status-${viewModel.status}`">{{ statusLabel }}</span>
          <p v-if="dataAsOf">数据截止：{{ dataAsOf }}</p>
        </div>
        <div class="view-provenance">
          <span>{{ viewModel.locale }} · {{ viewModel.timezone }}</span>
          <code :title="viewModel.content_hash">{{ viewModel.content_hash.slice(0, 12) }}</code>
        </div>
      </header>

      <aside v-if="viewModel.status === 'partial'" class="delivery-notice is-partial" role="status">
        <ShieldAlert :size="17" />
        当前结果只覆盖已验证证据，未覆盖部分已在“证据限制”中列出。
      </aside>
      <aside v-else-if="viewModel.status === 'failed'" class="delivery-notice is-failed" role="alert">
        <AlertCircle :size="17" />
        交付投影失败；页面不会回退为未治理的自由文本。
      </aside>

      <div class="block-stack">
        <component
          :is="resolveDeliveryBlockComponent(renderableBlockKind(block), viewModel.schema_version)"
          v-for="block in orderedBlocks"
          :key="block.block_id"
          :block="block"
          :schema-version="viewModel.schema_version"
          :citations="viewModel.citations"
          @action="emit('action', $event)"
        />
      </div>
    </template>
  </section>
</template>

<style scoped>
.answer-view {
  width: 100%;
  min-width: 0;
}

.view-meta {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 16px;
  margin-bottom: 12px;
}

.view-meta > div,
.view-provenance {
  display: flex;
  align-items: center;
  gap: 9px;
}

.view-meta p,
.view-provenance span,
.view-provenance code {
  margin: 0;
  color: var(--c-text-muted);
  font-size: 11px;
}

.view-provenance code {
  font-family: var(--font-mono);
}

.view-meta > div > span:first-child {
  border-radius: var(--r-pill);
  background: var(--c-success-soft);
  padding: 4px 9px;
  color: var(--c-success);
  font-size: 11px;
  font-weight: 800;
}

.view-meta .status-partial {
  background: var(--c-warning-soft);
  color: var(--c-warning);
}

.view-meta .status-refused,
.view-meta .status-failed {
  background: var(--c-danger-soft);
  color: var(--c-danger);
}

.delivery-notice {
  display: flex;
  align-items: flex-start;
  gap: 8px;
  margin-bottom: 12px;
  border: 1px solid color-mix(in srgb, var(--c-warning) 24%, transparent);
  border-radius: 9px;
  background: var(--c-warning-soft);
  padding: 10px 12px;
  color: var(--c-text-sub);
  line-height: 1.55;
}

.delivery-notice svg {
  flex: none;
  margin-top: 2px;
}

.delivery-notice.is-failed {
  border-color: color-mix(in srgb, var(--c-danger) 24%, transparent);
  background: var(--c-danger-soft);
}

.block-stack {
  display: grid;
  min-width: 0;
  gap: 14px;
}

.renderer-state {
  display: grid;
  min-height: 280px;
  place-items: center;
  align-content: center;
  gap: 9px;
  border: 1px dashed var(--c-border-strong);
  border-radius: var(--r-lg);
  background: var(--panel-bg-soft);
  padding: 28px;
  color: var(--c-text-sub);
  text-align: center;
}

.renderer-state strong {
  color: var(--c-text);
  font-size: 16px;
}

.renderer-state p {
  max-width: 480px;
  margin: 0;
}

.renderer-state.is-error {
  color: var(--c-danger);
}

.spinner {
  animation: spin 0.8s linear infinite;
}

@keyframes spin {
  to {
    transform: rotate(360deg);
  }
}

@media (max-width: 720px) {
  .view-meta,
  .view-meta > div,
  .view-provenance {
    align-items: flex-start;
  }

  .view-meta {
    flex-direction: column;
  }

  .view-meta > div,
  .view-provenance {
    flex-wrap: wrap;
  }
}

@media (prefers-reduced-motion: reduce) {
  .spinner {
    animation: none;
  }
}
</style>
