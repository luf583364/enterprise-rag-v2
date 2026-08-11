import { describe, expect, it } from "vitest";

import {
  buildShowcaseAssetContents,
  formatSrtTimestamp,
  SHOWCASE_ASSET_PATHS,
} from "../../../../scripts/showcase/generate_showcase_assets";
import { SHOWCASE_SCENES, type ShowcaseScene } from "./scenes";
import { isExpectedConsoleNetworkError } from "./runtime-audit";
import {
  buildExplanationCard,
  buildRuntimeDiagnostics,
  findUnsafeShowcaseContent,
  safeScreenshotName,
} from "./support";

const REQUIRED_ROUTES = [
  "/login",
  "/change-password",
  "/",
  "/dialogue",
  "/knowledge",
  "/admin/overview",
  "/admin/traces",
  "/admin/bad-cases",
  "/admin/evaluations?view=retrieval",
  "/admin/evaluations?view=model",
  "/admin/datasources",
  "/admin/knowledge-bases",
  "/admin/dictionaries",
  "/admin/query-catalog",
  "/admin/users",
  "/admin/policies",
  "/admin/model-config",
  "/admin/exports",
  "/admin/profile",
] as const;

describe("FDE showcase scene contract", () => {
  it("covers every real navigation entry from the feature map", () => {
    const routes = new Set(SHOWCASE_SCENES.map((scene) => scene.route));

    for (const route of REQUIRED_ROUTES) {
      expect(routes.has(route), `missing showcase route: ${route}`).toBe(true);
    }
  });

  it("keeps scene order deterministic and every required field useful", () => {
    const orders = SHOWCASE_SCENES.map((scene) => scene.order);

    expect(orders).toEqual([...orders].sort((left, right) => left - right));
    expect(new Set(orders).size).toBe(orders.length);

    for (const scene of SHOWCASE_SCENES) {
      expect(["main", "appendix"]).toContain(scene.track);
      expect(scene.title.trim()).not.toBe("");
      expect(scene.explanation.trim()).not.toBe("");
      expect(scene.narration.trim()).not.toBe("");
      expect(scene.route).toMatch(/^\/(?!\/)/);
      expect(scene.expectedText.length).toBeGreaterThan(0);
      expect(scene.expectedText.every((text) => text.trim().length > 0)).toBe(true);
      expect(scene.minDwellMs).toBeGreaterThanOrEqual(5_000);
    }
  });

  it("budgets the main film for eight to twelve minutes", () => {
    const mainFilmMs = SHOWCASE_SCENES.filter((scene) => scene.track === "main").reduce(
      (total, scene) => total + scene.minDwellMs,
      0,
    );

    expect(mainFilmMs).toBeGreaterThanOrEqual(8 * 60_000);
    expect(mainFilmMs).toBeLessThanOrEqual(12 * 60_000);
  });

  it("labels non-live configuration pages as planned appendix boundaries", () => {
    for (const route of ["/admin/dictionaries", "/admin/model-config"] as const) {
      const scene = SHOWCASE_SCENES.find((candidate) => candidate.route === route);
      expect(scene?.track).toBe("appendix");
      expect(scene?.explanation).toContain("规划中能力");
    }
  });

  it("contains no credential values or local absolute paths", () => {
    expect(findUnsafeShowcaseContent(JSON.stringify(SHOWCASE_SCENES))).toEqual([]);
  });
});

describe("showcase support", () => {
  const exampleScene: ShowcaseScene = {
    order: 7,
    track: "main",
    title: "Trace / 诊断",
    explanation: "<strong>只读</strong>",
    narration: "定位链路问题。",
    route: "/admin/traces",
    expectedText: ["线上 Trace 诊断"],
    minDwellMs: 10_000,
  };

  it("creates traversal-safe deterministic screenshot names", () => {
    expect(safeScreenshotName(exampleScene, "结果 01")).toBe("007-main-admin-traces-01.png");
    expect(safeScreenshotName(exampleScene, "../../escape")).not.toMatch(/[\\/]/);
  });

  it("escapes explanation-card content", () => {
    const html = buildExplanationCard(exampleScene);

    expect(html).toContain("&lt;strong&gt;只读&lt;/strong&gt;");
    expect(html).not.toContain("<strong>只读</strong>");
  });

  it("summarizes runtime checks without starting anything", () => {
    const report = buildRuntimeDiagnostics([
      { name: "Web", status: "pass", detail: "页面可访问" },
      { name: "API", status: "warn", detail: "等待人工确认" },
      { name: "Data", status: "fail", detail: "演示数据缺失" },
    ]);

    expect(report.summary).toEqual({ pass: 1, warn: 1, fail: 1 });
    expect(report.ready).toBe(false);
    expect(report.checks).toHaveLength(3);
  });

  it("ignores only the anonymous identity probe expected by the auth contract", () => {
    const anonymousProbe = "Failed to load resource: the server responded with a status of 401";

    expect(isExpectedConsoleNetworkError("/api/auth/me", anonymousProbe)).toBe(true);
    expect(isExpectedConsoleNetworkError("/api/sessions", anonymousProbe)).toBe(false);
    expect(
      isExpectedConsoleNetworkError(
        "/api/auth/me",
        "Failed to load resource: the server responded with a status of 500",
      ),
    ).toBe(false);
  });
});

