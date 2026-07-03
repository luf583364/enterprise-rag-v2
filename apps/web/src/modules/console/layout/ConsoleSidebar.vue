<script setup lang="ts">
import { RouterLink, useRoute } from "vue-router";

import ConsoleIcon from "@/modules/console/components/ConsoleIcon.vue";
import { navGroups } from "@/modules/console/nav";

defineProps<{ collapsed: boolean }>();
const emit = defineEmits<{ toggle: [] }>();

const route = useRoute();
function isActive(to: string): boolean {
  return route.path === to || route.path.startsWith(`${to}/`);
}
</script>

<template>
  <aside class="rail" :class="{ collapsed }">
    <div class="brand">
      <span class="brand-logo" aria-hidden="true"><ConsoleIcon name="brand" :size="18" /></span>
      <span v-if="!collapsed" class="brand-text">AI 企业知识与数据平台</span>
    </div>

    <nav class="nav">
      <div v-for="group in navGroups" :key="group.title" class="nav-group">
        <p v-if="!collapsed" class="group-title">{{ group.title }}</p>
        <RouterLink
          v-for="item in group.items"
          :key="item.to"
          :to="item.to"
          class="nav-item"
          :class="{ active: isActive(item.to) }"
          :title="collapsed ? item.label : ''"
        >
          <span class="nav-icon"><ConsoleIcon :name="item.icon" :size="17" /></span>
          <span v-if="!collapsed" class="nav-label">{{ item.label }}</span>
        </RouterLink>
      </div>
    </nav>

    <button type="button" class="collapse" @click="emit('toggle')">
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
  background: var(--console-rail-bg);
  color: var(--console-rail-text);
  border-right: 1px solid var(--console-rail-border);
  overflow: hidden;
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
  color: var(--console-primary);
}
.brand-text {
  font-size: 14px;
  font-weight: 600;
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
  font-size: 11px;
  font-weight: 600;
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
  font-size: 13px;
  text-decoration: none;
}
.nav-item:hover {
  background: var(--console-page-bg);
  color: var(--console-text-primary);
}
.nav-item.active {
  background: var(--console-rail-bg-active);
  color: var(--console-rail-text-active);
  font-weight: 600;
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
  font-size: 12px;
}
.collapse:hover {
  color: var(--console-text-primary);
}
</style>
