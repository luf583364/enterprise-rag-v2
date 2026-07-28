<script setup lang="ts">
import { computed } from "vue";

const props = defineProps<{ block: unknown }>();
const kind = computed(() => {
  if (!props.block || typeof props.block !== "object") return "unknown";
  const value = (props.block as { kind?: unknown }).kind;
  return typeof value === "string" ? value : "unknown";
});
</script>

<template>
  <section class="unknown-block" role="status">
    <strong>暂不支持的内容区块</strong>
    <p>
      类型 <code>{{ kind }}</code> 尚未注册。其余已支持内容仍可继续阅读。
    </p>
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

code {
  font-family: var(--font-mono);
}
</style>
