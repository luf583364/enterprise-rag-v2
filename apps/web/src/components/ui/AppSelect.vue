<script setup lang="ts">
import {
  computed,
  getCurrentInstance,
  nextTick,
  onBeforeUnmount,
  onMounted,
  ref,
  watch,
} from "vue";

import AppIcon from "@/components/AppIcon.vue";
import type { AppSelectOption, AppSelectValue } from "./select";

const props = withDefaults(
  defineProps<{
    modelValue?: AppSelectValue | null;
    options: readonly AppSelectOption[];
    placeholder?: string;
    ariaLabel?: string;
    disabled?: boolean;
    invalid?: boolean;
    id?: string;
    name?: string;
    size?: "small" | "medium";
    fit?: boolean;
  }>(),
  {
    modelValue: undefined,
    placeholder: "请选择",
    ariaLabel: "请选择",
    disabled: false,
    invalid: false,
    id: undefined,
    name: undefined,
    size: "medium",
    fit: false,
  },
);

const emit = defineEmits<{
  "update:modelValue": [value: AppSelectValue];
  change: [value: AppSelectValue];
} >();

const trigger = ref<HTMLButtonElement | null>(null);
const menu = ref<HTMLElement | null>(null);
const open = ref(false);
const activeIndex = ref(-1);
const internalValue = ref<AppSelectValue | null | undefined>(
  props.modelValue ?? props.options.find((option) => !option.disabled)?.value,
);
const menuStyle = ref<Record<string, string>>({});

const componentId = `app-select-${getCurrentInstance()?.uid ?? 0}`;
const triggerId = computed(() => props.id || `${componentId}-trigger`);
const listboxId = `${componentId}-listbox`;
const effectiveValue = computed(() =>
  props.modelValue === undefined ? internalValue.value : props.modelValue,
);
const selectedOption = computed(() =>
  props.options.find((option) => Object.is(option.value, effectiveValue.value)),
);
const selectedLabel = computed(() => selectedOption.value?.label || props.placeholder);
const activeDescendant = computed(() =>
  open.value && activeIndex.value >= 0 ? `${componentId}-option-${activeIndex.value}` : undefined,
);

watch(
  () => props.modelValue,
  (value) => {
    if (value !== undefined) internalValue.value = value;
  },
);

watch(
  () => props.options,
  (options) => {
    if (props.modelValue === undefined && !options.some((option) => Object.is(option.value, internalValue.value))) {
      internalValue.value = options.find((option) => !option.disabled)?.value;
    }
    if (open.value) setActiveToSelection();
  },
  { deep: true },
);

function setActiveToSelection(): void {
  const selectedIndex = props.options.findIndex(
    (option) => !option.disabled && Object.is(option.value, effectiveValue.value),
  );
  activeIndex.value = selectedIndex >= 0
    ? selectedIndex
    : props.options.findIndex((option) => !option.disabled);
}

function moveActive(direction: 1 | -1): void {
  if (!props.options.length) return;
  let index = activeIndex.value;
  for (let attempts = 0; attempts < props.options.length; attempts += 1) {
    index = (index + direction + props.options.length) % props.options.length;
    if (!props.options[index]?.disabled) {
      activeIndex.value = index;
      nextTick(() => document.getElementById(`${componentId}-option-${index}`)?.scrollIntoView({ block: "nearest" }));
      return;
    }
  }
}

function moveToEdge(edge: "first" | "last"): void {
  const indexes = props.options.map((_, index) => index);
  const index = (edge === "first" ? indexes : indexes.reverse()).find(
    (candidate) => !props.options[candidate]?.disabled,
  );
  if (index !== undefined) activeIndex.value = index;
}

function updateMenuPosition(): void {
  if (!open.value || !trigger.value) return;
  const rect = trigger.value.getBoundingClientRect();
  const viewportGap = 8;
  const menuGap = 6;
  const estimatedHeight = Math.min(props.options.length * 42 + 12, 320);
  const spaceBelow = window.innerHeight - rect.bottom - viewportGap;
  const spaceAbove = rect.top - viewportGap;
  const placeAbove = spaceBelow < Math.min(estimatedHeight, 180) && spaceAbove > spaceBelow;
  const maxHeight = Math.max(96, Math.min(320, placeAbove ? spaceAbove - menuGap : spaceBelow - menuGap));
  const width = Math.min(Math.max(rect.width, 148), window.innerWidth - viewportGap * 2);
  const left = Math.min(Math.max(viewportGap, rect.left), window.innerWidth - width - viewportGap);
  const top = placeAbove
    ? Math.max(viewportGap, rect.top - Math.min(estimatedHeight, maxHeight) - menuGap)
    : rect.bottom + menuGap;

  menuStyle.value = {
    top: `${Math.round(top)}px`,
    left: `${Math.round(left)}px`,
    width: `${Math.round(width)}px`,
    maxHeight: `${Math.round(maxHeight)}px`,
  };
}

