<script setup lang="ts">
import { computed, ref } from "vue";

import { displayCapabilityModule, displayCapabilityRiskLevel } from "./capabilityDisplay";
import type { CapabilityDefinition } from "@/types/authorization";
import type { CapabilityKey } from "@/types/identity";

const props = withDefaults(
  defineProps<{
    catalog: readonly CapabilityDefinition[];
    modelValue: readonly CapabilityKey[];
    disabled?: boolean;
  }>(),
  { disabled: false },
);

const emit = defineEmits<{ "update:modelValue": [value: CapabilityKey[]] }>();
const searchQuery = ref("");
const expandedModules = ref<Set<string>>(new Set());

const groups = computed(() => {
  const grouped = new Map<string, CapabilityDefinition[]>();
  for (const item of props.catalog) {
    const group = grouped.get(item.module) ?? [];
    group.push(item);
    grouped.set(item.module, group);
  }
  return [...grouped.entries()].map(([module, items]) => ({
    module,
    items: [...items].sort((left, right) => left.key.localeCompare(right.key)),
  }));
});

const normalizedSearch = computed(() => searchQuery.value.trim().toLocaleLowerCase());
const visibleGroups = computed(() => {
  const keyword = normalizedSearch.value;
  if (!keyword) return groups.value;
  return groups.value
    .map((group) => ({
      ...group,
      items: group.items.filter((item) =>
        [
          displayCapabilityModule(group.module),
          item.name,
          item.key,
          item.description,
          displayCapabilityRiskLevel(item.risk_level),
        ].some((value) => value.toLocaleLowerCase().includes(keyword)),
      ),
    }))
    .filter((group) => group.items.length > 0);
});
const selectedCount = computed(
  () => props.catalog.filter((item) => props.modelValue.includes(item.key)).length,
);
const allExpanded = computed(
  () => groups.value.length > 0 && groups.value.every((group) => expandedModules.value.has(group.module)),
);

function isGroupOpen(module: string): boolean {
  return Boolean(normalizedSearch.value) || expandedModules.value.has(module);
}

function toggleGroup(module: string): void {
  if (normalizedSearch.value) return;
  const next = new Set(expandedModules.value);
  if (next.has(module)) next.delete(module);
  else next.add(module);
  expandedModules.value = next;
}

function toggleAllGroups(): void {
  expandedModules.value = allExpanded.value
    ? new Set()
    : new Set(groups.value.map((group) => group.module));
}

function groupSelectedCount(items: readonly CapabilityDefinition[]): number {
  return items.filter((item) => props.modelValue.includes(item.key)).length;
}

function toggle(key: CapabilityKey, checked: boolean): void {
  if (props.disabled || !props.catalog.some((item) => item.key === key)) return;
  const next = new Set(props.modelValue);
  if (checked) next.add(key);
  else next.delete(key);
  emit("update:modelValue", [...next]);
}
</script>

<template>
  <div class="catalog-picker">
    <div v-if="groups.length" class="catalog-toolbar">
      <p><strong>已选 {{ selectedCount }}</strong><span>/ 共 {{ catalog.length }} 项</span></p>
      <div class="catalog-tools">
        <input
          v-model="searchQuery"
          type="search"
          aria-label="搜索权限能力"
          placeholder="搜索能力名称、key 或说明"
        >
        <button type="button" :disabled="Boolean(normalizedSearch)" @click="toggleAllGroups">
          {{ normalizedSearch ? "匹配已展开" : allExpanded ? "收起全部" : "展开全部" }}
        </button>
      </div>
    </div>

    <section v-for="(group, index) in visibleGroups" :key="group.module" class="catalog-group">
      <button
        class="group-toggle"
        type="button"
        :aria-expanded="isGroupOpen(group.module)"
        :aria-controls="`capability-group-${index}`"
        :disabled="Boolean(normalizedSearch)"
        @click="toggleGroup(group.module)"
      >
        <span>
          <strong>{{ displayCapabilityModule(group.module) }}</strong>
          <small>{{ groupSelectedCount(group.items) }} / {{ group.items.length }} 项已选</small>
        </span>
        <span class="group-action">{{ isGroupOpen(group.module) ? "收起" : "展开" }}</span>
      </button>
      <div
        v-show="isGroupOpen(group.module)"
        :id="`capability-group-${index}`"
        class="catalog-items"
      >
        <label v-for="item in group.items" :key="item.key" class="catalog-item">
          <input
            type="checkbox"
            :checked="modelValue.includes(item.key)"
            :disabled="disabled"
            @change="toggle(item.key, ($event.target as HTMLInputElement).checked)"
          >
          <span class="capability-copy">
            <span class="capability-heading">
              <b>{{ item.name }}</b>
              <em :class="`risk-${item.risk_level.toLowerCase()}`">{{ displayCapabilityRiskLevel(item.risk_level) }}</em>
            </span>
            <code>{{ item.key }}</code>
            <small :title="item.description">{{ item.description }}</small>
          </span>
        </label>
      </div>
    </section>
    <p v-if="!groups.length" class="empty">权限能力目录暂无可展示条目。</p>
    <p v-else-if="!visibleGroups.length" class="empty">没有匹配的权限能力。</p>
  </div>
