<script setup lang="ts">
import AppSelect from "@/components/ui/AppSelect.vue";
import type { ModelEntryWriteV1 } from "@shared/modelAccess";
const model = defineModel<ModelEntryWriteV1>("model", { required: true });
const emit = defineEmits<{ changeId: [event: Event] }>();
const kinds = [{ value: "chat", label: "对话" }, { value: "embedding", label: "向量化" }, { value: "rerank", label: "重排" }, { value: "ocr", label: "文字识别" }];
const triOptions = [{ value: "unknown", label: "未知" }, { value: "yes", label: "支持" }, { value: "no", label: "不支持" }];
const capabilities = [{ key: "streaming", label: "流式输出" }, { key: "structured_output", label: "结构化输出" }, { key: "vision", label: "图片理解" }, { key: "tool_calls", label: "工具调用" }] as const;
function positive(event: Event) { const value = Number((event.target as HTMLInputElement).value); return value > 0 ? value : null; }
</script>
<template>
  <div class="model-fields">
    <h3>基本信息</h3>
    <label>模型名称<input v-model="model.display_name" aria-label="模型名称" maxlength="120" placeholder="默认使用目录名称或模型 ID"></label>
    <label>模型 ID<input :value="model.model_id" aria-label="模型 ID" maxlength="256" required @input="emit('changeId', $event)"></label>
    <label>模型类型<AppSelect v-model="model.model_kind" :options="kinds" aria-label="模型类型" /></label>
    <h3>调用参数</h3>
    <p>按可追溯资料填写，未知值留空。连接测试不证明模型容量。</p>
    <label>能力依据<input v-model="model.metadata_provenance.source_ref" aria-label="能力依据" placeholder="官方文档引用或确认依据"></label>
    <div class="parameter-grid">
      <label>上下文容量<input :value="model.capabilities.context_tokens" aria-label="上下文容量" type="number" min="1" step="1" @input="model.capabilities.context_tokens = positive($event)"></label>
      <template v-if="model.model_kind === 'chat' || model.model_kind === 'ocr'">
        <label>最大输出<input :value="model.capabilities.max_output_tokens" aria-label="最大输出" type="number" min="1" step="1" @input="model.capabilities.max_output_tokens = positive($event)"></label>
        <label v-for="cap in capabilities.filter(item => model.model_kind === 'chat' || item.key !== 'tool_calls')" :key="cap.key">{{ cap.label }}<AppSelect :model-value="model.capabilities[cap.key] == null ? 'unknown' : model.capabilities[cap.key] ? 'yes' : 'no'" :options="triOptions" :aria-label="cap.label" @update:model-value="model.capabilities[cap.key] = $event === 'unknown' ? null : $event === 'yes'" /></label>
      </template>
      <template v-if="model.model_kind === 'embedding'">
        <label>向量维度<input :value="model.capabilities.embedding_dimensions" aria-label="向量维度" type="number" min="1" @input="model.capabilities.embedding_dimensions = positive($event)"></label>
        <label>嵌入空间 ID<input v-model="model.capabilities.embedding_space_id" aria-label="嵌入空间 ID"></label>
      </template>
    </div>
  </div>
</template>
<style scoped>
.model-fields { display: grid; gap: 16px; min-width: 0; }
h3 { margin: 0; font-size: var(--text-body); font-weight: var(--weight-semibold); }
h3:not(:first-child) { border-top: 1px solid var(--c-border); padding-top: 20px; }
p { margin: 0; font-size: var(--text-label); line-height: var(--leading-ui); color: var(--c-text-muted); }
label { display: grid; gap: 8px; min-width: 0; }
input { width: 100%; min-width: 0; box-sizing: border-box; border: 1px solid var(--c-border); border-radius: 7px; padding: 10px 12px; color: var(--c-text); background: var(--c-surface); font: inherit; }
input:focus-visible { outline: 2px solid var(--c-brand); outline-offset: 2px; }
.parameter-grid { display: grid; grid-template-columns: repeat(2,minmax(0,1fr)); gap: 16px; }
@media (max-width: 450px) { .parameter-grid { grid-template-columns: minmax(0,1fr); } }
</style>
