<script setup lang="ts">
import { computed, getCurrentInstance, nextTick, onBeforeUnmount, onMounted, ref, watch } from "vue";
import { RouterLink } from "vue-router";
import { Check, ChevronDown, Search } from "@lucide/vue";
import ProviderIcon from "@/components/ui/ProviderIcon.vue";
import type { AnswerModelOptionV1 } from "@shared/networkPolicy";

const props = withDefaults(defineProps<{
  options: AnswerModelOptionV1[]; modelValue?: string | null; disabled?: boolean;
  fallbackLabel?: string; canConfigure?: boolean;
}>(), { modelValue: null, fallbackLabel: "暂无可用模型", disabled: false, canConfigure: false });
const emit = defineEmits<{ 'update:modelValue': [id: string] }>();
const trigger = ref<HTMLButtonElement>();
const menu = ref<HTMLElement>();
const open = ref(false);
const restorePending = ref(false);
const query = ref("");
const position = ref<Record<string, string>>({});
const id = `answer-model-menu-${getCurrentInstance()?.uid ?? 0}`;
const selected = computed(() => props.options.find(item => item.model_entry_id === props.modelValue)
  ?? props.options.find(item => item.is_default));
const filtered = computed(() => props.options.filter(item => `${item.display_name} ${item.model_id} ${item.provider_display_name ?? ''}`.toLocaleLowerCase().includes(query.value.toLocaleLowerCase().trim())));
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
  position.value = { width: `${width}px`, left: `${Math.max(12, Math.min(rect.right - width, window.innerWidth - width - 12))}px`,
    bottom: `${Math.max(12, window.innerHeight - rect.top + 8)}px`, maxHeight: `${Math.max(100, rect.top - 20)}px` };
}
function restoreFocus() {
  if (props.disabled) { restorePending.value = true; return; }
  trigger.value?.focus(); restorePending.value = false;
}
function close(restore = false) { open.value = false; if (restore) void nextTick(restoreFocus); }
async function toggle() {
  if (props.disabled || !props.options.length) return;
  if (open.value) { close(); return; }
  query.value = ""; open.value = true;
  await nextTick(); place();
  (menu.value?.querySelector('input') ?? menu.value?.querySelector<HTMLElement>('[aria-checked="true"]') ?? menu.value?.querySelector<HTMLElement>('[role="menuitemradio"]'))?.focus();
}
function choose(item: AnswerModelOptionV1) {
  if (props.disabled || !props.options.some(option => option.model_entry_id === item.model_entry_id)) return;
  emit('update:modelValue', item.model_entry_id); close(true);
}
function keydown(event: KeyboardEvent) {
  if (event.key === 'Escape') { event.preventDefault(); event.stopPropagation(); close(true); return; }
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
watch(() => [props.disabled, props.modelValue, props.options], () => close());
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
    <span>{{ selected?.display_name ?? fallbackLabel }}</span><ChevronDown :size="13" />
  </button>
  <Teleport to="body">
    <div v-if="open" :id="id" ref="menu" class="answer-model-menu" :style="position" @keydown="keydown">
      <label v-if="options.length > 4" class="model-search"><Search :size="15" /><input v-model="query" aria-label="搜索模型" placeholder="搜索模型…"></label>
      <div class="model-options" role="menu" aria-label="选择回答模型">
        <section v-for="group in groups" :key="group.name">
          <h3>{{ group.name }}</h3>
          <button v-for="item in group.models" :key="item.model_entry_id" type="button" role="menuitemradio" :aria-checked="selected?.model_entry_id === item.model_entry_id" @click="choose(item)">
            <ProviderIcon :provider-key="item.provider_key" :logo-asset-id="item.logo_asset_id" :size="26" />
            <span class="model-info"><b>{{ item.display_name }}</b><small>{{ item.model_id }}</small></span>
            <small v-if="item.is_default" class="default-label">默认</small><Check v-if="selected?.model_entry_id === item.model_entry_id" :size="16" />
          </button>
        </section>
        <p v-if="!filtered.length" class="no-model">没有匹配的模型</p>
      </div>
      <footer><span>从下一次发送开始生效</span><RouterLink v-if="canConfigure" to="/admin/model-config" @click="close()">管理模型</RouterLink></footer>
    </div>
  </Teleport>
</template>

<style scoped>
.answer-model-trigger { display: inline-flex; align-items: center; justify-content: center; gap: 7px; min-width: 0; max-width: 240px; height: 36px; padding: 0 8px; border: 0; border-radius: 8px; color: var(--c-text); background: transparent; font: inherit; font-size: var(--text-label); cursor: pointer; }
.answer-model-trigger span { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.answer-model-trigger:hover:not(:disabled) { background: var(--c-surface-2); }
.answer-model-trigger:disabled { opacity: .65; cursor: default; }
.answer-model-menu { position: fixed; z-index: 1600; display: flex; flex-direction: column; padding: 8px; box-sizing: border-box; overflow: auto; border: 1px solid var(--c-border); border-radius: 12px; background: var(--c-surface); color: var(--c-text); box-shadow: 0 12px 32px rgba(25, 35, 31, .12); font-size: var(--text-label); }
.model-search { display: flex; flex: none; align-items: center; gap: 8px; padding: 5px 8px 12px; }
input { width: 100%; min-width: 0; border: 0; background: transparent; color: inherit; font: inherit; }
.model-options { overflow: auto; scrollbar-width: thin; scrollbar-color: var(--c-border-strong) transparent; }
h3 { margin: 8px 8px 5px; color: var(--c-text-sub); font-size: var(--text-caption); font-weight: var(--weight-medium); }
.model-options button { display: flex; align-items: center; gap: 10px; width: 100%; min-height: 54px; padding: 9px 8px; border: 0; border-radius: 7px; background: transparent; color: inherit; font: inherit; text-align: left; cursor: pointer; }
.model-options button:hover, .model-options button[aria-checked="true"] { background: var(--c-brand-soft); }
.model-info { display: grid; flex: 1; min-width: 0; gap: 3px; }
b, small { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
b { font-weight: var(--weight-semibold); } small, footer { font-size: var(--text-caption); color: var(--c-text-sub); }
.default-label { color: var(--c-brand-deep); }
footer { display: flex; flex: none; align-items: center; justify-content: space-between; gap: 8px; padding: 12px 8px 4px; margin-top: 6px; border-top: 1px solid var(--c-border); }
a { color: var(--c-brand-link); text-underline-offset: 3px; }
button:focus-visible, input:focus-visible, a:focus-visible { outline: 2px solid var(--c-brand-link); outline-offset: 2px; }
.no-model { padding: 12px 8px; }
@media(max-width: 600px) { .answer-model-trigger { max-width: 158px; } }
@media(max-width: 430px) { .answer-model-trigger { max-width: 100px; padding: 0 4px; gap: 4px; } }
</style>
