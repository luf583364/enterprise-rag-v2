<script setup lang="ts">
import { computed, onBeforeUnmount, ref, watch } from "vue";
import type { Component } from "vue";
import { RouterLink, RouterView, useRoute, useRouter } from "vue-router";
import {
  Activity,
  BookOpen,
  ChevronLeft,
  ChevronRight,
  House,
  MessageSquare,
  LogOut,
  Settings,
} from "@lucide/vue";

import { useAuthStore } from "@/stores/auth";
import { useResizableRail } from "@/composables/useResizableRail";
import { isPrimaryNavigationActive, primaryNavigationForRole } from "@/navigation/registry";
import type { PrimaryNavigationIcon, PrimaryNavigationItem } from "@/navigation/registry";
import { useDialogueStore } from "@/stores/dialogue";
import { useSessionsStore } from "@/stores/sessions";

const auth = useAuthStore();
const route = useRoute();
const router = useRouter();
const sessionsStore = useSessionsStore();
const dialogueStore = useDialogueStore();

const SIDEBAR_COLLAPSED_KEY = "app_primary_sidebar_collapsed";
const PRIMARY_WIDTH_KEY = "app_primary_sidebar_width";
const PRIMARY_COLLAPSE_THRESHOLD = 150;
const PRIMARY_MAX_WIDTH = 320;
const collapsed = ref(window.localStorage.getItem(SIDEBAR_COLLAPSED_KEY) === "true");
const primarySidebarWidth = ref(readPrimarySidebarWidth());
const workspaceRail = useResizableRail({
  storageKey: "app_workspace_sidebar_width",
  cssVar: "--workspace-sidebar-w",
  defaultWidth: 300,
  minWidth: 220,
  maxWidth: 460,
});
watch(collapsed, (value) => {
  window.localStorage.setItem(SIDEBAR_COLLAPSED_KEY, String(value));
});

const isAuthRoute = computed(() => route.meta.layout === "auth");
const isConsoleRoute = computed(() => route.path.startsWith("/admin"));
const displayUserName = computed(() => auth.user?.display_name || auth.user?.username || "未登录");
const avatarLetter = computed(() => displayUserName.value.slice(0, 1).toUpperCase());
const visibleNavigationGroups = computed(() => primaryNavigationForRole(auth.user?.role));
const appShellStyle = computed(() => ({
  "--primary-sidebar-w": `${primarySidebarWidth.value}px`,
  ...workspaceRail.style.value,
}));
const primaryIcons: Record<PrimaryNavigationIcon, Component> = {
  home: House,
  dialogue: MessageSquare,
  knowledge: BookOpen,
  operations: Activity,
  governance: Settings,
};

// P1-2: pull server-persisted sessions in once per app load, then point the
// unified dialogue pool at whichever session ends up active. Auth-only pages skip
// this because the session API is workspace state and may be stubbed as 501.
watch(
  [isAuthRoute, () => auth.isAuthenticated],
  ([authOnly, authenticated]) => {
    if (authOnly || !authenticated) {
      return;
    }
    void sessionsStore.ensureHydrated().then(() => {
      if (!sessionsStore.isPersistedSession(sessionsStore.activeDialogueSessionId)) return;
      dialogueStore.selectSession(sessionsStore.activeDialogueSessionId);
    });
  },
  { immediate: true },
);

let removePrimaryResizeListeners: (() => void) | null = null;

function readPrimarySidebarWidth(): number {
  const value = Number(window.localStorage.getItem(PRIMARY_WIDTH_KEY));
  return Number.isFinite(value) && value > 0 ? Math.min(Math.round(value), PRIMARY_MAX_WIDTH) : 232;
}

function cleanupPrimaryResize(): void {
  removePrimaryResizeListeners?.();
  removePrimaryResizeListeners = null;
  document.body.classList.remove("is-resizing-rail");
}

