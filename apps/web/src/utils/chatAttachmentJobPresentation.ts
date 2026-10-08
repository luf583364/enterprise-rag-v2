import type { ChatAttachmentJobStage } from "@/types/chatAttachments";

export function chatAttachmentStageLabel(stage?: ChatAttachmentJobStage): string {
  const labels: Partial<Record<ChatAttachmentJobStage, string>> = {
    queued: "上传完成，等待服务器处理…",
    validating: "上传完成，正在校验文件…",
    parsing: "文件校验完成，正在解析内容…",
    persisting: "解析完成，正在安全保存…",
  };
  return (stage && labels[stage]) || "服务器正在处理…";
}

export function chatAttachmentJobError(code: string | null): string {
  const messages: Record<string, string> = {
    ATTACHMENT_MODEL_UNAVAILABLE: "未配置可用的图片解析模型",
    ATTACHMENT_SOURCE_AUTHORIZATION_REQUIRED: "文件尚未获得外发解析授权",
    ATTACHMENT_ACCOUNT_PERMISSION_DENIED: "当前账号无附件解析权限",
    ATTACHMENT_MODEL_ACCESS_DENIED: "附件解析访问被拒绝",
    ATTACHMENT_JOB_CANCELLED: "附件处理已取消",
    ATTACHMENT_JOB_TIMED_OUT: "附件处理超时，请重试",
    ATTACHMENT_JOB_INTERRUPTED: "附件处理被中断，请重试",
    ATTACHMENT_TEXT_EMPTY: "附件中没有可分析的文字",
    ATTACHMENT_TYPE_UNSUPPORTED: "暂不支持这种文件格式",
  };
  return (code && messages[code]) || "附件处理失败，请重试";
}
