import { h } from "vue";
import { renderToString } from "vue/server-renderer";
import { describe, expect, it } from "vitest";
import CitationBadges from "./CitationBadges.vue";
import SourceCapsule from "./SourceCapsule.vue";
import RelatedConceptRow from "./RelatedConceptRow.vue";
import type { CitationItem } from "@/types/events";

function citation(page: number, overrides: Partial<CitationItem> = {}): CitationItem {
  return { citation_id: `c${page}`, source_type: "chunk", file_name: "员工考勤管理办法（2025年修订正式版）.pdf", page, ...overrides };
}

describe("compact answer sources", () => {
  it.each([0, 1, 2])("folds sources to the available limit %s without changing the originals", async limit => {
    const citations = [citation(1), citation(2, { file_name: "图片.png" }), citation(3, { file_name: "合同.docx" })];
    const html = await renderToString(h(CitationBadges, { citations, limit }));
    expect(html).toContain(`+${3 - limit}`);
    expect(html).not.toContain("合同.docx");
    if (limit === 0) expect(html).not.toContain("员工考勤管理办法");
    expect(citations).toHaveLength(3);
  });
  it("renders no empty source or concept region", async () => {
    expect(await renderToString(h(CitationBadges, { citations: [] }))).not.toContain("citation-badges");
    expect(await renderToString(h(RelatedConceptRow))).not.toContain("related-concepts");
  });

  it("keeps the original filename and all page identities without rendering excerpts", async () => {
    const citations = Array.from({ length: 26 }, (_, i) => citation(i + 1, { preview_text: "完整证据保留于引用详情" }));
    const before = JSON.stringify(citations);
    const html = await renderToString(h(CitationBadges, { citations }));
    expect(html.match(/class="source-capsule"/g)).toHaveLength(1);
    expect(html).toContain('data-source-kind="pdf"');
    expect(html).toContain(citations[0].file_name);
    expect(html).toContain("26 条引用");
    expect(html).toContain("25、26 页");
    expect(html).not.toContain("完整证据保留于引用详情");
    expect(JSON.stringify(citations)).toBe(before);
  });

  it("shows two sources and a +N control by default", async () => {
    const citations = [citation(1), citation(2, { file_name: "考勤6.png" }), citation(3, { file_name: "附件.docx" }), citation(4, { file_name: "明细.xlsx" })];
    const html = await renderToString(h(CitationBadges, { citations }));
    expect(html).toContain("考勤6.png");
    expect(html).toContain("+2");
    expect(html).toContain('aria-expanded="false"');
    expect(html).not.toContain("附件.docx");
    expect(html).not.toContain("明细.xlsx");
    expect(html).toContain('data-source-kind="image"');
  });

  it("links only actual safe web citations, with the real hostname", async () => {
    const html = await renderToString(h(CitationBadges, { citations: [citation(1, {
      source_type: "public_web", file_name: "Python 官方文档", source_span: "https://docs.python.org/3/", preview_text: "摘要不再占用胶囊空间",
    })] }));
    expect(html).toContain('href="https://docs.python.org/3/"');
    expect(html).toContain('rel="noopener noreferrer"');
    expect(html).toContain('target="_blank"');
    expect(html).toContain("docs.python.org");
    expect(html).not.toContain("摘要不再占用胶囊空间");
    for (const source_span of ["javascript:alert(1)", "http://example.com", "https://user:secret@example.com", null]) {
      const unsafe = await renderToString(h(CitationBadges, { citations: [citation(2, { source_type: "public_web", source_span })] }));
      expect(unsafe).not.toContain("href=");
      expect(unsafe).toContain('aria-disabled="true"');
    }
  });

  it("never turns business storage metadata into filenames or tooltip content", async () => {
    const html = await renderToString(h(CitationBadges, { citations: [citation(1, {
      source_type: "db_row", file_name: "private.schema.table", table_id: "private.schema.table",
      source_span: "SELECT secret FROM private.schema.table", preview_text: "credential=private-secret",
    })], dataAsOf: "2026-10-14", periodLabel: "2025年", metricLabels: ["销售总额"] }));
    expect(html).toContain('data-source-kind="data"');
    expect(html).toContain('data-source-kind="metric"');
    expect(html).toContain("业务数据");
    expect(html).toContain("销售总额");
    expect(html).toContain("2025年");
    expect(html).toContain("2026-10-14");
    for (const hidden of ["private.schema.table", "SELECT", "private-secret", "db_row"]) expect(html).not.toContain(hidden);
    expect(await renderToString(h(CitationBadges, { citations: [], metricLabels: ["不能伪造依据"] }))).not.toContain("不能伪造依据");
  });

  it("keeps concepts as optional next-question buttons, separate from citations", async () => {
    const html = await renderToString(h(RelatedConceptRow, { concepts: [{ label: "惯性", prompt: "解释惯性" }] }));
    expect(html).toContain("相关概念");
    expect(html).toContain("惯性");
    expect(html).not.toContain("citation");
    expect(html).not.toContain("<svg");
  });

  it("also validates direct capsule URLs and escapes untrusted labels", async () => {
    const html = await renderToString(h(SourceCapsule, { label: "<img src=x onerror=alert(1)>", href: "javascript:alert(1)", kind: "web" }));
    expect(html).not.toContain("href=");
    expect(html).not.toContain("<img");
    expect(html).toContain("&lt;img");
  });
});
