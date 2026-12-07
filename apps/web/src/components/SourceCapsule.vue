<script lang="ts">
export type SourceCapsuleKind = "pdf" | "word" | "sheet" | "image" | "document" | "web" | "data" | "metric" | "concept";
</script>

<script setup lang="ts">
import { computed, getCurrentInstance, nextTick, onBeforeUnmount, onMounted, ref } from "vue";
import { ChartColumn, Database, FileSpreadsheet, FileText, Image, Link } from "@lucide/vue";
import { safeCitationHttpsUrl } from "@/utils/citationSources";

defineOptions({ inheritAttrs: false });
const props = withDefaults(defineProps<{
  label: string;
  kind?: SourceCapsuleKind;
  description?: string;
  href?: string | null;
  disabled?: boolean;
}>(), { kind: "concept", description: "", href: null, disabled: false });
const emit = defineEmits<{ activate: []; preview: [active: boolean] }>();
const url = computed(() => safeCitationHttpsUrl(props.href));
const unavailable = computed(() => props.disabled || Boolean(props.href && !url.value));
const icon = computed(() => ({ pdf: FileText, word: FileText, sheet: FileSpreadsheet, image: Image,
  document: FileText, web: Link, data: Database, metric: ChartColumn, concept: null })[props.kind]);
const typeLabel = computed(() => ({ pdf: "PDF", word: "Word", sheet: "Excel", image: "图片",
  document: "文档", web: "链接", data: "数据", metric: "指标", concept: "" })[props.kind]);
const trigger = ref<HTMLElement | null>(null);
const tooltip = ref<HTMLElement | null>(null);
const visible = ref(false);
const position = ref({ left: "8px", top: "8px" });
const tooltipId = `source-tooltip-${getCurrentInstance()?.uid}`;
let timer: ReturnType<typeof setTimeout> | undefined;

function place(): void {
  if (!visible.value || !trigger.value || !tooltip.value) return;
  const anchor = trigger.value.getBoundingClientRect();
  const box = tooltip.value.getBoundingClientRect();
  const left = Math.max(8, Math.min(anchor.left + (anchor.width - box.width) / 2, window.innerWidth - box.width - 8));
  const above = anchor.top - box.height - 8;
  const top = Math.max(8, above >= 8 ? above : Math.min(anchor.bottom + 8, window.innerHeight - box.height - 8));
  position.value = { left: `${left}px`, top: `${top}px` };
}
function keepOpen(): void { clearTimeout(timer); }
function show(delay = 200): void {
  keepOpen();
  emit("preview", true);
  timer = setTimeout(async () => {
    visible.value = true;
    await nextTick();
    place();
  }, delay);
}
function close(): void {
  keepOpen();
  visible.value = false;
  emit("preview", false);
}
function leave(): void { keepOpen(); timer = setTimeout(close, 100); }
function activate(event: MouseEvent): void {
  if (unavailable.value) event.preventDefault();
  else emit("activate");
}
onMounted(() => {
  window.addEventListener("resize", place);
  window.addEventListener("scroll", place, true);
});
onBeforeUnmount(() => {
  keepOpen();
  window.removeEventListener("resize", place);
  window.removeEventListener("scroll", place, true);
});
</script>

<template>
  <span class="source-capsule-anchor" @mouseenter="show()" @mouseleave="leave">
    <component
      :is="url ? 'a' : 'button'" ref="trigger" v-bind="$attrs" class="source-capsule"
      :type="url ? undefined : 'button'" :href="url ?? undefined" :target="url ? '_blank' : undefined"
      :rel="url ? 'noopener noreferrer' : undefined" :aria-disabled="unavailable || undefined"
      :aria-label="[typeLabel, label, description].filter(Boolean).join(' · ')"
      :aria-describedby="visible ? tooltipId : undefined" :data-source-kind="kind"
      @click="activate" @focus="show(0)" @blur="close" @keydown.esc.stop="close"
    >
      <component :is="icon" v-if="icon" :size="14" aria-hidden="true" />
      <span v-if="typeLabel" class="source-capsule__type" aria-hidden="true">{{ typeLabel }}</span>
      <span class="source-capsule__label">{{ label }}</span>
    </component>
    <Teleport to="body">
      <div
        v-if="visible" :id="tooltipId" ref="tooltip" role="tooltip" class="source-tooltip" :style="position"
        @mouseenter="keepOpen" @mouseleave="leave"
      >
        <span>{{ label }}</span>
        <small v-if="description">{{ description }}</small>
      </div>
    </Teleport>
  </span>
</template>

<style scoped>
.source-capsule-anchor { display: inline-flex; min-width: 0; max-width: min(160px, 100%); }
.source-capsule {
  display: inline-flex; align-items: center; gap: 5px; min-width: 0; max-width: min(160px, 100%);
  height: 28px; padding: 0 9px; border: var(--border-width) solid var(--c-border); border-radius: 999px;
  background: var(--c-surface-2); color: var(--c-text-sub); font-size: var(--text-caption); font-weight: var(--weight-regular);
  line-height: 1; text-decoration: none; cursor: pointer;
  transition: background-color 140ms ease, border-color 140ms ease, color 140ms ease;
}
.source-capsule svg, .source-capsule__type { flex: none; }
.source-capsule__type { font-size: var(--text-caption); }
.source-capsule__label { min-width: 0; overflow: hidden; white-space: nowrap; text-overflow: ellipsis; }
.source-capsule:hover { background: var(--c-surface-hover); color: var(--c-text); border-color: var(--c-border-strong); }
.source-capsule:focus-visible { outline: var(--focus-outline); outline-offset: 3px; }
.source-capsule[aria-disabled="true"] { cursor: default; }
.source-tooltip {
  position: fixed; z-index: 1100; display: grid; gap: 4px; width: max-content;
  max-width: min(320px, calc(100vw - 16px)); max-height: min(280px, calc(100dvh - 16px)); overflow: auto;
  border: var(--border-width) solid var(--c-border); border-radius: 8px; padding: 9px 11px;
  background: var(--c-surface); color: var(--c-text); font-size: var(--text-caption); line-height: 1.6;
  overflow-wrap: anywhere; box-shadow: var(--sh-1); animation: tooltip-reveal 140ms ease-out;
}
.source-tooltip small { color: var(--c-text-sub); font-size: var(--text-caption); }
@keyframes tooltip-reveal { from { opacity: 0; } to { opacity: 1; } }
@media (prefers-reduced-motion: reduce) {
  .source-capsule { transition: none; }
  .source-tooltip { animation: none; }
}
</style>
