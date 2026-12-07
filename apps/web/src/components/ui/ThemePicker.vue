<script setup lang="ts">
import { Check, Palette, Search, X } from "@lucide/vue";
import { computed, nextTick, onBeforeUnmount, ref } from "vue";
import { useColorTheme, type ColorThemeId } from "../../composables/useColorTheme";

defineProps<{ workspace?: boolean }>();

const { colorTheme, setColorTheme, themes, workspaceBackground, setWorkspaceBackground } = useColorTheme();
const currentName = computed(() => themes.find(theme => theme.id === colorTheme.value)?.name);
const trigger = ref<HTMLButtonElement | null>(null);
const dialog = ref<HTMLDialogElement | null>(null);
const search = ref<HTMLInputElement | null>(null);
const open = ref(false);
const query = ref("");
const category = ref("all");
const categories = [{ id: "all", label: "全部" }, { id: "classic", label: "经典配色" }, { id: "inspiration", label: "灵感配色" }];
const filteredThemes = computed(() => themes.filter(theme =>
  (category.value === "all" || theme.category === category.value)
  && [theme.name, theme.description, ...theme.colors].join(" ").toLowerCase().includes(query.value.trim().toLowerCase()),
));

async function openPicker(): Promise<void> {
  query.value = "";
  category.value = "all";
  open.value = true;
  await nextTick();
  dialog.value?.showModal();
  search.value?.focus();
}

function closePicker(): void {
  dialog.value?.close();
  open.value = false;
  trigger.value?.focus();
}

function selectTheme(id: ColorThemeId): void {
  setColorTheme(id);
  closePicker();
}

function onGridKeydown(event: KeyboardEvent): void {
  const grid = event.currentTarget as HTMLElement;
  const options = [...grid.querySelectorAll<HTMLButtonElement>(".theme-picker__option")];
  const index = options.indexOf(event.target as HTMLButtonElement);
  if (index < 0) return;
  const columns = getComputedStyle(grid).gridTemplateColumns.split(" ").length;
  const offsets: Record<string, number> = { ArrowRight: 1, ArrowLeft: -1, ArrowDown: columns, ArrowUp: -columns };
  const next = event.key === "Home" ? 0 : event.key === "End" ? options.length - 1 : index + (offsets[event.key] ?? 0);
  if (event.key in offsets || event.key === "Home" || event.key === "End") {
    event.preventDefault();
    options[Math.max(0, Math.min(next, options.length - 1))]?.focus();
  }
}

function onBackdropClick(event: MouseEvent): void {
  if (event.target !== dialog.value || !dialog.value) return;
  const bounds = dialog.value.getBoundingClientRect();
  if (event.clientX < bounds.left || event.clientX > bounds.right || event.clientY < bounds.top || event.clientY > bounds.bottom) closePicker();
}

function containTab(event: KeyboardEvent): void {
  const controls = dialog.value?.querySelectorAll<HTMLElement>("button, input");
  const first = controls?.[0], last = controls?.[controls.length - 1];
  if (event.shiftKey && document.activeElement === first) {
    event.preventDefault(); last?.focus();
  } else if (!event.shiftKey && document.activeElement === last) {
    event.preventDefault(); first?.focus();
  }
}

onBeforeUnmount(() => dialog.value?.close());
</script>

<template>
  <div class="theme-picker">
    <button ref="trigger" type="button" class="theme-picker__trigger" aria-haspopup="dialog"
      :aria-expanded="open" :aria-label="'选择配色，当前：' + currentName"
      @click="openPicker" @keydown.down.prevent="openPicker">
      <Palette :size="17" aria-hidden="true" /><span>配色</span>
    </button>
    <dialog v-if="open" ref="dialog" class="theme-picker__panel" aria-label="选择配色"
      @cancel.prevent="closePicker" @click="onBackdropClick" @keydown.tab="containTab">
      <header class="theme-picker__header">
        <div><h2>选择配色</h2><p>{{ workspace ? "可以分别选择工作区背景和强调色。" : "选择登录页与工作区共用的强调色。" }}</p></div>
        <button type="button" class="theme-picker__close" aria-label="关闭配色面板" @click="closePicker"><X :size="20" /></button>
      </header>
      <div v-if="workspace" class="theme-picker__categories theme-picker__background" role="group" aria-label="工作区背景">
        <span>工作区背景</span>
        <button type="button" :aria-pressed="workspaceBackground === 'white'" @click="setWorkspaceBackground('white')">纯白（默认）</button>
        <button type="button" :aria-pressed="workspaceBackground === 'gradient'" @click="setWorkspaceBackground('gradient')">经典渐变</button>
      </div>
      <div class="theme-picker__toolbar">
        <div class="theme-picker__categories" role="group" aria-label="配色分类">
          <button v-for="item in categories" :key="item.id" type="button" :aria-pressed="category === item.id"
            @click="category = item.id">{{ item.label }}</button>
        </div>
        <label class="theme-picker__search field-shell"><Search :size="16" aria-hidden="true" />
          <input ref="search" v-model="query" type="search" aria-label="搜索配色" placeholder="搜索名称或颜色" />
        </label>
      </div>
      <div class="theme-picker__choices" role="group" aria-label="配色方案" @keydown="onGridKeydown">
        <button v-for="theme in filteredThemes" :key="theme.id" type="button" class="theme-picker__option"
          :aria-pressed="colorTheme === theme.id"
          :aria-label="theme.name + '，' + theme.description + (theme.id === 'original' ? '，默认配色' : '')"
          @click="selectTheme(theme.id)">
          <span class="theme-picker__swatches" aria-hidden="true">
            <span v-for="color in theme.colors" :key="color" :style="{ backgroundColor: color }" />
          </span>
          <span class="theme-picker__copy"><span class="theme-picker__name">{{ theme.name }}</span>
            <span class="theme-picker__description">{{ theme.description }}</span></span>
          <Check v-if="colorTheme === theme.id" :size="16" aria-hidden="true" />
          <span v-if="colorTheme === theme.id" class="sr-only">使用中</span>
        </button>
        <p v-if="!filteredThemes.length" class="theme-picker__empty">没有找到配色，试试其他名称或切换分类。</p>
      </div>
      <footer class="theme-picker__note"><span role="status">{{ filteredThemes.length }} 款配色</span><span>即时切换 · 偏好保存在当前浏览器</span></footer>
    </dialog>
  </div>
