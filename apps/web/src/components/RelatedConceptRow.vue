<script setup lang="ts">
import { ref } from "vue";
import SourceCapsule from "@/components/SourceCapsule.vue";
withDefaults(defineProps<{ concepts?: { label: string; prompt: string }[]; limit?: number }>(), { concepts: () => [], limit: 2 });
const emit = defineEmits<{ select: [prompt: string] }>();
const expanded = ref(false);
</script>

<template>
  <div v-if="concepts.length" class="related-concepts" aria-label="相关概念">
    <span v-if="limit > 0">相关概念：</span>
    <SourceCapsule
      v-for="(concept, index) in expanded ? concepts : concepts.slice(0, limit)" :key="index"
      :label="concept.label" @activate="emit('select', concept.prompt)"
    />
    <SourceCapsule
      v-if="concepts.length > limit" :label="expanded ? '收起' : `+${concepts.length - limit}`"
      class="capsule-toggle" :class="{ 'is-expanded': expanded }"
      :description="expanded ? '收起相关概念' : '展开相关概念'" :aria-expanded="expanded" @activate="expanded = !expanded"
    />
  </div>
</template>

<style scoped>
.related-concepts { display: flex; align-items: center; flex-wrap: wrap; gap: 7px; min-width: 0; margin-top: 9px; color: var(--c-text-sub); font-size: var(--text-caption); }
</style>
