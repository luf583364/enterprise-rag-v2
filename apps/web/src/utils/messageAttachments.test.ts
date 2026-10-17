import { describe, expect, it } from "vitest";
import { attachmentRefsFromStructuredResult, structuredResultFromMessage } from "./messageStructuredResult";
import type { MessageStructuredResultDTO } from "@/types/sessions";

describe("message attachment references", () => {
  it("round-trips only references for transcript reload, without local preview URLs", () => {
    const refs = ["att-a", "att-b"];
    const result = structuredResultFromMessage({ attachmentRefs: refs });
    expect(result).toEqual({ version: "message-structured-result.v1", blocks: [{ kind: "attachments", payload: { attachment_refs: refs } }] });
    expect(attachmentRefsFromStructuredResult(result)).toEqual(refs);
    refs.push("att-c");
    expect(attachmentRefsFromStructuredResult(result)).toEqual(["att-a", "att-b"]);
    expect(structuredResultFromMessage({ attachmentRefs: [] })).toBeNull();
    expect(attachmentRefsFromStructuredResult(null)).toEqual([]);
  });
  it.each([["a", 1], [""], Array(33).fill("a"), ["a".repeat(129)]])("rejects malformed historical references %j", (...refs) => {
    const result = { version: "message-structured-result.v1", blocks: [{ kind: "attachments", payload: { attachment_refs: refs } }] } as MessageStructuredResultDTO;
    expect(attachmentRefsFromStructuredResult(result)).toEqual([]);
  });
});
