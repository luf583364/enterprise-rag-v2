<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, watch } from "vue";
import { dialogRequest, useAppDialog } from "@/composables/useAppDialog";
import { LoaderCircle, MessageCirclePlus, MoreHorizontal, Pencil, Search, SlidersHorizontal, Trash2 } from "@lucide/vue";
import type { ChatSession } from "@/stores/sessions";
import { formatHistoryTime, groupSessionHistory } from "@/utils/sessionHistory";

const props = withDefaults(
  defineProps<{
    sessions: ChatSession[];
    renameSession: (sessionId: string, title: string) => Promise<boolean>;
    activeSessionId: string;
    actionsLocked: boolean;
    navigationLocked: boolean;
    unreadSessionIds: string[];
    runningSessionIds?: string[];
    title: string;
    description: string;
    createLabel?: string;
    groupByDate?: boolean;
  }>(),
  {
    createLabel: "新建对话",
    runningSessionIds: () => [],
    groupByDate: false,
  },
);

const emit = defineEmits<{
  create: [];
  select: [sessionId: string];
  remove: [sessionId: string];
}>();

const railRef = ref<HTMLElement | null>(null);
const menuRef = ref<HTMLElement | null>(null);
const ask = useAppDialog();
const controlsRef = ref<HTMLElement | null>(null);
const openMenuSessionId = ref<string | null>(null);
const previewSessionId = ref<string | null>(null);
const controlsOpen = ref(false);
const menuPosition = ref({ top: 0, left: 0 });
const previewPosition = ref({ top: 0, left: 0 });
const openMenuSession = computed(
  () => props.sessions.find((session) => session.id === openMenuSessionId.value) ?? null,
);
const sessionPreview = computed(
  () => props.sessions.find((session) => session.id === previewSessionId.value) ?? null,
);
const unreadSessionIdSet = computed(() => new Set(props.unreadSessionIds));
const runningSessionIdSet = computed(() => new Set(props.runningSessionIds));
const search = ref("");
const statusFilter = ref("全部");
const filteredSessions = computed(() => props.sessions.filter(session =>
  session.title.toLocaleLowerCase().includes(search.value.trim().toLocaleLowerCase()) &&
  (statusFilter.value === "全部" || (statusFilter.value === "进行中"
    ? runningSessionIdSet.value.has(session.id) : unreadSessionIdSet.value.has(session.id))),
));
const sessionGroups = computed(() => props.groupByDate ? groupSessionHistory(filteredSessions.value) :
  [{ id: "all", label: "", sessions: filteredSessions.value }]);
watch([search, statusFilter], () => { closeMenu(); closeSessionPreview(); });
const sessionPreviewStatus = computed(() => {
  const session = sessionPreview.value;
  if (!session) {
    return "";
  }

  const labels = [session.id === props.activeSessionId ? "当前会话" : "历史会话"];
  if (runningSessionIdSet.value.has(session.id)) labels.push("正在处理");
  if (unreadSessionIdSet.value.has(session.id)) {
    labels.push("有未读回答");
  }
  return labels.join(" · ");
});

function toggleMenu(sessionId: string, event: Event): void {
  controlsOpen.value = false;
  closeSessionPreview();
  if (openMenuSessionId.value === sessionId) {
    closeMenu();
    return;
  }

  openMenuSessionId.value = sessionId;
  const anchor = event.currentTarget as HTMLElement | null;
  if (anchor) {
    positionMenu(anchor);
  }
}

function closeMenu(): void {
  openMenuSessionId.value = null;
}

function toggleControls(): void {
  closeMenu();
  controlsOpen.value = !controlsOpen.value;
}

function closeControls(): void {
  controlsOpen.value = false;
}

function showSessionPreview(session: ChatSession, event: Event): void {
  if (openMenuSessionId.value || dialogRequest.value) return;
  previewSessionId.value = session.id;
  const anchor = event.currentTarget as HTMLElement | null;
  if (!anchor) {
    return;
  }

  const rect = anchor.getBoundingClientRect();
  const gap = 10;
  const viewportPadding = 12;
  const previewWidth = Math.min(320, window.innerWidth - viewportPadding * 2);
  let left = rect.right + gap;
  if (left + previewWidth > window.innerWidth - viewportPadding) {
    left = Math.max(viewportPadding, rect.left - previewWidth - gap);
  }

  previewPosition.value = {
    top: Math.min(
      Math.max(viewportPadding, rect.top),
      Math.max(viewportPadding, window.innerHeight - 180),
    ),
    left,
  };
}

