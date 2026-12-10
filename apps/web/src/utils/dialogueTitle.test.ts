import { describe, expect, it } from "vitest";
import { dialogueTitle } from "./dialogueTitle";

describe("provisional dialogue titles", () => {
  it.each([
    ["DMSO路线是什么？请根据资料说明，并提供引用。", "DMSO 路线说明"],
    ["请问，什么是库存周转率？", "库存周转率说明"],
    ["介绍一下东华能源", "东华能源介绍"],
    ["请总结季度经营情况", "季度经营情况总结"],
    ["对比今年与去年的运费", "对比今年与去年的运费"],
    ["总结附件，另外核对运费", "总结附件，另外核对运费"],
  ])("labels the first question %s", (question, label) => {
    expect(dialogueTitle("", undefined, question)).toBe(label);
  });
  it("prefers a saved title or a filename-aware display label", () => {
    expect(dialogueTitle("人工归档", "合同总结", "总结这个附件")).toBe("人工归档");
    expect(dialogueTitle("", "合同总结", "总结这个附件")).toBe("合同总结");
    expect(dialogueTitle("", "回流管线是什么")).toBe("回流管线说明");
    expect(dialogueTitle("")).toBe("新对话");
  });
});
