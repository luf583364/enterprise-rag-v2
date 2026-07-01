<script setup lang="ts">
defineProps<{ crumb?: string; title: string }>();
</script>

<template>
  <header class="page-header">
    <div class="titles">
      <span v-if="crumb" class="crumb">{{ crumb }} /</span>
      <h1>{{ title }}</h1>
    </div>
    <div class="actions"><slot name="actions" /></div>
  </header>
</template>

<style scoped>
.page-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  margin-bottom: var(--console-section-gap);
}
.titles {
  display: flex;
  align-items: baseline;
  gap: 8px;
  min-width: 0;
}
.crumb {
  color: var(--console-text-muted);
  font-size: 15px;
}
h1 {
  margin: 0;
  font-size: 18px;
  font-weight: 600;
  color: var(--console-text-primary);
}
.actions {
  display: flex;
  align-items: center;
  gap: 10px;
}
</style>
