<script setup lang="ts">
import { computed } from "vue";
import {
  Bell,
  CalendarClock,
  MessageSquareText,
  BadgeCheck,
  Book,
  BookOpenText,
  Bug,
  Box,
  ChevronLeft,
  ChevronRight,
  CircleHelp,
  CircleUserRound,
  Database,
  FileDown,
  FileText,
  FlaskConical,
  Gauge,
  Home,
  LayoutDashboard,
  Layers,
  LibraryBig,
  List,
  ListTree,
  PanelLeftClose,
  PanelLeftOpen,
  Puzzle,
  Rocket,
  Route,
  ScanSearch,
  ScrollText,
  Search,
  Server,
  Settings,
  Shield,
  ShieldCheck,
  SlidersHorizontal,
  TableProperties,
  Upload,
  UsersRound,
} from "@lucide/vue";

const props = withDefaults(defineProps<{ name: string; size?: number; playing?: boolean }>(), { size: 18, playing: false });

// Console-wide icon set — every console surface (rail, topbar, KPI cards,
// page headers) resolves through this one map so icon usage stays uniform.
const ICONS: Record<string, unknown> = {
  home: Home,
  route: Route,
  bug: Bug,
  feedback: MessageSquareText,
  layers: Layers,
  puzzle: Puzzle,
  flask: FlaskConical,
  rocket: Rocket,
  database: Database,
  server: Server,
  dictionary: TableProperties,
  "book-open-text": BookOpenText,
  book: Book,
  library: LibraryBig,
  file: FileText,
  box: Box,
  list: List,
  "list-tree": ListTree,
  gauge: Gauge,
  search: Search,
  shield: Shield,
  "badge-check": BadgeCheck,
  "scan-search": ScanSearch,
  "shield-check": ShieldCheck,
  scroll: ScrollText,
  upload: Upload,
  "file-down": FileDown,
  settings: Settings,
  "sliders-horizontal": SlidersHorizontal,
  user: CircleUserRound,
  users: UsersRound,
  bell: Bell,
  "calendar-clock": CalendarClock,
  help: CircleHelp,
  brand: LayoutDashboard,
  "panel-close": PanelLeftClose,
  "panel-open": PanelLeftOpen,
  "chevron-left": ChevronLeft,
  "chevron-right": ChevronRight,
};

const icon = computed(() => ICONS[props.name] ?? List);
</script>

<template>
  <component :is="icon" :size="size" :stroke-width="1.8" :class="[`console-icon--${name}`, { 'is-playing': playing }]" />
</template>

<style scoped>
@media (prefers-reduced-motion: no-preference) {
  .console-icon--gauge.is-playing :deep(path:first-child) { animation: console-needle 420ms ease-out; transform-origin: 12px 14px; }
  .console-icon--route.is-playing :deep(path),
  .console-icon--feedback.is-playing :deep(path),
  .console-icon--file-down.is-playing :deep(path),
  .console-icon--calendar-clock.is-playing :deep(path),
  .console-icon--dictionary.is-playing :deep(path),
  .console-icon--list-tree.is-playing :deep(path),
  .console-icon--scan-search.is-playing :deep(path),
  .console-icon--badge-check.is-playing :deep(path:last-child),
  .console-icon--shield-check.is-playing :deep(path:last-child) { animation: console-draw 440ms ease-out; }
  .console-icon--bug.is-playing,
  .console-icon--bell.is-playing { animation: console-resolve 450ms ease-out; transform-origin: center; }
  .console-icon--library.is-playing :deep(path:last-child) { animation: console-book 440ms ease-out; transform-box: fill-box; transform-origin: bottom; }
  .console-icon--puzzle.is-playing { animation: console-fit 440ms ease-out; transform-origin: center; }
  .console-icon--user.is-playing :deep(circle:first-of-type) { animation: console-appear 400ms ease-out; transform-box: fill-box; transform-origin: center; }
  .console-icon--server.is-playing :deep(line) { animation: console-indicator 420ms ease-out; }
  .console-icon--server.is-playing :deep(line:last-child) { animation-delay: 80ms; }
  .console-icon--sliders-horizontal.is-playing :deep(path:is(:nth-child(3), :nth-child(4), :nth-child(8))) { animation: console-adjust 440ms ease-out; }
}
@media (prefers-reduced-motion: reduce) {
  .is-playing, .is-playing :deep(*) { animation: none; transition: none; }
}

@keyframes console-needle { from { transform: rotate(-70deg); } to { transform: rotate(0); } }
@keyframes console-draw { from { stroke-dasharray: 80; stroke-dashoffset: 80; opacity: .2; } to { stroke-dasharray: 80; stroke-dashoffset: 0; opacity: 1; } }
@keyframes console-resolve { 0%, 100% { transform: rotate(0); } 35% { transform: rotate(-7deg); } 70% { transform: rotate(4deg); } }
@keyframes console-book { from { transform: rotate(12deg); } to { transform: rotate(0); } }
@keyframes console-fit { from { transform: translate(-2px, 1px) rotate(-10deg); } to { transform: translate(0, 0) rotate(0); } }
@keyframes console-appear { from { transform: scale(.6); opacity: .2; } to { transform: scale(1); opacity: 1; } }
@keyframes console-indicator { 0%, 40% { opacity: .15; } 100% { opacity: 1; } }
@keyframes console-adjust { 0%, 100% { transform: translateX(0); } 45% { transform: translateX(3px); } }
</style>