function srtTimestampToMs(timestamp: string): number {
  const match = /^(\d{2}):(\d{2}):(\d{2}),(\d{3})$/.exec(timestamp);
  if (!match) {
    throw new Error(`invalid SRT timestamp: ${timestamp}`);
  }
  const [, hours, minutes, seconds, milliseconds] = match;
  return (
    Number(hours) * 3_600_000 +
    Number(minutes) * 60_000 +
    Number(seconds) * 1_000 +
    Number(milliseconds)
  );
}

describe("generated showcase assets", () => {
  it("derives all four UTF-8 assets from the typed scene source", () => {
    const assets = buildShowcaseAssetContents();

    expect(Object.keys(assets).sort()).toEqual(Object.values(SHOWCASE_ASSET_PATHS).sort());
    for (const [path, content] of Object.entries(assets)) {
      expect(content, path).not.toContain("\u0000");
      expect(content.endsWith("\n"), path).toBe(true);
      expect(findUnsafeShowcaseContent(content), path).toEqual([]);
    }

    const manifest = JSON.parse(assets[SHOWCASE_ASSET_PATHS.manifest]);
    expect(manifest.schema).toBe("showcase-scene-manifest.v1");
    expect(manifest.generatedFrom).toBe("apps/web/e2e/showcase/scenes.ts");
    expect(manifest.scenes).toHaveLength(SHOWCASE_SCENES.length);
    expect(manifest.mainDurationMs).toBe(
      SHOWCASE_SCENES.filter((scene) => scene.track === "main").reduce(
        (total, scene) => total + scene.minDwellMs,
        0,
      ),
    );
  });

  it("emits strictly increasing, non-overlapping, readable main-film subtitles", () => {
    const assets = buildShowcaseAssetContents();
    const blocks = assets[SHOWCASE_ASSET_PATHS.subtitles].trim().split(/\n\n+/);
    let previousStart = -1;
    let previousEnd = -1;

    expect(blocks.length).toBeGreaterThan(
      SHOWCASE_SCENES.filter((scene) => scene.track === "main").length,
    );
    for (const [index, block] of blocks.entries()) {
      const [sequence, timeline, ...lines] = block.split("\n");
      const match = /^(\d{2}:\d{2}:\d{2},\d{3}) --> (\d{2}:\d{2}:\d{2},\d{3})$/.exec(timeline);
      expect(sequence).toBe(String(index + 1));
      expect(match).not.toBeNull();
      expect(lines.length).toBeGreaterThan(0);
      expect(lines.length).toBeLessThanOrEqual(2);
      expect(lines.every((line) => Array.from(line).length <= 24)).toBe(true);

      const start = srtTimestampToMs(match?.[1] ?? "");
      const end = srtTimestampToMs(match?.[2] ?? "");
      expect(start).toBeGreaterThan(previousStart);
      expect(start).toBeGreaterThan(previousEnd);
      expect(end).toBeGreaterThan(start);
      previousStart = start;
      previousEnd = end;
    }
  });

  it("keeps the narration and honest interview boundaries in generated docs", () => {
    const assets = buildShowcaseAssetContents();
    const narration = assets[SHOWCASE_ASSET_PATHS.narration];
    const onePager = assets[SHOWCASE_ASSET_PATHS.onePager];

    for (const scene of SHOWCASE_SCENES) {
      expect(narration).toContain(scene.title);
      expect(narration).toContain(scene.narration);
    }
    for (const requiredText of [
      "Query Routing",
      "Execution",
      "Evidence",
      "Analysis",
      "Delivery",
      "validation_snapshot",
      "xlsx-only active index",
      "规划中",
      "FFmpeg",
      "ffprobe",
      "面试追问",
    ]) {
      expect(onePager, requiredText).toContain(requiredText);
    }
  });

  it("formats SRT timestamps beyond one hour without truncation", () => {
    expect(formatSrtTimestamp(3_723_004)).toBe("01:02:03,004");
  });
});
