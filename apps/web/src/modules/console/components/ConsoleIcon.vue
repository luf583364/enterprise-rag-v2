<script setup lang="ts">
import { computed } from "vue";

const props = withDefaults(defineProps<{ name: string; size?: number }>(), { size: 18 });

// Outline icon paths (stroke). Keeps the console dependency-free; swap for an
// icon lib later if desired without touching call sites.
const PATHS: Record<string, string> = {
  home: "M3 11l9-8 9 8M5 10v10h14V10",
  route: "M6 3v12a3 3 0 0 0 3 3h6M6 6h.01M18 21a2 2 0 1 0 0-4 2 2 0 0 0 0 4z",
  bug: "M8 8V6a4 4 0 0 1 8 0v2M6 10h12v4a6 6 0 0 1-12 0v-4zM3 13h3M18 13h3M4 8l3 2M20 8l-3 2",
  layers: "M12 3l9 5-9 5-9-5 9-5zM3 13l9 5 9-5",
  flask: "M9 3h6M10 3v6l-5 9a2 2 0 0 0 2 3h10a2 2 0 0 0 2-3l-5-9V3",
  rocket: "M12 3c3 1 6 4 6 9l-3 3-3 1-1-3 3-3M9 15l-3 3M6 12l-3 3v3h3l3-3",
  database: "M12 3c4.5 0 8 1.3 8 3s-3.5 3-8 3-8-1.3-8-3 3.5-3 8-3zM4 6v12c0 1.7 3.5 3 8 3s8-1.3 8-3V6",
  book: "M4 5a2 2 0 0 1 2-2h13v16H6a2 2 0 0 0-2 2V5zM19 3v16",
  file: "M6 2h8l5 5v15H6zM14 2v5h5",
  box: "M3 8l9-5 9 5v8l-9 5-9-5V8zM3 8l9 5 9-5M12 13v8",
  list: "M8 6h13M8 12h13M8 18h13M3 6h.01M3 12h.01M3 18h.01",
  gauge: "M12 13l4-4M7 20a9 9 0 1 1 10 0H7z",
  search: "M11 19a8 8 0 1 0 0-16 8 8 0 0 0 0 16zM21 21l-4.3-4.3",
  shield: "M12 3l8 3v6c0 5-3.5 8-8 9-4.5-1-8-4-8-9V6l8-3z",
  scroll: "M6 3h12v14a3 3 0 0 1-3 3H6a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2zM18 3a2 2 0 0 1 2 2v2h-4",
  upload: "M12 15V4M8 8l4-4 4 4M4 17v2a1 1 0 0 0 1 1h14a1 1 0 0 0 1-1v-2",
  settings:
    "M12 15a3 3 0 1 0 0-6 3 3 0 0 0 0 6zM19 12a7 7 0 0 0-.1-1l2-1.5-2-3.5-2.3 1a7 7 0 0 0-1.7-1L14.5 3h-5l-.4 2.5a7 7 0 0 0-1.7 1l-2.3-1-2 3.5 2 1.5a7 7 0 0 0 0 2l-2 1.5 2 3.5 2.3-1a7 7 0 0 0 1.7 1l.4 2.5h5l.4-2.5a7 7 0 0 0 1.7-1l2.3 1 2-3.5-2-1.5c.06-.33.1-.66.1-1z",
};

const d = computed(() => PATHS[props.name] ?? PATHS.list);
</script>

<template>
  <svg
    :width="size"
    :height="size"
    viewBox="0 0 24 24"
    fill="none"
    stroke="currentColor"
    stroke-width="1.7"
    stroke-linecap="round"
    stroke-linejoin="round"
    aria-hidden="true"
  >
    <path :d="d" />
  </svg>
</template>
