<script setup lang="ts">
import { computed } from "vue";
import {
  Bell,
  Book,
  Bug,
  Box,
  ChevronLeft,
  ChevronRight,
  CircleHelp,
  CircleUserRound,
  Database,
  FileText,
  FlaskConical,
  Gauge,
  Home,
  LayoutDashboard,
  Layers,
  List,
  PanelLeftClose,
  PanelLeftOpen,
  Rocket,
  Route,
  ScrollText,
  Search,
  Settings,
  Shield,
  TableProperties,
  Upload,
  UsersRound,
} from "@lucide/vue";

const props = withDefaults(defineProps<{ name: string; size?: number }>(), { size: 18 });

// Console-wide icon set — every console surface (rail, topbar, KPI cards,
// page headers) resolves through this one map so icon usage stays uniform.
const ICONS: Record<string, unknown> = {
  home: Home,
  route: Route,
  bug: Bug,
  layers: Layers,
  flask: FlaskConical,
  rocket: Rocket,
  database: Database,
  dictionary: TableProperties,
  book: Book,
  file: FileText,
  box: Box,
  list: List,
  gauge: Gauge,
  search: Search,
  shield: Shield,
  scroll: ScrollText,
  upload: Upload,
  settings: Settings,
  user: CircleUserRound,
  users: UsersRound,
  bell: Bell,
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
  <component :is="icon" :size="size" :stroke-width="1.8" />
</template>
