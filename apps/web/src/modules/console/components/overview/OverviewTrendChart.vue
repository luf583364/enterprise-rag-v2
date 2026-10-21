<script setup lang="ts">
import { computed, ref } from "vue";

import type { DashboardTrendPoint } from "./dashboardModel";

const props = defineProps<{ points: DashboardTrendPoint[] }>();

const width = 960;
const height = 332;
const left = 54;
const right = 20;
const plotWidth = width - left - right;
const activeIndex = ref<number | null>(null);

function scaleX(index: number): number {
  return props.points.length <= 1 ? left : left + (plotWidth * index) / (props.points.length - 1);
}

function pathFor(values: number[], top: number, bottom: number): string {
  if (!values.length) return "";
  const min = Math.min(...values);
  const max = Math.max(...values);
  const range = Math.max(1, max - min);
  return values
    .map((value, index) => {
      const x = scaleX(index);
      const y = bottom - ((value - min) / range) * (bottom - top);
      return `${index === 0 ? "M" : "L"}${x.toFixed(1)},${y.toFixed(1)}`;
    })
    .join(" ");
}

function yFor(value: number, values: number[], top: number, bottom: number): number {
  const min = Math.min(...values);
  const max = Math.max(...values);
  return bottom - ((value - min) / Math.max(1, max - min)) * (bottom - top);
}

const requestValues = computed(() => props.points.map((point) => point.requests));
const averageValues = computed(() => props.points.map((point) => point.averageLatencyMs));
const p95Values = computed(() => props.points.map((point) => point.p95LatencyMs));
const requestPath = computed(() => pathFor(requestValues.value, 34, 126));
const averagePath = computed(() => pathFor(averageValues.value, 190, 276));
const p95Path = computed(() => pathFor(p95Values.value, 190, 276));
const activePoint = computed(() =>
  activeIndex.value === null ? null : props.points[activeIndex.value],
);
const tooltipLeft = computed(() => {
  if (activeIndex.value === null) return "50%";
  return `${(scaleX(activeIndex.value) / width) * 100}%`;
});
</script>

<template>
  <div class="trend-chart">
    <div class="chart-key" aria-hidden="true">
      <span><i class="key-line key-line--green" />请求量</span>
      <span><i class="key-line key-line--dark" />P95 延迟</span>
      <span><i class="key-line key-line--muted" />平均延迟</span>
    </div>

    <div class="chart-canvas">
      <svg
        class="chart-svg"
        :viewBox="`0 0 ${width} ${height}`"
        role="img"
        aria-labelledby="overview-trend-title overview-trend-desc"
      >
        <title id="overview-trend-title">七日请求量与延迟趋势</title>
        <desc id="overview-trend-desc">
          上图显示每日请求量，下图显示平均延迟和 P95 延迟，共用日期轴。
        </desc>

        <g class="grid-lines" aria-hidden="true">
          <line
            v-for="y in [34, 80, 126, 190, 233, 276]"
            :key="y"
            :x1="left"
            :x2="width - right"
            :y1="y"
            :y2="y"
          />
          <line
            v-for="(_, index) in points"
            :key="index"
            :x1="scaleX(index)"
            :x2="scaleX(index)"
            y1="28"
            y2="282"
          />
        </g>

        <text class="axis-title" x="0" y="22">请求量 / 次</text>
        <text class="axis-title" x="0" y="178">延迟 / ms</text>

        <path class="series series--requests" :d="requestPath" />
        <path class="series series--p95" :d="p95Path" />
        <path class="series series--average" :d="averagePath" />

        <g
          v-for="(point, index) in points"
          :key="point.date"
          class="focus-column"
          tabindex="0"
          role="button"
          :aria-label="`${point.date}：请求 ${point.requests} 次，平均延迟 ${point.averageLatencyMs} 毫秒，P95 延迟 ${point.p95LatencyMs} 毫秒`"
          @mouseenter="activeIndex = index"
          @mouseleave="activeIndex = null"
          @focus="activeIndex = index"
          @blur="activeIndex = null"
        >
          <rect :x="scaleX(index) - 34" y="22" width="68" height="268" fill="transparent" />
          <line
            v-if="activeIndex === index"
            class="focus-line"
            :x1="scaleX(index)"
            :x2="scaleX(index)"
            y1="28"
            y2="282"
          />
          <circle
            class="point point--requests"
            :cx="scaleX(index)"
            :cy="yFor(point.requests, requestValues, 34, 126)"
            r="4"
          />
          <circle
            class="point point--p95"
            :cx="scaleX(index)"
            :cy="yFor(point.p95LatencyMs, p95Values, 190, 276)"
            r="3.5"
          />
          <circle
            class="point point--average"
            :cx="scaleX(index)"
            :cy="yFor(point.averageLatencyMs, averageValues, 190, 276)"
            r="3.5"
          />
          <text class="date-label" :x="scaleX(index)" y="316" text-anchor="middle">
            {{ point.date }}
          </text>
        </g>
      </svg>

      <div v-if="activePoint" class="chart-tooltip" :style="{ left: tooltipLeft }" role="status">
        <strong>{{ activePoint.date }}</strong>
        <span>请求量 {{ activePoint.requests.toLocaleString() }} 次</span>
        <span>平均 {{ activePoint.averageLatencyMs.toLocaleString() }} ms</span>
        <span>P95 {{ activePoint.p95LatencyMs.toLocaleString() }} ms</span>
      </div>
    </div>

    <details class="data-details">
      <summary>查看精确数据与指标定义</summary>
      <p>请求量按请求接收时间计数；平均延迟和 P95 延迟只统计完成处理的请求。</p>
      <div class="table-wrap">
        <table>
          <thead>
            <tr>
              <th>日期</th>
              <th>请求量</th>
              <th>平均延迟</th>
              <th>P95 延迟</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="point in points" :key="point.date">
              <td>{{ point.date }}</td>
              <td>{{ point.requests }}</td>
              <td>{{ point.averageLatencyMs }} ms</td>
              <td>{{ point.p95LatencyMs }} ms</td>
            </tr>
          </tbody>
        </table>
      </div>
    </details>
  </div>
