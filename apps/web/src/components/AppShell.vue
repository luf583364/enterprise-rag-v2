<script setup lang="ts">
import { computed, onBeforeUnmount, ref, watch } from "vue";
import { RouterLink, RouterView, useRoute, useRouter } from "vue-router";
import {
  Bell,
  PanelLeftClose,
  PanelLeftOpen,
  ChevronRight,
  LogOut,
} from "@lucide/vue";

import { useAuthStore } from "@/stores/auth";
import { useResizableRail } from "@/composables/useResizableRail";
import { isPrimaryNavigationActive, primaryNavigationForCapabilities } from "@/navigation/registry";
import type { PrimaryNavigationItem } from "@/navigation/registry";
import ConsoleIcon from "@/modules/console/components/ConsoleIcon.vue";
import ThemePicker from "@/components/ui/ThemePicker.vue";
import NavigationIcon from "@/components/ui/NavigationIcon.vue";
import { useDialogueStore } from "@/stores/dialogue";
import { useSessionsStore } from "@/stores/sessions";
import brandSealUrl from "@/assets/dhe-brand-seal-sidebar.png";
import { listReportNotifications } from "@/api/reportNotifications";

const auth = useAuthStore();
const route = useRoute();
const router = useRouter();
const sessionsStore = useSessionsStore();
const dialogueStore = useDialogueStore();
const reportNotificationUnread = ref(0);

const SIDEBAR_COLLAPSED_KEY = "app_primary_sidebar_collapsed";
const PRIMARY_WIDTH_KEY = "app_primary_sidebar_width_v2";
const PRIMARY_COLLAPSE_THRESHOLD = 150;
const PRIMARY_MAX_WIDTH = 320;
const compactMedia = window.matchMedia("(max-width: 1099px)");
const compactViewport = ref(compactMedia.matches);
const collapsed = ref(
  compactViewport.value || window.localStorage.getItem(SIDEBAR_COLLAPSED_KEY) === "true",
);
function onViewportChange(event: MediaQueryListEvent): void {
  compactViewport.value = event.matches;
  if (event.matches) collapsed.value = true;
}
compactMedia.addEventListener("change", onViewportChange);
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
watch(
  [() => auth.initialized, () => auth.isAuthenticated, isAuthRoute],
  ([initialized, authenticated, authOnly]) => {
    if (initialized && !authenticated && !authOnly) void router.replace("/login");
  },
  { immediate: true, flush: "sync" },
);
const isConsoleRoute = computed(() => route.path.startsWith("/admin"));
const isRefinedLayout = computed(() => route.name === "dialogue" || isConsoleRoute.value);
const displayUserName = computed(() => auth.user?.display_name || auth.user?.username || "未登录");
const avatarLetter = computed(() => displayUserName.value.slice(0, 1).toUpperCase());
const displayUserRole = computed(() =>
  auth.accessContext?.roles.some((role) => role.key === "super_admin")
    ? "超级管理员"
    : auth.user?.department ||
      { admin: "系统管理员", analyst: "分析人员", viewer: "只读用户" }[auth.user?.role ?? "viewer"],
);
const visibleNavigationGroups = computed(() => primaryNavigationForCapabilities(auth.capabilities));
const openNavigationMenu = ref<string | null>(null);
const appShellStyle = computed(() => ({
  "--primary-sidebar-w": `${primarySidebarWidth.value}px`,
  ...workspaceRail.style.value,
}));
const clickedNavigationIcon = ref("");
const navigationIconVersion = ref(0);
function replayNavigationIcon(id: string): void {
  clickedNavigationIcon.value = id;
  navigationIconVersion.value += 1;
}

// P1-2: pull server-persisted sessions in once per app load, then point the
// unified dialogue pool at whichever session ends up active. Auth-only pages skip
// this because the session API is workspace state and may be stubbed as 501.
watch(
  [isAuthRoute, () => auth.identityRevision],
  ([authOnly]) => {
    if (authOnly || !auth.isAuthenticated) {
      return;
    }
    const identityRevision = auth.identityRevision;
    void sessionsStore.ensureHydrated().then((hydrated) => {
      if (identityRevision !== auth.identityRevision) return;
      if (hydrated && sessionsStore.isPersistedSession(sessionsStore.activeDialogueSessionId)) {
        dialogueStore.selectSession(sessionsStore.activeDialogueSessionId);
      }
      void dialogueStore.prepareNetworkAvailability();
    });
  },
  { immediate: true },
);

