import { describe, expect, it } from "vitest";

import { UPLOAD_FILE_ACCEPT, validateUploadFile } from "./uploadFileValidation";

function file(name: string, size: number): File {
  return { name, size } as File;
}

describe("validateUploadFile", () => {
  it("opens CSV only for explicitly opted-in chat callers", () => {
    expect(validateUploadFile(file("data.csv", 12))).not.toBeNull();
    expect(validateUploadFile(file("data.csv", 12), { allowCsv: false })).not.toBeNull();
    expect(validateUploadFile(file("data.CSV", 12), { allowCsv: true })).toBeNull();
    expect(validateUploadFile(file("data.csv", 0), { allowCsv: true })).toBe("文件内容为空");
    expect(validateUploadFile(file("data.csv", 50 * 1024 * 1024 + 1), { allowCsv: true })).toBe("文件不能超过 50 MB");
    expect(UPLOAD_FILE_ACCEPT).not.toContain(".csv");
  });
  it.each(["png", "jpg", "jpeg", "pdf", "docx", "xlsx", "txt", "md"])(
    "accepts .%s files",
    (suffix) => {
      expect(validateUploadFile(file(`manual.${suffix}`, 1))).toBeNull();
    },
  );

  it("accepts mixed-case suffixes and exactly 50 MiB", () => {
    expect(validateUploadFile(file("manual.PdF", 1))).toBeNull();
    expect(validateUploadFile(file("manual.pdf", 50 * 1024 * 1024))).toBeNull();
  });

  it("rejects unsupported suffixes before empty or oversized files", () => {
    expect(validateUploadFile(file("manual", 1))).toBe("仅支持 PNG、JPG、PDF、DOCX、XLSX、TXT、MD");
    expect(validateUploadFile(file("manual.pdf.exe", 0))).toBe(
      "仅支持 PNG、JPG、PDF、DOCX、XLSX、TXT、MD",
    );
  });

  it("rejects empty and oversized supported files", () => {
    expect(validateUploadFile(file("empty.txt", 0))).toBe("文件内容为空");
    expect(validateUploadFile(file("large.pdf", 50 * 1024 * 1024 + 1))).toBe(
      "文件不能超过 50 MB",
    );
  });

  it("exposes the eight supported suffixes for file inputs", () => {
    expect(UPLOAD_FILE_ACCEPT.split(",")).toEqual([
      ".png",
      ".jpg",
      ".jpeg",
      ".pdf",
      ".docx",
      ".xlsx",
      ".txt",
      ".md",
    ]);
  });
});