</template>

<style scoped>
.theme-picker { display: inline-flex; flex: none; }
.theme-picker__trigger {
  display: inline-flex; align-items: center; justify-content: center; gap: 7px;
  min-height: 34px; padding: 6px 12px; border: var(--border-width) solid var(--c-border);
  border-radius: var(--r-md); background: var(--c-surface); color: var(--c-brand-deep);
  font-size: var(--text-caption); font-weight: var(--weight-semibold);
}
.theme-picker__trigger:hover { border-color: var(--c-border-strong); background: var(--c-surface-hover); }
.theme-picker__panel {
  width: min(760px, calc(100vw - 48px)); height: min(580px, calc(100dvh - 64px)); max-height: none;
  padding: 24px; border: 0; border-radius: var(--r-panel);
  background: var(--c-surface); color: var(--c-text); box-shadow: var(--elevation-prominent);
}
.theme-picker__panel[open] { display: flex; flex-direction: column; gap: 20px; }
.theme-picker__panel::backdrop { background: var(--overlay-mask); }
.theme-picker__header { display: flex; align-items: flex-start; justify-content: space-between; gap: 16px; }
.theme-picker__header h2 { margin: 0; font-size: 20px; }
.theme-picker__header p { margin: 5px 0 0; color: var(--c-text-sub); font-size: var(--text-label); }
.theme-picker__close { display: grid; place-items: center; width: 32px; height: 32px; border: 0; border-radius: var(--r-md); color: var(--c-text-sub); background: transparent; }
.theme-picker__close:hover { background: var(--c-surface-hover); color: var(--c-text); }
.theme-picker__toolbar { display: flex; justify-content: space-between; gap: 12px; flex-wrap: wrap; }
.theme-picker__categories { display: flex; gap: 4px; }
.theme-picker__background { align-items: center; flex-wrap: wrap; }
.theme-picker__background > span { margin-right: 8px; color: var(--c-text-sub); font-size: var(--text-label); }
.theme-picker__categories button { border: 0; border-radius: var(--r-md); padding: 7px 12px; color: var(--c-text-sub); background: transparent; font-size: var(--text-label); }
.theme-picker__categories button[aria-pressed="true"] { color: var(--c-brand-deep); background: var(--c-brand-soft); font-weight: var(--weight-semibold); }
.theme-picker__search { display: flex; align-items: center; gap: 8px; padding: 6px 10px; color: var(--c-text-sub); }
.theme-picker__search input { width: 160px; min-width: 0; }
.theme-picker__choices { flex: 1; min-height: 0; overflow-y: auto; overscroll-behavior: contain; scrollbar-width: thin; display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); align-content: start; gap: 14px; padding: 3px; }
.theme-picker__option { position: relative; display: flex; align-items: center; flex-wrap: wrap; gap: 10px; min-width: 0; padding: 8px; border: var(--border-width) solid var(--c-border); border-radius: var(--r-lg); background: transparent; color: var(--c-text); text-align: left; }
.theme-picker__option:hover { background: var(--c-surface-hover); border-color: var(--c-border-strong); }
.theme-picker__option[aria-pressed="true"] { border-color: var(--c-brand-link); background: var(--c-brand-soft); color: var(--c-brand-deep); }
.theme-picker__option:focus-visible { outline: var(--focus-outline); outline-offset: 1px; }
.theme-picker__swatches { display: flex; width: 100%; height: 58px; overflow: hidden; border-radius: 6px; }
.theme-picker__swatches > span { flex: 1; }
.theme-picker__copy { flex: 1; display: grid; gap: 3px; padding: 0 2px 3px; }
.theme-picker__name { font-size: var(--text-label); font-weight: var(--weight-semibold); }
.theme-picker__description { color: var(--c-text-sub); font-size: var(--text-caption); }
.theme-picker__empty { grid-column: 1 / -1; padding: 56px 0; text-align: center; color: var(--c-text-sub); }
.theme-picker__note { display: flex; justify-content: space-between; gap: 12px; flex: none; padding-top: 14px; border-top: var(--border-width) solid var(--c-border); color: var(--c-text-sub); font-size: var(--text-caption); }
@media (max-width: 640px) { .theme-picker__choices { grid-template-columns: repeat(2, minmax(0, 1fr)); } }
</style>
