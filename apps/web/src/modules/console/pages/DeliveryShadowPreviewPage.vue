<script setup lang="ts">
import { computed, ref } from "vue";

import AnswerViewRenderer from "@/components/delivery/AnswerViewRenderer.vue";
import ReportPreviewDrawer from "@/components/business/ReportPreviewDrawer.vue";
import AppSelect from "@/components/ui/AppSelect.vue";
import type { AppSelectOption, AppSelectValue } from "@/components/ui/select";
import ConsolePageHeader from "@/modules/console/components/ConsolePageHeader.vue";
import type { DeliveryActionV1 } from "@shared/answer-view-model";
import {
  partialDeliveryPreview,
  readyDeliveryPreview,
  refusedDeliveryPreview,
} from "./deliveryPreviewFixtures";

type PreviewState = "ready" | "partial" | "refused" | "loading" | "empty" | "error";

const previewState = ref<PreviewState>("ready");
const reportOpen = ref(false);
const actionMessage = ref("");
const previewOptions: AppSelectOption[] = [
  { value: "ready", label: "完整交付" },
  { value: "partial", label: "部分交付" },
  { value: "refused", label: "拒绝交付" },
  { value: "loading", label: "加载中" },
  { value: "empty", label: "空结果" },
  { value: "error", label: "加载失败" },
];
const rendererState = computed(() => {
  if (previewState.value === "loading") return "loading";
  if (previewState.value === "empty") return "empty";
  if (previewState.value === "error") return "error";
  return "ready";
});
const viewModel = computed(() => {
  if (previewState.value === "partial") return partialDeliveryPreview;
  if (previewState.value === "refused") return refusedDeliveryPreview;
  if (previewState.value === "ready") return readyDeliveryPreview;
  return null;
});

const reportHtml = `<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8"><style>
body{font:14px/1.7 system-ui;color:#242621;padding:32px;max-width:880px;margin:auto}
h1{font-size:24px}table{width:100%;border-collapse:collapse}th,td{padding:10px;border:1px solid #ddd;text-align:left}
.note{padding:12px;background:#faf1de;border-radius:8px}
</style></head><body><h1>订单与技术标准核验报告</h1>
<p>该内容为 D4 前端契约预览，不代表实时业务结果。</p>
<table><thead><tr><th>订单号</th><th>订单状态</th><th>产品规格</th></tr></thead>
<tbody><tr><td>RD3601803140042</td><td>已完结 / 已支付</td><td>GM3035</td></tr></tbody></table>
<p class="note">产品与标准条目的直接映射尚未核验，因此仅并列展示已验证事实。</p>
</body></html>`;

function selectState(value: AppSelectValue): void {
  if (typeof value === "string") previewState.value = value as PreviewState;
}

function handleAction(action: DeliveryActionV1): void {
  actionMessage.value = "";
  if (action.action_type === "open_artifact") {
    reportOpen.value = true;
    return;
  }
  if (action.action_type === "view_evidence") {
    actionMessage.value = "证据操作已触发；D4 不新增证据详情接口，真实跳转将在 D5 绑定。";
    return;
  }
  actionMessage.value = `${action.label} 尚未连接真实制品接口。`;
}
</script>

