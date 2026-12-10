<script setup lang="ts">
import { onBeforeUnmount, ref, useId, watch } from "vue";

const props = defineProps<{ source: string }>();
const image = ref("");
const failed = ref(false);
const dimensions = ref({ width: 0, height: 0 });
const id = `diagram-${useId().replace(/[^a-zA-Z0-9_-]/g, "")}`;
let revision = 0;

watch(() => props.source, async source => {
  const current = ++revision;
  image.value = "";
  failed.value = false;
  try {
    // Model-supplied configuration, callbacks and resource directives never control the renderer.
    if (source.length > 12000 || !/^(?:flowchart|graph|sequenceDiagram)\b/.test(source.trim())
      || /%%\{|@\{|^\s*---|^\s*(?:click|links?|linkStyle|style|classDef)\b|<|https?:|data:|javascript:|\burl\s*\(/im.test(source)) throw new Error("unsupported_diagram");
    const { default: mermaid } = await import("mermaid");
    if (current !== revision) return;
    mermaid.initialize({ startOnLoad: false, securityLevel: "strict", suppressErrorRendering: true,
      maxTextSize: 12000, maxEdges: 80, theme: "neutral", fontFamily: "system-ui, sans-serif",
      htmlLabels: false, flowchart: { htmlLabels: false },
      secure: ["securityLevel", "startOnLoad", "maxTextSize", "maxEdges", "htmlLabels", "flowchart"] });
    const { svg } = await mermaid.render(id, source);
    // Measure the renderer's sanitized SVG after layout; its early bounds can omit node transforms.
    if (current === revision) {
      const element = new DOMParser().parseFromString(svg, "image/svg+xml").querySelector("svg")!;
      const measurement = document.createElement("div");
      measurement.inert = true;
      measurement.style.cssText = "position:absolute;visibility:hidden;pointer-events:none;left:0;top:0";
      measurement.attachShadow({ mode: "closed" }).append(element);
      document.body.append(measurement);
      try {
        await new Promise(requestAnimationFrame);
        if (current !== revision) return;
        const bounds = element.getBBox();
        dimensions.value = { width: Math.ceil(bounds.width + 16), height: Math.ceil(bounds.height + 16) };
        element.setAttribute("viewBox", `${bounds.x - 8} ${bounds.y - 8} ${dimensions.value.width} ${dimensions.value.height}`);
        element.setAttribute("width", String(dimensions.value.width));
        element.setAttribute("height", String(dimensions.value.height));
        element.style.maxWidth = "none";
        // The answer displays an inert SVG image, with no HTML, scripts or live links.
        image.value = `data:image/svg+xml;charset=utf-8,${encodeURIComponent(new XMLSerializer().serializeToString(element))}`;
      } finally { measurement.remove(); }
    }
  } catch {
    if (current === revision) failed.value = true;
  }
}, { immediate: true });
onBeforeUnmount(() => { revision += 1; });
</script>

<template>
  <figure class="safe-diagram">
    <div v-if="image" class="safe-diagram__viewport" tabindex="0" role="region" aria-label="图示，可横向滚动查看完整内容">
      <img :src="image" :width="dimensions.width" :height="dimensions.height" :style="{ '--diagram-width': `${dimensions.width}px` }" alt="图示，完整文字描述见下方图示源码" />
    </div>
    <p v-else role="status">{{ failed ? '图示暂无法排版，已保留原文。' : '正在排版图示…' }}</p>
    <details :open="!image">
      <summary>查看图示源码</summary>
      <pre><code>{{ source }}</code></pre>
    </details>
  </figure>
</template>

<style scoped>
.safe-diagram { min-width: 0; max-width: 100%; margin: 4px 0; }
.safe-diagram__viewport { max-width: 100%; overflow-x: auto; padding: 12px 0; }
.safe-diagram img { display: block; width: auto; height: auto; max-width: max(100%, min(var(--diagram-width), 36rem)); max-height: min(70vh, 45rem); }
.safe-diagram p, .safe-diagram summary { color: var(--c-text-sub); font-size: var(--text-caption); }
.safe-diagram p { margin: 0 0 8px; }
.safe-diagram summary { cursor: pointer; width: fit-content; }
.safe-diagram pre { max-width: 100%; overflow: auto; padding: 12px; background: var(--c-surface-2); border-radius: var(--r-md); font: var(--text-label)/1.6 var(--font-mono); }
.safe-diagram__viewport:focus-visible, .safe-diagram summary:focus-visible { outline: var(--focus-outline); outline-offset: 2px; }
</style>