function closeSessionPreview(sessionId?: string): void {
  if (sessionId && previewSessionId.value !== sessionId) {
    return;
  }
  previewSessionId.value = null;
}

function closeSessionPreviewOnViewportChange(): void {
  closeSessionPreview();
}

function positionMenu(anchor: HTMLElement): void {
  const rect = anchor.getBoundingClientRect();
  const menuWidth = 176;
  const menuHeight = 92;
  const gap = 8;
  const left = Math.min(window.innerWidth - menuWidth - gap, Math.max(gap, rect.right - menuWidth));
  let top = rect.bottom + gap;

  if (top + menuHeight > window.innerHeight - gap) {
    top = rect.top - menuHeight - gap;
  }

  menuPosition.value = {
    top: Math.max(gap, top),
    left,
  };
}

function canChange(session: ChatSession) {
  return !props.actionsLocked && !runningSessionIdSet.value.has(session.id) &&
    props.sessions.some(item => item.id === session.id);
}

async function requestSessionAction(action: "rename" | "delete"): Promise<void> {
  const session = openMenuSession.value;
  if (!session || !canChange(session)) return;
  railRef.value?.querySelector<HTMLButtonElement>(".menu-open .more-btn")?.focus({ preventScroll: true });
  closeMenu();
  if (action === "delete") {
    const confirmed = await ask({
      title: "删除会话", message: `确定删除“${session.title}”吗？此操作不会影响其他会话。`,
      danger: true, confirmLabel: "删除会话",
    });
    if (confirmed && canChange(session)) emit("remove", session.id);
    return;
  }
  await ask({
    title: "重命名会话", confirmLabel: "保存",
    fields: [{ label: "会话名称", initial: session.title, maxLength: 256 }],
    async submit([title]) {
      if (!canChange(session)) return "当前会话无法修改。";
      if (!(await props.renameSession(session.id, title))) return "名称未保存，请重试。";
    },
  });
}

function formatSessionTime(session: ChatSession): string {
  const time = new Date(session.createdAt);
  if (time.getTime() === 0) {
    return "默认会话";
  }
  return time.toLocaleString("zh-CN", {
    month: "2-digit",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
    hour12: false,
  });
}

function formatSessionDetailTime(session: ChatSession): string {
  const time = new Date(session.createdAt);
  if (!Number.isFinite(time.getTime()) || time.getTime() === 0) {
    return "默认会话";
  }
  return time.toLocaleString("zh-CN", {
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
    hour12: false,
  });
}

function onDocumentPointerDown(event: PointerEvent): void {
  const target = event.target as Node | null;
  if (!target) {
    return;
  }

  if (!railRef.value?.contains(target) && !menuRef.value?.contains(target)) {
    closeMenu();
  }
  if (!controlsRef.value?.contains(target)) {
    closeControls();
  }
}

onMounted(() => {
  document.addEventListener("pointerdown", onDocumentPointerDown);
  window.addEventListener("resize", closeMenu);
  window.addEventListener("resize", closeControls);
  window.addEventListener("resize", closeSessionPreviewOnViewportChange);
  window.addEventListener("scroll", closeMenu, true);
  window.addEventListener("scroll", closeControls, true);
  window.addEventListener("scroll", closeSessionPreviewOnViewportChange, true);
});

onBeforeUnmount(() => {
  document.removeEventListener("pointerdown", onDocumentPointerDown);
  window.removeEventListener("resize", closeMenu);
  window.removeEventListener("resize", closeControls);
  window.removeEventListener("resize", closeSessionPreviewOnViewportChange);
  window.removeEventListener("scroll", closeMenu, true);
  window.removeEventListener("scroll", closeControls, true);
  window.removeEventListener("scroll", closeSessionPreviewOnViewportChange, true);
});
</script>

