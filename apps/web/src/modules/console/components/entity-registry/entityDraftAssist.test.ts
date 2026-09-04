import { describe, expect, it } from "vitest";

import {
  buildQuickEntityDraft,
  mergeEntityAliases,
  newEntityId,
  normalizeEntityNames,
} from "./entityDraftAssist";

describe("entity draft assistance", () => {
  it("normalizes an Excel column without changing business text", () => {
    expect(normalizeEntityNames(" T03\nT30S\nT03\n\n聚丙烯\t忽略的第二列")).toEqual([
      "T03",
      "T30S",
      "聚丙烯",
    ]);
  });

  it("automatically includes the canonical name and removes duplicate aliases", () => {
    expect(mergeEntityAliases("T03", ["t03", "T-03", "T-03"])).toEqual([
      { value: "T03" },
      { value: "T-03" },
    ]);
  });

  it("builds a disabled draft that cannot silently enter the runtime", () => {
    expect(buildQuickEntityDraft(" T03 ", " product_grade ", "entity-fixed")).toEqual({
      entity_id: "entity-fixed",
      canonical_name: "T03",
      entity_type: "product_grade",
      aliases: [{ value: "T03" }],
      source_bindings: [],
      enabled: false,
    });
  });

  it("generates a bounded opaque entity id", () => {
    expect(newEntityId(() => "123e4567-e89b-12d3-a456-426614174000")).toBe(
      "entity-123e4567-e89b-12d3-a456-426614174000",
    );
  });
});
