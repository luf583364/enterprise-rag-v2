<script setup lang="ts">
import { reasoningLabels } from "@shared/modelAccess";
import AppSelect from "@/components/ui/AppSelect.vue";
import type { CatalogEntryV1, ModelEntryWriteV1 } from "@shared/modelAccess";
defineProps<{ defaults?: CatalogEntryV1; loadingDefaults?: boolean; displayName?: string }>();
const model = defineModel<ModelEntryWriteV1>("model", { required: true });
const emit = defineEmits<{ changeId: [event: Event]; applyDefaults: [] }>();
const kinds = [{ value: "chat", label: "对话" }, { value: "embedding", label: "向量化" }, { value: "rerank", label: "重排" }, { value: "ocr", label: "文字识别" }];
const triOptions = [{ value: "unknown", label: "未知" }, { value: "yes", label: "支持" }, { value: "no", label: "不支持" }];
const capabilities = [{ key: "streaming", label: "流式输出" }, { key: "structured_output", label: "结构化输出" }, { key: "vision", label: "图片理解" }, { key: "tool_calls", label: "工具调用" }] as const;
function positive(event: Event) { const value = Number((event.target as HTMLInputElement).value); return value > 0 ? value : null; }
</script>
<template>
  <div class="model-fields">
    <h3>基本信息</h3>
    <label>模型名称<input :value="displayName ?? model.display_name" aria-label="模型名称" maxlength="120" placeholder="默认使用目录名称或模型 ID" @input="model.display_name = ($event.target as HTMLInputElement).value"></label>
    <label>模型 ID<input :value="model.model_id" aria-label="模型 ID" maxlength="256" required @input="emit('changeId', $event)"></label>
    <label>模型类型<AppSelect v-model="model.model_kind" :options="kinds" aria-label="模型类型" /></label>
    <label v-if="model.model_kind === 'chat'">默认推理等级
      <AppSelect :model-value="model.reasoning_effort ?? ''" :options="[{ value: '', label: '沿用系统策略' }, ...(defaults?.reasoning_levels ?? []).map(level => ({ value: level, label: reasoningLabels[level] }))]" aria-label="默认推理等级" @update:model-value="model.reasoning_effort = ($event || null) as ModelEntryWriteV1['reasoning_effort']" />
      <small>{{ defaults?.reasoning_levels?.length ? '发布后作为该模型默认值，聊天可单独调整。更高等级可能更慢、消耗更多额度。' : '暂未确认此模型支持的推理等级，保留原调用策略。' }}</small>
    </label>
    <h3>能力与上限</h3>
    <div v-if="defaults" class="defaults">
      <p>已提供目录建议，可一键填入模型类型、已知能力和依据；这会替换下方当前设置。</p>
      <p v-if="defaults.metadata_source_ref?.includes('https://models.dev/')">部分参数由第三方公开目录 models.dev 补充，来源见下方“能力依据”。</p>
      <p v-if="defaults.metadata?.max_output_tokens == null && model.model_kind === 'chat'">目录未提供最大输出上限，请按官方资料确认后填写；默认输出长度不等于模型上限。</p>
      <button type="button" :disabled="loadingDefaults" @click="emit('applyDefaults')">应用目录建议值</button>
    </div>
    <p v-else>{{ loadingDefaults ? '正在读取模型能力…' : '暂无可用的目录建议，未知项保留未知，可按官方资料补充。' }}</p>
    <p>这里是模型能力上限，每次调用额度由用途分配控制。连接测试不证明模型容量。</p>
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
h3:not(:first-child) { border-top: var(--border-width) solid var(--c-border); padding-top: 20px; }
p { margin: 0; font-size: var(--text-label); line-height: var(--leading-ui); color: var(--c-text-muted); }
label { display: grid; gap: 8px; min-width: 0; }
input { width: 100%; min-width: 0; box-sizing: border-box; }
.parameter-grid { display: grid; grid-template-columns: repeat(2,minmax(0,1fr)); gap: 16px; }
.defaults { display: grid; gap: 8px; padding: 12px; border-radius: 8px; background: var(--c-surface-soft); }
.defaults button { justify-self: start; padding: 8px 12px; color: var(--c-text); background: var(--c-surface); border: var(--border-width) solid var(--c-border); border-radius: 7px; font: inherit; cursor: pointer; }
.defaults button:disabled { opacity: .5; cursor: not-allowed; }
.defaults button:focus-visible { outline: 2px solid var(--c-brand); outline-offset: 2px; }
@media (max-width: 450px) { .parameter-grid { grid-template-columns: minmax(0,1fr); } }
</style>