function startPrimaryResize(event: PointerEvent): void {
  event.preventDefault();
  cleanupPrimaryResize();

  const startX = event.clientX;
  const startWidth = primarySidebarWidth.value;
  document.body.classList.add("is-resizing-rail");

  const onMove = (moveEvent: PointerEvent) => {
    const nextWidth = Math.round(startWidth + moveEvent.clientX - startX);
    if (nextWidth <= PRIMARY_COLLAPSE_THRESHOLD) {
      collapsed.value = true;
      return;
    }
    collapsed.value = false;
    primarySidebarWidth.value = Math.min(nextWidth, PRIMARY_MAX_WIDTH);
  };
  const onUp = () => {
    if (!collapsed.value) {
      window.localStorage.setItem(PRIMARY_WIDTH_KEY, String(primarySidebarWidth.value));
    }
    cleanupPrimaryResize();
  };

  window.addEventListener("pointermove", onMove);
  window.addEventListener("pointerup", onUp, { once: true });
  removePrimaryResizeListeners = () => {
    window.removeEventListener("pointermove", onMove);
    window.removeEventListener("pointerup", onUp);
  };
}

function resizePrimaryRail(event: KeyboardEvent): void {
  if (event.key !== "ArrowLeft" && event.key !== "ArrowRight") return;
  event.preventDefault();
  if (event.key === "ArrowRight" && collapsed.value) {
    collapsed.value = false;
    primarySidebarWidth.value = Math.max(primarySidebarWidth.value, 232);
  } else {
    primarySidebarWidth.value = Math.min(
      PRIMARY_MAX_WIDTH,
      Math.max(
        PRIMARY_COLLAPSE_THRESHOLD + 1,
        primarySidebarWidth.value + (event.key === "ArrowLeft" ? -16 : 16),
      ),
    );
  }
  window.localStorage.setItem(PRIMARY_WIDTH_KEY, String(primarySidebarWidth.value));
}

onBeforeUnmount(cleanupPrimaryResize);

async function openHome(): Promise<void> {
  await router.push("/");
}

function isNavigationActive(item: PrimaryNavigationItem): boolean {
  return isPrimaryNavigationActive(item, route.path);
}

async function signOut(): Promise<void> {
  await auth.logout();
  await router.replace("/login");
}
</script>

<template>
  <main v-if="isAuthRoute" class="auth-panel">
    <RouterView />
  </main>

  <div
    v-else
    class="app-shell"
    :class="{ 'sidebar-collapsed': collapsed, 'obs-mode': isConsoleRoute }"
    :style="appShellStyle"
  >
    <aside class="sidebar" :class="{ collapsed }">
      <div class="brand-row">
        <button class="brand-mark" type="button" title="首页" @click="openHome">DHE</button>
        <div class="brand-copy">
          <strong class="brand-name">企业智能知识助手</strong>
          <span class="brand-subtitle">知识驱动 · 智能决策</span>
        </div>
        <button
          class="collapse-btn"
          type="button"
          :title="collapsed ? '展开侧边栏' : '折叠侧边栏'"
          @click="collapsed = !collapsed"
        >
          <ChevronRight v-if="collapsed" :size="15" />
          <ChevronLeft v-else :size="15" />
        </button>
      </div>

      <nav class="menu-section" aria-label="一级导航">
        <div v-for="group in visibleNavigationGroups" :key="group.id" class="menu-group">
          <p v-if="group.title" class="section-label">{{ group.title }}</p>
          <RouterLink
            v-for="item in group.items"
            :key="item.id"
            :to="item.to"
            class="menu-item"
            :class="{ active: isNavigationActive(item) }"
            :title="collapsed ? item.label : undefined"
            :aria-label="collapsed ? item.label : undefined"
            :aria-current="isNavigationActive(item) ? 'page' : undefined"
          >
            <span class="item-icon" aria-hidden="true">
              <component :is="primaryIcons[item.icon]" :size="16" />
            </span>
            <span class="item-text">{{ item.label }}</span>
          </RouterLink>
        </div>
      </nav>

      <footer class="sidebar-footer">
        <div class="user-row" :class="{ collapsed }">
          <RouterLink
            class="user-profile"
            to="/admin/profile"
            :title="`个人中心：${displayUserName}`"
          >
            <span class="user-avatar" aria-hidden="true">{{ avatarLetter }}</span>
            <span v-if="!collapsed" class="user-info">
              <strong>{{ displayUserName }}</strong>
              <span>{{
                auth.user?.department ||
                  { admin: "系统管理员", analyst: "分析人员", viewer: "只读用户" }[
                    auth.user?.role ?? "viewer"
                  ]
              }}</span>
            </span>
          </RouterLink>
          <button
            v-if="!collapsed"
            class="sign-out"
            type="button"
            title="退出登录"
            @click="signOut"
          >
            <LogOut :size="14" />
          </button>
        </div>
      </footer>
    </aside>
    <div
      v-if="!collapsed"
      class="primary-rail-resizer"
      role="separator"
      tabindex="0"
      aria-label="调整一级侧边栏宽度"
      aria-orientation="vertical"
      :aria-valuemin="151"
      :aria-valuemax="PRIMARY_MAX_WIDTH"
      :aria-valuenow="primarySidebarWidth"
      title="拖拽或使用左右方向键调整一级侧边栏宽度"
      @keydown="resizePrimaryRail"
      @pointerdown="startPrimaryResize"
    />

    <main class="main-panel">
      <RouterView />
    </main>
  </div>
