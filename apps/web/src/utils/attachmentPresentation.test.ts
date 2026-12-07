import { describe, expect, it } from "vitest";
import { attachmentFormat } from "./attachmentPresentation";

describe("file card identity", () => {
  it.each([
    ["手册.DOCX", "", "word", "DOCX"], ["表.XLSX", "application/octet-stream", "sheet", "XLSX"],
    ["表.csv", "text/plain", "csv", "CSV"], ["说明.markdown", "text/plain", "markdown", "MD"],
    ["日志.LOG", "text/plain", "log", "LOG"], ["无扩展名", "application/pdf", "pdf", "PDF"],
    ["数据.dat", "", "other", "DAT"], ["README", "", "other", "FILE"],
    ["图.jpg", "image/jpeg", "image", "JPG"], ["旧数据.doc", "application/pdf", "pdf", "PDF"],
    ["资料.7z", "", "archive", "7Z"], ["汇报.ppt", "", "slides", "PPT"],
    ["测试.constructor", "", "other", "CONSTRUCTOR"],
  ])("%s uses the source format", (name, mime, kind, badge) => {
    expect(attachmentFormat(name, mime)).toMatchObject({ kind, badge });
  });
  it("honors the server's normalized source family", () => {
    expect(attachmentFormat("sheet.xlsx", "image/png", "document").kind).toBe("other");
    expect(attachmentFormat("capture", "image/png", "image").label).toBe("PNG 图片");
  });
});
