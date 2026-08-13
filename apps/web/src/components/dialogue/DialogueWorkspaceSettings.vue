<script setup lang="ts">
import { computed } from "vue";

import type { KnowledgeBaseSummary } from "@/api/knowledgeBases";
import AppIcon from "@/components/AppIcon.vue";
import StreamingOutputToggle from "@/components/StreamingOutputToggle.vue";
import AppSelect from "@/components/ui/AppSelect.vue";
import type { AppSelectOption, AppSelectValue } from "@/components/ui/select";
import type { ResourceScopeMode } from "@shared/chat";
import type { RoutingPreference } from "@shared/workspace-routing";

const props = withDefaults(
  defineProps<{
    routingPreference: RoutingPreference;
    knowledgeBases: KnowledgeBaseSummary[];
    resourceScopeMode: ResourceScopeMode;
    selectedResourceIds: string[];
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
  "update:resourceScopeMode": [value: ResourceScopeMode];
  "update:selectedResourceIds": [value: string[]];
}>();

const routeDescription = computed(() => {
  if (props.routingPreference === "analytics") return "作为经营数据偏好提交；后端仍执行授权与能力校验";
  if (props.routingPreference === "knowledge") return "作为企业知识偏好提交；后端仍执行授权与能力校验";
  return "由后端理解大脑统一判断，页面不会在提交前拦截问题";
});

const routingOptions: readonly AppSelectOption[] = [
  { value: "auto", label: "后端统一理解" },
  { value: "analytics", label: "偏好经营数据" },
  { value: "knowledge", label: "偏好企业知识" },
];

const resourceScopeOptions: readonly AppSelectOption[] = [
  { value: "auto", label: "自动选择（推荐）" },
  { value: "scoped", label: "指定业务范围" },
  { value: "all_authorized", label: "全部授权资源" },
];

const resourceScopeDescription = computed(() => {
  if (props.resourceScopeMode === "scoped") {
    return `仅在已选的 ${props.selectedResourceIds.length} 个业务范围内检索`;
  }
  if (props.resourceScopeMode === "all_authorized") {
    return "在你有权访问的全部资源中执行有预算上限的检索";
  }
  return "系统依据问题与会话内容，从有权访问的资源中自动选择";
});

const selectedResourceSet = computed(() => new Set(props.selectedResourceIds));

function updateRoutingPreference(value: AppSelectValue): void {
  emit("update:routingPreference", value as RoutingPreference);
}

function updateResourceScopeMode(value: AppSelectValue): void {
  const mode = value as ResourceScopeMode;
  emit("update:resourceScopeMode", mode);
  if (
    mode === "scoped" &&
    props.selectedResourceIds.length === 0 &&
    props.knowledgeBases[0]
  ) {
    emit("update:selectedResourceIds", [props.knowledgeBases[0].kb_id]);
  }
}

function toggleResource(resourceId: string): void {
  if (selectedResourceSet.value.has(resourceId)) {
    if (props.selectedResourceIds.length === 1) return;
    emit(
      "update:selectedResourceIds",
      props.selectedResourceIds.filter((item) => item !== resourceId),
    );
    return;
  }
  if (props.selectedResourceIds.length >= 10) return;
  emit("update:selectedResourceIds", [...props.selectedResourceIds, resourceId]);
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
        处理偏好
      </span>
      <AppSelect
        class="workspace-select"
        :model-value="routingPreference"
        :options="routingOptions"
        :disabled="disabled"
        aria-label="处理偏好"
        @update:model-value="updateRoutingPreference"
      />
      <small>{{ routeDescription }}</small>
    </label>

    <div class="setting-field">
      <span class="field-label">
        <AppIcon name="book" :size="14" />
        知识检索范围
      </span>
      <AppSelect
        class="workspace-select"
        :model-value="resourceScopeMode"
        :options="resourceScopeOptions"
        :disabled="disabled"
        aria-label="资源范围模式"
        @update:model-value="updateResourceScopeMode"
      />
      <small v-if="knowledgeBasesError" class="field-error">{{ knowledgeBasesError }}</small>
      <small v-else>仅当后端将本题路由为企业知识时生效；{{ resourceScopeDescription }}</small>

      <div
        v-if="resourceScopeMode === 'scoped'"
        class="resource-checklist"
        aria-label="指定业务范围"
      >
        <p v-if="knowledgeBasesLoading">正在加载可用范围…</p>
        <p v-else-if="!knowledgeBases.length">当前没有可指定的业务范围。</p>
        <label
          v-for="resource in knowledgeBases"
          v-else
          :key="resource.kb_id"
          class="resource-option"
        >
          <input
            type="checkbox"
            :checked="selectedResourceSet.has(resource.kb_id)"
            :disabled="
              disabled ||
                (!selectedResourceSet.has(resource.kb_id) && selectedResourceIds.length >= 10)
            "
            @change="toggleResource(resource.kb_id)"
          >
          <span>{{ resource.name }}</span>
        </label>
        <small v-if="selectedResourceIds.length >= 10">单次最多选择 10 个范围。</small>
        <small v-else>指定范围至少保留 1 项，最多 10 项。</small>
      </div>
    </div>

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

.resource-checklist {
  display: grid;
  gap: 6px;
  max-height: 176px;
  overflow-y: auto;
  border: 1px solid rgba(31, 35, 32, 0.08);
  border-radius: 12px;
  background: #fbfaf6;
  padding: 7px;
}

.resource-checklist p {
  margin: 0;
  color: #8b897f;
  padding: 6px;
  font-size: 11px;
}

.resource-option {
  display: grid;
  grid-template-columns: 16px minmax(0, 1fr);
  align-items: center;
  gap: 8px;
  min-height: 32px;
  border-radius: 8px;
  color: #4d514b;
  padding: 3px 7px;
  font-size: 11px;
  font-weight: 700;
}

.resource-option:hover {
  background: #edf6f1;
}

.resource-option input {
  accent-color: #2f7b5d;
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
