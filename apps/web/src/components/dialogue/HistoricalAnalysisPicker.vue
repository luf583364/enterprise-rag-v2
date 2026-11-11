<script setup lang="ts">
import ConsoleRefreshButton from "@/modules/console/components/ConsoleRefreshButton.vue";
import { computed, onBeforeUnmount, onMounted, ref, watch } from "vue";
import AppSelect from "@/components/ui/AppSelect.vue";
import { listHistoricalAnalyses, type HistoricalAnalysisSummary } from "@/api/reportExport";
import { useAuthStore } from "@/stores/auth";
import { formatDateTime24 } from "@/utils/dateTime";
import type { RequestedAnalysisOutputRefV2 } from "@shared/chat";

const props = defineProps<{ modelValue: RequestedAnalysisOutputRefV2 | null; disabled?: boolean }>();
const emit = defineEmits<{
  "update:modelValue": [value: RequestedAnalysisOutputRefV2 | null];
  ready: [value: boolean];
}>();
const auth = useAuthStore();
const entries = ref<HistoricalAnalysisSummary[]>([]);
const loading = ref(false), error = ref("");
let controller: AbortController | null = null;
let generation = 0;
function key(value: RequestedAnalysisOutputRefV2): string {
  return JSON.stringify([value.artifact_id, value.revision, value.artifact_hash, value.artifact_schema_version]);
}
const selected = computed(() => props.modelValue ? entries.value.find(item => key(item.analysis_output_ref) === key(props.modelValue!)) : undefined);
const choice = computed({
  get: () => selected.value ? key(selected.value.analysis_output_ref) : "",
  set: (value: string | number) => emit("update:modelValue", entries.value.find(item => key(item.analysis_output_ref) === value)?.analysis_output_ref ?? null),
});
const ready = computed(() => Boolean(selected.value) && !loading.value && !error.value);
watch(ready, value => emit("ready", value), { immediate: true });
const options = computed(() => entries.value.map(item => ({
  value: key(item.analysis_output_ref),
  label: `${item.metric_ids.join("、") || "已验证分析"} · ${formatDateTime24(item.produced_at)} · r${item.analysis_output_ref.revision}`,
})));
async function load(): Promise<void> {
  controller?.abort(); controller = new AbortController();
  const current = ++generation;
  entries.value = []; error.value = ""; loading.value = true;
  try {
    // This endpoint applies the current session actor's resource authorization.
    const result = await listHistoricalAnalyses({ signal: controller.signal });
    if (current !== generation) return;
    entries.value = result;
    if (props.modelValue && !selected.value) emit("update:modelValue", null);
  } catch {
    if (current === generation) { error.value = "历史分析暂不可用，请重试。"; emit("update:modelValue", null); }
  } finally { if (current === generation) loading.value = false; }
}
watch(() => auth.identityRevision, () => { emit("update:modelValue", null); void load(); });
onMounted(load);
onBeforeUnmount(() => { ++generation; controller?.abort(); });
</script>

<template>
  <div class="analysis-picker">
    <label>已验证的历史分析<AppSelect v-model="choice" aria-label="已验证的历史分析" :options="options" :disabled="disabled || loading || !options.length" :placeholder="loading ? '正在确认当前授权…' : '选择本次报告依据的分析'" /></label>
    <p v-if="error" role="alert">{{ error }} <ConsoleRefreshButton :disabled="disabled || loading" :loading="loading" label="重试" @refresh="load" /></p>
    <p v-else-if="!loading && !entries.length" role="status">暂无当前账号可访问的历史分析，请先在智能对话中完成分析。</p>
    <p v-else-if="selected?.outcome === 'deliverable_with_limitations'">所选分析包含限制，报告将保留这些说明。</p>
    <p v-else>只呈现所选分析的已验证内容，发送时会重新核验访问权限。</p>
  </div>
</template>

<style scoped>
.analysis-picker { display:grid; gap:6px; min-width:0; }.analysis-picker label { display:grid; gap:7px; font-size:var(--text-caption); color:var(--c-text-sub); }.analysis-picker p { margin:0; font-size:var(--text-caption); line-height:1.6; color:var(--c-text-muted); }.analysis-picker p[role=alert] { color:var(--c-danger); }
</style>