<template>
  <section ref="railRef" class="session-rail" :class="{ 'is-grouped': groupByDate }" aria-label="会话列表">
    <div class="rail-head">
      <div class="rail-head-copy">
        <strong>{{ title }}</strong>
        <span v-if="description">{{ description }}</span>
      </div>
      <div v-if="$slots.actions || $slots.controls" class="rail-head-actions">
        <slot name="actions" />
        <div v-if="$slots.controls" ref="controlsRef" class="rail-settings-control">
          <button
            type="button"
            class="rail-icon-button"
            :class="{ active: controlsOpen }"
            title="对话偏好设置"
            aria-label="对话偏好设置"
            aria-controls="dialogue-workspace-settings"
            :aria-expanded="controlsOpen"
            @click="toggleControls"
            @keydown.esc="closeControls"
          >
            <SlidersHorizontal :size="16" :stroke-width="1.8" />
          </button>
          <div
            v-if="controlsOpen"
            id="dialogue-workspace-settings"
            class="rail-controls-popover"
            role="region"
            aria-label="对话偏好设置"
            @keydown.esc="closeControls"
          >
            <slot name="controls" />
          </div>
        </div>
      </div>
    </div>

    <button type="button" class="rail-create"
      :disabled="actionsLocked" :title="createLabel" :aria-label="createLabel" @click="emit('create')">
      <MessageCirclePlus :size="17" aria-hidden="true" /><span>{{ createLabel }}</span>
    </button>
    <div class="rail-search field-shell">
      <Search :size="16" aria-hidden="true" />
      <input v-model="search" type="search" aria-label="搜索已加载的对话" placeholder="搜索已加载的对话" />
    </div>
    <div class="rail-filters" role="group" aria-label="对话状态筛选">
      <button v-for="status in ['全部', '进行中', '未读']" :key="status" type="button"
        :aria-pressed="statusFilter === status" @click="statusFilter = status">{{ status }}</button>
    </div>

    <div v-if="!groupByDate" class="session-list-heading">
      <span>对话历史</span>
      <small>{{ props.sessions.length }}</small>
    </div>

    <div class="session-list">
      <p v-if="!filteredSessions.length" class="rail-empty" role="status">{{ sessions.length ? '没有匹配的对话，试试其他关键词或筛选。' : '暂无对话，开始一个新问题吧。' }}</p>
      <template v-for="group in sessionGroups" :key="group.id">
      <h3 v-if="group.label" class="session-group-title">{{ group.label }}</h3>
      <article
        v-for="session in group.sessions"
        :key="session.id"
        class="session-item"
        :class="{
          active: session.id === activeSessionId,
          'menu-open': openMenuSessionId === session.id,
        }"
        @mouseenter="showSessionPreview(session, $event)"
        @mouseleave="closeSessionPreview(session.id)"
      >
        <button
          type="button"
          class="session-main"
          :disabled="navigationLocked && session.id !== activeSessionId"
          :aria-current="session.id === activeSessionId ? 'true' : undefined"
          :aria-describedby="sessionPreview?.id === session.id ? 'session-detail-preview' : undefined"
          @focus="showSessionPreview(session, $event)"
          @blur="closeSessionPreview(session.id)"
          @keydown.esc="closeSessionPreview(session.id)"
          @click="emit('select', session.id)"
        >
          <span class="session-title-row">
            <span class="session-title">{{ session.title }}</span>
            <span
              v-if="unreadSessionIdSet.has(session.id)"
              class="session-unread-dot"
              role="status"
              aria-label="有未读回答"
            />
          </span>
          <small class="session-meta">
            <time>{{ groupByDate ? formatHistoryTime(session) : formatSessionTime(session) }}</time>
            <span v-if="runningSessionIdSet.has(session.id)" class="session-status">进行中</span>
            <span v-else-if="unreadSessionIdSet.has(session.id)" class="session-status">未读</span>
          </small>
        </button>

        <span v-if="runningSessionIdSet.has(session.id)" class="session-running" role="status" aria-label="正在处理" title="正在处理">
          <LoaderCircle :size="15" aria-hidden="true" />
        </span>

        <div class="session-actions">
          <button
            type="button"
            class="more-btn"
            :disabled="actionsLocked || runningSessionIdSet.has(session.id)"
            aria-label="更多会话操作"
            :aria-expanded="openMenuSessionId === session.id"
            @click.stop="toggleMenu(session.id, $event)"
          >
            <MoreHorizontal :size="16" aria-hidden="true" />
          </button>
        </div>
      </article>
      </template>
    </div>
    <p class="rail-footer">{{ filteredSessions.length }} 个对话 · {{ groupByDate ? '按时间分组' : '已加载记录' }}</p>
  </section>

  <Teleport to="body">
    <div
      v-if="openMenuSession"
      ref="menuRef"
      class="session-menu"
      :style="{ top: `${menuPosition.top}px`, left: `${menuPosition.left}px` }"
      @click.stop
    >
      <button type="button" aria-haspopup="dialog" :disabled="actionsLocked || runningSessionIdSet.has(openMenuSession.id)" @click="requestSessionAction('rename')">
        <Pencil :size="14" />
        <span>重命名会话</span>
      </button>
      <button type="button" class="danger" aria-haspopup="dialog" :disabled="actionsLocked || runningSessionIdSet.has(openMenuSession.id)" @click="requestSessionAction('delete')">
        <Trash2 :size="14" />
        <span>删除会话</span>
      </button>
    </div>
    <div
      v-if="sessionPreview"
      id="session-detail-preview"
      class="session-detail-preview"
      role="tooltip"
      :style="{ top: `${previewPosition.top}px`, left: `${previewPosition.left}px` }"
    >
      <span class="session-detail-label">会话详情</span>
      <strong>{{ sessionPreview.title }}</strong>
      <div class="session-detail-meta">
        <span>{{ formatSessionDetailTime(sessionPreview) }}</span>
        <span>{{ sessionPreviewStatus }}</span>
      </div>
    </div>
  </Teleport>
