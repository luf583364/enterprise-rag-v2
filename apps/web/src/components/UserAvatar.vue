<script setup lang="ts">
import { computed } from "vue";
import type { IdentityUser } from "@/types/identity";

const props = withDefaults(defineProps<{
  user?: Pick<IdentityUser, "display_name" | "username"> | null;
  size?: number;
}>(), { size: 26, user: null });

const initial = computed(() => {
  for (const value of [props.user?.display_name, props.user?.username]) {
    const name = value?.trim();
    if (!name || name.includes("@")) continue;
    const first = Array.from(name)[0];
    if (first && /^\p{L}$/u.test(first)) return Array.from(first.toUpperCase())[0];
  }
  return "用";
});
</script>

<template>
  <span class="user-avatar" aria-hidden="true" :style="{ width: `${size}px`, height: `${size}px` }">{{ initial }}</span>
</template>

<style scoped>
.user-avatar {
  display: inline-flex;
  flex: none;
  align-items: center;
  justify-content: center;
  overflow: hidden;
  border-radius: 50%;
  background: #547ccf;
  color: #ffffff;
  font-family: var(--font-sans);
  font-size: var(--text-label);
  font-weight: var(--weight-semibold);
  line-height: 1;
  user-select: none;
}
</style>
