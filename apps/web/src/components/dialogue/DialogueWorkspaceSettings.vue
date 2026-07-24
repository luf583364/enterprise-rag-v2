<script setup lang="ts">
import { computed } from "vue";

import type { KnowledgeBaseSummary } from "@/api/knowledgeBases";
import AppIcon from "@/components/AppIcon.vue";
import StreamingOutputToggle from "@/components/StreamingOutputToggle.vue";
import AppSelect from "@/components/ui/AppSelect.vue";
import type { AppSelectOption, AppSelectValue } from "@/components/ui/select";
import type { RoutingPreference } from "@shared/workspace-routing";

const props = withDefaults(
  defineProps<{
    routingPreference: RoutingPreference;
    knowledgeBases: KnowledgeBaseSummary[];
    knowledgeBaseId: string;
    knowledgeBasesLoading?: boolean;
    knowledgeBasesError?: string;
    disabled?: boolean;
  }>(),
  {
    knowledgeBasesLoading: false,
    knowledgeBasesError: "",
    disabled: false,
  },
);

const emit = defineEmits<{
  "update:routingPreference": [value: RoutingPreference];
  "update:knowledgeBaseId": [value: string];
}>();

const routeDescription = computed(() => {
  if (props.routingPreference === "analytics") return "只查询受治理的经营数据";
  if (props.routingPreference === "knowledge") return "使用 RAG 检索企业知识";
  return "由路由器判断经营数据或企业知识";
});

const routingOptions: readonly AppSelectOption[] = [
  { value: "auto", label: "自动判断" },
  { value: "analytics", label: "经营数据" },
  { value: "knowledge", label: "企业知识" },
];

const knowledgeBaseOptions = computed<readonly AppSelectOption[]>(() => [
  {
    value: "",
    label: props.knowledgeBasesLoading ? "正在加载知识库…" : "不绑定知识库",
    disabled: props.knowledgeBasesLoading,
  },
  ...props.knowledgeBases.map((kb) => ({ value: kb.kb_id, label: kb.name })),
]);

function updateRoutingPreference(value: AppSelectValue): void {
  emit("update:routingPreference", value as RoutingPreference);
}

function updateKnowledgeBase(value: AppSelectValue): void {
  emit("update:knowledgeBaseId", String(value));
}
</script>

<template>
  <section class="workspace-settings" aria-label="本次对话设置">
    <header>
      <div>
        <strong>本次对话</strong>
        <span>发送前可调整</span>
      </div>
      <AppIcon name="settings" :size="15" />
    </header>

    <label class="setting-field">
      <span class="field-label">
        <AppIcon name="activity" :size="14" />
        查询方式
      </span>
      <AppSelect
        class="workspace-select"
        :model-value="routingPreference"
        :options="routingOptions"
        :disabled="disabled"
        aria-label="查询方式"
        @update:model-value="updateRoutingPreference"
      />
      <small>{{ routeDescription }}</small>
    </label>

    <label v-if="routingPreference === 'knowledge'" class="setting-field">
      <span class="field-label">
        <AppIcon name="book" :size="14" />
        知识范围
      </span>
      <AppSelect
        class="workspace-select"
        :model-value="knowledgeBaseId"
        :options="knowledgeBaseOptions"
        :disabled="disabled || knowledgeBasesLoading"
        aria-label="知识范围"
        @update:model-value="updateKnowledgeBase"
      />
      <small v-if="knowledgeBasesError" class="field-error">{{ knowledgeBasesError }}</small>
      <small v-else>仅检索本次选择的已启用知识库</small>
    </label>

    <div class="streaming-setting">
      <div>
        <span class="field-label">
          <AppIcon name="message" :size="14" />
          回答方式
        </span>
        <small>开启后逐步显示知识回答</small>
      </div>
      <StreamingOutputToggle :disabled="disabled" />
    </div>
  </section>
</template>

<style scoped>
.workspace-settings {
  display: grid;
  gap: 13px;
  border: 1px solid rgba(31, 35, 32, 0.09);
  border-radius: 16px;
  background: rgba(255, 255, 252, 0.8);
  box-shadow: 0 8px 24px rgba(36, 35, 31, 0.035);
  padding: 13px;
}

header,
header > div,
.setting-field,
.streaming-setting > div {
  display: grid;
}

header {
  grid-template-columns: minmax(0, 1fr) auto;
  align-items: start;
  gap: 8px;
  color: #667168;
}

header > div {
  gap: 2px;
}

header strong {
  color: #2c302b;
  font-size: 12px;
  font-weight: 800;
}

header span,
.setting-field small,
.streaming-setting small {
  color: #8b897f;
  font-size: 10px;
  line-height: 1.45;
}

.setting-field {
  gap: 6px;
}

.field-label {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  color: #5d625b;
  font-size: 11px;
  font-weight: 750;
}

.workspace-select {
  width: 100%;
}

.workspace-select :deep(.app-select__trigger) {
  background: #fdfdfa;
  font-size: 12px;
  font-weight: 750;
}

.field-error {
  color: #9f3f32 !important;
}

.streaming-setting {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  border-top: 1px solid rgba(31, 35, 32, 0.08);
  padding-top: 12px;
}

.streaming-setting > div {
  min-width: 0;
  gap: 3px;
}

.streaming-setting :deep(.streaming-toggle) {
  min-width: 38px;
  height: 34px;
  border-radius: 11px;
  padding: 0 9px;
}

.streaming-setting :deep(.streaming-toggle .label) {
  display: none;
}
</style>