</template>

<style scoped>
.catalog-picker { display: grid; grid-auto-rows: max-content; align-content: start; gap: 12px; }
.catalog-toolbar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 16px;
  padding: 10px 12px;
  border: 1px solid var(--console-border);
  border-radius: 10px;
  background: #faf8f2;
}
.catalog-toolbar p { display: flex; align-items: baseline; gap: 4px; margin: 0; white-space: nowrap; }
.catalog-toolbar p strong { color: var(--console-text-primary); font-size: var(--text-caption); }
.catalog-toolbar p span { color: var(--console-text-muted); font-size: var(--text-caption); }
.catalog-tools { display: flex; justify-content: flex-end; gap: 8px; min-width: 0; }
.catalog-tools input {
  width: min(320px, 42vw);
  height: 34px;
  border: 1px solid var(--console-border);
  border-radius: 8px;
  padding: 0 10px;
  background: white;
  color: var(--console-text-primary);
}
.catalog-tools button {
  min-width: 76px;
  height: 34px;
  border: 1px solid var(--console-border);
  border-radius: 8px;
  background: white;
  color: var(--console-text-secondary);
  font-weight: var(--weight-semibold);
  white-space: nowrap;
}
.catalog-tools button:disabled { color: var(--console-text-muted); cursor: default; }
.catalog-tools input:focus-visible,.catalog-tools button:focus-visible,.group-toggle:focus-visible {
  outline: 2px solid var(--console-primary);
  outline-offset: 2px;
}
.catalog-group { overflow: hidden; border: 1px solid var(--console-border); border-radius: 10px; background: white; }
.group-toggle {
  display: flex;
  width: 100%;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  padding: 11px 12px;
  border: 0;
  background: #faf8f2;
  color: var(--console-text-primary);
  text-align: left;
}
.group-toggle:hover { background: var(--console-primary-soft); }
.group-toggle:disabled { background: #faf8f2; cursor: default; }
.group-toggle > span:first-child { display: flex; align-items: baseline; gap: 8px; min-width: 0; }
.group-toggle strong { font-size: var(--text-caption); }
.group-toggle small,.group-action { color: var(--console-text-muted); font-size: var(--text-caption); }
.group-action { flex: 0 0 auto; font-weight: var(--weight-semibold); }
.catalog-items {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(360px, 1fr));
  border-top: 1px solid var(--console-border);
  background: white;
}
.catalog-item { display: grid; grid-template-columns: auto minmax(0,1fr); align-items: start; gap: 10px; min-width: 0; padding: 10px 12px; border-right: 1px solid var(--console-border); border-bottom: 1px solid var(--console-border); background: white; }
.catalog-item:hover { background: #fffefa; }
.catalog-item input { margin-top: 3px; accent-color: var(--console-primary); }
.capability-copy { display: grid; gap: 3px; min-width: 0; }
.capability-heading { display: flex; align-items: center; justify-content: space-between; gap: 8px; min-width: 0; }
.catalog-item b { color: var(--console-text-primary); font-size: var(--text-caption); }
.catalog-item code { color: var(--console-text-muted); font-size: var(--text-caption); overflow-wrap: anywhere; }
.catalog-item small { overflow: hidden; color: var(--console-text-muted); font-size: var(--text-caption); text-overflow: ellipsis; white-space: nowrap; }
.catalog-item em { flex: 0 0 auto; padding: 3px 6px; border-radius: 999px; background: var(--console-neutral-soft); color: var(--console-neutral); font-size: var(--text-caption); font-style: normal; font-weight: var(--weight-semibold); }
.catalog-item em.risk-high,.catalog-item em.risk-critical { background: var(--console-danger-soft); color: var(--console-danger); }
.catalog-item em.risk-medium { background: var(--console-warning-soft); color: var(--console-warning); }
.empty { margin: 0; padding: 18px; color: var(--console-text-muted); text-align: center; }
@media (max-width: 720px) {
  .catalog-toolbar { align-items: stretch; flex-direction: column; }
  .catalog-tools input { width: 100%; }
  .catalog-tools { justify-content: stretch; }
  .catalog-tools input { flex: 1 1 auto; min-width: 0; }
  .catalog-items { grid-template-columns: 1fr; }
}
</style>
