import { describe, expect, it } from "vitest";

import { formatAdminFileUploadTime, formatAdminKbCreatedTime } from "./adminFileFormat";
import type { AdminFile, AdminKb } from "@/types/admin";

function fileWithTimes(fields: Partial<AdminFile>): AdminFile {
  return {
    file_id: "f1",
    kb_id: "kb1",
    filename: "source.txt",
    content_type: "text/plain",
    status: "ready",
    enabled: true,
    error: null,
    chunk_count: 1,
    ...fields,
  };
}

describe("admin file formatting", () => {
  it("formats uploaded_at with seconds", () => {
    expect(
      formatAdminFileUploadTime(fileWithTimes({ uploaded_at: "2026-06-18T14:46:50" })),
    ).toBe("2026/06/18 14:46:50");
  });

  it("falls back to created_at then updated_at", () => {
    expect(
      formatAdminFileUploadTime(fileWithTimes({ created_at: "2026-06-18T14:46:41" })),
    ).toBe("2026/06/18 14:46:41");
    expect(
      formatAdminFileUploadTime(fileWithTimes({ updated_at: "2026-06-15T14:50:59" })),
    ).toBe("2026/06/15 14:50:59");
  });

  it("falls back only when no timestamp exists", () => {
    expect(formatAdminFileUploadTime(fileWithTimes({}))).toBe("-");
  });
});

describe("admin knowledge base formatting", () => {
  it("formats knowledge base created_at with seconds", () => {
    const kb: AdminKb = {
      kb_id: "kb1",
      name: "KB One",
      file_count: 3,
      created_at: "2026-07-06T14:54:43",
      updated_at: "2026-07-06T14:55:01",
    };

    expect(formatAdminKbCreatedTime(kb)).toBe("2026/07/06 14:54:43");
  });

  it("falls back only when no knowledge base timestamp exists", () => {
    expect(formatAdminKbCreatedTime({ kb_id: "kb1", name: "KB One", file_count: 0 })).toBe("-");
  });
});
