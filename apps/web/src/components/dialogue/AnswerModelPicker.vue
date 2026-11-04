<script setup lang="ts">
import { computed, getCurrentInstance, nextTick, onBeforeUnmount, onMounted, ref, watch } from "vue";
import { RouterLink } from "vue-router";
import { ArrowLeft, Check, ChevronDown, ChevronRight, Search } from "@lucide/vue";
import ProviderIcon from "@/components/ui/ProviderIcon.vue";
import { modelDisplayName } from "@/utils/modelDisplayName";
import { reasoningLabels, type ReasoningEffort } from "@shared/modelAccess";
import type { AnswerModelOptionV1 } from "@shared/networkPolicy";

const props = withDefaults(defineProps<{
  reasoningEffort?: ReasoningEffort | null;
  options: AnswerModelOptionV1[]; modelValue?: string | null; disabled?: boolean;
  fallbackLabel?: string; canConfigure?: boolean;
}>(), { modelValue: null, fallbackLabel: "暂无可用模型", disabled: false, canConfigure: false });
const emit = defineEmits<{ 'update:modelValue': [id: string]; refresh: []; 'update:reasoningEffort': [value: ReasoningEffort | null] }>();
const trigger = ref<HTMLButtonElement>();
const menu = ref<HTMLElement>();
const open = ref(false);
const pane = ref<'summary' | 'models' | 'reasoning'>('summary');
const restorePending = ref(false);
const query = ref("");
const position = ref<Record<string, string>>({});
const id = `answer-model-menu-${getCurrentInstance()?.uid ?? 0}`;
const selected = computed(() => props.options.find(item => item.model_entry_id === props.modelValue)
  ?? props.options.find(item => item.is_default));
const effectiveEffort = computed(() => props.reasoningEffort ?? selected.value?.reasoning_effort);
const effortLabel = computed(() => effectiveEffort.value ? reasoningLabels[effectiveEffort.value] : '系统策略');
const effortShortLabel = computed(() => effectiveEffort.value === 'none' ? '关闭' : effectiveEffort.value ? effectiveEffort.value[0].toUpperCase() + effectiveEffort.value.slice(1) : '默认');
const filtered = computed(() => props.options.filter(item => `${modelDisplayName(item, item.provider_key)} ${item.model_id} ${item.provider_display_name ?? ''}`.toLocaleLowerCase().includes(query.value.toLocaleLowerCase().trim())));
const groups = computed(() => {
  const result = new Map<string, { name: string; models: AnswerModelOptionV1[] }>();
  for (const item of filtered.value) {
    const key = `${item.provider_key ?? ''}:${item.provider_display_name ?? ''}`;
    if (!result.has(key)) result.set(key, { name: item.provider_display_name || "模型服务", models: [] });
    result.get(key)!.models.push(item);
  }
  return [...result.values()];
});
function place() {
  if (!trigger.value || !open.value) return;
  const rect = trigger.value.getBoundingClientRect();
  const width = Math.min(328, window.innerWidth - 24);
  const above = rect.top - 20;
  const below = window.innerHeight - rect.bottom - 20;
  const useAbove = above >= 280 || above >= below;
  position.value = { width: `${width}px`, left: `${Math.max(12, Math.min(rect.right - width, window.innerWidth - width - 12))}px`,
    ...(useAbove ? { bottom: `${Math.max(12, window.innerHeight - rect.top + 8)}px` } : { top: `${rect.bottom + 8}px` }),
    maxHeight: `${Math.max(100, useAbove ? above : below)}px` };
}
function restoreFocus() {
  if (props.disabled) { restorePending.value = true; return; }
  trigger.value?.focus(); restorePending.value = false;
}
function close(restore = false) { open.value = false; if (restore) void nextTick(restoreFocus); }
async function showPane(value: typeof pane.value, returnTo = 'models') {
  pane.value = value;
  query.value = '';
  await nextTick(); place();
  const target = value === 'summary' ? `[data-pane="${returnTo}"]` : 'input, [aria-checked="true"]';
  (menu.value?.querySelector<HTMLElement>(target) ?? menu.value?.querySelector<HTMLElement>('button'))?.focus();
}
async function toggle() {
  if (props.disabled || !props.options.length) return;
  if (open.value) { close(); return; }
  open.value = true;
  emit('refresh');
  await showPane('summary');
}
function choose(item: AnswerModelOptionV1) {
  if (props.disabled || !props.options.some(option => option.model_entry_id === item.model_entry_id)) return;
  emit('update:modelValue', item.model_entry_id); close(true);
}
function keydown(event: KeyboardEvent) {
  if (event.key === 'Escape') {
    event.preventDefault(); event.stopPropagation();
    if (pane.value === 'summary') close(true);
    else void showPane('summary', pane.value);
    return;
  }
  const items = [...(menu.value?.querySelectorAll<HTMLElement>('input,button,a') ?? [])];
  const index = items.indexOf(document.activeElement as HTMLElement);
  if (event.key === 'Tab') {
    if ((event.shiftKey && index === 0) || (!event.shiftKey && index === items.length - 1)) { event.preventDefault(); close(true); }
  } else if (['ArrowDown', 'ArrowUp'].includes(event.key)) {
    event.preventDefault(); items[(index + (event.key === 'ArrowDown' ? 1 : -1) + items.length) % items.length]?.focus();
  }
}
function outside(event: PointerEvent) {
  if (!menu.value?.contains(event.target as Node) && !trigger.value?.contains(event.target as Node)) close();
}
function chooseEffort(value: ReasoningEffort | null) {
  if (props.disabled || (value && !selected.value?.reasoning_levels?.includes(value))) return;
  emit('update:reasoningEffort', value);
  void showPane('summary', 'reasoning');
}
watch(() => [props.disabled, props.modelValue], () => close());
watch(() => props.disabled, disabled => {
  if (!disabled && restorePending.value) void nextTick(() => {
    if (document.activeElement === document.body) restoreFocus();
    else restorePending.value = false;
  });
});
onMounted(() => { document.addEventListener('pointerdown', outside); window.addEventListener('resize', place); window.addEventListener('scroll', place, true); });
onBeforeUnmount(() => { document.removeEventListener('pointerdown', outside); window.removeEventListener('resize', place); window.removeEventListener('scroll', place, true); });
</script>

