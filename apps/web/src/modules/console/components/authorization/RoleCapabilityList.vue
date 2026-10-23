<script setup lang="ts">
import { computed, ref } from "vue";
import { ArrowRight, Search } from "@lucide/vue";
import AppSelect from "@/components/ui/AppSelect.vue";
import { displayCapabilityModule } from "./capabilityDisplay";
import type { CapabilityDefinition } from "@/types/authorization";

const props = defineProps<{ capabilities: readonly CapabilityDefinition[] }>();
const search = ref("");
const moduleFilter = ref("");
const expanded = ref(false);
const moduleOptions = computed(() => [
  { value: "", label: "全部模块" },
  ...[...new Set(props.capabilities.map(item => item.module).filter(Boolean))]
    .map(value => ({ value, label: displayCapabilityModule(value) })),
]);
const filtered = computed(() => {
  const keyword = search.value.trim().toLocaleLowerCase();
  return props.capabilities.filter(item =>
    (!moduleFilter.value || item.module === moduleFilter.value) &&
    (!keyword || [item.name, item.description, item.key].some(value => value?.toLocaleLowerCase().includes(keyword))),
  );
});
const displayed = computed(() => expanded.value ? filtered.value : filtered.value.slice(0, 6));
const filtering = computed(() => Boolean(search.value.trim() || moduleFilter.value));
</script>

<template>
  <section class="role-capabilities" aria-label="已配置的权限能力">
    <div v-if="capabilities.length" class="capability-toolbar">
      <label class="capability-search">
        <Search :size="17" aria-hidden="true" />
        <input v-model="search" type="search" aria-label="搜索权限名称或说明" placeholder="搜索权限名称或说明">
      </label>
      <AppSelect v-model="moduleFilter" :options="moduleOptions" aria-label="筛选权限模块" />
      <span v-if="filtering" class="match-count" role="status">匹配 {{ filtered.length }} 项 / 共 {{ capabilities.length }} 项</span>
    </div>
    <p v-if="!capabilities.length" class="capability-empty" role="status">该角色尚未配置权限能力。</p>
    <p v-else-if="!filtered.length" class="capability-empty" role="status">没有匹配的权限能力，请调整搜索或模块筛选。</p>
    <template v-else>
      <div class="capability-scroll" tabindex="0" role="region" aria-label="角色权限清单" :class="{ 'is-expanded': expanded }">
        <table>
          <colgroup><col class="name-column"><col class="module-column"><col></colgroup>
          <thead><tr><th scope="col">权限能力</th><th scope="col">所属模块</th><th scope="col">能力说明</th></tr></thead>
          <tbody>
            <tr v-for="item in displayed" :key="item.key">
              <td><strong :title="`${item.name || '未提供能力名称'} · ${item.key}`">{{ item.name || item.key }}</strong></td>
              <td><span :title="item.module ? displayCapabilityModule(item.module) : '未提供模块'">{{ item.module ? displayCapabilityModule(item.module) : "未提供模块" }}</span></td>
              <td><details v-if="item.description" class="capability-description"><summary :title="item.description">{{ item.description }}</summary><p>{{ item.description }}</p></details><span v-else class="missing">未提供能力说明</span></td>
            </tr>
          </tbody>
        </table>
      </div>
      <footer v-if="filtered.length > 6">
        <span>已显示 {{ displayed.length }} 项{{ filtering ? "匹配权限" : "已配置权限" }}</span>
        <button type="button" :aria-expanded="expanded" @click="expanded = !expanded">
          {{ expanded ? "收起" : `查看全部 ${filtered.length} 项` }}<ArrowRight v-if="!expanded" :size="16" aria-hidden="true" />
        </button>
      </footer>
    </template>
  </section>
</template>

<style scoped>
.role-capabilities { display: grid; gap: 16px; min-width: 0; }
.capability-toolbar { display: flex; align-items: center; flex-wrap: wrap; gap: 12px; }
.capability-search { display: flex; align-items: center; gap: 10px; width: 340px; max-width: 100%; min-height: var(--console-control-height); padding: 0 12px; border: 1px solid var(--console-border); border-radius: 8px; background: var(--c-surface); color: var(--console-text-secondary); }
.capability-search:focus-within { outline: var(--focus-outline); outline-offset: 2px; }
.capability-search input { width: 100%; min-width: 0; padding: 8px 0; border: 0; outline: none; background: transparent; color: var(--console-text-primary); font: inherit; }
.capability-toolbar :deep(.app-select) { width: 190px; }
.match-count { color: var(--console-text-muted); font-size: var(--text-label); }
.capability-scroll { min-width: 0; overflow: auto; border: 1px solid var(--console-border); border-radius: 8px; }
.capability-scroll.is-expanded { max-height: 560px; scrollbar-gutter: stable; }
table { width: 100%; min-width: 620px; table-layout: fixed; border-collapse: collapse; font-size: var(--text-body); }
.name-column { width: 27%; }.module-column { width: 21%; }
th { height: 40px; padding: 8px 18px; background: var(--console-neutral-soft); color: var(--console-text-primary); text-align: left; font-weight: var(--weight-semibold); }
.is-expanded th { position: sticky; top: 0; z-index: 1; }
td { height: 54px; padding: 12px 18px; border-top: 1px solid var(--console-border); vertical-align: middle; color: var(--console-text-secondary); }
td strong, td > span { display: block; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
td strong { color: var(--console-text-primary); font-weight: var(--weight-semibold); }
tbody tr:hover { background: var(--console-surface-subtle); }
.capability-description { min-width: 0; }
.capability-description summary { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; cursor: pointer; }
.capability-description p { margin: 10px 0 0; overflow-wrap: anywhere; white-space: pre-wrap; }
.missing { color: var(--console-text-muted); }
footer { display: flex; justify-content: space-between; align-items: center; gap: 12px; font-size: var(--text-label); color: var(--console-text-muted); }
footer button { display: inline-flex; align-items: center; gap: 8px; padding: 4px 0 4px 12px; border: 0; background: transparent; color: var(--console-primary-ink); font: inherit; font-weight: var(--weight-semibold); cursor: pointer; }
.capability-empty { margin: 0; padding: 32px 16px; text-align: center; color: var(--console-text-muted); }
button:focus-visible, summary:focus-visible, .capability-scroll:focus-visible { outline: var(--focus-outline); outline-offset: 2px; }
</style>
