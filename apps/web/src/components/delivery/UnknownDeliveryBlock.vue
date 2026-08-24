<script setup lang="ts">
defineProps<{ block: unknown }>();
</script>

<template>
  <section class="unknown-block" role="status">
    <strong>暂不支持的内容区块</strong>
    <p>当前内容形式暂不支持展示，其余已支持内容仍可继续阅读。</p>
  </section>
</template>

<style scoped>
.unknown-block {
  border: 1px dashed var(--c-warning);
  border-radius: var(--r-lg);
  background: var(--c-warning-soft);
  padding: 14px 16px;
}

.unknown-block p {
  margin: 5px 0 0;
  color: var(--c-text-sub);
}

</style>
