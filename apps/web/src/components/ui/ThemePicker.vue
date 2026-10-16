<script setup lang="ts">
import { Check, Palette } from "@lucide/vue";
import { computed, nextTick, onBeforeUnmount, onMounted, ref } from "vue";
import { useColorTheme, type ColorThemeId } from "../../composables/useColorTheme";

const { colorTheme, setColorTheme, themes } = useColorTheme();
const currentName = computed(() => themes.find((theme) => theme.id === colorTheme.value)?.name);
const root = ref<HTMLElement | null>(null);
const trigger = ref<HTMLButtonElement | null>(null);
const menu = ref<HTMLElement | null>(null);
const open = ref(false);
const activeIndex = ref(0);

function focusOption(index: number): void {
  activeIndex.value = (index + themes.length) % themes.length;
  menu.value?.querySelectorAll<HTMLButtonElement>("[role=menuitemradio]")[activeIndex.value]?.focus();
}

async function openMenu(index = themes.findIndex((theme) => theme.id === colorTheme.value)): Promise<void> {
  open.value = true;
  await nextTick();
  focusOption(index);
}

function closeMenu(restoreFocus = false): void {
  open.value = false;
  if (restoreFocus) trigger.value?.focus();
}

function selectTheme(id: ColorThemeId): void {
  setColorTheme(id);
  closeMenu(true);
}

function onMenuKeydown(event: KeyboardEvent): void {
  if (event.key === "Escape") {
    event.preventDefault();
    event.stopPropagation();
    closeMenu(true);
  } else if (event.key === "Tab") {
    // Restore the trigger before normal Tab navigation continues past the popup.
    closeMenu(true);
  } else if (event.key === "ArrowDown" || event.key === "ArrowUp") {
    event.preventDefault();
    focusOption(activeIndex.value + (event.key === "ArrowDown" ? 1 : -1));
  } else if (event.key === "Home" || event.key === "End") {
    event.preventDefault();
    focusOption(event.key === "Home" ? 0 : themes.length - 1);
  }
  // Enter and Space retain native button activation.
}

function onDocumentPointerDown(event: PointerEvent): void {
  if (!root.value?.contains(event.target as Node)) closeMenu();
}

function onFocusOut(event: FocusEvent): void {
  if (!root.value?.contains(event.relatedTarget as Node | null)) closeMenu();
}

onMounted(() => document.addEventListener("pointerdown", onDocumentPointerDown));
onBeforeUnmount(() => document.removeEventListener("pointerdown", onDocumentPointerDown));
</script>

<template>
  <div ref="root" class="theme-picker" @focusout="onFocusOut">
    <button
      ref="trigger"
      type="button"
      class="theme-picker__trigger"
      aria-haspopup="menu"
      :aria-expanded="open"
      :aria-label="`选择配色，当前：${currentName}`"
      @click="open ? closeMenu() : openMenu()"
      @keydown.down.prevent="openMenu()"
      @keydown.up.prevent="openMenu(themes.length - 1)"
      @keydown.esc="closeMenu(true)"
    >
      <Palette :size="17" aria-hidden="true" />
      <span>配色</span>
    </button>
    <div v-if="open" ref="menu" class="theme-picker__panel" role="menu" aria-label="选择配色" @keydown="onMenuKeydown">
      <p class="theme-picker__title">选择配色</p>
      <button
        v-for="(theme, index) in themes"
        :key="theme.id"
        type="button"
        role="menuitemradio"
        tabindex="-1"
        class="theme-picker__option"
        :class="{ 'is-selected': colorTheme === theme.id }"
        :aria-checked="colorTheme === theme.id"
        :aria-label="`${theme.name}，${theme.description}${theme.id === 'original' ? '，默认配色' : ''}`"
        @focus="activeIndex = index"
        @click="selectTheme(theme.id)"
      >
        <span class="theme-picker__swatches" aria-hidden="true">
          <span v-for="color in theme.colors" :key="color" :style="{ backgroundColor: color }" />
        </span>
        <span class="theme-picker__name">{{ theme.name }}</span>
        <span v-if="theme.id === 'original'" class="theme-picker__default">默认</span>
        <Check v-if="colorTheme === theme.id" :size="15" aria-hidden="true" />
        <span v-if="colorTheme === theme.id" class="sr-only">使用中</span>
      </button>
      <p class="theme-picker__note">仅切换配色，保留布局与动效<br>偏好保存在当前浏览器</p>
    </div>
  </div>
</template>

<style scoped>
.theme-picker { position: relative; display: inline-flex; flex: none; }
.theme-picker__trigger {
  display: inline-flex; align-items: center; justify-content: center; gap: 7px;
  min-height: 34px; padding: 6px 12px; border: 1px solid var(--c-border);
  border-radius: var(--r-lg); background: var(--c-brand-soft); color: var(--c-brand-deep);
  font-size: var(--text-caption); font-weight: var(--weight-semibold);
}
.theme-picker__trigger:hover { border-color: var(--c-border-strong); background: var(--c-surface-hover); }
.theme-picker__panel {
  position: absolute; z-index: 200; top: calc(100% + 10px); right: 0;
  width: 292px; max-width: calc(100vw - 24px); padding: 12px;
  border: 1px solid var(--c-border); border-radius: 18px;
  background: var(--c-surface); color: var(--c-text); box-shadow: var(--sh-3);
}
.theme-picker__title { margin: 2px 7px 10px; font-size: var(--text-label); font-weight: var(--weight-semibold); }
.theme-picker__option {
  display: flex; align-items: center; gap: 10px; width: 100%; min-height: 50px;
  padding: 7px; border: 1px solid transparent; border-radius: 9px;
  background: transparent; color: var(--c-text); text-align: left;
}
.theme-picker__option:hover { background: var(--c-surface-hover); }
.theme-picker__option.is-selected { background: var(--c-brand-soft); color: var(--c-brand-deep); }
.theme-picker__option:focus-visible { outline: var(--focus-outline); outline-offset: -2px; }
.theme-picker__swatches {
  display: flex; flex: none; gap: 3px; padding: 3px; border: 1px solid var(--c-border);
  border-radius: 7px; background: var(--c-surface);
}
.theme-picker__swatches > span { width: 24px; height: 28px; border-radius: 3px; }
.theme-picker__name { flex: 1; font-size: var(--text-caption); font-weight: var(--weight-semibold); white-space: nowrap; }
.theme-picker__default { padding: 2px 5px; border-radius: 4px; background: var(--c-surface); color: var(--c-text-sub); font-size: var(--text-caption); }
.theme-picker__note { margin: 10px 0 2px; padding-top: 10px; border-top: 1px solid var(--c-border); color: var(--c-text-sub); text-align: center; font-size: var(--text-caption); line-height: 1.7; }
</style>
