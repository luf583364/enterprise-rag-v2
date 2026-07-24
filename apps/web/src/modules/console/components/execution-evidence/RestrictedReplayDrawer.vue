<script setup lang="ts">
import { ref, watch } from "vue";
import { getExecutionEvidenceRestrictedView, isConsoleApiError } from "@/modules/console/api";
import type {
  ComparisonRestrictedViewResponse,
  ReplayAccessPurpose,
} from "@shared/execution-evidence-comparison";

const props = defineProps<{ open: boolean; comparisonId: string; available: boolean }>();
const emit = defineEmits<{ close: [] }>();
const purpose = ref<ReplayAccessPurpose>("incident_investigation");
const state = ref<"idle" | "loading" | "ready" | "denied" | "expired" | "unavailable">("idle");
const result = ref<ComparisonRestrictedViewResponse | null>(null);
const message = ref("");
watch(
  () => props.open,
  (open) => {
    if (!open) {
      state.value = "idle";
      result.value = null;
      message.value = "";
    }
  },
);
async function load(): Promise<void> {
  state.value = "loading";
  result.value = null;
  message.value = "";
  try {
    result.value = await getExecutionEvidenceRestrictedView(props.comparisonId, purpose.value);
    state.value = "ready";
  } catch (error) {
    const status = isConsoleApiError(error) ? error.status : undefined;
    state.value = status === 403 ? "denied" : status === 410 ? "expired" : "unavailable";
    message.value = error instanceof Error ? error.message : "受限视图不可用";
  }
}
</script>
<template>
  <Teleport to="body">
    <div v-if="open" class="backdrop" @click.self="emit('close')">
      <aside class="drawer" role="dialog" aria-modal="true" aria-labelledby="restricted-title">
        <header>
          <div>
            <h2 id="restricted-title">受限控制视图</h2>
            <p>每次读取均由后端鉴权并写入审计；关闭后立即清空。</p>
          </div>
          <button type="button" class="close" aria-label="关闭受限控制视图" @click="emit('close')">
            ×
          </button>
        </header>
        <label>审计目的<AppSelect
          :model-value="purpose"
          :options="[
            { value: 'incident_investigation', label: '事件调查' },
            { value: 'audit_review', label: '审计复核' },
            { value: 'regression_analysis', label: '回归分析' },
          ]"
          :disabled="state === 'loading'"
          aria-label="审计目的"
          @update:model-value="purpose = $event as ReplayAccessPurpose"
        /></label><button
          type="button"
          class="load"
          :disabled="!available || state === 'loading'"
          @click="load"
        >
          {{ state === "loading" ? "授权校验中…" : "授权读取" }}
        </button>
        <p v-if="!available" class="notice">该记录没有 Restricted Replay 引用。</p>
        <p v-else-if="state === 'denied'" class="notice danger">权限被拒绝：{{ message }}</p>
        <p v-else-if="state === 'expired'" class="notice warning">快照已过期：{{ message }}</p>
        <p v-else-if="state === 'unavailable'" class="notice danger">
          受限视图不可用：{{ message }}
        </p>
        <section v-if="result" class="control">
          <h3>授权范围（标识符级）</h3>
          <dl>
            <div>
              <dt>角色</dt>
              <dd>{{ result.control.authorized_scope.role }}</dd>
            </div>
            <div>
              <dt>能力</dt>
              <dd>
                {{ result.control.authorized_scope.authorized_capability_ids.join(", ") || "-" }}
              </dd>
            </div>
            <div>
              <dt>来源</dt>
              <dd>{{ result.control.authorized_scope.authorized_source_ids.join(", ") || "-" }}</dd>
            </div>
            <div>
              <dt>实体</dt>
              <dd>{{ result.control.authorized_scope.authorized_entity_ids.join(", ") || "-" }}</dd>
            </div>
            <div>
              <dt>行策略</dt>
              <dd>{{ result.control.authorized_scope.row_policy_refs.join(", ") || "-" }}</dd>
            </div>
            <div>
              <dt>字段策略</dt>
              <dd>{{ result.control.authorized_scope.field_policy_refs.join(", ") || "-" }}</dd>
            </div>
          </dl>
          <p>此接口不返回 SQL、数据库原始行、文档全文或对话内容。</p>
        </section>
      </aside>
    </div>
  </Teleport>
</template>
<style scoped>
.backdrop {
  position: fixed;
  inset: 0;
  z-index: 1200;
  display: flex;
  justify-content: flex-end;
  background: rgba(31, 31, 26, 0.28);
}
.drawer {
  width: min(520px, 92vw);
  height: 100%;
  padding: 22px;
  overflow: auto;
  color: var(--console-text-primary, #1f1f1a);
  background: #fff;
  box-shadow: -14px 0 40px rgba(31, 31, 26, 0.16);
}
header {
  display: flex;
  justify-content: space-between;
  gap: 16px;
  border-bottom: 1px solid var(--console-border, #e8e3d8);
}
h2,
p {
  margin: 0;
}
header p {
  margin: 6px 0 16px;
  color: #6f6a60;
  font-size: 12px;
}
.close {
  align-self: start;
  width: 34px;
  height: 34px;
  background: #fff;
  border: 1px solid #d9d2c1;
  border-radius: 8px;
}
label {
  display: grid;
  gap: 6px;
  margin-top: 18px;
  color: #6f6a60;
  font-size: 12px;
}
.load {
  width: 100%;
  height: 38px;
  margin-top: 12px;
  color: #fff;
  background: #2f6d55;
  border: 0;
  border-radius: 8px;
}
.notice {
  margin-top: 14px;
  padding: 11px;
  background: #efebe2;
  border-radius: 8px;
}
.danger {
  color: #9f3f32;
  background: #f8e9e5;
}
.warning {
  color: #9b6b24;
  background: #faf1de;
}
.control {
  margin-top: 18px;
}
dl {
  display: grid;
  gap: 8px;
}
dl div {
  padding: 10px;
  background: #fbfaf5;
  border: 1px solid #e8e3d8;
  border-radius: 8px;
}
dt {
  color: #6f6a60;
  font-size: 11px;
}
dd {
  margin: 4px 0 0;
  overflow-wrap: anywhere;
  font-family: var(--font-mono, monospace);
  font-size: 12px;
}
</style>