<template>
  <button ref="trigger" class="answer-model-trigger" type="button" aria-label="回答模型" aria-haspopup="menu" :aria-expanded="open" :aria-controls="open ? id : undefined" :disabled="disabled || !options.length" @click="toggle" @keydown.down.prevent="!open && toggle()" @keydown.up.prevent="!open && toggle()">
    <ProviderIcon :provider-key="selected?.provider_key" :logo-asset-id="selected?.logo_asset_id" :size="20" />
    <span class="trigger-model">{{ selected ? modelDisplayName(selected, selected.provider_key) : fallbackLabel }}</span>
    <span v-if="selected?.reasoning_levels?.length" class="trigger-effort" :title="effortLabel">{{ effortShortLabel }}</span><ChevronDown :size="13" />
  </button>
  <Teleport to="body">
    <div v-if="open" :id="id" ref="menu" class="answer-model-menu" :style="position" @keydown="keydown">
      <div v-if="pane === 'summary'" class="summary-options" role="menu" aria-label="模型与推理设置">
        <button type="button" role="menuitem" data-pane="models" @click="showPane('models')">
          <span class="row-label">模型</span>
          <ProviderIcon :provider-key="selected?.provider_key" :logo-asset-id="selected?.logo_asset_id" :size="20" />
          <span class="row-value" :title="selected ? modelDisplayName(selected, selected.provider_key) : fallbackLabel">{{ selected ? modelDisplayName(selected, selected.provider_key) : fallbackLabel }}</span><ChevronRight :size="15" />
        </button>
        <button v-if="selected?.reasoning_levels?.length" type="button" role="menuitem" data-pane="reasoning" @click="showPane('reasoning')">
          <span class="row-label">推理等级</span><span class="row-value">{{ effortLabel }}</span><ChevronRight :size="15" />
        </button>
      </div>
      <template v-else>
        <header class="pane-heading"><button type="button" aria-label="返回模型与推理设置" @click="showPane('summary', pane)"><ArrowLeft :size="16" /></button><span>{{ pane === 'models' ? '选择模型' : '推理等级' }}</span></header>
      </template>
      <label v-if="pane === 'models' && options.length > 4" class="model-search"><Search :size="15" /><input v-model="query" aria-label="搜索模型" placeholder="搜索模型…"></label>
      <div v-if="pane === 'models'" class="model-options" role="menu" aria-label="选择回答模型">
        <section v-for="group in groups" :key="group.name">
          <h3>{{ group.name }}</h3>
          <button v-for="item in group.models" :key="item.model_entry_id" type="button" role="menuitemradio" :aria-checked="selected?.model_entry_id === item.model_entry_id" @click="choose(item)">
            <ProviderIcon :provider-key="item.provider_key" :logo-asset-id="item.logo_asset_id" :size="22" />
            <span class="model-info" :title="item.model_id">{{ modelDisplayName(item, item.provider_key) }}</span>
            <small v-if="item.is_default" class="default-label">默认</small><Check v-if="selected?.model_entry_id === item.model_entry_id" :size="16" />
          </button>
        </section>
        <p v-if="!filtered.length" class="no-model">没有匹配的模型</p>
      </div>
      <div v-if="pane === 'reasoning'" class="model-options reasoning-options" role="menu" aria-label="选择推理等级">
        <button type="button" role="menuitemradio" :aria-checked="reasoningEffort == null" @click="chooseEffort(null)"><span class="model-info">默认 <small>跟随模型配置</small></span><Check v-if="reasoningEffort == null" :size="16" /></button>
        <button v-for="level in selected?.reasoning_levels" :key="level" type="button" role="menuitemradio" :aria-checked="reasoningEffort === level" @click="chooseEffort(level)"><span class="model-info">{{ reasoningLabels[level] }}</span><Check v-if="reasoningEffort === level" :size="16" /></button>
      </div>
      <footer><span>{{ pane === 'reasoning' ? '更高等级可能更慢、消耗更多额度。' : '从下一次发送开始生效' }}</span><RouterLink v-if="canConfigure && pane === 'summary'" to="/admin/model-config" @click="close()">管理模型</RouterLink></footer>
    </div>
  </Teleport>
