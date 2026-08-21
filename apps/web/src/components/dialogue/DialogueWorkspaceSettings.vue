<script setup lang="ts">
import { computed } from "vue";

import AppIcon from "@/components/AppIcon.vue";
import StreamingOutputToggle from "@/components/StreamingOutputToggle.vue";
import AppSelect from "@/components/ui/AppSelect.vue";
import type { AppSelectOption, AppSelectValue } from "@/components/ui/select";
import type { RoutingPreference } from "@shared/workspace-routing";

const props = withDefaults(
  defineProps<{
    routingPreference: RoutingPreference;
    disabled?: boolean;
  }>(),
  {
    disabled: false,
  },
);

const emit = defineEmits<{
  "update:routingPreference": [value: RoutingPreference];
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

function updateRoutingPreference(value: AppSelectValue): void {
  emit("update:routingPreference", value as RoutingPreference);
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

    <div class="automatic-knowledge" role="status">
      <span class="automatic-knowledge__icon">
        <AppIcon name="book" :size="15" />
      </span>
      <div>
        <strong>自动检索已授权企业知识</strong>
        <small>系统将依据当前账号权限自动确定可查询范围</small>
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

.automatic-knowledge {
  display: grid;
  grid-template-columns: 30px minmax(0, 1fr);
  align-items: center;
  gap: 9px;
  border: 1px solid rgba(47, 123, 93, 0.14);
  border-radius: 12px;
  background: #f2f8f4;
  padding: 10px;
}

.automatic-knowledge__icon {
  display: grid;
  place-items: center;
  width: 30px;
  height: 30px;
  border-radius: 9px;
  background: #dcefe6;
  color: #2f7b5d;
}

.automatic-knowledge > div {
  display: grid;
  gap: 2px;
}

.automatic-knowledge strong {
  color: #2c302b;
  font-size: 11px;
  font-weight: 800;
}

.automatic-knowledge small {
  color: #778078;
  font-size: 10px;
  line-height: 1.45;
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
