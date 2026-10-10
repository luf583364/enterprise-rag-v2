<script setup lang="ts">
import { ref, watchEffect } from "vue";
import { MODE_FRAMES, paintFrame, resolvePreset, type OrbSize, type OrbState } from "thinking-orbs/engine";
import { useColorTheme } from "@/composables/useColorTheme";

const props = withDefaults(defineProps<{
  state?: OrbState;
  size?: OrbSize;
  speed?: number;
  dark?: boolean;
  paused?: boolean;
}>(), { state: "working", size: 64, speed: 1, dark: false, paused: false });

const canvas = ref<HTMLCanvasElement | null>(null);
const { colorTheme } = useColorTheme();
let time = 0.6;

watchEffect((onCleanup) => {
  const element = canvas.value;
  if (!element) return;
  const { state, size, speed, dark, paused } = props;
  // Follow the application's palette, independently of the OS light/dark preference.
  void colorTheme.value;
  const context = element.getContext("2d");
  if (!context) return;
  const dpr = Math.min(2, window.devicePixelRatio || 1);
  element.width = Math.round(size * dpr);
  element.height = Math.round(size * dpr);
  const { mode, speed: baseSpeed, opts } = resolvePreset(state, size);
  const rgb = getComputedStyle(element).getPropertyValue("--c-brand-rgb").split(",").map(Number);
  const tint = rgb.length === 3 && rgb.every(Number.isFinite)
    ? { r: rgb[0], g: rgb[1], b: rgb[2] } : undefined;
  const motion = window.matchMedia("(prefers-reduced-motion: reduce)");
  let visible = true;
  let raf = 0;

  function draw() {
    context!.setTransform(dpr, 0, 0, dpr, 0, 0);
    context!.clearRect(0, 0, size, size);
    paintFrame(context!, MODE_FRAMES[mode](size, motion.matches ? 0.6 : time, opts), dark, tint);
  }
  function tick(now: number) {
    time = now / 1000 * baseSpeed * speed;
    draw();
    raf = requestAnimationFrame(tick);
  }
  function sync() {
    cancelAnimationFrame(raf);
    draw();
    if (!paused && !motion.matches && visible && document.visibilityState !== "hidden") {
      raf = requestAnimationFrame(tick);
    }
  }
  const observer = typeof IntersectionObserver !== "undefined"
    ? new IntersectionObserver(([entry]) => { visible = entry.isIntersecting; sync(); }) : null;
  observer?.observe(element);
  motion.addEventListener("change", sync);
  document.addEventListener("visibilitychange", sync);
  sync();
  onCleanup(() => {
    cancelAnimationFrame(raf);
    observer?.disconnect();
    motion.removeEventListener("change", sync);
    document.removeEventListener("visibilitychange", sync);
  });
});
</script>

<template>
  <canvas
    ref="canvas"
    class="thinking-orb"
    :data-orb-state="state"
    aria-hidden="true"
    :style="{ width: `${size}px`, height: `${size}px` }"
  />
</template>

<style scoped>
.thinking-orb { display: block; flex: none; }
</style>