</template>

<style scoped>
.auth-panel {
  min-height: 100vh;
  background: var(--c-bg);
}

.app-shell {
  --chat-sidebar-w: var(--primary-sidebar-w, var(--sidebar-w));
  --chat-sidebar-collapsed: 64px;
  --side-ink: #242621;
  --side-muted: #77776f;
  --side-soft: #f1efe8;
  --side-line: rgba(31, 35, 32, 0.09);
  --green: #2f6d55;
  --green-soft: #e8f2ee;

  min-height: 100vh;
  height: 100vh;
  display: flex;
  align-items: stretch;
  background: #f7f5ef;
  overflow: hidden;
}

.sidebar {
  position: sticky;
  top: 0;
  z-index: 10;
  flex: 0 0 var(--chat-sidebar-w);
  display: flex;
  flex-direction: column;
  gap: 14px;
  width: var(--chat-sidebar-w);
  height: 100vh;
  border-right: 1px solid var(--side-line);
  background: rgba(255, 254, 250, 0.94);
  color: var(--side-ink);
  padding: 20px 12px 14px;
  box-shadow: 12px 0 34px rgba(36, 35, 31, 0.04);
  transition:
    flex-basis 0.18s ease,
    width 0.18s ease;
}

.primary-rail-resizer {
  position: relative;
  z-index: 11;
  flex: 0 0 8px;
  width: 8px;
  height: 100vh;
  margin-left: -4px;
  cursor: col-resize;
}

.primary-rail-resizer::after {
  content: "";
  position: absolute;
  top: 12px;
  bottom: 12px;
  left: 3px;
  width: 2px;
  border-radius: 999px;
  background: transparent;
}

.primary-rail-resizer:hover::after {
  background: rgba(47, 109, 85, 0.34);
}

.sidebar.collapsed {
  flex-basis: var(--chat-sidebar-collapsed);
  align-items: center;
  width: var(--chat-sidebar-collapsed);
  padding: 16px 8px 14px;
}

.main-panel {
  flex: 1;
  min-width: 0;
  height: 100vh;
  min-height: 0;
  overflow: auto;
  background:
    radial-gradient(circle at 52% -16%, rgba(255, 255, 255, 0.86), transparent 30%), var(--c-bg);
}

.brand-row {
  display: flex;
  align-items: center;
  gap: 10px;
  min-height: 48px;
  padding: 0 2px;
}

.brand-mark {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  min-width: 44px;
  height: 44px;
  border: 1px solid #242621;
  border-radius: 13px;
  background: #1f211d;
  color: #fffdf8;
  font-size: 12px;
  font-weight: 800;
  letter-spacing: 0;
  box-shadow: 0 10px 24px rgba(36, 35, 31, 0.1);
}

.brand-mark:hover {
  background: #2c2e29;
}

.brand-copy {
  flex: 1;
  min-width: 0;
  display: grid;
  gap: 2px;
}