async function showMenu(preferredDirection?: 1 | -1): Promise<void> {
  if (props.disabled || !props.options.length) return;
  open.value = true;
  setActiveToSelection();
  if (preferredDirection && !selectedOption.value) moveActive(preferredDirection);
  await nextTick();
  updateMenuPosition();
}

function hideMenu(restoreFocus = false): void {
  open.value = false;
  activeIndex.value = -1;
  if (restoreFocus) nextTick(() => trigger.value?.focus());
}

function toggleMenu(): void {
  if (open.value) hideMenu();
  else void showMenu();
}

function selectOption(option: AppSelectOption): void {
  if (option.disabled) return;
  internalValue.value = option.value;
  emit("update:modelValue", option.value);
  emit("change", option.value);
  hideMenu(true);
}

function onKeydown(event: KeyboardEvent): void {
  if (props.disabled) return;
  if (event.key === "ArrowDown" || event.key === "ArrowUp") {
    event.preventDefault();
    if (!open.value) void showMenu(event.key === "ArrowDown" ? 1 : -1);
    else moveActive(event.key === "ArrowDown" ? 1 : -1);
    return;
  }
  if (event.key === "Home" && open.value) {
    event.preventDefault();
    moveToEdge("first");
    return;
  }
  if (event.key === "End" && open.value) {
    event.preventDefault();
    moveToEdge("last");
    return;
  }
  if ((event.key === "Enter" || event.key === " ") && open.value) {
    event.preventDefault();
    const option = props.options[activeIndex.value];
    if (option) selectOption(option);
    return;
  }
  if (event.key === "Enter" || event.key === " ") {
    event.preventDefault();
    void showMenu();
    return;
  }
  if (event.key === "Escape" && open.value) {
    event.preventDefault();
    hideMenu(true);
  } else if (event.key === "Tab") {
    hideMenu();
  }
}

function onDocumentPointerDown(event: PointerEvent): void {
  const target = event.target as Node;
  if (!trigger.value?.contains(target) && !menu.value?.contains(target)) hideMenu();
}

function onViewportChange(): void {
  if (open.value) updateMenuPosition();
}

onMounted(() => {
  document.addEventListener("pointerdown", onDocumentPointerDown);
  window.addEventListener("resize", onViewportChange);
  document.addEventListener("scroll", onViewportChange, true);
});

onBeforeUnmount(() => {
  document.removeEventListener("pointerdown", onDocumentPointerDown);
  window.removeEventListener("resize", onViewportChange);
  document.removeEventListener("scroll", onViewportChange, true);
});
</script>

<template>
  <div
    class="app-select"
    :class="[
      `app-select--${size}`,
      { 'app-select--fit': fit, 'is-open': open, 'is-disabled': disabled, 'is-invalid': invalid },
    ]"
  >
    <input v-if="name" type="hidden" :name="name" :value="effectiveValue ?? ''">
    <button
      :id="triggerId"
      ref="trigger"
      type="button"
      class="app-select__trigger"
      role="combobox"
      aria-haspopup="listbox"
      :aria-label="ariaLabel"
      :aria-controls="listboxId"
      :aria-expanded="open"
      :aria-activedescendant="activeDescendant"
      :aria-invalid="invalid || undefined"
      :disabled="disabled"
      @click="toggleMenu"
      @keydown="onKeydown"
    >
      <span class="app-select__value" :class="{ 'is-placeholder': !selectedOption }">{{ selectedLabel }}</span>
      <AppIcon class="app-select__chevron" name="chevronDown" :size="14" />
    </button>

    <Teleport to="body">
      <div
        v-if="open"
        :id="listboxId"
        ref="menu"
        class="app-select__menu"
        role="listbox"
        :aria-label="ariaLabel"
        :style="menuStyle"
      >
        <button
          v-for="(option, index) in options"
          :id="`${componentId}-option-${index}`"
          :key="`${typeof option.value}:${option.value}`"
          type="button"
          class="app-select__option"
          :class="{
            'is-selected': Object.is(option.value, effectiveValue),
            'is-active': index === activeIndex,
          }"
          role="option"
          :aria-selected="Object.is(option.value, effectiveValue)"
          :disabled="option.disabled"
          @mouseenter="!option.disabled && (activeIndex = index)"
          @click="selectOption(option)"
        >
          <span>{{ option.label }}</span>
          <AppIcon
            v-if="Object.is(option.value, effectiveValue)"
            class="app-select__check"
            name="check"
            :size="15"
          />
        </button>
      </div>
    </Teleport>
  </div>