let removePrimaryResizeListeners: (() => void) | null = null;

function readPrimarySidebarWidth(): number {
  const value = Number(window.localStorage.getItem(PRIMARY_WIDTH_KEY));
  return Number.isFinite(value) && value > 0 ? Math.min(Math.round(value), PRIMARY_MAX_WIDTH) : 248;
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
    primarySidebarWidth.value = Math.max(primarySidebarWidth.value, 248);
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

function toggleNavigationMenu(area: string): void {
  replayNavigationIcon(area);
  if (collapsed.value) {
    collapsed.value = false;
    openNavigationMenu.value = area;
    return;
  }
  openNavigationMenu.value = openNavigationMenu.value === area ? null : area;
}

function closeNavigationMenu(): void {
  const triggerId = openNavigationMenu.value;
  openNavigationMenu.value = null;
  if (triggerId) document.getElementById(`navigation-trigger-${triggerId}`)?.focus();
}

function activeConsoleAreaForRoute(): string | null {
  return (
    visibleNavigationGroups.value
      .flatMap((group) => group.items)
      .find((item) => item.children && isNavigationActive(item))?.id ?? null
  );
}

function onNavigationClick(id: string): void {
  replayNavigationIcon(id);
  if (compactViewport.value) collapsed.value = true;
}

onBeforeUnmount(() => {
  cleanupPrimaryResize();
  compactMedia.removeEventListener("change", onViewportChange);
});

watch(
  [() => route.path, visibleNavigationGroups],
  () => {
    openNavigationMenu.value = activeConsoleAreaForRoute();
  },
  { immediate: true },
);

async function openHome(): Promise<void> {
  await router.push("/");
}

async function openProfile(): Promise<void> {
  await router.push("/admin/profile");
}

async function openReportNotifications(): Promise<void> {
  await router.push("/admin/report-notifications");
}

watch(
  [() => auth.identityRevision, () => auth.hasCapability("report.read")],
  async ([identityRevision, canReadReports], _previous, onCleanup) => {
    let current = true;
    onCleanup(() => { current = false; });
    reportNotificationUnread.value = 0;
    if (!canReadReports) {
      return;
    }
    try {
      const result = await listReportNotifications();
      if (current && identityRevision === auth.identityRevision) reportNotificationUnread.value = result.unread_count;
    } catch {
      if (current) reportNotificationUnread.value = 0;
    }
  },
  { immediate: true, flush: "sync" },
);

function isNavigationActive(item: PrimaryNavigationItem): boolean {
  return isPrimaryNavigationActive(item, route.path);
}

async function signOut(): Promise<void> {
  await auth.logout();
  if (!auth.isAuthenticated) await router.replace("/login");
}
</script>

<template>
  <main v-if="isAuthRoute" class="auth-panel">
    <RouterView v-slot="{ Component, route: renderedRoute }">
      <Transition name="route-page" mode="out-in" appear>
        <component :is="Component" :key="renderedRoute.path" />
      </Transition>
    </RouterView>
  </main>

  <div
    v-else-if="auth.isAuthenticated"
    :key="auth.identityRevision"
    class="app-shell"
    :class="{
      'sidebar-collapsed': collapsed,
      'obs-mode': isConsoleRoute,
      'is-refined': isRefinedLayout,
      'compact-viewport': compactViewport,
    }"
    :style="appShellStyle"
  >
    <button
      v-if="compactViewport && !collapsed"
      class="sidebar-backdrop"
      type="button"
      aria-label="关闭导航"
      @click="collapsed = true"
    />
    <aside
      class="sidebar"
      :class="{ collapsed }"
      @keydown.esc="compactViewport ? (collapsed = true) : closeNavigationMenu()"
    >
      <div class="brand-row">
        <button class="brand-mark" type="button" title="首页" @click="openHome">
          <img :src="brandSealUrl" alt="DHE 品牌标识">
        </button>
        <div class="brand-copy">
          <strong class="brand-name">DHE 企业智能助手</strong>
          <span class="brand-subtitle">企业工作台</span>
        </div>
        <button
          class="collapse-btn"
          type="button"
          :title="collapsed ? '展开侧边栏' : '折叠侧边栏'"
          :aria-label="collapsed ? '展开侧边栏' : '折叠侧边栏'"
          :aria-expanded="!collapsed"
          @click="collapsed = !collapsed"
        >
          <PanelLeftOpen v-if="collapsed" :size="19" :stroke-width="1.7" />
          <PanelLeftClose v-else :size="19" :stroke-width="1.7" />
        </button>
      </div>

      <nav class="menu-section" aria-label="一级导航">
        <section
          v-for="group in visibleNavigationGroups"
          :key="group.id"
          class="menu-group"
          :aria-label="group.title"
        >
          <h2 class="menu-group-title">{{ group.title }}</h2>
          <div
            v-for="item in group.items"
            :key="item.id"
            class="menu-entry"
            data-primary-navigation-menu
          >
            <button
              v-if="item.children"
              :id="`navigation-trigger-${item.id}`"
              class="menu-item menu-trigger"
              :class="{
                active: isNavigationActive(item),
                expanded: !collapsed && openNavigationMenu === item.id,
              }"
              type="button"
              :title="collapsed ? item.label : undefined"
              :aria-label="collapsed ? item.label : undefined"
              :aria-controls="`navigation-${item.id}`"
              :aria-expanded="!collapsed && openNavigationMenu === item.id"
              @click.stop="toggleNavigationMenu(item.id)"
              @keydown.esc.stop="closeNavigationMenu"
            >
              <span class="item-icon" aria-hidden="true">
                <NavigationIcon :key="`${item.id}-${clickedNavigationIcon === item.id ? navigationIconVersion : 0}`" :icon="item.icon" :active="isNavigationActive(item) || openNavigationMenu === item.id" :playing="clickedNavigationIcon === item.id" />
              </span>
              <span class="item-text">{{ item.label }}</span>
              <ChevronRight class="menu-chevron" :size="15" aria-hidden="true" />
            </button>

            <RouterLink
              v-else
              :to="item.to"
              class="menu-item"
              :class="{ active: isNavigationActive(item) }"
              :title="collapsed ? item.label : undefined"
              :aria-label="collapsed ? item.label : undefined"
              :aria-current="isNavigationActive(item) ? 'page' : undefined"
              @click="onNavigationClick(item.id)"
            >
              <span class="item-icon" aria-hidden="true">
                <NavigationIcon :key="`${item.id}-${clickedNavigationIcon === item.id ? navigationIconVersion : 0}`" :icon="item.icon" :active="isNavigationActive(item)" :playing="clickedNavigationIcon === item.id" />
              </span>
              <span class="item-text">{{ item.label }}</span>
            </RouterLink>

            <Transition name="navigation-submenu">
              <section
                v-if="!collapsed && item.children && openNavigationMenu === item.id"
                :id="`navigation-${item.id}`"
                class="navigation-submenu"
                :aria-label="`${item.label}功能菜单`"
                @keydown.esc.stop="closeNavigationMenu"
              >
                <RouterLink
                  v-for="child in item.children"
                  :key="child.id"
                  :to="child.to"
                  class="submenu-item"
                  :class="{
                    active: route.path === child.to || route.path.startsWith(`${child.to}/`),
                  }"
                  :aria-current="
                    route.path === child.to || route.path.startsWith(`${child.to}/`)
                      ? 'page'
                      : undefined
                  "
                  @click="onNavigationClick(child.id)"
                >
                  <span class="submenu-icon" aria-hidden="true">
                    <ConsoleIcon :key="`${child.id}-${clickedNavigationIcon === child.id ? navigationIconVersion : 0}`" :name="child.icon" :size="17" :playing="clickedNavigationIcon === child.id" />
                  </span>
                  <span>{{ child.label }}</span>
                </RouterLink>
              </section>
            </Transition>
          </div>
        </section>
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
              <span>{{ displayUserRole }}</span>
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
      v-if="!collapsed && !compactViewport"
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
      <div class="workspace-atmosphere" aria-hidden="true">
        <div class="workspace-grid" />
        <span class="workspace-orbit workspace-orbit-a" />
        <span class="workspace-orbit workspace-orbit-b" />
        <i class="workspace-node workspace-node-a" />
        <i class="workspace-node workspace-node-b" />
        <i class="workspace-node workspace-node-c" />
      </div>
      <header class="app-topbar">
        <div class="topbar-actions">
          <ThemePicker />
          <button
            v-if="auth.hasCapability('report.read')"
            class="notification-button"
            type="button"
            title="报告通知"
            aria-label="报告通知"
            @click="openReportNotifications"
          >
            <Bell :size="17" />
            <i v-if="reportNotificationUnread" aria-hidden="true">{{ reportNotificationUnread }}</i>
          </button>
          <button v-if="!isRefinedLayout" class="topbar-profile" type="button" title="个人中心" @click="openProfile">
            <span>{{ avatarLetter }}</span>
            <strong>{{ displayUserName }}</strong>
          </button>
        </div>
      </header>
      <div class="route-stage" :class="{ 'is-workspace': route.name === 'dialogue' }">
        <RouterView v-slot="{ Component, route: renderedRoute }">
          <Transition name="route-page" mode="out-in" appear>
            <component :is="Component" :key="renderedRoute.path" @welcome="collapsed = true" />
          </Transition>
        </RouterView>
      </div>
    </main>
  </div>
