<script setup lang="ts">
import { computed, onBeforeUnmount, ref, watch } from "vue";
import type { Component as VueComponent } from "vue";
import { RouterLink, RouterView, useRoute, useRouter } from "vue-router";
import {
  Activity,
  Bell,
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
import {
  consoleNavigationForCapabilities,
  isPrimaryNavigationActive,
  primaryNavigationForCapabilities,
} from "@/navigation/registry";
import type {
  ConsoleAreaId,
  ConsoleNavigationArea,
  PrimaryNavigationIcon,
  PrimaryNavigationItem,
} from "@/navigation/registry";
import ConsoleIcon from "@/modules/console/components/ConsoleIcon.vue";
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
const visibleNavigationGroups = computed(() =>
  primaryNavigationForCapabilities(auth.capabilities),
);
const consoleNavigationMenus = computed<Record<ConsoleAreaId, ConsoleNavigationArea>>(() => ({
  operations: consoleNavigationForCapabilities("operations", auth.capabilities),
  governance: consoleNavigationForCapabilities("governance", auth.capabilities),
}));
const visibleNavigationEntries = computed(() =>
  visibleNavigationGroups.value.flatMap((group) =>
    group.items.map((item) => ({
      item,
      menu:
        item.id === "operations" || item.id === "governance"
          ? consoleNavigationMenus.value[item.id]
          : null,
    })),
  ),
);
const openNavigationMenu = ref<ConsoleAreaId | null>(null);
const appShellStyle = computed(() => ({
  "--primary-sidebar-w": `${primarySidebarWidth.value}px`,
  ...workspaceRail.style.value,
}));
const primaryIcons: Record<PrimaryNavigationIcon, VueComponent> = {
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
  [isAuthRoute, () => auth.identityRevision],
  ([authOnly]) => {
    if (authOnly || !auth.isAuthenticated) {
      return;
    }
    const identityRevision = auth.identityRevision;
    void sessionsStore.ensureHydrated().then((hydrated) => {
      if (!hydrated || identityRevision !== auth.identityRevision) return;
      if (!sessionsStore.isPersistedSession(sessionsStore.activeDialogueSessionId)) return;
      dialogueStore.selectSession(sessionsStore.activeDialogueSessionId);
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

function toggleNavigationMenu(area: ConsoleAreaId): void {
  if (collapsed.value) collapsed.value = false;
  openNavigationMenu.value = openNavigationMenu.value === area ? null : area;
}

function closeNavigationMenu(): void {
  openNavigationMenu.value = null;
}

function activeConsoleAreaForRoute(): ConsoleAreaId | null {
  return (
    visibleNavigationEntries.value.find(
      ({ item, menu }) => menu !== null && isNavigationActive(item),
    )?.menu?.id ?? null
  );
}

async function navigateToConsoleItem(to: string): Promise<void> {
  if (route.path === to) return;
  await router.push(to);
}

onBeforeUnmount(() => {
  cleanupPrimaryResize();
});

watch(
  () => route.path,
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
  async ([, canReadReports]) => {
    if (!canReadReports) {
      reportNotificationUnread.value = 0;
      return;
    }
    try {
      reportNotificationUnread.value = (await listReportNotifications()).unread_count;
    } catch {
      reportNotificationUnread.value = 0;
    }
  },
  { immediate: true },
);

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
    <RouterView v-slot="{ Component, route: renderedRoute }">
      <Transition name="route-page" mode="out-in" appear>
        <component :is="Component" :key="renderedRoute.path" />
      </Transition>
    </RouterView>
  </main>

  <div
    v-else
    class="app-shell"
    :class="{ 'sidebar-collapsed': collapsed, 'obs-mode': isConsoleRoute }"
    :style="appShellStyle"
  >
    <aside class="sidebar" :class="{ collapsed, 'has-open-menu': openNavigationMenu }">
      <div class="brand-row">
        <button class="brand-mark" type="button" title="首页" @click="openHome">
          <img :src="brandSealUrl" alt="DHE 品牌标识">
        </button>
        <div class="brand-copy">
          <strong class="brand-name">DHE · 企业知识中枢</strong>
          <span class="brand-subtitle">知识与经营协同</span>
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
        <div
          v-for="entry in visibleNavigationEntries"
          :key="entry.item.id"
          class="menu-entry"
          data-primary-navigation-menu
        >
          <button
            v-if="entry.menu"
            class="menu-item menu-trigger"
            :class="{
              active: isNavigationActive(entry.item),
              expanded: openNavigationMenu === entry.menu.id,
            }"
            type="button"
            :title="collapsed ? entry.item.label : undefined"
            :aria-label="collapsed ? entry.item.label : undefined"
            aria-haspopup="menu"
            :aria-expanded="openNavigationMenu === entry.menu.id"
            @click.stop="toggleNavigationMenu(entry.menu.id)"
            @keydown.esc="closeNavigationMenu"
          >
            <span class="item-icon" aria-hidden="true">
              <component :is="primaryIcons[entry.item.icon]" :size="18" />
            </span>
            <span class="item-text">{{ entry.item.label }}</span>
            <ChevronRight class="menu-chevron" :size="15" aria-hidden="true" />
          </button>

          <RouterLink
            v-else
            :to="entry.item.to"
            class="menu-item"
            :class="{ active: isNavigationActive(entry.item) }"
            :title="collapsed ? entry.item.label : undefined"
            :aria-label="collapsed ? entry.item.label : undefined"
            :aria-current="isNavigationActive(entry.item) ? 'page' : undefined"
          >
            <span class="item-icon" aria-hidden="true">
              <component :is="primaryIcons[entry.item.icon]" :size="18" />
            </span>
            <span class="item-text">{{ entry.item.label }}</span>
          </RouterLink>

          <Transition name="navigation-submenu">
            <section
              v-if="entry.menu && openNavigationMenu === entry.menu.id"
              class="navigation-submenu"
              role="menu"
              :aria-label="`${entry.item.label}功能菜单`"
              @keydown.esc="closeNavigationMenu"
            >
              <div
                v-for="group in entry.menu.groups"
                :key="group.title"
                class="submenu-group"
              >
                <p>{{ group.title }}</p>
                <button
                  v-for="item in group.items"
                  :key="item.id"
                  class="submenu-item"
                  :class="{ active: route.path === item.to || route.path.startsWith(`${item.to}/`) }"
                  role="menuitem"
                  type="button"
                  :aria-current="route.path === item.to || route.path.startsWith(`${item.to}/`) ? 'page' : undefined"
                  @click.stop="navigateToConsoleItem(item.to)"
                >
                  <span class="submenu-icon" aria-hidden="true">
                    <ConsoleIcon :name="item.icon" :size="17" />
                  </span>
                  <span>{{ item.label }}</span>
                  <ChevronRight :size="14" aria-hidden="true" />
                </button>
              </div>
            </section>
          </Transition>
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
          <button class="topbar-profile" type="button" title="个人中心" @click="openProfile">
            <span>{{ avatarLetter }}</span>
            <strong>{{ displayUserName }}</strong>
          </button>
        </div>
      </header>
      <div class="route-stage" :class="{ 'is-workspace': route.name === 'dialogue' }">
        <RouterView v-slot="{ Component, route: renderedRoute }">
          <Transition name="route-page" mode="out-in" appear>
            <component :is="Component" :key="renderedRoute.path" />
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
  gap: 24px;
  width: var(--chat-sidebar-w);
  height: 100vh;
  border-right: 1px solid var(--side-line);
  background:
    radial-gradient(circle at 16% 20%, rgba(136, 188, 162, 0.11), transparent 31%),
    rgba(255, 254, 250, 0.88);
  color: var(--side-ink);
  padding: 20px 16px 16px;
  box-shadow: 10px 0 34px rgba(36, 35, 31, 0.025);
  backdrop-filter: blur(16px);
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
  background:
    radial-gradient(circle at 12% 26%, rgba(125, 181, 153, 0.16), transparent 24%),
    radial-gradient(circle at 84% 8%, rgba(202, 171, 119, 0.12), transparent 27%),
    radial-gradient(circle at 58% 84%, rgba(255, 254, 248, 0.76), transparent 35%);
}

.workspace-grid {
  position: absolute;
  inset: -24% -15%;
  opacity: 0.36;
  transform: rotate(-8deg);
  background-image:
    linear-gradient(rgba(47, 109, 85, 0.045) 1px, transparent 1px),
    linear-gradient(90deg, rgba(47, 109, 85, 0.045) 1px, transparent 1px);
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
  background: rgba(47, 109, 85, 0.3);
  box-shadow: 0 0 0 5px rgba(47, 109, 85, 0.06);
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

.app-topbar {
  position: relative;
  z-index: 8;
  display: flex;
  align-items: center;
  justify-content: flex-end;
  gap: 20px;
  flex: 0 0 var(--app-topbar-h, 50px);
  min-height: var(--app-topbar-h, 50px);
  padding: 0 clamp(20px, 2vw, 36px);
  border-bottom: 1px solid rgba(31, 35, 32, 0.075);
  background: rgba(255, 254, 250, 0.78);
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
  border: 1px solid #fffefa;
  border-radius: 50%;
  background: var(--green);
}

.notification-button:hover,
.topbar-profile:hover {
  background: rgba(47, 109, 85, 0.07);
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
  background: #dceae3;
  color: var(--green);
  font-size: 11px;
  font-weight: 800;
}

.topbar-profile strong {
  overflow: hidden;
  max-width: 126px;
  color: var(--side-ink);
  font-size: 12px;
  font-weight: 700;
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
  font-family: "Microsoft YaHei UI", "Microsoft YaHei", sans-serif;
  font-size: 13px;
  font-weight: 700;
  letter-spacing: 0.015em;
  line-height: 1.25;
}

.brand-subtitle {
  display: none;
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
  gap: 8px;
  flex: 1;
  padding-top: 2px;
}

.menu-entry {
  position: relative;
  width: 100%;
}

.menu-item {
  display: flex;
  align-items: center;
  gap: 12px;
  width: 100%;
  min-height: 48px;
  border: 0;
  border-radius: 10px;
  background: transparent;
  color: #3f423b;
  padding: 0 13px;
  text-align: left;
  font-size: 14px;
  text-decoration: none;
}

.menu-item:hover {
  background: rgba(47, 109, 85, 0.055);
  color: #1f211d;
}

.menu-item.active {
  background: rgba(218, 235, 226, 0.72);
  color: var(--green);
  font-weight: 760;
  box-shadow: inset 0 0 0 1px rgba(47, 109, 85, 0.045);
}

.menu-trigger {
  cursor: pointer;
}

.menu-trigger.expanded {
  background: rgba(218, 235, 226, 0.88);
  color: var(--green);
}

.menu-chevron {
  flex: none;
  opacity: 0.48;
  transition: transform 160ms ease, opacity 160ms ease;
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
  color: currentColor;
}

.item-text {
  flex: 1;
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.navigation-submenu {
  position: relative;
  width: calc(100% - 18px);
  max-height: 680px;
  margin: 5px 0 2px 18px;
  overflow: hidden;
  border-left: 1px solid rgba(47, 109, 85, 0.18);
  padding: 5px 0 5px 10px;
}

.submenu-group {
  display: grid;
  gap: 2px;
}

.submenu-group + .submenu-group {
  margin-top: 8px;
  padding-top: 8px;
  border-top: 1px solid rgba(31, 35, 32, 0.05);
}

.submenu-group > p {
  margin: 0;
  padding: 3px 8px 5px;
  color: #929087;
  font-size: 10px;
  font-weight: 650;
}

.submenu-item {
  display: grid;
  grid-template-columns: 26px minmax(0, 1fr) auto;
  align-items: center;
  gap: 7px;
  min-height: 36px;
  border: 0;
  border-radius: 8px;
  background: transparent;
  color: #565950;
  padding: 0 7px;
  font-size: 13px;
  font-family: inherit;
  text-align: left;
  text-decoration: none;
  transition: background 120ms ease, color 120ms ease;
}

.submenu-item:hover,
.submenu-item.active {
  background: rgba(47, 109, 85, 0.075);
  color: var(--green);
}

.submenu-item.active {
  font-weight: 750;
}

.submenu-item:focus-visible {
  outline: 2px solid rgba(30, 126, 96, 0.5);
  outline-offset: 2px;
}

.submenu-icon {
  display: grid;
  place-items: center;
  width: 26px;
  height: 26px;
  border-radius: 7px;
  background: rgba(47, 109, 85, 0.055);
}

.navigation-submenu-enter-active,
.navigation-submenu-leave-active {
  transition: max-height 210ms ease, opacity 150ms ease, transform 180ms ease;
}

.navigation-submenu-enter-from,
.navigation-submenu-leave-to {
  max-height: 0;
  opacity: 0;
  transform: translateY(-5px);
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
.sidebar.collapsed .item-text {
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
  .sidebar:not(.collapsed) .item-text,
  .sidebar:not(.collapsed) .menu-chevron,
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

@media (max-width: 720px) {
  .app-topbar {
    padding: 0 14px;
  }

  .topbar-profile strong {
    display: none;
  }
}

@media (prefers-reduced-motion: reduce) {
  .route-page-enter-active,
  .route-page-leave-active {
    transition: none;
  }

  .route-page-enter-from,
  .route-page-leave-to {
    opacity: 1;
    transform: none;
  }
}
</style>