<template>
  <div class="delivery-preview-page">
    <ConsolePageHeader
      crumb="分析与优化"
      title="交付视图预览"
      subtitle="验证 AnswerViewModel v1 的结构化渲染、降级状态与可访问性；当前使用本地契约样例，不读取实时 Shadow 业务载荷。"
    >
      <template #actions>
        <span class="preview-badge">D4 · CONTRACT PREVIEW</span>
      </template>
    </ConsolePageHeader>

    <section class="preview-control" aria-labelledby="preview-control-title">
      <div>
        <p>前端投影验证</p>
        <h2 id="preview-control-title">切换交付状态</h2>
        <span>真实 View Model 的 SSE 与持久化接入属于 D5，本页不会改变现网答案。</span>
      </div>
      <label>
        <span>预览状态</span>
        <AppSelect
          :model-value="previewState"
          :options="previewOptions"
          aria-label="选择交付预览状态"
          @update:model-value="selectState"
        />
      </label>
    </section>

    <main class="preview-canvas">
      <aside class="preview-context">
        <strong>边界说明</strong>
        <ul>
          <li>输入：类型化 AnswerViewModelV1</li>
          <li>渲染：显式 Block Registry</li>
          <li>未知区块：局部降级，不中断回答</li>
          <li>禁止：v-html、二次引用映射、隐藏检索</li>
        </ul>
      </aside>

      <section class="answer-surface">
        <AnswerViewRenderer
          :view-model="viewModel"
          :state="rendererState"
          error-message="契约样例加载失败；未回退为自由 Markdown。"
          @action="handleAction"
        />
        <p v-if="actionMessage" class="action-message" role="status">{{ actionMessage }}</p>
      </section>
    </main>

    <ReportPreviewDrawer
      :open="reportOpen"
      status="ready"
      :html="reportHtml"
      report-title="订单与技术标准核验报告"
      period-label="D4 契约样例"
      data-as-of="2026-07-27T02:30:00Z"
      @close="reportOpen = false"
    />
  </div>
</template>

<style scoped>
.delivery-preview-page {
  width: 100%;
  min-width: 0;
}

.preview-badge {
  border-radius: var(--r-pill);
  background: var(--console-primary-soft);
  padding: 6px 10px;
  color: var(--console-primary);
  font-size: 11px;
  font-weight: 800;
  letter-spacing: 0.05em;
}

.preview-control {
  display: flex;
  align-items: flex-end;
  justify-content: space-between;
  gap: 24px;
  border: 1px solid var(--console-border);
  border-radius: var(--console-card-radius);
  background: var(--console-card-bg);
  padding: 15px 18px;
  box-shadow: var(--console-card-shadow-soft);
}

.preview-control > div {
  min-width: 0;
}

.preview-control p,
.preview-control h2 {
  margin: 0;
}

.preview-control p {
  color: var(--console-primary);
  font-size: 11px;
  font-weight: 800;
  letter-spacing: 0.07em;
}

.preview-control h2 {
  margin-top: 3px;
  font-size: 17px;
}

.preview-control > div > span {
  display: block;
  margin-top: 5px;
  color: var(--console-text-secondary);
  font-size: 12px;
}

.preview-control label {
  display: grid;
  width: min(260px, 100%);
  flex: none;
  gap: 6px;
  color: var(--console-text-secondary);
  font-size: 12px;
}

.preview-canvas {
  display: grid;
  min-width: 0;
  grid-template-columns: minmax(190px, 240px) minmax(0, 1fr);
  gap: var(--console-section-gap);
  margin-top: var(--console-section-gap);
}

.preview-context {
  align-self: start;
  border: 1px solid var(--console-border);
  border-radius: var(--console-card-radius);
  background: var(--console-card-bg);
  padding: 16px;
  box-shadow: var(--console-card-shadow-soft);
}

.preview-context ul {
  display: grid;
  gap: 9px;
  margin: 12px 0 0;
  padding-left: 18px;
  color: var(--console-text-secondary);
  font-size: 12px;
  line-height: 1.55;
}

.answer-surface {
  min-width: 0;
  border: 1px solid var(--console-border);
  border-radius: var(--console-card-radius);
  background: #fbfaf6;
  padding: clamp(14px, 2vw, 24px);
  box-shadow: var(--console-card-shadow);
}

.action-message {
  margin: 12px 0 0;
  border-radius: 8px;
  background: var(--console-info-soft);
  padding: 9px 11px;
  color: var(--console-text-secondary);
  font-size: 12px;
}

@media (max-width: 1100px) {
  .preview-canvas {
    grid-template-columns: 1fr;
  }
}

@media (max-width: 720px) {
  .preview-control {
    align-items: stretch;
    flex-direction: column;
  }

  .preview-control label {
    width: 100%;
  }
}
</style>