</template>

<style scoped>
.auth-panel {
  min-height: 100vh;
  background: var(--c-bg);
}

.app-shell {
  position: relative;
  --font-display: var(--font-sans);
  --chat-sidebar-w: var(--primary-sidebar-w, var(--sidebar-w));
  --chat-sidebar-collapsed: 64px;
  --side-ink: var(--c-text);
  --side-muted: var(--c-text-sub);
  --side-soft: var(--c-surface-2);
  --side-line: var(--c-border);
  --green: var(--c-brand-link);
  --green-soft: var(--c-brand-soft);

  min-height: 100vh;
  height: 100vh;
  display: flex;
  align-items: stretch;
  background: var(--c-bg);
  overflow: hidden;
}

.sidebar {
  position: sticky;
  top: 0;
  z-index: 10;
  flex: 0 0 var(--chat-sidebar-w);
  display: flex;
  flex-direction: column;
  gap: 24px;
  width: var(--chat-sidebar-w);
  height: 100vh;
  border-right: 1px solid var(--c-border);
  background:
    radial-gradient(circle at 16% 20%, rgba(var(--c-brand-rgb), 0.05), transparent 31%),
    var(--panel-bg);
  color: var(--side-ink);
  padding: 20px 16px 16px;
  backdrop-filter: blur(16px);
  transition:
    flex-basis 0.18s ease,
    width 0.18s ease;
}