</template>

<style scoped>
.trend-chart {
  min-width: 0;
}
.chart-key {
  display: flex;
  flex-wrap: wrap;
  justify-content: flex-end;
  gap: 10px 18px;
  margin: -25px 0 8px;
  color: var(--console-text-secondary);
  font-size: var(--text-caption);
}
.chart-key span {
  display: inline-flex;
  align-items: center;
  gap: 6px;
}
.key-line {
  width: 18px;
  height: 2px;
  background: #2f6d55;
}
.key-line--dark {
  background: #343c38;
}
.key-line--muted {
  background: #9a9e98;
  border-top: 1px dashed #fff;
}
.chart-canvas {
  position: relative;
  min-width: 0;
}
.chart-svg {
  display: block;
  width: 100%;
  height: auto;
  min-height: 250px;
  overflow: visible;
}
.grid-lines line {
  stroke: #ece7dc;
  stroke-width: 1;
}
.grid-lines line:nth-child(n + 7) {
  stroke-dasharray: 2 7;
  opacity: 0.7;
}
.axis-title,
.date-label {
  fill: var(--console-text-muted);
  font-size: var(--text-caption);
  font-family: var(--font-sans);
}
.series {
  fill: none;
  stroke-linecap: round;
  stroke-linejoin: round;
  vector-effect: non-scaling-stroke;
}
.series--requests {
  stroke: #2f6d55;
  stroke-width: 2.4;
}
.series--p95 {
  stroke: #343c38;
  stroke-width: 2;
}
.series--average {
  stroke: #9a9e98;
  stroke-width: 1.8;
  stroke-dasharray: 5 5;
}
.point {
  vector-effect: non-scaling-stroke;
  stroke-width: 2;
}
.point--requests {
  fill: #fffefa;
  stroke: #2f6d55;
}
.point--p95 {
  fill: #343c38;
  stroke: #fffefa;
}
.point--average {
  fill: #fffefa;
  stroke: #9a9e98;
}
.focus-column {
  outline: none;
  cursor: crosshair;
}
.focus-column:focus .point--requests {
  stroke-width: 4;
}
.focus-line {
  stroke: #6f6a60;
  stroke-dasharray: 3 4;
  opacity: 0.6;
}
.chart-tooltip {
  position: absolute;
  top: 22%;
  display: grid;
  gap: 3px;
  min-width: 154px;
  padding: 10px 12px;
  transform: translateX(-50%);
  border: 1px solid var(--console-border-strong);
  border-radius: 7px;
  background: rgba(255, 254, 250, 0.98);
  box-shadow: 0 12px 28px rgba(31, 31, 26, 0.12);
  color: var(--console-text-secondary);
  font-size: var(--text-caption);
  pointer-events: none;
  z-index: 2;
}
.chart-tooltip strong {
  color: var(--console-text-primary);
}
.data-details {
  margin-top: 4px;
  border-top: 1px solid var(--console-border);
  padding-top: 10px;
  color: var(--console-text-secondary);
  font-size: var(--text-caption);
}
.data-details summary {
  width: fit-content;
  cursor: pointer;
  color: var(--console-primary-ink);
  font-weight: var(--weight-semibold);
}
.data-details p {
  margin: 10px 0;
}
.table-wrap {
  overflow-x: auto;
}
table {
  width: 100%;
  border-collapse: collapse;
  min-width: 520px;
}
th,
td {
  padding: 7px 10px;
  border-bottom: 1px solid var(--console-border);
  text-align: left;
}
th {
  color: var(--console-text-primary);
  font-weight: var(--weight-semibold);
}
@media (max-width: 900px) {
  .chart-key {
    justify-content: flex-start;
    margin: 0 0 8px;
  }
  .chart-svg {
    min-width: 680px;
  }
  .chart-canvas {
    overflow-x: auto;
    padding-bottom: 4px;
  }
}
</style>
