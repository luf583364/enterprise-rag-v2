import { h } from "vue";
import { renderToString } from "vue/server-renderer";
import { describe, expect, it } from "vitest";

import CitationBadges from "./CitationBadges.vue";
import type { CitationItem } from "@/types/events";

function citation(page: number, overrides: Partial<CitationItem> = {}): CitationItem {
  return {
    citation_id: `c${page}`,
    source_type: "chunk",
    file_name: "2503282024年全球碳纤维复合材料市场报告.pdf",
    page,
    ...overrides,
  };
}

describe("CitationBadges", () => {
  it("delays citation visibility until the streamed answer settles", async () => {
    const source = await import("./CitationBadges.vue?raw");
    expect(source.default).toContain("animation: citation-reveal 150ms ease-out 110ms both");
    expect(source.default).toContain("@media (prefers-reduced-motion: reduce)");
  });

  it("provides pointer and keyboard preview events without changing the click action", async () => {
    const source = await import("./CitationBadges.vue?raw");

    expect(source.default).toContain("previewSource: [citation: CitationItem | null]");
    expect(source.default).toContain("@mouseenter=\"emit('previewSource', group.first)\"");
    expect(source.default).toContain("@focus=\"emit('previewSource', group.first)\"");
    expect(source.default).toContain("@mouseleave=\"emit('previewSource', null)\"");
    expect(source.default).toContain("@blur=\"emit('previewSource', null)\"");
  });

  it("caps a single source's page list instead of listing every page", async () => {
    const citations = Array.from({ length: 26 }, (_, index) => citation(index + 1));

    const html = await renderToString(h(CitationBadges, { citations }));
    const visiblePages = html.match(/<small[^>]*>([^<]*)<\/small>/)?.[1];

    expect(html).toContain("26 条引用");
    // Only the first 4 pages are rendered inline, followed by a count suffix —
    // not all 26 "p.N" labels concatenated into one unbounded pill. The full
    // list still lives in the title attribute for hover, so scope this
    // assertion to the visible <small> text rather than the whole markup.
    expect(visiblePages).toBe("p.1 / p.2 / p.3 / p.4 等26页");
    expect(visiblePages).not.toContain("p.5");
    // The hover tooltip keeps the complete, uncapped list.
    expect(html).toContain('title="2503282024年全球碳纤维复合材料市场报告.pdf · p.1 / p.2');
    expect(html).toContain('p.26"');
  });

  it("leaves short page lists untouched", async () => {
    const citations = [citation(3), citation(7)];

    const html = await renderToString(h(CitationBadges, { citations }));

    expect(html).toContain("p.3 / p.7");
    expect(html).not.toContain("等");
  });

  it("groups distinct sources into separate badges", async () => {
    const citations = [
      citation(1),
      citation(2),
      citation(1, { citation_id: "d1", file_name: "另一份文档.pdf" }),
    ];

    const html = await renderToString(h(CitationBadges, { citations }));

    expect(html).toContain("2503282024年全球碳纤维复合材料市场报告.pdf");
    expect(html).toContain("另一份文档.pdf");
  });

  it("renders public web title, summary and a safe explicit link", async () => {
    const html = await renderToString(
      h(CitationBadges, {
        citations: [
          citation(1, {
            source_type: "public_web",
            file_name: "Python 官方文档",
            source_span: "https://docs.python.org/3/",
            preview_text: "Python documentation.",
          }),
        ],
      }),
    );

    expect(html).toContain("Python 官方文档");
    expect(html).toContain("Python documentation.");
    expect(html).toContain('href="https://docs.python.org/3/"');
    expect(html).toContain('target="_blank"');
    expect(html).toContain('rel="noopener noreferrer"');
    expect(html).toContain("打开网页");

    const unsafe = await renderToString(
      h(CitationBadges, {
        citations: [
          citation(2, {
            source_type: "public_web",
            file_name: "不安全来源",
            source_span: "javascript:alert(1)",
            preview_text: "仅展示文本。",
          }),
        ],
      }),
    );
    expect(unsafe).toContain("不安全来源");
    expect(unsafe).not.toContain("href=");
    expect(unsafe).not.toContain("打开网页");
  });
});
