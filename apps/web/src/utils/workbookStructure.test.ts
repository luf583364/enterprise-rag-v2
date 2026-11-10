import { describe, expect, it } from "vitest";
import { inspectCsv, inspectWorkbook } from "./workbookStructure";
import { zipSync, strToU8 } from "fflate";

describe("local table range suggestions", () => {
  it("preserves quoted commas, record-based rows, zero and false", () => {
    const [sheet] = inspectCsv('\uFEFF订单号,备注,数量\r\nA,"一行,说明\n第二行",0\r\nB,false,20\r\n');
    expect(sheet).toEqual({ sheet: "CSV", headers: ["订单号", "备注", "数量"], warning: "", range: { header: 1, firstRow: 2, lastRow: 3, firstColumn: 1, lastColumn: 3 } });
  });
  it.each(["a,a\n1,2", "标题\na,b\n1,2", "a,b\n1,2\n\n3,4", "a,b\n1,2\n合计,2", "a;b\n1;2", "a,b"])("requires manual review for ambiguous data %s", text => {
    expect(inspectCsv(text)[0].range).toBeNull();
    expect(inspectCsv(text)[0].warning).not.toBe("");
  });
  it.each(['a,b\n"unclosed,1', 'a,b\n"x"oops,1', 'a,b\nx"y,1'])("rejects malformed CSV quoting", text => {
    expect(() => inspectCsv(text)).toThrow(/引号/);
  });
  it("rejects oversized selections", () => {
    expect(() => inspectCsv("a\n" + "x\n".repeat(10000))).toThrow(/范围/);
  });
  it("rejects unsupported formats before reading", async () => {
    await expect(inspectWorkbook({ name: "macro.xlsm", size: 12 } as File)).rejects.toThrow(/XLSX/);
    await expect(inspectWorkbook({ name: "big.xlsx", size: 8 * 1024 * 1024 + 1 } as File)).rejects.toThrow(/8 MiB/);
  });
  it("bounds decompression even when ZIP size metadata is untrusted", async () => {
    const bytes = zipSync({ "xl/workbook.xml": strToU8("x".repeat(17 * 1024 * 1024)) });
    // Forged local uncompressed size must not allow an unbounded expansion.
    new DataView(bytes.buffer).setUint32(22, 1, true);
    await expect(inspectWorkbook({ name: "bomb.xlsx", size: bytes.length, arrayBuffer: async () => bytes.buffer } as File)).rejects.toThrow(/预算|过大/);
  });
});
