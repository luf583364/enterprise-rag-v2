import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { describe, expect, it } from "vitest";

const source = readFileSync(fileURLToPath(new URL("./OverviewPage.vue", import.meta.url)), "utf8");

describe("overview content presentation", () => {
  it("renders the existing anomaly projection in a labelled table without inventing row actions", () => {
    expect(source).toContain('class="anomaly-table" aria-label="异常请求记录"');
    expect(source).toContain('v-for="item in payload.anomalies.slice(0, 4)"');
    expect(source).toContain('{{ item.answer_preview || "未记录回答摘要" }}');
    expect(source).toContain('{{ item.refused ? "已拒答" : `${item.latency_ms} ms` }}');
    expect(source).toContain("{{ formatTime(item.ts) }}");
    expect(source).toContain('to="/admin/traces"');
    expect(source).not.toContain("示例请求");
  });

  it("retains loading, permission, failure, retry and empty states", () => {
    expect(source).toContain('v-if="pageState === \'loading\'"');
    expect(source).toContain('v-else-if="pageState === \'permission-denied\'"');
    expect(source).toContain('v-else-if="pageState === \'error\'"');
    expect(source).toContain('<ConsoleRefreshButton label="重试" @refresh="loadPage" />');
    expect(source).toContain("近期没有异常请求。");
    expect(source).toContain("暂无待复核 Bad Case。");
    expect(source).toContain("payload.value = await getOverview()");
  });

  it("keeps the real metric list, chart series and route color identities", () => {
    expect(source).toContain('v-for="m in payload.metrics"');
    expect(source).toContain('name: "请求数", type: "bar", data: points.map((item) => item.requests)');
    expect(source).toContain("data: points.map((item) => item.p95)");
    expect(source).toContain("data: points.map((item) => item.avg)");
    expect(source).toContain('doc: "#2f6d55"');
    expect(source).toContain('db: "#5f7e9a"');
    expect(source).toContain('hybrid: "#d59b2a"');
    expect(source).toContain('clarify: "#8b7ba8"');
  });

  it("keeps overflow inside the data table and adapts the metric strip to narrow content", () => {
    expect(source).toMatch(/\.anomaly-table-wrap\s*\{[^}]*overflow-x: auto/s);
    expect(source).toContain("container-type: inline-size");
    expect(source).toContain("@container (max-width: 620px)");
    expect(source).toContain("font-family: var(--font-display)");
    expect(source).toContain("color: var(--console-primary-ink)");
    expect(source).not.toContain("--console-sidebar-width");
  });
});
