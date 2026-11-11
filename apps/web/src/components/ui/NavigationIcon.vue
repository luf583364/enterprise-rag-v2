<script setup lang="ts">
import type { Component } from "vue";
import {
  Activity, Bell, BookOpenText, CalendarClock, ChartColumn, Truck, Ship,
  DatabaseZap, House, FileDown, MessageCircleMore, Settings, UsersRound,
} from "@lucide/vue";
import type { PrimaryNavigationIcon } from "@/navigation/registry";

defineProps<{ icon: PrimaryNavigationIcon; active: boolean; playing: boolean }>();

const icons: Record<PrimaryNavigationIcon, Component> = {
  home: House,
  dialogue: MessageCircleMore,
  knowledge: BookOpenText,
  "sales-bi": ChartColumn,
  "logistics-bi": Truck,
  "foreign-trade": Ship,
  "data-services": DatabaseZap,
  operations: Activity,
  organization: UsersRound,
  platform: Settings,
  exports: FileDown,
  schedules: CalendarClock,
  notifications: Bell,
};
</script>

<template>
  <span class="navigation-icon" :class="[`navigation-icon--${icon}`, { 'is-active': active, 'is-playing': playing }]" aria-hidden="true">
    <component :is="icons[icon]" :size="18" />
  </span>
</template>

<style scoped>
.navigation-icon { display: inline-flex; flex: none; width: 18px; height: 18px; }
.navigation-icon :deep(svg) { display: block; overflow: visible; transform-origin: center; }
.navigation-icon--knowledge :deep(path:is(:nth-child(2), :nth-child(3), :nth-child(5), :nth-child(6))) { opacity: 0; transform-box: fill-box; transform-origin: left; }
.navigation-icon--knowledge.is-active :deep(path) { opacity: 1; }

/* These parts belong to the existing Lucide glyphs; only the book's text is added. */
@media (prefers-reduced-motion: no-preference) {
  .navigation-icon--knowledge.is-playing :deep(path:is(:nth-child(2), :nth-child(3), :nth-child(5), :nth-child(6))) { animation: icon-write 260ms ease-out backwards; }
  .navigation-icon--knowledge.is-playing :deep(path:nth-child(6)) { animation-delay: 40ms; }
  .navigation-icon--knowledge.is-playing :deep(path:nth-child(3)) { animation-delay: 100ms; }
  .navigation-icon--knowledge.is-playing :deep(path:nth-child(5)) { animation-delay: 180ms; }
  .navigation-icon--knowledge.is-playing :deep(path:nth-child(2)) { animation-delay: 240ms; }
  .navigation-icon--dialogue.is-playing :deep(path:not(:first-child)) { animation: icon-dot 420ms ease-out both; transform-box: fill-box; transform-origin: center; }
  .navigation-icon--dialogue.is-playing :deep(path:nth-child(3)) { animation-delay: 70ms; }
  .navigation-icon--dialogue.is-playing :deep(path:nth-child(4)) { animation-delay: 140ms; }
  .navigation-icon--sales-bi.is-playing :deep(path:not(:first-child)) { animation: icon-bar 420ms cubic-bezier(.16, 1, .3, 1) both; transform-box: fill-box; transform-origin: bottom; }
  .navigation-icon--sales-bi.is-playing :deep(path:nth-child(3)) { animation-delay: 60ms; }
  .navigation-icon--sales-bi.is-playing :deep(path:nth-child(2)) { animation-delay: 120ms; }
  .navigation-icon--home.is-playing :deep(path:first-child) { animation: icon-write 400ms ease-out; transform-box: fill-box; transform-origin: left; }
  .navigation-icon--logistics-bi.is-playing :deep(svg) { animation: icon-drive 500ms ease-out; }
  .navigation-icon--foreign-trade.is-playing :deep(svg) { animation: icon-sail 520ms ease-out; }
  .navigation-icon--data-services.is-playing :deep(path:nth-of-type(3)),
  .navigation-icon--operations.is-playing :deep(path) { animation: icon-trace 550ms ease-out; }
  .navigation-icon--organization.is-playing :deep(path:last-child) { animation: icon-person 450ms ease-out; }
  .navigation-icon--platform.is-playing :deep(svg) { animation: icon-gear 500ms cubic-bezier(.16, 1, .3, 1); }
  .navigation-icon--exports.is-playing :deep(path:nth-child(n+3)) { animation: icon-download 480ms ease-out; }
  .navigation-icon--schedules.is-playing :deep(path:first-child) { animation: icon-clock 500ms ease-out; transform-origin: 16px 16px; }
  .navigation-icon--notifications.is-playing :deep(svg) { animation: icon-bell 520ms ease-out; transform-origin: 50% 15%; }
}
@media (prefers-reduced-motion: reduce) {
  .navigation-icon, .navigation-icon :deep(*) { animation: none; transition: none; }
}

@keyframes icon-write { from { opacity: 0; transform: scaleX(0); } to { opacity: 1; transform: scaleX(1); } }
@keyframes icon-dot { 0% { opacity: .2; transform: scale(.3); } 65%, 100% { opacity: 1; transform: scale(1); } }
@keyframes icon-bar { from { transform: scaleY(.15); } to { transform: scaleY(1); } }
@keyframes icon-drive { 0% { transform: translateX(-2px); } 65% { transform: translateX(1px); } 100% { transform: translateX(0); } }
@keyframes icon-sail { 0%, 100% { transform: rotate(0); } 30% { transform: translateY(-1px) rotate(-4deg); } 65% { transform: rotate(3deg); } }
@keyframes icon-trace { from { stroke-dasharray: 64; stroke-dashoffset: 64; opacity: .35; } to { stroke-dasharray: 64; stroke-dashoffset: 0; opacity: 1; } }
@keyframes icon-person { from { opacity: .15; transform: translateX(-2px); } to { opacity: 1; transform: translateX(0); } }
@keyframes icon-gear { from { transform: rotate(-60deg); } to { transform: rotate(0); } }
@keyframes icon-download { 0% { opacity: .2; transform: translateY(-2px); } 75%, 100% { opacity: 1; transform: translateY(0); } }
@keyframes icon-clock { from { transform: rotate(-100deg); } to { transform: rotate(0); } }
@keyframes icon-bell { 0%, 100% { transform: rotate(0); } 25% { transform: rotate(12deg); } 55% { transform: rotate(-8deg); } 80% { transform: rotate(3deg); } }
</style>
