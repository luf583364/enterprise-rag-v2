<script setup lang="ts">
import type { CatalogReadIssue } from "@shared/dataServiceHub";
defineProps<{ issues: CatalogReadIssue[] }>();
const names = { queries: "业务查询目录", knowledge: "知识库目录", foreign_trade: "外贸快照", entity_registry: "实体与关联目录", unknown: "目录来源" };
const reasons: Record<CatalogReadIssue["reason_code"], string> = {
  CATALOG_DISABLED: "该能力尚未启用。启用前需完成对应配置与验收。",
  CATALOG_READ_FORBIDDEN: "当前账号无权读取此目录。请联系权限管理员核对授权。",
  CATALOG_NOT_WIRED: "功能已启用，但后端服务尚未接线。需要检查运行配置。",
  CATALOG_NOT_PREPARED: "尚未准备可读取的离线资料。请先生成并发布快照。",
  CATALOG_AUDIT_UNAVAILABLE: "访问审计暂不可用，系统已停止交付此来源。",
  CATALOG_DEPENDENCY_UNAVAILABLE: "来源读取失败。请结合请求编号检查后端服务。",
  CATALOG_VERSION_CHANGED: "读取过程中发布版本发生变化，请重新读取目录。",
  CATALOG_METADATA_UNKNOWN: "来源缺少必要元数据，需要补齐后再验证。",
  CATALOG_LIMIT_EXCEEDED: "目录超过本次读取范围，需要缩小范围后重试。",
};
</script>

<template>
  <section v-if="issues.length" class="hub-panel catalog-issues" aria-label="目录待处理项">
    <h2>目录待处理项</h2>
    <ul><li v-for="(issue, index) in issues" :key="`${issue.authority}-${index}`">
      <strong>{{ names[issue.authority] }}</strong><span>{{ reasons[issue.reason_code] }}</span>
    </li></ul>
  </section>
</template>

<style scoped>
.catalog-issues { padding: 16px; margin-bottom: var(--console-section-gap); }
h2 { margin: 0 0 12px; font-size: var(--text-chat); }
ul { list-style: none; margin: 0; padding: 0; }
li { display: grid; grid-template-columns: 140px minmax(0, 1fr); gap: 12px; padding: 10px 0; font-size: var(--text-label); line-height: 1.7; }
li + li { border-top: var(--border-width) solid var(--console-border); }
strong { font-weight: var(--weight-medium); }
span { color: var(--console-text-secondary); }
@media (max-width: 700px) { li { grid-template-columns: 1fr; gap: 4px; } }
</style>