</template>

<style scoped>
.answer-model-trigger { display: inline-flex; align-items: center; justify-content: center; gap: 7px; min-width: 0; max-width: 280px; height: 36px; padding: 0 8px; border: 0; border-radius: 8px; color: var(--c-text); background: transparent; font: inherit; font-size: var(--text-label); cursor: pointer; }
.answer-model-trigger span { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.answer-model-trigger .trigger-effort { flex: none; padding-left: 8px; border-left: 1px solid var(--c-border); color: var(--c-text-sub); font-size: var(--text-caption); }
.answer-model-trigger > :deep(svg), .summary-options svg, .model-options svg { flex-shrink: 0; }
.answer-model-trigger:hover:not(:disabled) { background: var(--c-surface-2); }
.answer-model-trigger:disabled { opacity: .65; cursor: default; }
.answer-model-menu { position: fixed; z-index: 1600; display: flex; flex-direction: column; padding: 8px; box-sizing: border-box; overflow: auto; border-radius: 12px; background: var(--c-surface); color: var(--c-text); box-shadow: 0 10px 36px rgba(25, 35, 31, .16); font-size: var(--text-label); }
.summary-options button, .pane-heading button { display: flex; align-items: center; gap: 8px; border: 0; border-radius: 7px; background: transparent; color: inherit; font: inherit; cursor: pointer; }
.summary-options button { width: 100%; min-height: 44px; padding: 8px; text-align: left; }
.summary-options button:hover, .pane-heading button:hover { background: var(--c-surface-2); }
.row-label { flex: none; width: 64px; color: var(--c-text-sub); }
.row-value { flex: 1; min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; text-align: right; }
.pane-heading { display: flex; flex: none; align-items: center; gap: 6px; padding: 0 0 6px; font-weight: var(--weight-semibold); }
.pane-heading button { justify-content: center; width: 32px; height: 32px; }
.model-search { display: flex; flex: none; align-items: center; gap: 8px; margin: 0 4px 6px; padding: 8px; border-radius: 7px; background: var(--c-surface-2); color: var(--c-text-sub); }
.model-search:focus-within { outline: 2px solid var(--c-brand-link); outline-offset: -2px; }
input { width: 100%; min-width: 0; padding: 0; border: 0; outline: none; background: transparent; color: var(--c-text); caret-color: var(--c-brand-link); font: inherit; }
input::placeholder { color: var(--c-text-sub); opacity: 1; }
.model-options { max-height: 280px; overflow: auto; scrollbar-width: thin; scrollbar-color: var(--c-border-strong) transparent; }
h3 { margin: 8px 8px 5px; color: var(--c-text-sub); font-size: var(--text-caption); font-weight: var(--weight-medium); }
.model-options button { display: flex; align-items: center; gap: 10px; width: 100%; min-height: 42px; padding: 9px 8px; border: 0; border-radius: 7px; background: transparent; color: inherit; font: inherit; text-align: left; cursor: pointer; }
.model-options button:hover, .model-options button[aria-checked="true"] { background: var(--c-brand-soft); }
.model-info { flex: 1; min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.model-info small { margin-left: 8px; }
small, footer { font-size: var(--text-caption); color: var(--c-text-sub); }
.default-label { color: var(--c-brand-deep); }
footer { display: flex; flex: none; align-items: center; justify-content: space-between; gap: 8px; padding: 12px 8px 4px; margin-top: 6px; border-top: 1px solid var(--c-border); }
a { color: var(--c-brand-link); text-underline-offset: 3px; }
button:focus-visible, a:focus-visible { outline: 2px solid var(--c-brand-link); outline-offset: -2px; }
.no-model { padding: 12px 8px; }
@media (max-width: 600px) { .answer-model-trigger { max-width: 200px; } }
</style>