.primary-rail-resizer {
  position: absolute;
  top: 0;
  left: calc(var(--primary-sidebar-w) - 4px);
  z-index: 11;
  width: 8px;
  height: 100vh;
  cursor: col-resize;
}
:global(body.is-resizing-rail) .sidebar { transition: none; }

.primary-rail-resizer:focus-visible {
  outline: var(--focus-outline);
  outline-offset: -2px;
}

.sidebar.collapsed {
  flex-basis: var(--chat-sidebar-collapsed);
  align-items: center;
  width: var(--chat-sidebar-collapsed);
  padding: 16px 8px 14px;
}

.main-panel {
  position: relative;
  flex: 1;
  min-width: 0;
  height: 100vh;
  min-height: 0;
  display: flex;
  flex-direction: column;
  overflow: hidden;
  isolation: isolate;
  background: var(--app-canvas);
}

.workspace-atmosphere {
  position: absolute;
  z-index: 0;
  inset: 0;
  overflow: hidden;
  pointer-events: none;
}

.workspace-atmosphere::before {
  content: "";
  position: absolute;
  inset: 0;
  background: var(
    --workspace-ambient,
    radial-gradient(circle at 12% 26%, rgba(125, 181, 153, 0.16), transparent 24%),
    radial-gradient(circle at 84% 8%, rgba(202, 171, 119, 0.12), transparent 27%),
    radial-gradient(circle at 58% 84%, rgba(255, 254, 248, 0.76), transparent 35%)
  );
}

.workspace-grid {
  position: absolute;
  inset: -24% -15%;
  opacity: 0.36;
  transform: rotate(-8deg);
  background-image:
    linear-gradient(rgba(var(--c-brand-rgb), 0.045) 1px, transparent 1px),
    linear-gradient(90deg, rgba(var(--c-brand-rgb), 0.045) 1px, transparent 1px);
  background-size: 76px 76px;
  mask-image: linear-gradient(90deg, rgba(0, 0, 0, 0.7), transparent 84%);
}

