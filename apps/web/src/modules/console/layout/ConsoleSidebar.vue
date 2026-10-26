<script setup lang="ts">
import { computed } from "vue";
import { RouterLink, useRoute } from "vue-router";

import ConsoleIcon from "@/modules/console/components/ConsoleIcon.vue";
import { consoleNavigationForCapabilities } from "@/navigation/registry";
import type { ConsoleAreaId } from "@/modules/console/nav";
import { useAuthStore } from "@/stores/auth";

const props = defineProps<{ collapsed: boolean; area: ConsoleAreaId }>();
const emit = defineEmits<{ toggle: [] }>();

const route = useRoute();
const auth = useAuthStore();
const navigation = computed(() =>
  consoleNavigationForCapabilities(props.area, auth.capabilities),
);
function isActive(to: string): boolean {
  return route.path === to || route.path.startsWith(`${to}/`);
}
</script>

<template>
  <aside class="rail" :class="{ collapsed }">
    <div class="brand">
      <span class="brand-logo" aria-hidden="true"><ConsoleIcon name="brand" :size="18" /></span>
      <span v-if="!collapsed" class="brand-copy">
        <small>{{ navigation.eyebrow }}</small>
        <strong>{{ navigation.label }}</strong>
      </span>
    </div>

    <nav class="nav" :aria-label="`${navigation.label}二级导航`">
      <div v-for="group in navigation.groups" :key="group.title" class="nav-group">
        <p v-if="!collapsed" class="group-title">{{ group.title }}</p>
        <RouterLink
          v-for="item in group.items"
          :key="item.to"
          :to="item.to"
          class="nav-item"
          :class="{ active: isActive(item.to) }"
          :title="collapsed ? item.label : undefined"
          :aria-label="collapsed ? item.label : undefined"
          :aria-current="isActive(item.to) ? 'page' : undefined"
          :data-schedule-control="item.id === 'report-schedules' ? 'true' : undefined"
        >
          <span class="nav-icon"><ConsoleIcon :name="item.icon" :size="17" /></span>
          <span v-if="!collapsed" class="nav-label">{{ item.label }}</span>
        </RouterLink>
      </div>
    </nav>

    <button
      type="button"
      class="collapse"
      :aria-label="collapsed ? `展开${navigation.label}导航` : `收起${navigation.label}导航`"
      :aria-expanded="!collapsed"
      @click="emit('toggle')"
    >
      <ConsoleIcon :name="collapsed ? 'panel-open' : 'panel-close'" :size="16" />
      <span v-if="!collapsed">收起侧边栏</span>
    </button>
  </aside>
</template>

<style scoped>
.rail {
  position: sticky;
  top: 0;
  flex: none;
  display: flex;
  flex-direction: column;
  width: var(--console-sidebar-width);
  height: 100vh;
  background: rgba(255, 254, 250, 0.68);
  color: var(--console-rail-text);
  border-right: 1px solid var(--console-rail-border);
  overflow: hidden;
  backdrop-filter: blur(16px);
}
.rail.collapsed {
  width: var(--workspace-sidebar-w-collapsed, 60px);
}
.brand {
  display: flex;
  align-items: center;
  gap: 9px;
  min-height: var(--console-topbar-height);
  padding: 0 16px;
  color: var(--console-text-primary);
  border-bottom: 1px solid var(--console-rail-border);
}
.brand-logo {
  display: flex;
  color: var(--console-primary-ink);
}
.brand-copy {
  display: grid;
  gap: 1px;
  min-width: 0;
}
.brand-copy small {
  color: var(--console-rail-group);
  font-size: var(--text-caption);
  font-weight: var(--weight-semibold);
  letter-spacing: 0.08em;
}
.brand-copy strong {
  overflow: hidden;
  color: var(--console-text-primary);
  font-family: var(--font-sans);
  font-size: var(--text-chat);
  font-weight: var(--weight-semibold);
  text-overflow: ellipsis;
  white-space: nowrap;
}
.nav {
  flex: 1;
  overflow-y: auto;
  padding: 10px 10px;
}
.nav-group + .nav-group {
  margin-top: 14px;
}
.group-title {
  margin: 0 0 6px;
  padding: 0 8px;
  color: var(--console-rail-group);
  font-size: var(--text-caption);
  font-weight: var(--weight-semibold);
  letter-spacing: 0.04em;
  text-transform: uppercase;
}
.nav-item {
  display: flex;
  align-items: center;
  gap: 10px;
  height: 36px;
  padding: 0 10px;
  border-radius: 8px;
  color: var(--console-rail-text);
  font-size: var(--text-label);
  text-decoration: none;
}
.nav-item:hover {
  background: var(--console-page-bg);
  color: var(--console-text-primary);
}
.nav-item.active {
  background: var(--console-rail-bg-active);
  color: var(--console-rail-text-active);
  font-weight: var(--weight-semibold);
}
.nav-icon {
  display: flex;
  flex: none;
}
.nav-label {
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}
.collapse {
  display: flex;
  align-items: center;
  gap: 8px;
  height: 42px;
  padding: 0 16px;
  border: 0;
  border-top: 1px solid var(--console-rail-border);
  background: transparent;
  color: var(--console-rail-text-muted);
  font-size: var(--text-caption);
}
.collapse:hover {
  color: var(--console-text-primary);
}
</style>