</template>

<style scoped>
.session-rail {
  position: relative;
  display: flex;
  flex-direction: column;
  gap: 12px;
  min-height: 0;
  min-width: 0;
  width: 100%;
  overflow: hidden;
  border-right: var(--border-width) solid var(--c-border);
  background: var(--c-surface);
  padding: 20px 14px 12px;
}

.rail-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
}

.rail-create { display: flex; align-items: center; justify-content: center; gap: 8px; flex: none; min-height: 40px; width: 100%; border: 1px solid var(--c-border); border-radius: 8px; background: var(--c-surface-soft); color: var(--c-text); font: inherit; font-size: var(--text-label); }
.rail-create:is(:hover, :focus-visible):not(:disabled) { border-color: var(--c-brand); background: var(--c-brand-soft); color: var(--c-brand-link); }
.rail-create:disabled { opacity: .5; cursor: not-allowed; }
.rail-create span { white-space: nowrap; }
.rail-search { display: flex; align-items: center; gap: 8px; min-width: 0; min-height: 38px; padding: 0 10px; color: var(--c-text-sub); }
.rail-search svg { flex: none; }
.rail-search input { min-width: 0; width: 100%; }
.rail-create:focus-visible, .rail-filters button:focus-visible { outline: var(--focus-outline); outline-offset: 2px; }
.rail-filters { display: flex; gap: 4px; }
.rail-filters button { min-height: 32px; padding: 5px 9px; border: 0; border-radius: 6px; color: var(--c-text-sub); background: transparent; font: inherit; font-size: var(--text-caption); }
.rail-filters button[aria-pressed="true"] { background: var(--c-brand-soft); color: var(--c-brand-link); }
.rail-empty, .rail-footer { margin: 0; color: var(--c-text-sub); font-size: var(--text-caption); line-height: 1.7; }
.rail-empty { padding: 16px 8px; }
.rail-footer { border-top: var(--border-width) solid var(--c-border); padding-top: 12px; }

.rail-head-copy {
  min-width: 0;
  display: grid;
  gap: 3px;
}

.rail-head strong {
  color: var(--c-text);
  font-size: var(--text-chat);
  font-weight: var(--weight-semibold);
}

.rail-head span {
  color: var(--c-text-sub);
  font-size: var(--text-caption);
  line-height: 1.4;
}

.rail-head-actions {
  display: flex;
  align-items: center;
  gap: 6px;
}

.rail-settings-control {
  position: static;
}

.rail-icon-button {
  display: grid;
  place-items: center;
  flex: none;
  width: 30px;
  height: 30px;
  border: 1px solid rgba(31, 35, 32, 0.12);
  border-radius: 9px;
  background: var(--c-surface-soft);
  color: var(--c-brand-link);
}