.workspace-orbit {
  position: absolute;
  border: 1px solid rgba(64, 122, 94, 0.11);
  border-radius: 50%;
  transform: rotate(-12deg);
}

.workspace-orbit-a {
  top: -31%;
  left: -19%;
  width: 75%;
  height: 67%;
}

.workspace-orbit-b {
  right: -18%;
  bottom: -29%;
  width: 67%;
  height: 62%;
  border-color: rgba(172, 130, 77, 0.1);
  transform: rotate(13deg);
}

.workspace-node {
  position: absolute;
  width: 5px;
  height: 5px;
  border-radius: 50%;
  background: rgba(var(--c-brand-rgb), 0.3);
  box-shadow: 0 0 0 5px rgba(var(--c-brand-rgb), 0.06);
}

.workspace-node-a {
  top: 18%;
  left: 24%;
}

.workspace-node-b {
  top: 42%;
  right: 9%;
}

.workspace-node-c {
  bottom: 13%;
  left: 46%;
}

/* Only the existing decorative orbits and dots move; content and grid stay still. */
@media (prefers-reduced-motion: no-preference) {
  .workspace-orbit-a {
    animation: workspace-orbit-a-drift 56s ease-in-out infinite alternate;
  }
  .workspace-orbit-b {
    animation: workspace-orbit-b-drift 68s ease-in-out infinite alternate;
  }
  .workspace-node {
    animation: workspace-node-breathe 14s ease-in-out infinite alternate;
  }
  .workspace-node-b {
    animation-delay: -5s;
  }
  .workspace-node-c {
    animation-delay: -9s;
  }
}

@keyframes workspace-orbit-a-drift {
  from {
    transform: rotate(-12deg) translate(0, 0);
  }
  to {
    transform: rotate(-12deg) translate(3px, 2px);
  }
}
@keyframes workspace-orbit-b-drift {
  from {
    transform: rotate(13deg) translate(0, 0);
  }
  to {
    transform: rotate(13deg) translate(-3px, -2px);
  }
}
@keyframes workspace-node-breathe {
  from {
    opacity: 0.75;
  }
  to {
    opacity: 1;
  }
}

.app-topbar {
  position: relative;
  z-index: 8;
  display: flex;
  align-items: center;
  justify-content: flex-end;
  gap: 20px;
  flex: 0 0 var(--app-topbar-h, 50px);
  min-height: var(--app-topbar-h, 50px);
  padding: 0 var(--workspace-pad-x);
  border-bottom: 1px solid var(--c-border);
  background: var(--panel-bg);
  box-shadow: none;
  backdrop-filter: blur(14px);
}

.topbar-actions {
  display: flex;
  align-items: center;
  gap: 8px;
}

.notification-button,
.topbar-profile {
  border: 0;
  background: transparent;
  color: var(--side-muted);
}

.notification-button {
  position: relative;
  display: grid;
  place-items: center;
  width: 34px;
  height: 34px;
  border-radius: 8px;
}

.notification-button i {
  position: absolute;
  top: 7px;
  right: 7px;
  width: 5px;
  height: 5px;
  border: 1px solid var(--c-surface-soft);
  border-radius: 50%;
  background: var(--green);
}

.notification-button:hover,
.topbar-profile:hover {
  background: rgba(var(--c-brand-rgb), 0.07);
  color: var(--green);
}

.topbar-profile {
  display: flex;
  align-items: center;
  gap: 8px;
  min-height: 38px;
  padding: 3px 8px 3px 4px;
  border-radius: 9px;
}

.topbar-profile span {
  display: grid;
  place-items: center;
  width: 30px;
  height: 30px;
  border-radius: 50%;
  background: var(--c-brand-soft);
  color: var(--green);
  font-size: var(--text-caption);
  font-weight: var(--weight-semibold);
}

.topbar-profile strong {
  overflow: hidden;
  max-width: 126px;
  color: var(--side-ink);
  font-size: var(--text-caption);
  font-weight: var(--weight-semibold);
  text-overflow: ellipsis;
  white-space: nowrap;
}

.route-stage {
  position: relative;
  z-index: 1;
  flex: 1;
  min-width: 0;
  min-height: 0;
  overflow: auto;
  scrollbar-gutter: stable;
}