</template>

<style scoped>
.app-select {
  position: relative;
  display: inline-block;
  width: 100%;
  min-width: 0;
  color: var(--c-text);
  font: inherit;
  vertical-align: middle;
}

.app-select__trigger {
  display: flex;
  width: 100%;
  min-width: 0;
  min-height: 40px;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  border: 1px solid rgba(var(--c-brand-rgb), 0.24);
  border-radius: 14px;
  background: color-mix(in srgb, var(--c-surface) 96%, transparent);
  color: var(--c-text);
  padding: 0 12px 0 14px;
  font-size: var(--text-label);
  font-weight: var(--weight-semibold);
  line-height: 1.35;
  text-align: left;
  box-shadow: 0 1px 2px rgba(36, 35, 31, 0.025);
}

.app-select--small .app-select__trigger {
  min-height: 34px;
  border-radius: 11px;
  padding-inline: 11px 10px;
  font-size: var(--text-caption);
}

.app-select--fit {
  width: auto;
}

.app-select--fit .app-select__trigger {
  min-width: 108px;
}

.app-select__trigger:hover:not(:disabled) {
  border-color: rgba(var(--c-brand-rgb), 0.48);
  background: var(--c-surface);
}

.app-select__trigger:focus-visible,
.is-open .app-select__trigger {
  border-color: var(--c-brand-link);
  outline: 0;
  box-shadow: 0 0 0 3px rgba(var(--c-brand-rgb), 0.12);
}

.is-invalid .app-select__trigger {
  border-color: var(--c-danger);
}

.app-select__value {
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.app-select__value.is-placeholder {
  color: var(--c-text-muted);
  font-weight: var(--weight-medium);
}

.app-select__chevron {
  flex: 0 0 auto;
  color: var(--c-text-sub);
  transition: transform 0.18s ease;
}

.is-open .app-select__chevron {
  transform: rotate(180deg);
}

.app-select__trigger:disabled {
  cursor: not-allowed;
  border-color: var(--c-border);
  background: var(--c-surface-2);
  color: var(--c-text-muted);
  opacity: 0.72;
}

.app-select__menu {
  position: fixed;
  z-index: 2400;
  display: grid;
  gap: 3px;
  overflow-x: hidden;
  overflow-y: auto;
  border: 1px solid var(--c-border);
  border-radius: 14px;
  background: color-mix(in srgb, var(--c-surface) 99%, transparent);
  padding: 6px;
  box-shadow: 0 16px 38px rgba(36, 35, 31, 0.16), 0 2px 8px rgba(36, 35, 31, 0.07);
  animation: app-select-enter 0.14s ease-out;
}

.app-select__option {
  display: grid;
  width: 100%;
  min-height: 36px;
  grid-template-columns: minmax(0, 1fr) auto;
  align-items: center;
  gap: 10px;
  border: 0;
  border-radius: 9px;
  background: transparent;
  color: var(--c-text);
  padding: 8px 10px;
  font-size: var(--text-label);
  line-height: 1.35;
  text-align: left;
}

.app-select__option span {
  min-width: 0;
  overflow-wrap: anywhere;
}

.app-select__option.is-active:not(:disabled) {
  background: var(--c-surface-hover);
}

.app-select__option.is-selected {
  background: var(--c-brand-soft);
  color: var(--c-brand-link);
  font-weight: var(--weight-semibold);
}

.app-select__option.is-selected.is-active {
  background: var(--c-brand-soft);
}

.app-select__option:disabled {
  cursor: not-allowed;
  color: var(--c-text-muted);
  opacity: 0.58;
}

.app-select__check {
  color: var(--c-brand-link);
}

@keyframes app-select-enter {
  from {
    opacity: 0;
    transform: translateY(-4px) scale(0.985);
  }
  to {
    opacity: 1;
    transform: translateY(0) scale(1);
  }
}

@media (prefers-reduced-motion: reduce) {
  .app-select__menu {
    animation: none;
  }

  .app-select__chevron {
    transition: none;
  }
}
</style>
