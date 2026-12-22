import { describe, expect, it } from "vitest";

import {
  ingestionDisplayStage,
  ingestionDisplayStatus,
  ingestionProgressValue,
  ingestionStageLabel,
  ingestionStatusLabel,
  isTerminalIngestionStatus,
} from "./ingestionProgress";

describe("ingestion progress display", () => {
  it("treats files with chunks as completed even if the backend status is still uploaded", () => {
    const file = {
      status: "uploaded",
      stage: "uploaded",
      progress: 0,
      chunk_count: 57,
    };

    expect(ingestionDisplayStatus(file)).toBe("ready");
    expect(ingestionDisplayStage(file)).toBe("ready");
    expect(ingestionProgressValue(file)).toBe(100);
    expect(isTerminalIngestionStatus(ingestionDisplayStatus(file))).toBe(true);
  });

  it("shows a non-zero upload progress before parsing starts", () => {
    expect(ingestionProgressValue({ status: "uploaded", stage: "uploaded", progress: 0 })).toBe(5);
    expect(ingestionStatusLabel("uploaded")).toBe("已上传");
    expect(ingestionStageLabel("uploaded")).toBe("上传");
  });

  it("maps the ingestion pipeline to visible intermediate progress values", () => {
    expect(ingestionProgressValue({ status: "processing", stage: "parsing" })).toBe(25);
    expect(ingestionProgressValue({ status: "processing", stage: "chunked" })).toBe(50);
    expect(ingestionProgressValue({ status: "processing", stage: "indexed" })).toBe(80);
    expect(ingestionProgressValue({ status: "ready", stage: "ready" })).toBe(100);
  });

  it("shows indexed-but-not-active documents as a terminal activation wait", () => {
    expect(
      ingestionProgressValue({
        status: "pending_activation",
        stage: "pending_activation",
        progress: 100,
      }),
    ).toBe(100);
    expect(ingestionStatusLabel("pending_activation")).toBe("待激活");
    expect(ingestionStageLabel("pending_activation")).toBe("等待索引激活");
    expect(ingestionStageLabel("current_release")).toBe("已发布");
    expect(isTerminalIngestionStatus("pending_activation")).toBe(true);
  });

  it("treats persisted change-job outcomes as terminal states", () => {
    expect(ingestionStatusLabel("succeeded")).toBe("已完成");
    expect(ingestionStatusLabel("cancelled")).toBe("已取消");
    expect(isTerminalIngestionStatus("succeeded")).toBe(true);
    expect(isTerminalIngestionStatus("cancelled")).toBe(true);
  });

  it("keeps explicit backend progress authoritative and clamps invalid values", () => {
    expect(ingestionProgressValue({ status: "processing", stage: "parsing", progress: 42 })).toBe(42);
    expect(ingestionProgressValue({ status: "processing", stage: "parsing", progress: 150 })).toBe(100);
    expect(ingestionProgressValue({ status: "processing", stage: "parsing", progress: -12 })).toBe(25);
  });
});