.rail-icon-button:hover:not(:disabled),
.rail-icon-button.active {
  border-color: rgba(var(--c-brand-rgb), 0.24);
  background: var(--c-brand-soft);
}

.rail-icon-button:focus-visible {
  outline: 2px solid rgba(var(--c-brand-rgb), 0.34);
  outline-offset: 2px;
}

.rail-controls-popover {
  position: absolute;
  z-index: 30;
  top: 56px;
  right: 10px;
  left: 10px;
  min-width: 0;
  filter: drop-shadow(0 14px 28px rgba(31, 35, 32, 0.12));
}

.session-list-heading {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  margin-top: 2px;
  color: var(--c-text-sub);
  font-size: var(--text-caption);
  font-weight: var(--weight-semibold);
  letter-spacing: 0.05em;
}

.session-list-heading small {
  display: grid;
  place-items: center;
  min-width: 20px;
  height: 20px;
  border-radius: 999px;
  background: rgba(var(--c-brand-rgb), 0.08);
  color: var(--c-brand-link);
  font-size: var(--text-caption);
  letter-spacing: 0;
}

.session-list {
  flex: 1;
  min-height: 0;
  overflow-x: hidden;
  overflow-y: auto;
  display: grid;
  grid-auto-rows: max-content;
  align-content: start;
  gap: 8px;
}

.session-group-title { margin: 14px 8px 2px; color: var(--c-text-muted); font-size: var(--text-caption); font-weight: 500; }
.session-group-title:first-child { margin-top: 2px; }
.is-grouped .session-list { gap: 4px; }
.is-grouped .session-item { min-height: 50px; border-radius: 8px; }
.is-grouped .session-main { display: grid; gap: 2px; min-height: 48px; padding: 6px 30px 6px 10px; }
.is-grouped .session-title-row { flex: 1; min-width: 0; }
.is-grouped .session-title { font-size: var(--text-label); }
.is-grouped .session-main small { flex: none; font-size: 11px; color: var(--c-text-muted); }

.session-item {
  position: relative;
  display: block;
  width: 100%;
  min-width: 0;
  min-height: 58px;
  border: 1px solid transparent;
  border-radius: 12px;
  background: transparent;
  color: var(--c-text-sub);
  transition:
    border-color 0.14s ease,
    background 0.14s ease;
}

.session-item.active {
  background: var(--c-brand-soft);
  color: var(--c-brand-deep);
}

.session-item.active::before {
  content: "";
  position: absolute;
  inset: 9px auto 9px 2px;
  width: 3px;
  border-radius: 3px;
  background: var(--c-brand-link);
  pointer-events: none;
}

.session-item:hover,
.session-item:has(:focus-visible),
.session-item.menu-open {
  border-color: rgba(var(--c-brand-rgb), 0.32);
  background: color-mix(in srgb, var(--c-brand) 19%, var(--c-surface));
  color: var(--c-text);
}

.session-item.menu-open {
  z-index: 3;
  box-shadow: 0 10px 22px rgba(31, 35, 32, 0.08);
}

.session-main {
  display: grid;
  gap: 4px;
  width: 100%;
  min-width: 0;
  min-height: 56px;
  border: 0;
  background: transparent;
  color: inherit;
  padding: 9px 42px 9px 10px;
  text-align: left;
}

.session-main:disabled {
  cursor: not-allowed;
  opacity: 0.62;
}

.session-main:focus-visible,
.more-btn:focus-visible {
  outline: var(--focus-outline);
  outline-offset: -2px;
}

