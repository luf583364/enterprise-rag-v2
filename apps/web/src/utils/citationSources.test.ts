import { describe, expect, it } from "vitest";
import {
  citationWebUrl,
  groupCitationSources,
  safeCitationHttpsUrl,
  type SourceCitation,
} from "./citationSources";

describe("citation source presentation", () => {
  it("groups 19 references without losing or mutating their canonical objects", () => {
    const items: SourceCitation[] = Array.from({ length: 19 }, (_, i) => ({
      schema_version: "citation-item.v2", citation_id: `c${i}`, evidence_id: `e${i}`,
      source_type: "chunk", file_id: "file-a", file_name: "采购.xlsx", page: i + 1,
      source_span: `Sheet1!A${i + 1}:G${i + 1}`, preview_text: `记录 ${i + 1}`,
    }));
    const before = JSON.stringify(items);
    const groups = groupCitationSources(items);
    expect(groups).toHaveLength(1);
    expect(groups[0].items).toHaveLength(19);
    groups[0].items.forEach((item, i) => expect(item).toBe(items[i]));
    expect(JSON.stringify(items)).toBe(before);
  });
  it("keeps same-name different files and attachments separate", () => {
    const groups = groupCitationSources([
      { citation_id: "a", source_type: "chunk", file_id: "a", file_name: "同名.pdf" },
      { citation_id: "b", source_type: "chunk", file_id: "b", file_name: "同名.pdf" },
      { schema_version: "citation-item.v2", evidence_id: "e", citation_id: "c", source_type: "temporary_attachment", file_id: "a", file_name: "同名.pdf" },
    ] satisfies SourceCitation[]);
    expect(groups).toHaveLength(3);
  });
  it("does not merge unidentified sources or infer analytics lineage from their label", () => {
    expect(groupCitationSources([
      { citation_id: "a", source_type: "chunk" },
      { citation_id: "b", source_type: "chunk" },
    ])).toHaveLength(2);
  });

  it("groups public web citations by safe URL and rejects unsafe link schemes or credentials", () => {
    const items = [
      {
        citation_id: "web-a",
        source_type: "public_web",
        file_name: "Python 官方文档",
        source_span: "https://docs.python.org/3/",
        preview_text: "Python documentation.",
      },
      {
        citation_id: "web-b",
        source_type: "public_web",
        file_name: "另一个标题",
        source_span: "https://docs.python.org/3/",
      },
    ] satisfies SourceCitation[];

    expect(groupCitationSources(items)).toHaveLength(1);
    expect(citationWebUrl(items[0])).toBe("https://docs.python.org/3/");
    expect(safeCitationHttpsUrl("http://example.com")).toBeNull();
    expect(safeCitationHttpsUrl("https://user:secret@example.com")).toBeNull();
  });
});
