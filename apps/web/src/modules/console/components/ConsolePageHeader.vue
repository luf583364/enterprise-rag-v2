<script setup lang="ts">
defineProps<{ crumb?: string; title: string; subtitle?: string }>();
</script>

<template>
  <header class="page-header">
    <div class="row">
      <div class="titles">
        <span v-if="crumb" class="crumb">{{ crumb }} /</span>
        <h1>{{ title }}</h1>
      </div>
      <div class="actions"><slot name="actions" /></div>
    </div>
    <p v-if="subtitle" class="subtitle">{{ subtitle }}</p>
  </header>
</template>

<style scoped>
.page-header {
  margin-bottom: var(--console-section-gap);
}
.row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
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
.subtitle {
  margin: 6px 0 0;
  color: var(--console-text-secondary);
  font-size: 13px;
}
.actions {
  display: flex;
  align-items: center;
  gap: 10px;
}
</style>
