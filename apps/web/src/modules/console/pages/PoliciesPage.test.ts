import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { describe, expect, it } from "vitest";

const source = readFileSync(fileURLToPath(new URL("./PoliciesPage.vue", import.meta.url)), "utf8");

describe("PoliciesPage", () => {
  it("renders restricted and masked fields as wrapping field lists", () => {
    expect(source).toContain('class="field-list" aria-label="受限字段"');
    expect(source).toContain('class="field-list" aria-label="脱敏字段"');
    expect(source).toContain('v-for="field in row.restrictedFields"');
    expect(source).toContain('v-for="field in row.maskedFields"');
    expect(source).not.toContain('row.maskedFields.join("、")');
  });

  it("keeps the policy matrix readable without fixed-width text markers", () => {
    expect(source).toContain(".matrix-table { table-layout: fixed; min-width: 760px; }");
    expect(source).toContain(".field-list {");
    expect(source).toContain("flex-wrap: wrap;");
    expect(source).toContain("overflow-wrap: anywhere;");
    expect(source).not.toMatch(/\.mark\s*\{[^}]*width:\s*22px/s);
  });

  it("centers field rules beneath their column headers", () => {
    expect(source).toContain(".matrix-table .field-cell { text-align: center; }");
    expect(source).toContain("align-items: center; justify-content: center;");
    expect(source).toMatch(/\.field-list\s*\{[^}]*justify-content:\s*center;/s);
  });

  it("uses distinct typography for masking fields, states, and query identifiers", () => {
    expect(source).toContain('class="mask-policy-table"');
    expect(source).toContain('class="mask-field-name"');
    expect(source).toContain('class="mask-state">结果脱敏');
    expect(source).toContain('class="mask-query-name"');
    expect(source).toContain("font-family: var(--font-mono);");
    expect(source).toContain("overflow-wrap: anywhere;");
  });

  it("keeps masking policy values on one line when space permits", () => {
    expect(source).toContain(".mask-policy-table .mask-state-column { width: 22%; }");
    expect(source).toContain(".mask-policy-table .mask-query-column { width: 42%; }");
    expect(source).toContain("text-overflow: ellipsis;");
    expect(source).toContain("white-space: nowrap;");
    expect(source).toContain(':title="item.field"');
    expect(source).toContain(':title="item.queryId"');
  });
});