.route-stage.is-workspace {
  overflow: hidden;
}

.route-page-enter-active {
  will-change: opacity;
  transition: opacity 260ms cubic-bezier(0.22, 1, 0.36, 1);
}

.route-page-leave-active {
  will-change: opacity;
  transition: opacity 120ms ease;
}

.route-page-enter-from {
  opacity: 0;
}

.route-page-leave-to {
  opacity: 0;
}

.brand-row {
  display: flex;
  align-items: center;
  gap: 10px;
  min-height: 50px;
  padding: 0 2px;
  flex-shrink: 0;
}

.brand-mark {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  min-width: 38px;
  width: 38px;
  height: 38px;
  padding: 2px;
  border: 0;
  border-radius: 50%;
  background: transparent;
  box-shadow: none;
  overflow: hidden;
}

.brand-mark img {
  display: block;
  width: 100%;
  height: 100%;
  object-fit: contain;
}

.brand-mark:hover {
  background: rgba(184, 121, 63, 0.1);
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
  font-family: var(--font-sans);
  font-size: var(--text-label);
  font-weight: var(--weight-semibold);
  letter-spacing: 0.015em;
  line-height: 1.25;
}

.brand-subtitle {
  display: block;
  color: var(--side-muted);
  font-size: var(--text-caption);
  line-height: 1.4;
}

.collapse-btn {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 32px;
  height: 32px;
  flex: none;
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
  gap: 26px;
  flex: 1;
  min-height: 0;
  overflow-y: auto;
  overflow-x: hidden;
  scrollbar-width: thin;
  padding-top: 2px;
}

.menu-group {
  display: grid;
  flex-shrink: 0;
  gap: 2px;
}

.menu-group-title {
  display: flex;
  align-items: center;
  gap: 12px;
  margin: 0 7px 11px;
  color: var(--green);
  font-size: var(--text-label);
  line-height: 22px;
  font-weight: var(--weight-semibold);
  letter-spacing: 0.025em;
}

.menu-group-title::after {
  content: "";
  flex: 1;
  height: 1px;
  background: var(--c-border-strong);
}

.menu-entry {
  position: relative;
  width: 100%;
}

.menu-item {
  position: relative;
  display: flex;
  align-items: center;
  gap: 12px;
  width: 100%;
  min-height: 42px;
  border: 0;
  border-radius: 6px;
  background: transparent;
  color: var(--side-ink);
  padding: 0 13px;
  text-align: left;
  font-size: var(--text-body);
  text-decoration: none;
}

.menu-item:focus-visible,
.collapse-btn:focus-visible {
  outline: var(--focus-outline);
  outline-offset: -2px;
}

.menu-item.active::before {
  content: "";
  position: absolute;
  inset: 7px auto 7px 0;
  width: 3px;
  border-radius: 2px;
  background: var(--green);
}

.menu-item:hover {
  background: rgba(var(--c-brand-rgb), 0.055);
  color: var(--side-ink);
}

.menu-item.active {
  background: var(--c-brand-soft);
  color: var(--green);
  font-weight: var(--weight-semibold);
  box-shadow: inset 0 0 0 1px rgba(var(--c-brand-rgb), 0.045);
}

.menu-trigger {
  cursor: pointer;
}

.menu-trigger.expanded {
  background: var(--c-brand-soft);
  color: var(--green);
}

.menu-chevron {
  flex: none;
  opacity: 0.48;
  transition:
    transform 160ms ease,
    opacity 160ms ease;
}

.menu-trigger.expanded .menu-chevron {
  opacity: 0.9;
  transform: rotate(90deg);
}

.item-icon {
  flex: none;
  width: 18px;
  display: inline-flex;
  justify-content: center;
  color: var(--green);
}