.brand-name,
.brand-subtitle {
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.brand-name {
  color: var(--side-ink);
  font-size: 15px;
  font-weight: 800;
}

.brand-subtitle {
  color: var(--side-muted);
  font-size: 12px;
}

.collapse-btn {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 24px;
  height: 24px;
  border: 0;
  border-radius: 7px;
  background: transparent;
  color: var(--side-muted);
}

.collapse-btn:hover {
  background: var(--side-soft);
  color: var(--side-ink);
}

.menu-section {
  display: flex;
  flex-direction: column;
  gap: 2px;
  flex: 1;
}

.menu-group {
  display: grid;
  gap: 4px;
}

.section-label {
  margin: 12px 8px 7px;
  color: #8d897f;
  font-size: 11px;
  font-weight: 600;
  letter-spacing: 0;
  text-transform: uppercase;
}

.menu-item {
  display: flex;
  align-items: center;
  gap: 9px;
  width: 100%;
  min-height: 40px;
  border: 0;
  border-radius: 8px;
  background: transparent;
  color: #3f423b;
  padding: 0 10px;
  text-align: left;
  font-size: 14px;
  text-decoration: none;
}

.menu-item:hover {
  background: #f1efe8;
  color: #1f211d;
}

.menu-item.active {
  background: linear-gradient(90deg, #e9eee9, #f3f1ea);
  color: #20231f;
  font-weight: 800;
  box-shadow:
    inset 3px 0 0 var(--green),
    inset 0 0 0 1px rgba(31, 35, 32, 0.04);
}

.item-icon {
  flex: none;
  width: 18px;
  display: inline-flex;
  justify-content: center;
  color: currentColor;
}

.item-text {
  flex: 1;
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.sidebar-footer {
  display: grid;
  gap: 8px;
  border-top: 1px solid var(--side-line);
  padding-top: 12px;
}

.api-key-row {
  display: grid;
  gap: 6px;
  padding: 0 8px;
  color: #9a968c;
  font-size: 11px;
  font-weight: 600;
}

.api-key-row input {
  min-width: 0;
  height: 28px;
  border: 1px solid var(--side-line);
  border-radius: 7px;
  background: #f7f5ef;
  color: #555951;
  padding: 0 8px;
  font-size: 12px;
  opacity: 0.72;
}

.api-key-row input:focus {
  border-color: rgba(47, 123, 93, 0.36);
  outline: 3px solid rgba(47, 123, 93, 0.1);
  opacity: 1;
}

.user-row {
  display: flex;
  align-items: center;
  gap: 8px;
  border-radius: 8px;
  padding: 5px 8px;
}

.user-row:focus-within,
.user-row:hover {
  background: #f1efe8;
}

.user-profile {
  display: flex;
  flex: 1;
  min-width: 0;
  align-items: center;
  gap: 8px;
  color: inherit;
  text-decoration: none;
}

.user-avatar {
  display: grid;
  flex: none;
  place-items: center;
  width: 28px;
  height: 28px;
  border-radius: 999px;
  background: #1f211d;
  color: #fffdf8;
  font-size: 12px;
  font-weight: 700;
}

.user-info {
  flex: 1;
  min-width: 0;
  display: grid;
  gap: 1px;
}

.sign-out {
  display: grid;
  flex: none;
  place-items: center;
  width: 28px;
  height: 28px;
  border: 0;
  border-radius: 7px;
  background: transparent;
  color: var(--side-muted);
}

.sign-out:hover {
  background: #fffdf8;
  color: #9f493c;
}

.user-info strong,
.user-info span {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.user-info strong {
  color: var(--side-ink);
  font-size: 12px;
  font-weight: 700;
}

.user-info span {
  color: var(--side-muted);
  font-size: 11px;
}

.sidebar.collapsed .brand-copy,
.sidebar.collapsed .section-label,
.sidebar.collapsed .item-text {
  display: none;
}

/* Keep the collapse toggle visible and reachable when collapsed — it's the
   only way back to the expanded rail. Stack it under the brand mark instead
   of beside it so both fit inside the narrow collapsed width. */
.sidebar.collapsed .brand-row {
  flex-direction: column;
  gap: 8px;
}

.sidebar.collapsed .menu-item {
  justify-content: center;
  width: 42px;
  padding: 0;
}

.sidebar.collapsed .user-row,
.sidebar.collapsed .user-profile {
  justify-content: center;
  width: 42px;
  padding: 0;
}

/* 1100–1439px: give the QA three-column workspace room by auto-narrowing
   the primary rail to icons-only. Full navigation stays at 1440px+. */
@media (max-width: 1099px) {
  .sidebar:not(.collapsed) {
    flex-basis: var(--chat-sidebar-collapsed);
    width: var(--chat-sidebar-collapsed);
    align-items: center;
    padding: 16px 8px 14px;
  }

  .sidebar:not(.collapsed) .brand-copy,
  .sidebar:not(.collapsed) .collapse-btn,
  .sidebar:not(.collapsed) .section-label,
  .sidebar:not(.collapsed) .item-text,
  .sidebar:not(.collapsed) .api-key-row,
  .sidebar:not(.collapsed) .user-info {
    display: none;
  }

  .sidebar:not(.collapsed) .menu-item {
    justify-content: center;
    width: 42px;
    padding: 0;
  }
}
</style>
