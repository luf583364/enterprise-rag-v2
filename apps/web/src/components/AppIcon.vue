<script setup lang="ts">
import { computed } from "vue";

const props = withDefaults(defineProps<{ name: string; size?: number }>(), { size: 16 });

const PATHS: Record<string, string> = {
  activity: "M22 12h-4l-3 8-6-16-3 8H2",
  book: "M4 5a2 2 0 0 1 2-2h13v16H6a2 2 0 0 0-2 2V5zM19 3v16",
  check: "M20 6 9 17l-5-5",
  chevronDown: "M6 9l6 6 6-6",
  chevronLeft: "M15 18 9 12l6-6",
  chevronRight: "M9 18l6-6-6-6",
  database: "M12 3c4.5 0 8 1.3 8 3s-3.5 3-8 3-8-1.3-8-3 3.5-3 8-3zM4 6v12c0 1.7 3.5 3 8 3s8-1.3 8-3V6",
  download: "M12 3v12M8 11l4 4 4-4M5 19h14",
  eye: "M2 12s4-7 10-7 10 7 10 7-4 7-10 7S2 12 2 12zM12 15a3 3 0 1 0 0-6 3 3 0 0 0 0 6z",
  file: "M6 2h8l5 5v15H6zM14 2v5h5",
  folder: "M3 6h6l2 2h10v10a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V6z",
  home: "M3 11l9-8 9 8M5 10v10h5v-6h4v6h5V10",
  info: "M12 17v-6M12 7h.01M21 12a9 9 0 1 1-18 0 9 9 0 0 1 18 0z",
  logout: "M10 17l5-5-5-5M15 12H3M21 3v18h-6",
  message: "M21 15a4 4 0 0 1-4 4H8l-5 3V7a4 4 0 0 1 4-4h10a4 4 0 0 1 4 4v8z",
  messageCircle: "M21 11.5a8.5 8.5 0 0 1-12.6 7.4L3 21l2.1-5.4A8.5 8.5 0 1 1 21 11.5z",
  paperclip: "M21 8 10.5 18.5a5 5 0 0 1-7-7L14 1a3.5 3.5 0 0 1 5 5L8.5 16.5a2 2 0 0 1-3-3L16 3",
  plus: "M12 5v14M5 12h14",
  refresh: "M21 12a9 9 0 0 1-15.5 6.2M3 12A9 9 0 0 1 18.5 5.8M18 3v4h-4M6 21v-4h4",
  search: "M11 19a8 8 0 1 0 0-16 8 8 0 0 0 0 16zM21 21l-4.3-4.3",
  send: "M22 2 11 13M22 2l-7 20-4-9-9-4 20-7z",
  settings: "M12 15.5a3.5 3.5 0 1 0 0-7 3.5 3.5 0 0 0 0 7zM19.4 15a1.7 1.7 0 0 0 .3 1.9l.1.1-2 3.5-.2-.1a1.7 1.7 0 0 0-1.9.1 8 8 0 0 1-1.7 1l-.4.2a1.7 1.7 0 0 0-1.1 1.6V23h-4v-.2a1.7 1.7 0 0 0-1.1-1.6l-.4-.2a8 8 0 0 1-1.7-1 1.7 1.7 0 0 0-1.9-.1l-.2.1-2-3.5.1-.1A1.7 1.7 0 0 0 4.6 15a8 8 0 0 1 0-2 1.7 1.7 0 0 0-.3-1.9l-.1-.1 2-3.5.2.1a1.7 1.7 0 0 0 1.9-.1 8 8 0 0 1 1.7-1l.4-.2A1.7 1.7 0 0 0 11.5 5V5h4v.2a1.7 1.7 0 0 0 1.1 1.6l.4.2a8 8 0 0 1 1.7 1 1.7 1.7 0 0 0 1.9.1l.2-.1 2 3.5-.1.1a1.7 1.7 0 0 0-.3 1.9 8 8 0 0 1 0 2z",
  trash: "M3 6h18M8 6V4h8v2M6 6l1 15h10l1-15",
  upload: "M12 15V4M8 8l4-4 4 4M4 17v2a1 1 0 0 0 1 1h14a1 1 0 0 0 1-1v-2",
  user: "M20 21a8 8 0 0 0-16 0M12 11a4 4 0 1 0 0-8 4 4 0 0 0 0 8z",
  x: "M18 6 6 18M6 6l12 12",
};

const d = computed(() => PATHS[props.name] ?? PATHS.file);
</script>

<template>
  <svg
    :width="size"
    :height="size"
    viewBox="0 0 24 24"
    fill="none"
    stroke="currentColor"
    stroke-width="1.8"
    stroke-linecap="round"
    stroke-linejoin="round"
    aria-hidden="true"
  >
    <path :d="d" />
  </svg>
</template>