.item-text {
  flex: 1;
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.navigation-submenu {
  display: grid;
  gap: 2px;
  position: relative;
  width: calc(100% - 18px);
  max-height: 680px;
  margin: 5px 0 2px 18px;
  overflow: hidden;
  border-left: 1px solid rgba(var(--c-brand-rgb), 0.18);
  padding: 5px 0 5px 10px;
}

.submenu-item {
  display: grid;
  grid-template-columns: 18px minmax(0, 1fr);
  align-items: center;
  gap: 7px;
  min-height: 36px;
  border: 0;
  border-radius: 8px;
  background: transparent;
  color: var(--side-ink);
  padding: 0 7px;
  font-size: var(--text-label);
  font-family: inherit;
  text-align: left;
  text-decoration: none;
  transition:
    background 120ms ease,
    color 120ms ease;
}

.submenu-item:hover,
.submenu-item.active {
  background: rgba(var(--c-brand-rgb), 0.075);
  color: var(--green);
}

.submenu-item.active {
  font-weight: var(--weight-semibold);
}

.submenu-item:focus-visible {
  outline: var(--focus-outline);
  outline-offset: 2px;
}

.submenu-icon {
  display: grid;
  place-items: center;
  width: 18px;
  color: var(--green);
}

.navigation-submenu-enter-active,
.navigation-submenu-leave-active {
  transition:
    max-height 210ms ease,
    opacity 150ms ease,
    transform 180ms ease;
}

.navigation-submenu-enter-from,
.navigation-submenu-leave-to {
  max-height: 0;
  opacity: 0;
  transform: translateY(-5px);
}

.sidebar-footer {
  flex-shrink: 0;
  display: grid;
  gap: 8px;
  border-top: 1px solid var(--side-line);
  padding-top: 12px;
}

.api-key-row {
  display: grid;
  gap: 6px;
  padding: 0 8px;
  color: var(--c-text-sub);
  font-size: var(--text-caption);
  font-weight: var(--weight-semibold);
}

.api-key-row input {
  min-width: 0;
  height: 28px;
  border: 1px solid var(--side-line);
  border-radius: 7px;
  background: var(--c-bg);
  color: var(--c-text);
  padding: 0 8px;
  font-size: var(--text-caption);
  opacity: 0.72;
}

.api-key-row input:focus {
  border-color: var(--c-interactive-border);
  outline: var(--focus-outline);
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
  background: var(--side-soft);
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
  background: var(--c-text);
  color: var(--c-surface-soft);
  font-size: var(--text-caption);
  font-weight: var(--weight-semibold);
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
  background: var(--c-surface-soft);
  color: var(--c-danger);
}

.user-info strong,
.user-info span {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.user-info strong {
  color: var(--side-ink);
  font-size: var(--text-caption);
  font-weight: var(--weight-semibold);
}

.user-info span {
  color: var(--side-muted);
  font-size: var(--text-caption);
}

.sidebar.collapsed .brand-copy,
.sidebar.collapsed .item-text,
.sidebar.collapsed .menu-group-title {
  display: none;
}

.sidebar.collapsed .menu-chevron {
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

.sidebar-backdrop {
  position: fixed;
  inset: 0;
  z-index: 9;
  border: 0;
  background: rgba(36, 38, 33, 0.16);
}

.compact-viewport:not(.sidebar-collapsed) {
  padding-left: var(--chat-sidebar-collapsed);
}

.compact-viewport .sidebar:not(.collapsed) {
  position: fixed;
  left: 0;
  width: min(var(--primary-sidebar-w), calc(100vw - 48px));
  background: var(--c-surface-soft);
}


@media (prefers-reduced-motion: reduce) {
  .route-page-enter-active,
  .route-page-leave-active,
  .navigation-submenu-enter-active,
  .navigation-submenu-leave-active,
  .menu-chevron,
  .sidebar {
    transition: none;
  }

  .route-page-enter-from,
  .route-page-leave-to {
    opacity: 1;
    transform: none;
  }
}
.app-shell.is-refined { --app-topbar-h: 56px; --workspace-pad-x: clamp(20px, 3vw, 56px); }
.app-shell.is-refined .app-topbar { backdrop-filter: none; }
.app-shell.is-refined :deep(.result-table--document) { border: 0; border-radius: 4px; }
.app-shell.is-refined :deep(.result-table--document th) { color: var(--c-text-sub); font-size: var(--text-caption); }
.app-shell.is-refined :deep(.result-table--document td + td),
.app-shell.is-refined :deep(.result-table--document th + th) { border-left: 0; }
.app-shell.is-refined :deep(.result-table--document td) { border-bottom-color: color-mix(in srgb, var(--c-border) 45%, transparent); }
.app-shell.is-refined :deep(.result-table--document tbody tr:nth-child(even)) { background: transparent; }
</style>
