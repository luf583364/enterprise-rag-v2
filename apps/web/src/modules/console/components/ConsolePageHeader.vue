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
  gap: 18px;
}
.titles {
  display: flex;
  align-items: baseline;
  gap: 8px;
  min-width: 0;
}
.crumb {
  color: var(--console-text-muted);
  font-size: 13px;
}
h1 {
  margin: 0;
  font-family: "Songti SC", "STSong", serif;
  font-size: 24px;
  font-weight: 760;
  line-height: 1.2;
  color: var(--console-text-primary);
}
.subtitle {
  max-width: 980px;
  margin: 8px 0 0;
  color: var(--console-text-secondary);
  font-size: 14px;
  line-height: 1.6;
}
.actions {
  display: flex;
  align-items: center;
  gap: 10px;
  flex-wrap: wrap;
  justify-content: flex-end;
}
</style>