.session-title-row,
.session-title,
.session-main small {
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.session-title-row {
  display: flex;
  align-items: center;
  gap: 7px;
}

.session-running {
  position: absolute;
  top: 21px;
  right: 14px;
  color: var(--c-brand-deep);
}

.session-running svg { animation: session-spin 900ms linear infinite; }
@keyframes session-spin { to { transform: rotate(360deg); } }
.session-item:has(.session-running) .session-actions { display: none; }
@media (prefers-reduced-motion: reduce) { .session-running svg { animation: none; } }

.session-title {
  font-size: var(--text-body);
  font-weight: var(--weight-semibold);
}
.is-grouped .session-title { display: -webkit-box; -webkit-line-clamp: 2; -webkit-box-orient: vertical; white-space: normal; overflow-wrap: anywhere; line-height: 1.6; font-weight: var(--weight-medium); }
.session-main .session-meta { display: flex; align-items: center; gap: 8px; min-height: 20px; }
.session-status { display: inline-flex; align-items: center; min-height: 20px; padding: 0 5px; border-radius: 4px; color: var(--c-brand-link); background: var(--c-brand-soft); font-size: 11px; line-height: 1; }

.session-unread-dot {
  flex: none;
  width: 7px;
  height: 7px;
  border-radius: 50%;
  background: #13866a;
  box-shadow: 0 0 0 3px rgba(19, 134, 106, 0.1);
}

.session-main small {
  font-size: var(--text-label);
  color: var(--c-text-muted);
}

.session-actions {
  position: absolute;
  top: 50%;
  right: 9px;
  z-index: 2;
  transform: translateY(-50%);
}

.more-btn {
  display: grid;
  place-items: center;
  width: 26px;
  height: 26px;
  padding: 0;
  border: 1px solid rgba(var(--c-brand-rgb), 0.23);
  border-radius: 8px;
  background: var(--c-surface);
  color: var(--c-text);
  opacity: 0;
  transform: translateX(2px);
  transition:
    opacity 0.14s ease,
    transform 0.14s ease,
    background 0.14s ease;
}

.session-item:hover .more-btn,
.session-item:has(:focus-visible) .more-btn,
.session-item.menu-open .more-btn {
  opacity: 1;
  transform: translateX(0);
}

@media (prefers-reduced-motion: reduce) {
  .session-item,
  .more-btn { transition: none; }
}

.more-btn:hover:not(:disabled) {
  border-color: rgba(var(--c-brand-rgb), 0.22);
  background: var(--c-surface-soft);
  color: var(--c-brand-link);
}

:global(.session-menu) {
  position: fixed;
  z-index: 1000;
  display: grid;
  gap: 4px;
  width: 176px;
  padding: 6px;
  border: 1px solid rgba(31, 35, 32, 0.12);
  border-radius: 10px;
  background: var(--c-surface-soft);
  box-shadow:
    inset 0 1px 0 rgba(255, 255, 255, 0.72),
    0 14px 28px rgba(31, 35, 32, 0.16);
}

:global(.session-menu button) {
  display: flex;
  align-items: center;
  gap: 8px;
  width: 100%;
  min-width: 0;
  min-height: 34px;
  border: 0;
  border-radius: 8px;
  background: transparent;
  color: var(--c-text);
  padding: 0 10px;
  font-size: var(--text-label);
  font-weight: var(--weight-semibold);
  text-align: left;
}

:global(.session-menu button span) {
  min-width: 0;
  overflow: visible;
  white-space: nowrap;
}

:global(.session-menu button:hover) {
  background: var(--c-brand-soft);
}

:global(.session-menu button.danger) {
  color: #a95549;
}

:global(.session-menu button.danger:hover) {
  background: #f8ebe7;
  color: #8f3e35;
}

:global(.session-detail-preview) {
  position: fixed;
  z-index: 1100;
  display: grid;
  gap: 8px;
  width: min(320px, calc(100vw - 24px));
  max-height: calc(100vh - 24px);
  overflow: auto;
  padding: 12px 14px;
  border: 1px solid rgba(31, 35, 32, 0.13);
  border-radius: 12px;
  background: var(--c-surface-soft);
  color: var(--c-text);
  box-shadow:
    inset 0 1px 0 rgba(255, 255, 255, 0.8),
    0 16px 34px rgba(31, 35, 32, 0.16);
  pointer-events: none;
}

:global(.session-detail-preview strong) {
  overflow-wrap: anywhere;
  font-size: var(--text-body);
  line-height: 1.55;
}

:global(.session-detail-label) {
  color: var(--c-brand-link);
  font-size: var(--text-caption);
  font-weight: var(--weight-semibold);
  letter-spacing: 0.06em;
}

:global(.session-detail-meta) {
  display: flex;
  flex-wrap: wrap;
  justify-content: space-between;
  gap: 6px 12px;
  padding-top: 8px;
  border-top: 1px solid rgba(31, 35, 32, 0.08);
  color: var(--c-text-sub);
  font-size: var(--text-caption);
}

</style>
