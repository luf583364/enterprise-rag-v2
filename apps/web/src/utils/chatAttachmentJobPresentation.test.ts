import { describe, expect, it } from "vitest";

import {
  chatAttachmentJobError,
  chatAttachmentStageLabel,
} from "./chatAttachmentJobPresentation";

describe("chat attachment job presentation", () => {
  it("shows server stages without presenting fake upload percentages", () => {
    expect(chatAttachmentStageLabel("validating")).toBe("上传完成，正在校验文件…");
    expect(chatAttachmentStageLabel("parsing")).toBe("文件校验完成，正在解析内容…");
    expect(chatAttachmentStageLabel("persisting")).toBe("解析完成，正在安全保存…");
  });

  it("maps safe job errors without exposing server detail", () => {
    expect(chatAttachmentJobError("ATTACHMENT_JOB_TIMED_OUT")).toBe(
      "附件处理超时，请重试",
    );
    expect(chatAttachmentJobError("ATTACHMENT_MODEL_UNAVAILABLE")).toBe("未配置可用的图片解析模型");
    expect(chatAttachmentJobError("ATTACHMENT_SOURCE_AUTHORIZATION_REQUIRED")).toBe("文件尚未获得外发解析授权");
    expect(chatAttachmentJobError("ATTACHMENT_ACCOUNT_PERMISSION_DENIED")).toBe("当前账号无附件解析权限");
    expect(chatAttachmentJobError("UNKNOWN_INTERNAL_VALUE")).toBe("附件处理失败，请重试");
  });
});
