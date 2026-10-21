<script setup lang="ts">
defineProps<{ crumb?: string; title: string; subtitle?: string }>();
</script>

<template>
  <header class="page-header">
    <div class="row">
      <div class="titles">
        <span v-if="crumb" class="crumb">{{ crumb }}</span>
        <h1>{{ title }}</h1>
        <p v-if="subtitle" class="subtitle">{{ subtitle }}</p>
      </div>
      <div class="actions"><slot name="actions" /></div>
    </div>
  </header>
</template>

<style scoped>
.page-header {
  margin-bottom: var(--console-section-gap);
}
.row {
  display: flex;
  align-items: flex-end;
  justify-content: space-between;
  gap: 18px;
}
.titles {
  display: grid;
  flex: 1 1 320px;
  gap: 8px;
  min-width: 0;
}
.crumb {
  color: var(--console-text-muted);
  font-size: var(--text-label);
}
h1 {
  margin: 0;
  font-family: var(--font-sans);
  font-size: var(--text-title);
  font-weight: var(--weight-semibold);
  line-height: 1.2;
  color: var(--console-text-primary);
}
.subtitle {
  max-width: 980px;
  margin: 0;
  color: var(--console-text-secondary);
  font-size: var(--text-body);
  line-height: 1.6;
}
.actions {
  display: flex;
  flex: 0 0 auto;
  max-width: 100%;
  align-items: center;
  gap: 10px;
  flex-wrap: wrap;
  justify-content: flex-end;
}

@media (max-width: 620px) {
  .row { align-items: stretch; flex-direction: column; gap: 16px; }
  .titles { flex: none; }
  .actions { justify-content: flex-start; }
}
</style>
