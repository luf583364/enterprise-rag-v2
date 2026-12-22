<template>
  <button type="submit" class="bi-query-button"><slot /></button>
</template>

<style scoped>
.bi-query-button {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  min-height: 40px;
  padding: var(--sp-2) var(--sp-4);
  border: var(--border-width) solid var(--c-brand);
  border-radius: var(--r-md);
  background: var(--c-brand);
  color: var(--c-on-brand);
  font: inherit;
  white-space: nowrap;
  cursor: pointer;
}
.bi-query-button:disabled { opacity: .55; cursor: default; }
.bi-query-button:focus-visible { outline: var(--focus-outline); outline-offset: 3px; }
</style>
